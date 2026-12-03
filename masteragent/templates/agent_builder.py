"""
Template and Code Synthesizer for Generated LangGraph Agents
"""
from typing import Dict, Any, List

def build_email_classifier_agent_code(
    agent_name: str,
    categories: List[str],
    selected_tools: List[Dict[str, Any]],
    description: str
) -> str:
    """
    Generates a production-ready LangGraph agent script that connects to Gmail,
    fetches incoming emails, classifies each into the target categories,
    routes them appropriately, and produces a summary report.
    """
    categories_str = repr(categories)
    
    code = f'''"""
Generated LangGraph Agent: {agent_name}
Description: {description}
Created by: Chassis Internal Master Agent
"""
import json
import sys
import logging
from pathlib import Path
from typing import Dict, Any, List, Optional, TypedDict
from datetime import datetime

# Ensure project root is in sys.path when running script directly
_PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from masteragent.graph_compat import StateGraph, START, END

# Imported Tools from Master Agent Tools Registry
from masteragent.tools.gmail_fetch_emails import fetch_emails
from masteragent.tools.email_classifier import classify_email
from masteragent.tools.gmail_send_reply import send_reply

logger = logging.getLogger("{agent_name}")
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

# Target categories requested by user
TARGET_CATEGORIES = {categories_str}

class EmailRecord(TypedDict, total=False):
    id: str
    sender: str
    subject: str
    body: str
    date: str
    classification: Dict[str, Any]
    action_taken: str

class AgentState(TypedDict, total=False):
    query: str
    max_results: int
    mock_data: Optional[List[Dict[str, Any]]]
    fetched_emails: List[Dict[str, Any]]
    current_index: int
    current_email: Optional[Dict[str, Any]]
    current_category: str
    classified_records: List[EmailRecord]
    category_counts: Dict[str, int]
    action_logs: List[str]
    summary_report: Dict[str, Any]
    status: str

# =========================================================================
# NODE IMPLEMENTATIONS
# =========================================================================

def fetch_emails_node(state: AgentState) -> Dict[str, Any]:
    """Node 1: Connect to Gmail and fetch unread emails using gmail_fetch_emails tool."""
    query = state.get("query", "is:unread")
    max_results = state.get("max_results", 10)
    mock_data = state.get("mock_data")

    logger.info(f"Connecting to Gmail inbox with query: '{{query}}'...")
    res = fetch_emails(query=query, max_results=max_results, mock_data=mock_data)
    emails = res.get("emails", [])

    counts = {{cat: 0 for cat in TARGET_CATEGORIES}}

    return {{
        "fetched_emails": emails,
        "current_index": 0,
        "classified_records": [],
        "category_counts": counts,
        "action_logs": [f"Successfully fetched {{len(emails)}} emails from Gmail inbox."],
        "status": "EMAILS_FETCHED"
    }}

def classify_current_email_node(state: AgentState) -> Dict[str, Any]:
    """Node 2: Classify current email using email_classifier tool."""
    emails = state.get("fetched_emails", [])
    idx = state.get("current_index", 0)

    if idx >= len(emails):
        return {{"status": "PROCESSING_COMPLETE"}}

    email = emails[idx]
    logger.info(f"Classifying email [{{idx+1}}/{{len(emails)}}]: '{{email.get('subject')}}'")

    # Invoke specialized email classifier tool
    classification = classify_email(
        subject=email.get("subject", ""),
        body=email.get("body", ""),
        categories=TARGET_CATEGORIES,
        sender=email.get("sender", "")
    )

    category = classification.get("category", "other")
    if category not in TARGET_CATEGORIES:
        category = "other"

    logger.info(f"Classification result -> Category: '{{category}}' (confidence: {{classification.get('confidence')}})")

    return {{
        "current_email": email,
        "current_category": category,
        "status": "CLASSIFIED"
    }}

def handle_enquiry_node(state: AgentState) -> Dict[str, Any]:
    """Node 3A: Business enquiry action handler (prepare pre-sales triage)."""
    email = state.get("current_email", {{}})
    logs = list(state.get("action_logs", []))
    log_msg = f"[ENQUIRY ACTION] Flagged for Sales/Solutions team: '{{email.get('subject')}}' from {{email.get('sender')}}"
    logs.append(log_msg)
    logger.info(log_msg)
    return {{"status": "ENQUIRY_ROUTED", "action_logs": logs}}

def handle_support_node(state: AgentState) -> Dict[str, Any]:
    """Node 3B: Support action handler (prioritize technical ticket)."""
    email = state.get("current_email", {{}})
    logs = list(state.get("action_logs", []))
    log_msg = f"[SUPPORT ACTION] Escalated to Engineering Support queue: '{{email.get('subject')}}' from {{email.get('sender')}}"
    logs.append(log_msg)
    logger.info(log_msg)
    return {{"status": "SUPPORT_ROUTED", "action_logs": logs}}

def handle_other_node(state: AgentState) -> Dict[str, Any]:
    """Node 3C: General/Other handler (tag & archive)."""
    email = state.get("current_email", {{}})
    logs = list(state.get("action_logs", []))
    log_msg = f"[OTHER ACTION] Tagged as General/Informational: '{{email.get('subject')}}'"
    logs.append(log_msg)
    logger.info(log_msg)
    return {{"status": "OTHER_ROUTED", "action_logs": logs}}

def advance_and_record_node(state: AgentState) -> Dict[str, Any]:
    """Node 4: Record classification into state and increment index."""
    email = state.get("current_email", {{}})
    category = state.get("current_category", "other")
    idx = state.get("current_index", 0)
    classified_records = list(state.get("classified_records", []))
    counts = dict(state.get("category_counts", {{}}))

    counts[category] = counts.get(category, 0) + 1

    record = {{
        "id": email.get("id", f"msg_{{idx}}"),
        "sender": email.get("sender", "unknown"),
        "subject": email.get("subject", ""),
        "body": email.get("body", ""),
        "date": email.get("date", ""),
        "category": category,
        "action_taken": f"Routed to {{category.upper()}} pipeline"
    }}
    classified_records.append(record)

    return {{
        "current_index": idx + 1,
        "classified_records": classified_records,
        "category_counts": counts,
        "current_email": None,
        "current_category": None,
        "status": "ADVANCED"
    }}

def generate_summary_node(state: AgentState) -> Dict[str, Any]:
    """Node 5: Generate final classification summary report."""
    total = len(state.get("classified_records", []))
    counts = state.get("category_counts", {{}})
    records = state.get("classified_records", [])

    report = {{
        "agent_name": "{agent_name}",
        "processed_at": datetime.now().isoformat(),
        "total_emails_processed": total,
        "breakdown": counts,
        "classified_emails": [
            {{
                "id": r["id"],
                "subject": r["subject"],
                "sender": r["sender"],
                "category": r["category"],
                "action": r["action_taken"]
            }}
            for r in records
        ]
    }}

    logger.info(f"Agent Execution Summary: {{total}} emails processed -> {{counts}}")

    return {{
        "summary_report": report,
        "status": "COMPLETED"
    }}

# =========================================================================
# ROUTING FUNCTIONS (CONDITIONAL EDGES)
# =========================================================================

def route_category_edge(state: AgentState) -> str:
    """Routes based on classified category."""
    cat = state.get("current_category", "other")
    if cat == "enquiry":
        return "handle_enquiry"
    elif cat == "support":
        return "handle_support"
    else:
        return "handle_other"

def check_loop_edge(state: AgentState) -> str:
    """Decides whether to process next email or finish."""
    idx = state.get("current_index", 0)
    total = len(state.get("fetched_emails", []))
    if idx < total:
        return "classify_email"
    return "generate_summary"

# =========================================================================
# LANGGRAPH ASSEMBLY
# =========================================================================

def build_graph() -> StateGraph:
    """Constructs and returns the compiled LangGraph workflow for {agent_name}."""
    builder = StateGraph(AgentState)

    # Register Nodes
    builder.add_node("fetch_emails", fetch_emails_node)
    builder.add_node("classify_email", classify_current_email_node)
    builder.add_node("handle_enquiry", handle_enquiry_node)
    builder.add_node("handle_support", handle_support_node)
    builder.add_node("handle_other", handle_other_node)
    builder.add_node("advance_and_record", advance_and_record_node)
    builder.add_node("generate_summary", generate_summary_node)

    # Register Edges
    builder.add_edge(START, "fetch_emails")
    builder.add_edge("fetch_emails", "classify_email")

    # Conditional Branch: Route by category
    builder.add_conditional_edges(
        "classify_email",
        route_category_edge,
        {{
            "handle_enquiry": "handle_enquiry",
            "handle_support": "handle_support",
            "handle_other": "handle_other"
        }}
    )

    # Rejoin at advance node
    builder.add_edge("handle_enquiry", "advance_and_record")
    builder.add_edge("handle_support", "advance_and_record")
    builder.add_edge("handle_other", "advance_and_record")

    # Conditional Loop: Process next email or summarize
    builder.add_conditional_edges(
        "advance_and_record",
        check_loop_edge,
        {{
            "classify_email": "classify_email",
            "generate_summary": "generate_summary"
        }}
    )

    builder.add_edge("generate_summary", END)

    return builder.compile()

# Singleton compiled app
app = build_graph()

def run_agent(
    query: str = "is:unread",
    max_results: int = 5,
    mock_data: Optional[List[Dict[str, Any]]] = None
) -> Dict[str, Any]:
    """Runs the compiled LangGraph agent end-to-end."""
    initial_state: AgentState = {{
        "query": query,
        "max_results": max_results,
        "mock_data": mock_data
    }}
    final_state = app.invoke(initial_state)
    return final_state

if __name__ == "__main__":
    print("=" * 60)
    print("Running Generated Agent: {agent_name}")
    print("=" * 60)
    result = run_agent(max_results=3)
    summary = result.get("summary_report", {{}})
    print("\\nExecution Result Summary:")
    print(json.dumps(summary, indent=2))
'''
    return code


def build_cicd_dev_agent_code(
    agent_name: str,
    selected_tools: List[Dict[str, Any]],
    description: str,
    target_branch: str = "dev",
) -> str:
    """
    Generates a LangGraph agent that connects to the `dev` branch of a GitHub repository
    via `github-helper` and sets up CI/CD automatically on a target VM.
    """
    code = f'''"""
Generated LangGraph Agent: {agent_name}
Description: {description}
Created by: Chassis Internal Master Agent
"""
import json
import sys
import logging
from pathlib import Path
from typing import Dict, Any, List, Optional, TypedDict
from datetime import datetime

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_GITHUB_HELPER = _PROJECT_ROOT / "github-helper"
for _p in (str(_PROJECT_ROOT), str(_GITHUB_HELPER)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from masteragent.graph_compat import StateGraph, START, END
from store import load_state, public_github_view, public_vm_view
from cicd_agent import run_cicd_setup_agent

logger = logging.getLogger("{agent_name}")
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

TARGET_BRANCH = {repr(target_branch)}


class CicdAgentState(TypedDict, total=False):
    repo_id: str
    vm_id: str
    branch: str
    mode: str
    push_to_dev: bool
    provision_vm: bool
    github_status: Dict[str, Any]
    selected_repo: Dict[str, Any]
    selected_vm: Dict[str, Any]
    cicd_result: Dict[str, Any]
    summary_report: Dict[str, Any]
    status: str


def verify_connections_node(state: CicdAgentState) -> Dict[str, Any]:
    """Node 1: Verify GitHub SSH, target repository, and VM connection."""
    app_state = load_state()
    gh = public_github_view(app_state.get("github", {{}}))
    repos = app_state.get("repos", [])
    vms = app_state.get("vms", [])

    repo_id = state.get("repo_id") or (repos[0]["id"] if repos else "")
    vm_id = state.get("vm_id") or (vms[0]["id"] if vms else "")

    selected_repo = next((r for r in repos if r["id"] == repo_id or r["full_name"] == repo_id), {{}})
    selected_vm = next((v for v in vms if v["id"] == vm_id or v["name"] == vm_id), {{}})

    return {{
        "github_status": gh,
        "repo_id": selected_repo.get("id", repo_id),
        "vm_id": selected_vm.get("id", vm_id),
        "selected_repo": selected_repo,
        "selected_vm": public_vm_view(selected_vm) if selected_vm else {{}},
        "status": "CONNECTIONS_VERIFIED" if (selected_repo and selected_vm) else "MISSING_TARGET",
    }}


def setup_cicd_on_vm_node(state: CicdAgentState) -> Dict[str, Any]:
    """Node 2: Connect to `dev` branch and configure CI/CD pipeline on target VM."""
    if state.get("status") == "MISSING_TARGET":
        return {{
            "cicd_result": {{
                "status": "SKIPPED",
                "reason": "Connect a GitHub repository and VM in the UI to execute live CI/CD setup.",
            }},
            "status": "SKIPPED",
        }}

    result = run_cicd_setup_agent(
        repo_id=state["repo_id"],
        vm_id=state["vm_id"],
        branch=state.get("branch", TARGET_BRANCH),
        mode=state.get("mode", "dry_run"),
        push_to_dev=bool(state.get("push_to_dev", False)),
        provision_vm=bool(state.get("provision_vm", False)),
    )
    return {{"cicd_result": result, "status": "CICD_CONFIGURED"}}


def summarize_cicd_node(state: CicdAgentState) -> Dict[str, Any]:
    """Node 3: Summarize CI/CD setup run."""
    cicd = state.get("cicd_result", {{}})
    report = {{
        "agent_name": "{agent_name}",
        "target_branch": state.get("branch", TARGET_BRANCH),
        "status": state.get("status"),
        "repo": state.get("selected_repo", {{}}).get("full_name", "not-configured"),
        "vm": state.get("selected_vm", {{}}).get("name", "not-configured"),
        "workflow_path": cicd.get("workflow_path", ".github/workflows/cicd-dev.yml"),
        "stack": cicd.get("stack", "auto"),
        "timestamp": datetime.now().isoformat(),
    }}
    return {{"summary_report": report, "status": "COMPLETED"}}


def build_graph() -> StateGraph:
    builder = StateGraph(CicdAgentState)
    builder.add_node("verify_connections", verify_connections_node)
    builder.add_node("setup_cicd_on_vm", setup_cicd_on_vm_node)
    builder.add_node("summarize_cicd", summarize_cicd_node)
    builder.add_edge(START, "verify_connections")
    builder.add_edge("verify_connections", "setup_cicd_on_vm")
    builder.add_edge("setup_cicd_on_vm", "summarize_cicd")
    builder.add_edge("summarize_cicd", END)
    return builder.compile()


app = build_graph()


def run_agent(
    repo_id: str = "",
    vm_id: str = "",
    branch: str = TARGET_BRANCH,
    mode: str = "dry_run",
    push_to_dev: bool = False,
    provision_vm: bool = False,
) -> Dict[str, Any]:
    return app.invoke({{
        "repo_id": repo_id,
        "vm_id": vm_id,
        "branch": branch,
        "mode": mode,
        "push_to_dev": push_to_dev,
        "provision_vm": provision_vm,
    }})


if __name__ == "__main__":
    print(json.dumps(run_agent().get("summary_report", {{}}), indent=2))
'''
    return code


def build_generic_agent_code(
    agent_name: str,
    selected_tools: List[Dict[str, Any]],
    description: str,
    user_prompt: str,
) -> str:
    """Generates a general-purpose runnable LangGraph agent wired to selected registry tools."""
    tool_names = [t.get("name", "") for t in selected_tools]
    code = f'''"""
Generated LangGraph Agent: {agent_name}
Description: {description}
Created by: Chassis Internal Master Agent
"""
import json
import sys
import logging
from pathlib import Path
from typing import Dict, Any, List, TypedDict
from datetime import datetime

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from masteragent.graph_compat import StateGraph, START, END
from masteragent.tools.call_llm import call_llm
from masteragent.tools.text_summarizer import summarize_text

logger = logging.getLogger("{agent_name}")
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

REGISTERED_TOOLS = {repr(tool_names)}
ORIGINAL_PROMPT = {repr(user_prompt)}


class GenericAgentState(TypedDict, total=False):
    input_text: str
    analysis: Dict[str, Any]
    summary: Dict[str, Any]
    summary_report: Dict[str, Any]
    status: str


def analyze_input_node(state: GenericAgentState) -> Dict[str, Any]:
    """Node 1: Reason over the user input using call_llm."""
    text = state.get("input_text") or ORIGINAL_PROMPT
    res = call_llm(
        prompt=f"Analyze and execute task: {{text}}",
        system_prompt="You are {agent_name}. {description}",
        response_format="json",
    )
    return {{"analysis": res, "status": "ANALYZED"}}


def synthesize_output_node(state: GenericAgentState) -> Dict[str, Any]:
    """Node 2: Summarize reasoning and produce structured report."""
    content = state.get("analysis", {{}}).get("content", "")
    summary = summarize_text(content or ORIGINAL_PROMPT, max_bullets=3)
    report = {{
        "agent_name": "{agent_name}",
        "tools_bound": REGISTERED_TOOLS,
        "analysis_status": state.get("analysis", {{}}).get("status", "OK"),
        "summary": summary.get("summary", ""),
        "key_points": summary.get("key_points", []),
        "processed_at": datetime.now().isoformat(),
    }}
    return {{"summary": summary, "summary_report": report, "status": "COMPLETED"}}


def build_graph() -> StateGraph:
    builder = StateGraph(GenericAgentState)
    builder.add_node("analyze_input", analyze_input_node)
    builder.add_node("synthesize_output", synthesize_output_node)
    builder.add_edge(START, "analyze_input")
    builder.add_edge("analyze_input", "synthesize_output")
    builder.add_edge("synthesize_output", END)
    return builder.compile()


app = build_graph()


def run_agent(input_text: str = "") -> Dict[str, Any]:
    return app.invoke({{"input_text": input_text or ORIGINAL_PROMPT}})


if __name__ == "__main__":
    print(json.dumps(run_agent().get("summary_report", {{}}), indent=2))
'''
    return code
