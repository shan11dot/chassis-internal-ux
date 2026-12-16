"""
Generated LangGraph Agent: SmartRSEnquirySalesforceAgent
Description: Autonomous LangGraph agent generated for: Create the SmartRS Enquiry Capture to Salesforce Opportunity Phase 1 agent for RS Components & Controls (I) Ltd. Connect to the enquiry mailbox, classify incoming emails into 4 categories (1. Labelled and structured, 2. Unlabelled free text, 3. Description with image, 4. Details in an attachment; plus flag image-only emails to the Operations Console without guessing), extract line items (description, specification, quantity, unit of measure), determine Purpose of Procurement and Opportunity Type, send a pre-filled customer form for missing details, match customers in Salesforce by sender email and GST number (retrieving payer code/account history or creating contact/dummy account), and create Account, Contact, and Opportunity records.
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

logger = logging.getLogger("SmartRSEnquirySalesforceAgent")
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

REGISTERED_TOOLS = ['call_llm', 'text_summarizer']
ORIGINAL_PROMPT = 'Create the SmartRS Enquiry Capture to Salesforce Opportunity Phase 1 agent for RS Components & Controls (I) Ltd. Connect to the enquiry mailbox, classify incoming emails into 4 categories (1. Labelled and structured, 2. Unlabelled free text, 3. Description with image, 4. Details in an attachment; plus flag image-only emails to the Operations Console without guessing), extract line items (description, specification, quantity, unit of measure), determine Purpose of Procurement and Opportunity Type, send a pre-filled customer form for missing details, match customers in Salesforce by sender email and GST number (retrieving payer code/account history or creating contact/dummy account), and create Account, Contact, and Opportunity records.'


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
        prompt=f"Analyze and execute task: {text}",
        system_prompt="You are SmartRSEnquirySalesforceAgent. Autonomous LangGraph agent generated for: Create the SmartRS Enquiry Capture to Salesforce Opportunity Phase 1 agent for RS Components & Controls (I) Ltd. Connect to the enquiry mailbox, classify incoming emails into 4 categories (1. Labelled and structured, 2. Unlabelled free text, 3. Description with image, 4. Details in an attachment; plus flag image-only emails to the Operations Console without guessing), extract line items (description, specification, quantity, unit of measure), determine Purpose of Procurement and Opportunity Type, send a pre-filled customer form for missing details, match customers in Salesforce by sender email and GST number (retrieving payer code/account history or creating contact/dummy account), and create Account, Contact, and Opportunity records.",
        response_format="json",
    )
    return {"analysis": res, "status": "ANALYZED"}


def synthesize_output_node(state: GenericAgentState) -> Dict[str, Any]:
    """Node 2: Summarize reasoning and produce structured report."""
    content = state.get("analysis", {}).get("content", "")
    summary = summarize_text(content or ORIGINAL_PROMPT, max_bullets=3)
    report = {
        "agent_name": "SmartRSEnquirySalesforceAgent",
        "tools_bound": REGISTERED_TOOLS,
        "analysis_status": state.get("analysis", {}).get("status", "OK"),
        "summary": summary.get("summary", ""),
        "key_points": summary.get("key_points", []),
        "processed_at": datetime.now().isoformat(),
    }
    return {"summary": summary, "summary_report": report, "status": "COMPLETED"}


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
    return app.invoke({"input_text": input_text or ORIGINAL_PROMPT})


if __name__ == "__main__":
    print(json.dumps(run_agent().get("summary_report", {}), indent=2))
