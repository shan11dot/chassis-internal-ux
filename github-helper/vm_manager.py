"""
VM Connection Manager for github-helper.
Allows adding, editing, deleting, testing SSH connectivity, and executing
remote CI/CD setup scripts on target VMs.
"""
import os
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

from store import (
    KEYS_DIR,
    ensure_data_dirs,
    find_vm,
    load_state,
    new_id,
    now_iso,
    public_vm_view,
    sanitize_slug,
    save_state,
)


def list_vms() -> List[Dict[str, Any]]:
    state = load_state()
    return [public_vm_view(vm) for vm in state.get("vms", [])]


def add_or_update_vm(payload: Dict[str, Any], vm_id: Optional[str] = None) -> Dict[str, Any]:
    """Create or update a VM SSH connection."""
    ensure_data_dirs()
    state = load_state()
    existing = find_vm(state, vm_id) if vm_id else None

    name = (payload.get("name") or "").strip()
    host = (payload.get("host") or "").strip()
    username = (payload.get("username") or "ubuntu").strip()
    port = int(payload.get("port") or 22)
    auth_type = (payload.get("auth_type") or "ssh_key").strip()
    deploy_path = (payload.get("deploy_path") or "/opt/apps").strip()
    runtime = (payload.get("runtime") or "auto").strip()
    app_port = int(payload.get("app_port") or 8000)

    if not name or not host:
        raise ValueError("VM name and host/IP address are required.")

    record_id = existing["id"] if existing else new_id("vm")
    ssh_key_path = existing.get("ssh_key_path", "") if existing else ""

    raw_ssh_key = (payload.get("ssh_key") or "").strip()
    provided_key_path = (payload.get("ssh_key_path") or "").strip()
    reuse_github_key = bool(payload.get("reuse_github_key", False))

    if raw_ssh_key:
        if "PRIVATE KEY" not in raw_ssh_key:
            raise ValueError("Invalid VM SSH private key format.")
        normalized = raw_ssh_key.replace("\r\n", "\n").strip() + "\n"
        key_file = KEYS_DIR / f"{sanitize_slug(name, record_id)}_{record_id}_id"
        key_file.write_text(normalized, encoding="utf-8")
        os.chmod(key_file, 0o600)
        ssh_key_path = str(key_file)
    elif reuse_github_key and state["github"].get("private_key_path"):
        ssh_key_path = state["github"]["private_key_path"]
    elif provided_key_path:
        ssh_key_path = provided_key_path

    password = payload.get("password")
    if password is None and existing:
        password = existing.get("password", "")

    record = {
        "id": record_id,
        "name": name,
        "host": host,
        "port": port,
        "username": username,
        "auth_type": auth_type,
        "ssh_key_path": ssh_key_path,
        "password": password or "",
        "deploy_path": deploy_path,
        "runtime": runtime,
        "app_port": app_port,
        "status": existing.get("status", "untested") if existing else "untested",
        "last_tested_at": existing.get("last_tested_at", "") if existing else "",
        "system_info": existing.get("system_info", {}) if existing else {},
        "last_error": existing.get("last_error", "") if existing else "",
        "created_at": existing.get("created_at", now_iso()) if existing else now_iso(),
    }

    if existing:
        state["vms"] = [record if v["id"] == existing["id"] else v for v in state["vms"]]
    else:
        state["vms"].append(record)
    save_state(state)
    return public_vm_view(record)


def delete_vm(vm_id: str) -> bool:
    state = load_state()
    before = len(state["vms"])
    state["vms"] = [v for v in state["vms"] if v["id"] != vm_id and v["name"] != vm_id]
    save_state(state)
    return len(state["vms"]) < before


def _build_ssh_base_cmd(vm: Dict[str, Any], timeout: int = 10) -> List[str]:
    cmd = ["ssh", "-p", str(vm.get("port", 22))]
    key_path = vm.get("ssh_key_path", "")
    if key_path and os.path.exists(key_path):
        cmd.extend(["-i", key_path, "-o", "IdentitiesOnly=yes"])
    cmd.extend([
        "-o", "StrictHostKeyChecking=accept-new",
        "-o", "BatchMode=yes",
        "-o", f"ConnectTimeout={timeout}",
        f"{vm['username']}@{vm['host']}",
    ])
    return cmd


def run_vm_command(vm: Dict[str, Any], remote_script: str, timeout: int = 45) -> Dict[str, Any]:
    """Execute a bash script on the VM over SSH."""
    cmd = _build_ssh_base_cmd(vm)
    cmd.append("bash -s")
    res = subprocess.run(
        cmd,
        input=remote_script,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    return {
        "returncode": res.returncode,
        "stdout": res.stdout.strip(),
        "stderr": res.stderr.strip(),
    }


def test_vm_connection(vm_id: str) -> Dict[str, Any]:
    """Test SSH connectivity to a saved VM and probe available runtimes."""
    state = load_state()
    vm = find_vm(state, vm_id)
    if not vm:
        raise ValueError(f"VM '{vm_id}' not found.")

    probe_script = (
        "set -e\n"
        "echo HOST=$(hostname)\n"
        "echo USER=$(whoami)\n"
        "echo OS=$(uname -srm)\n"
        "echo GIT=$(command -v git || echo missing)\n"
        "echo DOCKER=$(command -v docker || echo missing)\n"
        "echo PYTHON=$(command -v python3 || echo missing)\n"
        "echo NODE=$(command -v node || echo missing)\n"
        "echo SYSTEMCTL=$(command -v systemctl || echo missing)\n"
    )

    try:
        res = run_vm_command(vm, probe_script, timeout=15)
        if res["returncode"] == 0:
            info: Dict[str, str] = {}
            for line in res["stdout"].splitlines():
                if "=" in line:
                    k, v = line.split("=", 1)
                    info[k.strip().lower()] = v.strip()
            vm["status"] = "connected"
            vm["system_info"] = info
            vm["last_error"] = ""
        else:
            vm["status"] = "error"
            vm["last_error"] = res["stderr"] or res["stdout"] or f"SSH exited with code {res['returncode']}"
    except Exception as exc:
        vm["status"] = "error"
        vm["last_error"] = str(exc)

    vm["last_tested_at"] = now_iso()
    save_state(state)
    return public_vm_view(vm)
