"""
AI Prompt Generator for Antigravity, Claude, and other AI coding assistants.
Generates copy-pasteable prompts that include the project's stored context
and timeline stage so developers can paste the AI output back into the portal.
"""
from typing import Any, Dict


DOC_TYPE_LABELS = {
    "context": "Project Context Discovery",
    "arch": "Architecture Document",
    "tech": "Technical Documentation",
    "weekly": "Weekly Progress Report",
    "runbook": "Dev Deployment Runbook",
}


def build_prompt_for_ai(
    project: Dict[str, Any],
    doc_type: str,
    week_number: int = 1,
    custom_focus: str = "",
) -> str:
    """Return a ready-to-copy prompt tailored for Antigravity / Claude / any AI tool."""
    name = project.get("name", "Project")
    repo = project.get("repo_name") or "(current workspace repository)"
    phase = project.get("phase", "kickoff")
    stack = project.get("tech_stack") or "(auto-detect from repo)"
    existing_context = (project.get("merged_context") or "").strip()
    context_excerpt = existing_context[-1800:] if existing_context else "No prior context stored yet."
    focus_line = f"\nExtra Focus Requested: {custom_focus.strip()}\n" if custom_focus.strip() else ""

    header = (
        f"Project: {name}\n"
        f"Repository / Workspace: {repo}\n"
        f"Current Timeline: Week {week_number} | Phase: {phase}\n"
        f"Known Tech Stack: {stack}\n"
        f"{focus_line}"
        f"\n--- Existing Stored Project Context ---\n{context_excerpt}\n---\n"
    )

    if doc_type == "context":
        return (
            "You are inspecting our active codebase. Analyze the repository and output a concise, structured "
            "Project Context Snapshot so I can store it in our documentation portal:\n\n"
            + header
            + "\nPlease provide:\n"
            "1. Project Purpose & Core Users\n"
            "2. Tech Stack, Frameworks, Runtime & Dependencies\n"
            "3. Key Directories, Entrypoints & Services\n"
            "4. External Integrations (APIs, Databases, Queues, Auth, CI/CD)\n"
            "5. Current Implementation Status & Recent Changes\n"
            "Keep it factual and grounded strictly in files present in the codebase."
        )

    if doc_type == "arch":
        return (
            "Analyze the codebase and generate a complete **System Architecture Summary** that I will paste back into our portal:\n\n"
            + header
            + "\nInclude these sections in clear Markdown:\n"
            "1. High-Level Architecture & Design Goals\n"
            "2. Component / Service Breakdown & Responsibilities\n"
            "3. Data Flow & Request Lifecycle (include a Mermaid `flowchart` or `sequenceDiagram`)\n"
            "4. Data Storage, State & Persistence Strategy\n"
            "5. Security, Auth, Secrets & Network Boundaries\n"
            "6. Deployment Topology & Scalability / Bottleneck Notes\n"
            "7. Key Architectural Decisions & Trade-offs\n"
            "Reference exact file paths and module names from the repository."
        )

    if doc_type == "tech":
        return (
            "Inspect the implementation details of this project and generate **Developer Technical Documentation** "
            "that I will paste back into our portal:\n\n"
            + header
            + "\nInclude these sections in clear Markdown:\n"
            "1. Local Environment Setup, Prerequisites & Configuration (env vars, ports, commands)\n"
            "2. Module-by-Module Code Guide (exact file paths, key classes/functions)\n"
            "3. API Endpoints / CLI Commands / Event Contracts (request & response schemas)\n"
            "4. Data Models & Persistence Schema\n"
            "5. Error Handling, Edge Cases & Logging\n"
            "6. Testing & Verification Commands\n"
            "7. Known Technical Debt / Next Engineering Improvements"
        )

    if doc_type == "runbook":
        return (
            "Inspect this codebase and generate a complete **Dev Deployment Runbook** in clean Markdown matching our standard runbook structure:\n\n"
            + header
            + "\nInclude these exact sections:\n"
            "1. How to use this runbook & Placeholder Reference Table (`<PROJECT_NAME>`, `<PROJECT_SLUG>`, `<BRANCH>`, `<SERVICE_NAME>`, `<CONTAINER_NAME>`, `<DEPLOY_PATH>`, `<HOST_PORT>`, `<CONTAINER_PORT>`, `<HEALTH_PATH>`, `<HOSTNAME>`, `<BASE_IMAGE>`, `<INSTALL_CMD>`, `<START_CMD>`)\n"
            "2. Architecture (Request flow + Deploy flow code blocks + Files on VPS)\n"
            "3. Step 1: Project Inventory Table (Stack, Runtime version, Install/Start commands, Internal port, Bind `0.0.0.0`, Health endpoint, Env variable names read from source)\n"
            "4. Step 2: Dockerfile & `.dockerignore`\n"
            "5. Step 3-4: Free Host Port Allocation & `docker-compose.dev.yml`\n"
            "6. Step 5-6: GitHub Environment Variables/Secrets & `.github/workflows/hostinger-dev.yaml`\n"
            "7. Steps 7-9: DNS A Record, Nginx Reverse Proxy & Certbot SSL\n"
            "8. Verification Checklist, Troubleshooting Table, Agent Phases (A-F), Safety Rules & Deployment Record JSON"
        )

    # Default: weekly report
    return (
        f"Review recent commits, modified files, tests, and work completed during **Week {week_number}** "
        "and generate a structured **Weekly Engineering Report** that I will paste back into our portal:\n\n"
        + header
        + "\nInclude these sections in clear Markdown:\n"
        "1. Executive Summary (2-3 sentences for stakeholders)\n"
        "2. Completed Deliverables & Features This Week (with concrete file/module references)\n"
        "3. Architecture / Technical Changes & Context Updates\n"
        "4. Testing, QA & Deployment Status\n"
        "5. Blockers, Risks & Open Decisions\n"
        "6. Plan & Priorities for Next Week"
    )
