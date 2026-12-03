"""
Generated LangGraph Agent: GmailEmailClassifierAgent
Description: Autonomous LangGraph agent connected to Gmail that fetches and classifies emails into ['enquiry', 'support', 'other'].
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

logger = logging.getLogger("GmailEmailClassifierAgent")
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

# Target categories requested by user
TARGET_CATEGORIES = ['enquiry', 'support', 'other']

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

    logger.info(f"Connecting to Gmail inbox with query: '{query}'...")
    res = fetch_emails(query=query, max_results=max_results, mock_data=mock_data)
    emails = res.get("emails", [])

    counts = {cat: 0 for cat in TARGET_CATEGORIES}

    return {
        "fetched_emails": emails,
        "current_index": 0,
        "classified_records": [],
        "category_counts": counts,
        "action_logs": [f"Successfully fetched {len(emails)} emails from Gmail inbox."],
        "status": "EMAILS_FETCHED"
    }

def classify_current_email_node(state: AgentState) -> Dict[str, Any]:
    """Node 2: Classify current email using email_classifier tool."""
    emails = state.get("fetched_emails", [])
    idx = state.get("current_index", 0)

    if idx >= len(emails):
        return {"status": "PROCESSING_COMPLETE"}

    email = emails[idx]
    logger.info(f"Classifying email [{idx+1}/{len(emails)}]: '{email.get('subject')}'")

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

    logger.info(f"Classification result -> Category: '{category}' (confidence: {classification.get('confidence')})")

    return {
        "current_email": email,
        "current_category": category,
        "status": "CLASSIFIED"
    }

def handle_enquiry_node(state: AgentState) -> Dict[str, Any]:
    """Node 3A: Business enquiry action handler (prepare pre-sales triage)."""
    email = state.get("current_email", {})
    logs = list(state.get("action_logs", []))
    log_msg = f"[ENQUIRY ACTION] Flagged for Sales/Solutions team: '{email.get('subject')}' from {email.get('sender')}"
    logs.append(log_msg)
    logger.info(log_msg)
    return {"status": "ENQUIRY_ROUTED", "action_logs": logs}

def handle_support_node(state: AgentState) -> Dict[str, Any]:
    """Node 3B: Support action handler (prioritize technical ticket)."""
    email = state.get("current_email", {})
    logs = list(state.get("action_logs", []))
    log_msg = f"[SUPPORT ACTION] Escalated to Engineering Support queue: '{email.get('subject')}' from {email.get('sender')}"
    logs.append(log_msg)
    logger.info(log_msg)
    return {"status": "SUPPORT_ROUTED", "action_logs": logs}

def handle_other_node(state: AgentState) -> Dict[str, Any]:
    """Node 3C: General/Other handler (tag & archive)."""
    email = state.get("current_email", {})
    logs = list(state.get("action_logs", []))
    log_msg = f"[OTHER ACTION] Tagged as General/Informational: '{email.get('subject')}'"
    logs.append(log_msg)
    logger.info(log_msg)
    return {"status": "OTHER_ROUTED", "action_logs": logs}

def advance_and_record_node(state: AgentState) -> Dict[str, Any]:
    """Node 4: Record classification into state and increment index."""
    email = state.get("current_email", {})
    category = state.get("current_category", "other")
    idx = state.get("current_index", 0)
    classified_records = list(state.get("classified_records", []))
    counts = dict(state.get("category_counts", {}))

    counts[category] = counts.get(category, 0) + 1

    record = {
        "id": email.get("id", f"msg_{idx}"),
        "sender": email.get("sender", "unknown"),
        "subject": email.get("subject", ""),
        "body": email.get("body", ""),
        "date": email.get("date", ""),
        "category": category,
        "action_taken": f"Routed to {category.upper()} pipeline"
    }
    classified_records.append(record)

    return {
        "current_index": idx + 1,
        "classified_records": classified_records,
        "category_counts": counts,
        "current_email": None,
        "current_category": None,
        "status": "ADVANCED"
    }

def generate_summary_node(state: AgentState) -> Dict[str, Any]:
    """Node 5: Generate final classification summary report."""
    total = len(state.get("classified_records", []))
    counts = state.get("category_counts", {})
    records = state.get("classified_records", [])

    report = {
        "agent_name": "GmailEmailClassifierAgent",
        "processed_at": datetime.now().isoformat(),
        "total_emails_processed": total,
        "breakdown": counts,
        "classified_emails": [
            {
                "id": r["id"],
                "subject": r["subject"],
                "sender": r["sender"],
                "category": r["category"],
                "action": r["action_taken"]
            }
            for r in records
        ]
    }

    logger.info(f"Agent Execution Summary: {total} emails processed -> {counts}")

    return {
        "summary_report": report,
        "status": "COMPLETED"
    }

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
    """Constructs and returns the compiled LangGraph workflow for GmailEmailClassifierAgent."""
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
        {
            "handle_enquiry": "handle_enquiry",
            "handle_support": "handle_support",
            "handle_other": "handle_other"
        }
    )

    # Rejoin at advance node
    builder.add_edge("handle_enquiry", "advance_and_record")
    builder.add_edge("handle_support", "advance_and_record")
    builder.add_edge("handle_other", "advance_and_record")

    # Conditional Loop: Process next email or summarize
    builder.add_conditional_edges(
        "advance_and_record",
        check_loop_edge,
        {
            "classify_email": "classify_email",
            "generate_summary": "generate_summary"
        }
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
    initial_state: AgentState = {
        "query": query,
        "max_results": max_results,
        "mock_data": mock_data
    }
    final_state = app.invoke(initial_state)
    return final_state

if __name__ == "__main__":
    print("=" * 60)
    print("Running Generated Agent: GmailEmailClassifierAgent")
    print("=" * 60)
    result = run_agent(max_results=3)
    summary = result.get("summary_report", {})
    print("\nExecution Result Summary:")
    print(json.dumps(summary, indent=2))
