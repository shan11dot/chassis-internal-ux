"""
GitHub Repository Manager for github-helper.
Discovers repositories from the user's GitHub account, verifies SSH connectivity,
inspects branches (targeting the `dev` branch), and clones/updates local workspaces.
"""
import json
import re
import subprocess
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ssh_manager import get_github_ssh_env
from store import (
    WORKSPACES_DIR,
    ensure_data_dirs,
    find_repo,
    load_state,
    new_id,
    now_iso,
    sanitize_slug,
    save_state,
)


def normalize_repo_identifier(repo_input: str) -> Tuple[str, str]:
    """
    Convert 'owner/repo', 'https://github.com/owner/repo(.git)', or
    'git@github.com:owner/repo.git' into (full_name, ssh_url).
    """
    raw = repo_input.strip()
    if not raw:
        raise ValueError("Repository name or URL is required.")

    ssh_match = re.match(r"^git@github\.com:([^/]+/[^/]+?)(?:\.git)?/?$", raw)
    if ssh_match:
        full_name = ssh_match.group(1)
        return full_name, f"git@github.com:{full_name}.git"

    https_match = re.match(r"^https?://github\.com/([^/]+/[^/]+?)(?:\.git)?/?$", raw)
    if https_match:
        full_name = https_match.group(1)
        return full_name, f"git@github.com:{full_name}.git"

    slug_match = re.match(r"^([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?$", raw)
    if slug_match:
        full_name = slug_match.group(1)
        return full_name, f"git@github.com:{full_name}.git"

    raise ValueError(
        f"Unrecognized GitHub repository format '{repo_input}'. "
        "Use 'owner/repo' or 'git@github.com:owner/repo.git'."
    )


def fetch_github_account_repos(
    username: Optional[str] = None,
    pat_token: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Fetch repositories from the user's GitHub account via GitHub REST API.
    Uses PAT if provided/saved (supports private repos); otherwise fetches public repos for username.
    """
    state = load_state()
    gh = state["github"]
    token = (pat_token if pat_token is not None else gh.get("pat_token", "")).strip()
    user = (username if username is not None else gh.get("username", "")).strip()

    if token:
        url = "https://api.github.com/user/repos?per_page=100&sort=updated&affiliation=owner,collaborator,organization_member"
        headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "User-Agent": "ChassisInternal-GitHub-Helper",
        }
    elif user:
        url = f"https://api.github.com/users/{user}/repos?per_page=100&sort=updated"
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "ChassisInternal-GitHub-Helper",
        }
    else:
        raise ValueError(
            "Provide a GitHub username (or run SSH test to auto-detect it) "
            "or add a GitHub Personal Access Token to fetch private & public repos."
        )

    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"GitHub API error ({e.code}): {body[:300]}") from e
    except Exception as exc:
        raise RuntimeError(f"Failed to contact GitHub API: {exc}") from exc

    repos = []
    for item in payload:
        full_name = item.get("full_name", "")
        repos.append({
            "full_name": full_name,
            "name": item.get("name", ""),
            "owner": (item.get("owner") or {}).get("login", ""),
            "private": bool(item.get("private", False)),
            "ssh_url": item.get("ssh_url") or f"git@github.com:{full_name}.git",
            "default_branch": item.get("default_branch", "main"),
            "description": item.get("description") or "",
            "updated_at": item.get("updated_at") or "",
        })

    return {"count": len(repos), "username": user, "used_token": bool(token), "repos": repos}


def list_remote_branches(ssh_url: str) -> List[str]:
    """List remote branches of a repository over SSH using git ls-remote."""
    env = get_github_ssh_env()
    res = subprocess.run(
        ["git", "ls-remote", "--heads", ssh_url],
        capture_output=True,
        text=True,
        timeout=20,
        env=env,
    )
    if res.returncode != 0:
        err = res.stderr.strip() or res.stdout.strip() or "git ls-remote failed"
        raise RuntimeError(f"Unable to reach '{ssh_url}' via SSH: {err}")

    branches: List[str] = []
    for line in res.stdout.splitlines():
        parts = line.strip().split("\t")
        if len(parts) == 2 and parts[1].startswith("refs/heads/"):
            branches.append(parts[1].replace("refs/heads/", "", 1))
    return branches


def connect_repository(
    repo_input: str,
    target_branch: str = "dev",
    verify_ssh: bool = True,
) -> Dict[str, Any]:
    """Connect a GitHub repository via SSH, inspect its branches, and save it."""
    full_name, ssh_url = normalize_repo_identifier(repo_input)
    branch_name = (target_branch or "dev").strip()

    branches: List[str] = []
    status = "connected"
    ssh_error = ""

    if verify_ssh:
        try:
            branches = list_remote_branches(ssh_url)
        except Exception as exc:
            status = "ssh_error"
            ssh_error = str(exc)
    else:
        status = "saved_unverified"

    has_dev = branch_name in branches
    default_branch = "main" if "main" in branches else ("master" if "master" in branches else (branches[0] if branches else "main"))

    state = load_state()
    existing = find_repo(state, full_name)
    record = {
        "id": existing["id"] if existing else new_id("repo"),
        "full_name": full_name,
        "ssh_url": ssh_url,
        "target_branch": branch_name,
        "default_branch": default_branch,
        "branches": branches,
        "has_dev_branch": has_dev,
        "status": status,
        "ssh_error": ssh_error,
        "detected_stack": existing.get("detected_stack", "") if existing else "",
        "last_checked_at": now_iso(),
        "created_at": existing.get("created_at", now_iso()) if existing else now_iso(),
    }

    if existing:
        state["repos"] = [record if r["id"] == existing["id"] else r for r in state["repos"]]
    else:
        state["repos"].append(record)
    save_state(state)
    return record


def remove_repository(repo_id: str) -> bool:
    state = load_state()
    before = len(state["repos"])
    state["repos"] = [r for r in state["repos"] if r["id"] != repo_id and r["full_name"] != repo_id]
    save_state(state)
    return len(state["repos"]) < before


def clone_or_update_branch(
    ssh_url: str,
    full_name: str,
    branch: str = "dev",
    create_if_missing: bool = False,
) -> Dict[str, Any]:
    """
    Clone or update the specified branch (default: `dev`) into a managed workspace
    under github-helper/data/workspaces/.
    """
    ensure_data_dirs()
    env = get_github_ssh_env()
    slug = sanitize_slug(full_name.replace("/", "_"), "repo")
    workspace_dir = WORKSPACES_DIR / slug

    remote_branches = list_remote_branches(ssh_url)
    branch_exists = branch in remote_branches

    if not branch_exists and not create_if_missing:
        raise RuntimeError(
            f"Branch '{branch}' does not exist in {full_name}. "
            f"Available branches: {remote_branches or ['(none)']}. "
            "Enable 'Create dev branch if missing' to branch it automatically."
        )

    if workspace_dir.exists() and (workspace_dir / ".git").exists():
        # Fetch and reset cleanly
        subprocess.run(["git", "-C", str(workspace_dir), "remote", "set-url", "origin", ssh_url], check=True, env=env)
        subprocess.run(["git", "-C", str(workspace_dir), "fetch", "origin"], check=True, capture_output=True, text=True, env=env)
    else:
        if workspace_dir.exists():
            import shutil
            shutil.rmtree(workspace_dir)
        clone_branch = branch if branch_exists else (remote_branches[0] if remote_branches else "main")
        res = subprocess.run(
            ["git", "clone", "--branch", clone_branch, ssh_url, str(workspace_dir)],
            capture_output=True,
            text=True,
            timeout=60,
            env=env,
        )
        if res.returncode != 0:
            raise RuntimeError(f"git clone failed: {res.stderr.strip() or res.stdout.strip()}")

    if branch_exists:
        subprocess.run(["git", "-C", str(workspace_dir), "checkout", branch], check=True, capture_output=True, text=True, env=env)
        subprocess.run(["git", "-C", str(workspace_dir), "pull", "origin", branch], check=True, capture_output=True, text=True, env=env)
        created_branch = False
    else:
        subprocess.run(["git", "-C", str(workspace_dir), "checkout", "-b", branch], check=True, capture_output=True, text=True, env=env)
        created_branch = True

    return {
        "workspace_dir": str(workspace_dir),
        "branch": branch,
        "created_branch": created_branch,
        "remote_branches": remote_branches,
    }
