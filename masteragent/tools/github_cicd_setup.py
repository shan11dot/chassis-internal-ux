"""
Master Agent tool wrapper for GitHub `dev` branch CI/CD setup on a target VM.
Delegates execution to `github-helper/cicd_agent.py`.
"""
import sys
from pathlib import Path
from typing import Any, Dict, Optional

_ROOT = Path(__file__).resolve().parents[2]
_HELPER = _ROOT / "github-helper"
if str(_HELPER) not in sys.path:
    sys.path.insert(0, str(_HELPER))

from cicd_agent import run_cicd_setup_agent  # noqa: E402


def setup_cicd_pipeline(
    repo_id: str,
    vm_id: str,
    branch: str = "dev",
    mode: str = "dry_run",
    push_to_dev: bool = False,
    provision_vm: bool = False,
    create_dev_if_missing: bool = False,
    app_port: Optional[int] = None,
) -> Dict[str, Any]:
    """Connects to the `dev` branch of a GitHub repo and configures CI/CD on the target VM."""
    return run_cicd_setup_agent(
        repo_id=repo_id,
        vm_id=vm_id,
        branch=branch,
        mode=mode,
        push_to_dev=push_to_dev,
        provision_vm=provision_vm,
        create_dev_if_missing=create_dev_if_missing,
        app_port=app_port,
    )
