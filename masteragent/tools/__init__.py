import json
import logging
from typing import Dict, Any, List, Optional
from pathlib import Path
from masteragent.config import settings

from masteragent.tools.call_llm import call_llm
from masteragent.tools.email_classifier import classify_email
from masteragent.tools.gmail_fetch_emails import fetch_emails
from masteragent.tools.gmail_send_reply import send_reply
from masteragent.tools.text_summarizer import summarize_text
from masteragent.tools.github_cicd_setup import setup_cicd_pipeline

logger = logging.getLogger("masteragent.tools")

def load_tools_registry() -> List[Dict[str, Any]]:
    """Loads all tools defined in tools.json"""
    path = settings.TOOLS_JSON_PATH
    if not path.exists():
        logger.warning(f"tools.json not found at {path}")
        return []
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
        return data.get("tools", [])

def get_tool(tool_name: str) -> Optional[Dict[str, Any]]:
    """Retrieves tool definition by name"""
    tools = load_tools_registry()
    for t in tools:
        if t.get("name") == tool_name:
            return t
    return None

def list_tool_names() -> List[str]:
    """Returns list of registered tool names"""
    return [t.get("name", "") for t in load_tools_registry() if t.get("name")]

# Tool Dispatch Table
TOOL_FUNCTIONS = {
    "call_llm": call_llm,
    "email_classifier": classify_email,
    "gmail_fetch_emails": fetch_emails,
    "gmail_send_reply": send_reply,
    "text_summarizer": summarize_text,
    "github_cicd_setup": setup_cicd_pipeline
}

def execute_tool(tool_name: str, **kwargs) -> Dict[str, Any]:
    """Executes a registered tool function dynamically with kwargs"""
    if tool_name not in TOOL_FUNCTIONS:
        raise ValueError(f"Tool '{tool_name}' is not registered in TOOL_FUNCTIONS.")
    fn = TOOL_FUNCTIONS[tool_name]
    return fn(**kwargs)

__all__ = [
    "load_tools_registry",
    "get_tool",
    "list_tool_names",
    "execute_tool",
    "call_llm",
    "classify_email",
    "fetch_emails",
    "send_reply",
    "summarize_text",
    "setup_cicd_pipeline"
]
