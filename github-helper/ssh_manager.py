"""
GitHub SSH Key Manager for github-helper.
Supports saving user-provided SSH private keys, generating new Ed25519 keypairs,
extracting public keys/fingerprints, and verifying connectivity via `ssh -T git@github.com`.
"""
import os
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, Optional

from store import (
    KEYS_DIR,
    ensure_data_dirs,
    load_state,
    now_iso,
    public_github_view,
    sanitize_slug,
    save_state,
)


def _normalize_private_key(raw_key: str) -> str:
    key = raw_key.replace("\r\n", "\n").strip()
    if not key.endswith("\n"):
        key += "\n"
    return key


def _extract_key_metadata(key_path: Path) -> Dict[str, str]:
    """Extract public key and SHA256 fingerprint from a private key via ssh-keygen."""
    public_key = ""
    fingerprint = ""

    pub_file = key_path.with_suffix(".pub")
    if pub_file.exists():
        public_key = pub_file.read_text(encoding="utf-8", errors="ignore").strip()

    if not public_key:
        try:
            res = subprocess.run(
                ["ssh-keygen", "-y", "-f", str(key_path)],
                capture_output=True,
                text=True,
                timeout=8,
                env={**os.environ, "SSH_ASKPASS_REQUIRE": "never"},
            )
            if res.returncode == 0 and res.stdout.strip():
                public_key = res.stdout.strip()
        except Exception:
            pass

    try:
        fp_res = subprocess.run(
            ["ssh-keygen", "-lf", str(key_path)],
            capture_output=True,
            text=True,
            timeout=8,
        )
        if fp_res.returncode == 0 and fp_res.stdout.strip():
            fingerprint = fp_res.stdout.strip().splitlines()[0]
    except Exception:
        pass

    return {"public_key": public_key, "fingerprint": fingerprint}


def save_github_ssh_key(
    private_key: str,
    label: str = "github-default",
    username: Optional[str] = None,
    pat_token: Optional[str] = None,
) -> Dict[str, Any]:
    """Validate and save a GitHub SSH private key securely inside github-helper/data/keys/."""
    ensure_data_dirs()
    normalized = _normalize_private_key(private_key)
    if "PRIVATE KEY" not in normalized:
        raise ValueError("Invalid SSH private key format. Expected a PEM or OpenSSH private key block.")

    slug = sanitize_slug(label, "github")
    key_path = KEYS_DIR / f"gh_{slug}_id"
    key_path.write_text(normalized, encoding="utf-8")
    os.chmod(key_path, 0o600)

    meta = _extract_key_metadata(key_path)

    state = load_state()
    gh = state["github"]
    gh["key_label"] = label.strip() or "github-default"
    gh["private_key_path"] = str(key_path)
    gh["public_key"] = meta["public_key"]
    gh["fingerprint"] = meta["fingerprint"]
    if username is not None and username.strip():
        gh["username"] = username.strip()
    if pat_token is not None and pat_token.strip():
        gh["pat_token"] = pat_token.strip()
    gh["ssh_verified"] = False
    gh["ssh_message"] = "Key saved. Run SSH connection test to verify with GitHub."
    save_state(state)

    return public_github_view(gh)


def generate_github_ssh_key(
    label: str = "chassis-github",
    comment: str = "chassis-github-helper",
    username: Optional[str] = None,
) -> Dict[str, Any]:
    """Generate a new Ed25519 SSH keypair for GitHub."""
    ensure_data_dirs()
    slug = sanitize_slug(label, "chassis-github")
    key_path = KEYS_DIR / f"gh_{slug}_id"
    pub_path = Path(f"{key_path}.pub")

    if key_path.exists():
        key_path.unlink()
    if pub_path.exists():
        pub_path.unlink()

    res = subprocess.run(
        [
            "ssh-keygen",
            "-t",
            "ed25519",
            "-N",
            "",
            "-C",
            comment.strip() or "chassis-github-helper",
            "-f",
            str(key_path),
        ],
        capture_output=True,
        text=True,
        timeout=15,
    )
    if res.returncode != 0:
        raise RuntimeError(f"ssh-keygen failed: {res.stderr.strip() or res.stdout.strip()}")

    os.chmod(key_path, 0o600)
    if pub_path.exists():
        os.chmod(pub_path, 0o644)

    meta = _extract_key_metadata(key_path)
    state = load_state()
    gh = state["github"]
    gh["key_label"] = label.strip() or "chassis-github"
    gh["private_key_path"] = str(key_path)
    gh["public_key"] = meta["public_key"]
    gh["fingerprint"] = meta["fingerprint"]
    if username is not None and username.strip():
        gh["username"] = username.strip()
    gh["ssh_verified"] = False
    gh["ssh_message"] = "Generated Ed25519 keypair. Add the public key to GitHub SSH Settings, then test connection."
    save_state(state)

    return public_github_view(gh)


def update_github_account(username: Optional[str] = None, pat_token: Optional[str] = None) -> Dict[str, Any]:
    """Update optional GitHub username and/or Personal Access Token for repo listing."""
    state = load_state()
    gh = state["github"]
    if username is not None:
        gh["username"] = username.strip()
    if pat_token is not None:
        gh["pat_token"] = pat_token.strip()
    save_state(state)
    return public_github_view(gh)


def get_github_ssh_env(key_path: Optional[str] = None) -> Dict[str, str]:
    """Build environment dict with GIT_SSH_COMMAND pointing to the saved GitHub SSH key."""
    state = load_state()
    resolved = key_path or state["github"].get("private_key_path", "")
    env = os.environ.copy()
    if resolved and os.path.exists(resolved):
        env["GIT_SSH_COMMAND"] = (
            f'ssh -i "{resolved}" -o IdentitiesOnly=yes '
            "-o StrictHostKeyChecking=accept-new -o BatchMode=yes -o ConnectTimeout=12"
        )
    else:
        env["GIT_SSH_COMMAND"] = "ssh -o StrictHostKeyChecking=accept-new -o BatchMode=yes -o ConnectTimeout=12"
    return env


def test_github_ssh_connection(key_path: Optional[str] = None) -> Dict[str, Any]:
    """Test SSH authentication against git@github.com and parse the authenticated GitHub username."""
    state = load_state()
    gh = state["github"]
    resolved = key_path or gh.get("private_key_path", "")

    cmd = ["ssh", "-T"]
    if resolved and os.path.exists(resolved):
        cmd.extend(["-i", resolved, "-o", "IdentitiesOnly=yes"])
    cmd.extend([
        "-o", "StrictHostKeyChecking=accept-new",
        "-o", "BatchMode=yes",
        "-o", "ConnectTimeout=10",
        "git@github.com",
    ])

    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        output = ((res.stdout or "") + "\n" + (res.stderr or "")).strip()
        match = re.search(r"Hi\s+([A-Za-z0-9-]+)!\s+You've successfully authenticated", output)
        authenticated = bool(match)
        detected_user = match.group(1) if match else gh.get("username", "")

        gh["ssh_verified"] = authenticated
        if detected_user:
            gh["username"] = detected_user
        gh["last_tested_at"] = now_iso()
        gh["ssh_message"] = output or ("Authenticated" if authenticated else "SSH test did not authenticate.")
        save_state(state)

        return {
            "authenticated": authenticated,
            "username": detected_user,
            "message": gh["ssh_message"],
            "github": public_github_view(gh),
        }
    except Exception as exc:
        gh["ssh_verified"] = False
        gh["last_tested_at"] = now_iso()
        gh["ssh_message"] = str(exc)
        save_state(state)
        return {
            "authenticated": False,
            "username": gh.get("username", ""),
            "message": f"SSH connection error: {exc}",
            "github": public_github_view(gh),
        }
