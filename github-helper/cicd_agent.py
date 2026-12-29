"""
Autonomous Dev-URL CI/CD Pipeline Automation Agent for github-helper.
Implements the 6-phase Dev Deployment Runbook (Phases A-F, Steps 1-9):
  A. Analyze  - Inspect `dev` branch repo, extract env vars, build inventory, generate Dockerfile & .dockerignore
  B. Allocate - Read deployment registry & live VPS ports, reserve free host_port & container/compose names
  C. Configure - Generate docker-compose.dev.yml, .github/workflows/hostinger-dev.yaml, and GH Env manifest
  D. Route    - Generate DNS A record, Nginx site config, and Certbot SSL commands (approval-gated)
  E. Deploy   - Optionally commit/push to `dev` branch and provision VPS over SSH
  F. Record   - Persist structured deployment record in PostgreSQL (`deployment_records`) & state store
"""
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from repo_manager import clone_or_update_branch
from ssh_manager import get_github_ssh_env
from store import (
    find_repo,
    find_vm,
    load_state,
    new_id,
    now_iso,
    sanitize_slug,
    save_state,
)
from vm_manager import run_vm_command


def _extract_env_vars_from_repo(workspace_dir: Optional[Path]) -> List[str]:
    """Scan .env.example and source files for referenced environment variable names (never guessed)."""
    if not workspace_dir or not workspace_dir.exists():
        return ["PORT", "NODE_ENV"]

    found: Set[str] = set()
    env_ex = workspace_dir / ".env.example"
    if env_ex.exists():
        for line in env_ex.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                found.add(line.split("=", 1)[0].strip())

    patterns = [
        re.compile(r"process\.env\.([A-Z][A-Z0-9_]{1,50})"),
        re.compile(r"os\.(?:getenv|environ\.get)\(\s*['\"]([A-Z][A-Z0-9_]{1,50})['\"]"),
        re.compile(r"os\.environ\[\s*['\"]([A-Z][A-Z0-9_]{1,50})['\"]\s*\]"),
        re.compile(r"alias\s*=\s*['\"]([A-Z][A-Z0-9_]{1,50})['\"]"),
    ]
    for p in workspace_dir.rglob("*"):
        if not p.is_file() or any(part in (".git", "node_modules", ".venv", "__pycache__", "data") for part in p.parts):
            continue
        if p.suffix.lower() not in (".py", ".js", ".ts", ".mjs", ".cjs", ".go", ".yaml", ".yml"):
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        for pat in patterns:
            for m in pat.findall(text):
                found.add(m)

    ordered = sorted(found)
    return ordered[:30] if ordered else ["PORT"]


def _detect_health_and_streaming(workspace_dir: Optional[Path]) -> Dict[str, Any]:
    health_path = "/health"
    websocket_sse = False
    max_upload = "20M"

    if not workspace_dir or not workspace_dir.exists():
        return {"health_path": health_path, "websocket_sse": websocket_sse, "max_upload": max_upload}

    for p in workspace_dir.rglob("*"):
        if not p.is_file() or any(part in (".git", "node_modules", ".venv", "__pycache__", "data") for part in p.parts):
            continue
        if p.suffix.lower() not in (".py", ".js", ".ts", ".go"):
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        if "/api/health" in text:
            health_path = "/api/health"
        elif "/healthz" in text:
            health_path = "/healthz"
        elif "/health" in text:
            health_path = "/health"
        if any(k in text.lower() for k in ("websocket", "socket.io", "text/event-stream", "sse")):
            websocket_sse = True
        if any(k in text.lower() for k in ("multer", "upload", "multipart")):
            max_upload = "50M"

    return {"health_path": health_path, "websocket_sse": websocket_sse, "max_upload": max_upload}


def _detect_container_port(workspace_dir: Optional[Path], default_port: int) -> int:
    """Detect exposed port from Dockerfile EXPOSE or .env.example PORT before falling back."""
    if not workspace_dir or not workspace_dir.exists():
        return default_port
    dockerfile = workspace_dir / "Dockerfile"
    if dockerfile.exists():
        try:
            m = re.search(r"^\s*EXPOSE\s+(\d{2,5})", dockerfile.read_text(encoding="utf-8", errors="ignore"), re.MULTILINE)
            if m:
                port = int(m.group(1))
                if 1 <= port <= 65535:
                    return port
        except Exception:
            pass
    env_ex = workspace_dir / ".env.example"
    if env_ex.exists():
        try:
            m = re.search(r"^\s*(?:APP_PORT|PORT)\s*=\s*(\d{2,5})", env_ex.read_text(encoding="utf-8", errors="ignore"), re.MULTILINE)
            if m:
                port = int(m.group(1))
                if 1 <= port <= 65535:
                    return port
        except Exception:
            pass
    return default_port


def detect_repo_stack(workspace_dir: Optional[Path], runtime_override: str = "auto") -> Dict[str, Any]:
    """Phase A (Step 1): Inspect manifest files, entrypoints, ports, env vars, and health routes."""
    files: Set[str] = set()
    if workspace_dir and workspace_dir.exists():
        files = {p.name for p in workspace_dir.iterdir() if p.is_file()}

    if runtime_override and runtime_override != "auto":
        stack_type = runtime_override
    elif "package.json" in files:
        stack_type = "node"
    elif "requirements.txt" in files or "pyproject.toml" in files or "app.py" in files or "main.py" in files:
        stack_type = "python"
    elif "go.mod" in files:
        stack_type = "go"
    elif "Dockerfile" in files:
        stack_type = "docker"
    elif "index.html" in files:
        stack_type = "static"
    else:
        stack_type = "python"

    env_vars = _extract_env_vars_from_repo(workspace_dir)
    probe = _detect_health_and_streaming(workspace_dir)

    base_image = "python:3.12-slim"
    install_cmd = "pip install --no-cache-dir -r requirements.txt"
    start_cmd = '["python3", "app.py"]'
    container_port = 8000
    runtime_label = "Python 3.12"

    if stack_type == "node":
        base_image = "node:22-alpine"
        install_cmd = "npm ci --omit=dev" if "package-lock.json" in files else "npm install --omit=dev"
        start_cmd = '["npm", "run", "start"]'
        container_port = 5000
        runtime_label = "Node.js 22"
        if workspace_dir and (workspace_dir / "package.json").exists():
            try:
                pkg = json.loads((workspace_dir / "package.json").read_text(encoding="utf-8"))
                scripts = pkg.get("scripts") or {}
                if "start" not in scripts and (workspace_dir / "server.js").exists():
                    start_cmd = '["node", "server.js"]'
            except Exception:
                pass
    elif stack_type == "python":
        entry = "app.py"
        if workspace_dir and (workspace_dir / "main.py").exists() and not (workspace_dir / "app.py").exists():
            entry = "main.py"
        base_image = "python:3.12-slim"
        install_cmd = "pip install --no-cache-dir -r requirements.txt" if "requirements.txt" in files else "echo 'No requirements.txt'"
        start_cmd = f'["python3", "{entry}"]'
        container_port = 8000
        runtime_label = "Python 3.12"
    elif stack_type == "go":
        base_image = "golang:1.22-alpine"
        install_cmd = "go mod download"
        start_cmd = '["/app/server"]'
        container_port = 8080
        runtime_label = "Go 1.22"
    elif stack_type == "static":
        base_image = "nginx:1.27-alpine"
        install_cmd = "echo 'Static bundle'"
        start_cmd = '["nginx", "-g", "daemon off;"]'
        container_port = 80
        runtime_label = "Nginx Static"

    container_port = _detect_container_port(workspace_dir, container_port)

    return {
        "stack": stack_type,
        "runtime_label": runtime_label,
        "base_image": base_image,
        "install_cmd": install_cmd,
        "start_cmd": start_cmd,
        "container_port": container_port,
        "bind_address": "0.0.0.0",
        "health_path": probe["health_path"],
        "websocket_sse": probe["websocket_sse"],
        "max_upload": probe["max_upload"],
        "env_var_names": env_vars,
        "has_dockerfile": "Dockerfile" in files,
        "files_found": sorted([f for f in files][:25]),
    }


def _allocate_host_port(
    state: Dict[str, Any],
    preferred_port: Optional[int],
    vm: Dict[str, Any],
    project_slug: str,
    live_check: bool = False,
) -> Dict[str, Any]:
    """Phase B (Step 3): Check deployment_records registry + live VPS ports to choose a free host_port."""
    used_ports: Set[int] = set()
    existing_rec = None
    for rec in state.get("deployment_records", []):
        if rec.get("project") == project_slug:
            existing_rec = rec
        elif rec.get("host_port"):
            used_ports.add(int(rec["host_port"]))

    if existing_rec and existing_rec.get("host_port") and not preferred_port:
        candidate = int(existing_rec["host_port"])
    else:
        candidate = int(preferred_port or 5060)

    while candidate in used_ports:
        candidate += 1

    vps_ports_checked = False
    if live_check:
        try:
            probe = run_vm_command(
                vm,
                "ss -ltn 2>/dev/null || netstat -ltn 2>/dev/null || true",
                timeout=12,
            )
            if probe["returncode"] == 0:
                vps_ports_checked = True
                while f":{candidate} " in probe["stdout"] or f":{candidate}\t" in probe["stdout"]:
                    candidate += 1
        except Exception:
            pass

    return {
        "host_port": candidate,
        "registry_used_ports": sorted(used_ports),
        "vps_ports_checked": vps_ports_checked,
    }


def _build_dockerfile(stack_info: Dict[str, Any], container_port: int, health_path: str) -> str:
    stack = stack_info["stack"]
    base = stack_info["base_image"]
    install_cmd = stack_info["install_cmd"]
    start_cmd = stack_info["start_cmd"]

    if stack == "node":
        return f"""FROM {base}

WORKDIR /app

RUN apk add --no-cache curl \\
    && addgroup -S appgroup \\
    && adduser -S appuser -G appgroup

COPY package*.json ./
RUN {install_cmd} && npm cache clean --force

COPY --chown=appuser:appgroup . .

USER appuser

ENV PORT={container_port}
EXPOSE {container_port}

HEALTHCHECK --interval=30s --timeout=10s --start-period=20s --retries=3 \\
    CMD curl -fsS http://127.0.0.1:{container_port}{health_path} || exit 1

CMD {start_cmd}
"""
    if stack == "go":
        return f"""FROM {base} AS builder
WORKDIR /src
COPY go.* ./
RUN {install_cmd}
COPY . .
RUN CGO_ENABLED=0 GOOS=linux go build -o /out/server .

FROM alpine:3.20
WORKDIR /app
RUN apk add --no-cache curl ca-certificates \\
    && addgroup -S appgroup && adduser -S appuser -G appgroup
COPY --from=builder --chown=appuser:appgroup /out/server /app/server
USER appuser
ENV PORT={container_port}
EXPOSE {container_port}
HEALTHCHECK --interval=30s --timeout=10s --start-period=20s --retries=3 \\
    CMD curl -fsS http://127.0.0.1:{container_port}{health_path} || exit 1
CMD ["/app/server"]
"""
    # Python / default Debian slim template
    return f"""FROM {base}

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends curl \\
    && rm -rf /var/lib/apt/lists/* \\
    && groupadd -r appgroup && useradd -r -g appgroup appuser

COPY requirements*.txt ./
RUN if [ -f requirements.txt ]; then pip install --no-cache-dir -r requirements.txt; fi

COPY --chown=appuser:appgroup . .

USER appuser

ENV PORT={container_port}
ENV HOST=0.0.0.0
EXPOSE {container_port}

HEALTHCHECK --interval=30s --timeout=10s --start-period=20s --retries=3 \\
    CMD curl -fsS http://127.0.0.1:{container_port}{health_path} || exit 1

CMD {start_cmd}
"""


def _build_dockerignore(stack: str) -> str:
    extra = "node_modules\nnpm-debug.log*\n" if stack == "node" else "__pycache__\n*.pyc\n.venv\nvenv\n"
    return f""".git
.github
{extra}Dockerfile*
docker-compose*.yml
.dockerignore
.env
.env.*
!.env.example
*.pem
*.key
*.p12
*.pfx
*.log
logs
.vscode
.idea
.DS_Store
tmp
temp
.cache
"""


def generate_runbook_artifacts(
    repo_full_name: str,
    vm: Dict[str, Any],
    stack_info: Dict[str, Any],
    branch: str,
    host_port: int,
    container_port: int,
    hostname: str,
    acr_repo: str,
    runner_label: str,
    gh_env: str,
    service_name: str = "backend",
    cpu_limit: str = "1",
    mem_limit: str = "1G",
) -> Dict[str, Any]:
    """Steps 2-9: Synthesize Dockerfile, .dockerignore, docker-compose.dev.yml, hostinger-dev.yaml, Nginx & Certbot."""
    project_slug = sanitize_slug(repo_full_name.split("/")[-1], "app")
    compose_project = f"{project_slug}-dev"
    container_name = f"dev-{project_slug}"
    deploy_base = (vm.get("deploy_path") or f"/home/{vm.get('username', 'ubuntu')}/Products/Dev").rstrip("/")
    deploy_path = deploy_base if deploy_base.endswith(project_slug) else f"{deploy_base}/{project_slug}"
    health_path = stack_info["health_path"]
    env_var_names: List[str] = stack_info.get("env_var_names") or ["PORT"]

    secret_keywords = ("KEY", "SECRET", "PASSWORD", "TOKEN", "DATABASE_URL", "URI", "PASS")
    env_vars_plain = [v for v in env_var_names if not any(k in v for k in secret_keywords)]
    env_vars_secret = [v for v in env_var_names if any(k in v for k in secret_keywords)]

    env_mappings_lines = []
    for v in env_vars_secret:
        env_mappings_lines.append(f"          {v}: ${{{{ secrets.{v} }}}}")
    for v in env_vars_plain:
        env_mappings_lines.append(f"          {v}: ${{{{ vars.{v} }}}}")
    env_mappings_block = "\n".join(env_mappings_lines)
    env_keys_space = " ".join(env_var_names)

    dockerfile = _build_dockerfile(stack_info, container_port, health_path)
    dockerignore = _build_dockerignore(stack_info["stack"])

    compose_yaml = f"""name: {compose_project}

services:
  {service_name}:
    image: ${{ACR_REGISTRY}}/{acr_repo}:${{IMAGE_TAG}}
    container_name: {container_name}
    ports:
      - "{host_port}:{container_port}"
    env_file:
      - path: .env
        required: true
    restart: unless-stopped
    extra_hosts:
      - "host.docker.internal:host-gateway"
    deploy:
      resources:
        limits:
          cpus: "{cpu_limit}"
          memory: {mem_limit}
        reservations:
          cpus: "0.1"
          memory: 64M
    healthcheck:
      test: ["CMD-SHELL", "curl -fsS http://127.0.0.1:{container_port}{health_path} || exit 1"]
      interval: 30s
      timeout: 10s
      retries: 3
      start_period: 20s
    logging:
      driver: "json-file"
      options:
        max-size: "20m"
        max-file: "3"
    labels:
      app: "{project_slug}"
      env: "dev"
      team: "algorizz"
"""

    workflow_yaml = f"""name: Deploy {repo_full_name} - Dev

on:
  push:
    branches:
      - {branch}
  workflow_dispatch:

concurrency:
  group: {project_slug}-dev-deploy
  cancel-in-progress: false

env:
  ACR_REPO: {acr_repo}
  DEPLOY_PATH: {deploy_path}
  CONTAINER_NAME: {container_name}
  HOST_PORT: "{host_port}"
  HEALTH_PATH: {health_path}

jobs:
  build:
    runs-on: {runner_label}
    environment: {gh_env}
    outputs:
      image_tag: ${{{{ steps.tag.outputs.image_tag }}}}
    steps:
      - name: Checkout
        uses: actions/checkout@v4

      - name: Generate immutable image tag
        id: tag
        run: |
          SHORT_SHA=$(echo "$GITHUB_SHA" | cut -c1-7)
          echo "image_tag=${{SHORT_SHA}}-$(date +'%Y%m%d-%H%M')" >> "$GITHUB_OUTPUT"

      - name: Login to ACR
        env:
          ACR_PASSWORD: ${{{{ secrets.ACR_PASSWORD }}}}
        run: |
          echo "$ACR_PASSWORD" | docker login "${{{{ vars.ACR_REGISTRY }}}}" -u "${{{{ secrets.ACR_USERNAME }}}}" --password-stdin

      - name: Build and push
        run: |
          IMAGE="${{{{ vars.ACR_REGISTRY }}}}/${{ACR_REPO}}:${{{{ steps.tag.outputs.image_tag }}}}"
          docker build -t "$IMAGE" .
          docker push "$IMAGE"

      - name: Clean up runner (this build only)
        if: always()
        run: |
          docker rmi "${{{{ vars.ACR_REGISTRY }}}}/${{ACR_REPO}}:${{{{ steps.tag.outputs.image_tag }}}}" || true
          docker image prune -f

  deploy:
    needs: build
    runs-on: {runner_label}
    environment: {gh_env}
    steps:
      - name: Checkout
        uses: actions/checkout@v4

      - name: Render runtime env file
        env:
          ENV_KEYS: >-
            {env_keys_space}
{env_mappings_block}
        run: |
          set -euo pipefail
          umask 077
          : > runtime.env
          for name in $ENV_KEYS; do
            value="${{!name:-}}"
            if [ -z "$value" ]; then
              echo "::error::Missing value for $name"
              exit 1
            fi
            printf '%s=%s\\n' "$name" "$value" >> runtime.env
          done

      - name: Copy Compose file and env file to VPS
        uses: appleboy/scp-action@v0.1.7
        with:
          host: ${{{{ vars.SSH_HOST }}}}
          username: ${{{{ vars.SSH_USER }}}}
          key: ${{{{ secrets.SSH_PRIVATE_KEY }}}}
          source: "docker-compose.dev.yml,runtime.env"
          target: ${{{{ env.DEPLOY_PATH }}}}

      - name: Deploy on VPS
        uses: appleboy/ssh-action@v1.0.3
        env:
          ACR_REGISTRY: ${{{{ vars.ACR_REGISTRY }}}}
          ACR_USERNAME: ${{{{ secrets.ACR_USERNAME }}}}
          ACR_PASSWORD: ${{{{ secrets.ACR_PASSWORD }}}}
          IMAGE_TAG: ${{{{ needs.build.outputs.image_tag }}}}
        with:
          host: ${{{{ vars.SSH_HOST }}}}
          username: ${{{{ vars.SSH_USER }}}}
          key: ${{{{ secrets.SSH_PRIVATE_KEY }}}}
          script_stop: true
          envs: ACR_REGISTRY,ACR_USERNAME,ACR_PASSWORD,IMAGE_TAG,ACR_REPO,DEPLOY_PATH,CONTAINER_NAME,HOST_PORT,HEALTH_PATH
          script: |
            set -euo pipefail
            cd "$DEPLOY_PATH"
            COMPOSE="docker compose --env-file .deploy.env -f docker-compose.dev.yml"

            PREV_TAG=""
            [ -f .last_good_tag ] && PREV_TAG=$(cat .last_good_tag)

            install -m 600 runtime.env .env
            rm -f runtime.env
            printf 'ACR_REGISTRY=%s\\nIMAGE_TAG=%s\\n' "$ACR_REGISTRY" "$IMAGE_TAG" > .deploy.env

            echo "$ACR_PASSWORD" | docker login "$ACR_REGISTRY" -u "$ACR_USERNAME" --password-stdin

            $COMPOSE config > /dev/null
            $COMPOSE pull
            $COMPOSE up -d --force-recreate --remove-orphans

            healthy=false
            sleep 15
            for i in $(seq 1 24); do
              state=$(docker inspect --format '{{{{if .State.Health}}}}{{{{.State.Health.Status}}}}{{{{else}}}}none{{{{end}}}}' "$CONTAINER_NAME" 2>/dev/null || echo missing)
              if [ "$state" = "healthy" ] && curl -fsS "http://127.0.0.1:${{HOST_PORT}}${{HEALTH_PATH}}" > /dev/null; then
                healthy=true
                break
              fi
              sleep 5
            done

            if [ "$healthy" = true ]; then
              echo "$IMAGE_TAG" > .last_good_tag
              echo "Deployed ${{ACR_REPO}}:${{IMAGE_TAG}}"
              docker images "${{ACR_REGISTRY}}/${{ACR_REPO}}" --format '{{{{.Tag}}}}' \\
                | tail -n +4 | grep -v -x -e "$IMAGE_TAG" -e "$PREV_TAG" \\
                | xargs -r -I{{}} docker rmi "${{ACR_REGISTRY}}/${{ACR_REPO}}:{{}}" || true
              exit 0
            fi

            echo "Health gate failed for ${{IMAGE_TAG}}. Last logs:"
            docker logs --tail 100 "$CONTAINER_NAME" || true

            if [ -n "$PREV_TAG" ]; then
              echo "Rolling back to ${{PREV_TAG}}"
              printf 'ACR_REGISTRY=%s\\nIMAGE_TAG=%s\\n' "$ACR_REGISTRY" "$PREV_TAG" > .deploy.env
              $COMPOSE up -d --force-recreate
              echo "ROLLED BACK to ${{PREV_TAG}}; ${{IMAGE_TAG}} failed"
            else
              echo "FIRST DEPLOYMENT FAILED: no previous tag to roll back to. Container left in place for debugging."
            fi
            exit 1
"""

    ws_upgrade_block = ""
    if stack_info.get("websocket_sse"):
        ws_upgrade_block = """
        # WebSocket & SSE streaming support
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection $connection_upgrade;
        proxy_buffering off;
        proxy_cache off;"""

    nginx_site = f"""server {{
    listen 80;
    server_name {hostname};

    client_max_body_size {stack_info['max_upload']};

    location / {{
        proxy_pass http://127.0.0.1:{host_port};
        proxy_http_version 1.1;

        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;{ws_upgrade_block}

        proxy_connect_timeout 1200s;
        proxy_send_timeout 1200s;
        proxy_read_timeout 1200s;
        send_timeout 1200s;
    }}
}}
"""

    certbot_commands = f"""# Step 7: Verify DNS A record points to {vm['host']}
dig +short {hostname}

# Step 8: Enable Nginx site and reload safely
sudo ln -sf /etc/nginx/sites-available/{hostname} /etc/nginx/sites-enabled/{hostname}
sudo nginx -t
sudo systemctl reload nginx

# Step 9: Issue SSL certificate via Certbot
sudo certbot --nginx -d {hostname}
sudo nginx -t
sudo systemctl reload nginx
curl -I https://{hostname}
sudo certbot renew --dry-run
"""

    github_variables = [
        {"name": "ACR_REGISTRY", "value_hint": "yourregistry.azurecr.io"},
        {"name": "ACR_NAME", "value_hint": "yourregistry"},
        {"name": "SSH_HOST", "value_hint": vm["host"]},
        {"name": "SSH_USER", "value_hint": vm["username"]},
        *[{"name": v, "value_hint": f"dev value for {v}"} for v in env_vars_plain],
    ]
    github_secrets = [
        {"name": "SSH_PRIVATE_KEY", "value_hint": "Private key matching ~/.ssh/authorized_keys on VPS"},
        {"name": "ACR_USERNAME", "value_hint": "ACR service principal or token name"},
        {"name": "ACR_PASSWORD", "value_hint": "ACR password or token"},
        *[{"name": v, "value_hint": f"secret value for {v}"} for v in env_vars_secret],
    ]

    return {
        "project_slug": project_slug,
        "compose_project": compose_project,
        "container_name": container_name,
        "deploy_path": deploy_path,
        "acr_repo": acr_repo,
        "hostname": hostname,
        "nginx_site_path": f"/etc/nginx/sites-available/{hostname}",
        "dockerfile_path": "Dockerfile",
        "dockerfile": dockerfile,
        "dockerignore_path": ".dockerignore",
        "dockerignore": dockerignore,
        "compose_path": "docker-compose.dev.yml",
        "compose_yaml": compose_yaml,
        "workflow_path": ".github/workflows/hostinger-dev.yaml",
        "workflow_yaml": workflow_yaml,
        "nginx_site": nginx_site,
        "certbot_commands": certbot_commands,
        "github_variables": github_variables,
        "github_secrets": github_secrets,
    }


def run_cicd_setup_agent(
    repo_id: str,
    vm_id: str,
    branch: str = "dev",
    mode: str = "dry_run",
    push_to_dev: bool = False,
    provision_vm: bool = False,
    approve_routing: bool = False,
    create_dev_if_missing: bool = False,
    app_port: Optional[int] = None,
    hostname: str = "",
    acr_repo: str = "",
    runner_label: str = "algorizz-self-hosted-runner",
    gh_env: str = "development",
    health_path: str = "",
) -> Dict[str, Any]:
    """Execute Phases A-F of the Dev Deployment Runbook."""
    state = load_state()
    repo = find_repo(state, repo_id)
    vm = find_vm(state, vm_id)

    if not repo:
        raise ValueError(f"Repository '{repo_id}' not found. Connect a repository first.")
    if not vm:
        raise ValueError(f"VM '{vm_id}' not found. Add a VM connection first.")

    target_branch = (branch or repo.get("target_branch") or "dev").strip()
    project_slug = sanitize_slug(repo["full_name"].split("/")[-1], "app")
    effective_hostname = (hostname or f"dev.{project_slug}.algorizz.com").strip()
    effective_acr_repo = (acr_repo or project_slug).strip()
    effective_runner = (runner_label or "algorizz-self-hosted-runner").strip()
    effective_gh_env = (gh_env or "development").strip()

    logs: List[str] = []
    phases: List[Dict[str, Any]] = []
    workspace_path: Optional[Path] = None
    checkout_ok = False

    # PHASE A: ANALYZE (Steps 1-2)
    logs.append(f"[Phase A: Analyze] Connecting to {repo['full_name']} (branch: {target_branch}) via GitHub SSH...")
    try:
        checkout = clone_or_update_branch(
            ssh_url=repo["ssh_url"],
            full_name=repo["full_name"],
            branch=target_branch,
            create_if_missing=create_dev_if_missing,
        )
        workspace_path = Path(checkout["workspace_dir"])
        checkout_ok = True
        logs.append(f"[Phase A] Checked out '{target_branch}' into {workspace_path}")
    except Exception as exc:
        if mode == "dry_run":
            logs.append(f"[Phase A] SSH checkout skipped in dry_run ({exc}). Using template defaults.")
        else:
            phases.append({"step": "Phase A: Analyze", "status": "failed", "detail": str(exc)})
            raise RuntimeError(f"Phase A failed connecting to '{target_branch}': {exc}") from exc

    stack_info = detect_repo_stack(workspace_path, runtime_override=vm.get("runtime", "auto"))
    if health_path.strip():
        stack_info["health_path"] = health_path.strip()
    container_port = int(stack_info["container_port"])
    repo["detected_stack"] = stack_info["stack"]
    phases.append({
        "step": "Phase A: Analyze",
        "status": "passed",
        "detail": f"stack={stack_info['stack']}, env_vars={len(stack_info['env_var_names'])}, health={stack_info['health_path']}",
    })

    # PHASE B: ALLOCATE (Step 3)
    alloc = _allocate_host_port(
        state=state,
        preferred_port=app_port or vm.get("app_port"),
        vm=vm,
        project_slug=project_slug,
        live_check=(mode == "live" and provision_vm),
    )
    host_port = int(alloc["host_port"])
    logs.append(f"[Phase B: Allocate] Reserved host_port={host_port} -> container_port={container_port}, container=dev-{project_slug}")
    phases.append({
        "step": "Phase B: Allocate",
        "status": "passed",
        "detail": f"host_port={host_port}, container=dev-{project_slug}, vps_checked={alloc['vps_ports_checked']}",
    })

    # PHASE C: CONFIGURE (Steps 4-6)
    artifacts = generate_runbook_artifacts(
        repo_full_name=repo["full_name"],
        vm=vm,
        stack_info=stack_info,
        branch=target_branch,
        host_port=host_port,
        container_port=container_port,
        hostname=effective_hostname,
        acr_repo=effective_acr_repo,
        runner_label=effective_runner,
        gh_env=effective_gh_env,
    )
    logs.append(f"[Phase C: Configure] Generated Dockerfile, .dockerignore, docker-compose.dev.yml, and {artifacts['workflow_path']}")
    phases.append({
        "step": "Phase C: Configure",
        "status": "passed",
        "detail": f"{artifacts['workflow_path']} + docker-compose.dev.yml ({len(artifacts['github_secrets'])} secrets)",
    })

    if workspace_path and workspace_path.exists():
        for rel_path, content in [
            (artifacts["dockerfile_path"], artifacts["dockerfile"]),
            (artifacts["dockerignore_path"], artifacts["dockerignore"]),
            (artifacts["compose_path"], artifacts["compose_yaml"]),
            (artifacts["workflow_path"], artifacts["workflow_yaml"]),
        ]:
            target_f = workspace_path / rel_path
            target_f.parent.mkdir(parents=True, exist_ok=True)
            if rel_path == "Dockerfile" and target_f.exists() and stack_info.get("has_dockerfile"):
                continue
            target_f.write_text(content, encoding="utf-8")

    # PHASE D: ROUTE (Steps 7-9 — human-approval gated)
    nginx_configured = False
    if mode == "live" and approve_routing:
        logs.append(f"[Phase D: Route] Approval granted. Configuring Nginx site for {effective_hostname} on VPS...")
        nginx_script = f"""set -euo pipefail
mkdir -p /tmp/chassis-nginx
cat <<'NGINXCONF' > /tmp/chassis-nginx/{effective_hostname}
{artifacts['nginx_site']}
NGINXCONF
sudo mv /tmp/chassis-nginx/{effective_hostname} /etc/nginx/sites-available/{effective_hostname}
sudo ln -sf /etc/nginx/sites-available/{effective_hostname} /etc/nginx/sites-enabled/{effective_hostname}
sudo nginx -t
sudo systemctl reload nginx
echo "NGINX_ROUTED:{effective_hostname}"
"""
        r_res = run_vm_command(vm, nginx_script, timeout=30)
        if r_res["returncode"] == 0:
            nginx_configured = True
            phases.append({"step": "Phase D: Route", "status": "passed", "detail": f"Nginx site enabled for {effective_hostname}"})
            logs.append(f"[Phase D: Route] {r_res['stdout']}")
        else:
            phases.append({"step": "Phase D: Route", "status": "failed", "detail": r_res["stderr"] or r_res["stdout"]})
            logs.append(f"[Phase D: Route] Warning: {r_res['stderr'] or r_res['stdout']}")
    else:
        reason = "Awaiting human approval (approve_routing=false)" if mode == "live" else "Dry-run preview (DNS/Nginx/Certbot manifest generated)"
        phases.append({"step": "Phase D: Route", "status": "skipped", "detail": reason})
        logs.append(f"[Phase D: Route] {reason}")

    # PHASE E: DEPLOY (Push workflow to `dev` + prepare VPS deploy_path)
    pushed = False
    vm_provisioned = False
    if mode == "live" and push_to_dev:
        if not checkout_ok or not workspace_path:
            raise RuntimeError("Cannot push to dev branch without a valid SSH checkout.")
        env = get_github_ssh_env()
        subprocess.run(
            ["git", "-C", str(workspace_path), "add", "Dockerfile", ".dockerignore", "docker-compose.dev.yml", artifacts["workflow_path"]],
            check=True,
            env=env,
        )
        status_res = subprocess.run(["git", "-C", str(workspace_path), "status", "--porcelain"], capture_output=True, text=True, env=env)
        if status_res.stdout.strip():
            subprocess.run(
                ["git", "-C", str(workspace_path), "commit", "-m", f"ci: add dev runbook pipeline for {effective_hostname}"],
                check=True,
                capture_output=True,
                text=True,
                env=env,
            )
            push_res = subprocess.run(
                ["git", "-C", str(workspace_path), "push", "-u", "origin", target_branch],
                capture_output=True,
                text=True,
                timeout=30,
                env=env,
            )
            if push_res.returncode != 0:
                err = push_res.stderr.strip() or push_res.stdout.strip()
                phases.append({"step": "Phase E: Deploy", "status": "failed", "detail": err})
                raise RuntimeError(f"Failed pushing CI/CD files to {target_branch}: {err}")
            pushed = True
            logs.append(f"[Phase E: Deploy] Pushed runbook workflow & compose to {repo['full_name']}@{target_branch}")
        else:
            logs.append("[Phase E: Deploy] Workflow & compose already up-to-date on dev branch.")

    if mode == "live" and provision_vm:
        vps_prep = f"""set -euo pipefail
mkdir -p "{artifacts['deploy_path']}"
cat <<'COMPOSEEOF' > "{artifacts['deploy_path']}/docker-compose.dev.yml"
{artifacts['compose_yaml']}
COMPOSEEOF
chmod 750 "{artifacts['deploy_path']}"
echo "VPS_READY:{artifacts['deploy_path']}"
"""
        vm_res = run_vm_command(vm, vps_prep, timeout=30)
        if vm_res["returncode"] == 0:
            vm_provisioned = True
            vm["status"] = "connected"
            logs.append(f"[Phase E: Deploy] Prepared VPS directory {artifacts['deploy_path']}")
            phases.append({"step": "Phase E: Deploy", "status": "passed", "detail": f"Pushed={pushed}, VPS directory prepared"})
        else:
            phases.append({"step": "Phase E: Deploy", "status": "failed", "detail": vm_res["stderr"] or vm_res["stdout"]})
            logs.append(f"[Phase E: Deploy] VPS prep warning: {vm_res['stderr'] or vm_res['stdout']}")
    else:
        phases.append({"step": "Phase E: Deploy", "status": "skipped", "detail": "Preview/dry-run mode"})

    # PHASE F: RECORD (Store deployment record in PostgreSQL + state)
    deployment_record = {
        "project": project_slug,
        "environment": "dev",
        "vps": vm["name"],
        "project_path": artifacts["deploy_path"],
        "compose_file": "docker-compose.dev.yml",
        "container_name": artifacts["container_name"],
        "acr_repository": effective_acr_repo,
        "host_port": host_port,
        "container_port": container_port,
        "health_path": stack_info["health_path"],
        "hostname": effective_hostname,
        "nginx_site": artifacts["nginx_site_path"],
        "branch": target_branch,
        "last_good_tag": "pending-first-build",
    }

    recs = [r for r in state.get("deployment_records", []) if r.get("project") != project_slug]
    recs.insert(0, deployment_record)
    state["deployment_records"] = recs
    phases.append({"step": "Phase F: Record", "status": "passed", "detail": f"Recorded {project_slug} on port {host_port} ({effective_hostname})"})
    logs.append(f"[Phase F: Record] Saved deployment record for {project_slug} -> https://{effective_hostname}")

    run_record = {
        "id": new_id("cicd"),
        "repo_id": repo["id"],
        "repo_name": repo["full_name"],
        "branch": target_branch,
        "vm_id": vm["id"],
        "vm_name": vm["name"],
        "vm_host": vm["host"],
        "mode": mode,
        "pushed_to_dev": pushed,
        "vm_provisioned": vm_provisioned,
        "nginx_configured": nginx_configured,
        "stack": stack_info["stack"],
        "hostname": effective_hostname,
        "dev_url": f"https://{effective_hostname}",
        "host_port": host_port,
        "container_port": container_port,
        "health_path": stack_info["health_path"],
        "app_dir": artifacts["deploy_path"],
        "workflow_path": artifacts["workflow_path"],
        "workflow_yaml": artifacts["workflow_yaml"],
        "compose_yaml": artifacts["compose_yaml"],
        "dockerfile": artifacts["dockerfile"],
        "dockerignore": artifacts["dockerignore"],
        "nginx_site": artifacts["nginx_site"],
        "certbot_commands": artifacts["certbot_commands"],
        "deploy_script_path": "docker-compose.dev.yml",
        "deploy_script": artifacts["compose_yaml"],
        "github_variables": artifacts["github_variables"],
        "secrets_checklist": artifacts["github_secrets"],
        "deployment_record": deployment_record,
        "inventory": stack_info,
        "steps": phases,
        "logs": logs,
        "status": "COMPLETED",
        "created_at": now_iso(),
    }

    state["cicd_runs"].insert(0, run_record)
    state["cicd_runs"] = state["cicd_runs"][:30]
    save_state(state)
    return run_record
