# GitHub Helper & VM CI/CD Automation

This folder manages:
- **GitHub SSH Keys (`ssh_manager.py`)**: Save an existing SSH private key or generate a new Ed25519 keypair, view the public key, and verify authentication against `git@github.com`.
- **GitHub Repository Connections (`repo_manager.py`)**: Discover repositories from your GitHub account (via username or Personal Access Token), connect via SSH, inspect branches (targeting `dev`), and manage local checkouts.
- **VM Connections (`vm_manager.py`)**: Add, edit, delete, and SSH-test target deployment VMs.
- **CI/CD Setup Agent (`cicd_agent.py`)**: Connects to the `dev` branch of a selected repository, detects the application stack, generates `.github/workflows/cicd-dev.yml` and `deploy/deploy.sh`, optionally pushes to `dev`, and provisions/deploys onto the selected VM.

All keys and runtime state are stored locally under `github-helper/data/` with `0700`/`0600` permissions (ignored by git).
