"""
Comprehensive Test Suite for Chassis Internal Master Agent
"""
import os
import sys
import json
from pathlib import Path

# Ensure workspace root is in sys.path
ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from masteragent.tools import load_tools_registry, execute_tool
from masteragent.master_graph import create_agent_from_prompt

def test_tools_registry_structure():
    """Verify tools.json exists and all tools have required schema fields."""
    tools = load_tools_registry()
    assert len(tools) >= 4, "Expected at least 4 tools in tools.json"

    tool_names = [t["name"] for t in tools]
    assert "call_llm" in tool_names, "Missing call_llm tool"
    assert "email_classifier" in tool_names, "Missing email_classifier tool"
    assert "gmail_fetch_emails" in tool_names, "Missing gmail_fetch_emails tool"
    assert "gmail_send_reply" in tool_names, "Missing gmail_send_reply tool"

    for t in tools:
        assert "name" in t
        assert "description" in t
        assert "parameters" in t
        assert "category" in t

def test_email_classifier_tool():
    """Verify email_classifier tool correctly identifies enquiry, support, and other."""
    # Test Enquiry
    enq = execute_tool(
        "email_classifier",
        subject="Pricing for enterprise AI tier",
        body="Can you provide a formal quote for 100 seats?"
    )
    assert enq["category"] == "enquiry"
    assert enq["confidence"] > 0.6

    # Test Support
    sup = execute_tool(
        "email_classifier",
        subject="Critical bug: 500 error in auth",
        body="Our users cannot login, service is down and throwing 500 internal server error."
    )
    assert sup["category"] == "support"
    assert sup["confidence"] > 0.6

    # Test Other
    oth = execute_tool(
        "email_classifier",
        subject="Monthly Engineering Newsletter",
        body="Here are the engineering platform updates for November."
    )
    assert oth["category"] == "other"

def test_master_agent_creates_new_agent():
    """Verify Master Agent processes user prompt and synthesizes a runnable LangGraph agent."""
    prompt = (
        "I want to make an agent that will be connected through my gmail "
        "and it will classify my mails into 3 parts enquiry, support, other"
    )

    state = create_agent_from_prompt(prompt)

    # Check Master Agent completed
    report = state.get("final_report", {})
    assert report.get("status") == "COMPLETED"

    # Check tool selection
    selected_names = [t["tool_name"] for t in report.get("tools_selected", [])]
    assert "gmail_fetch_emails" in selected_names
    assert "email_classifier" in selected_names

    # Check generated files
    created = report.get("created_agent", {})
    agent_path = Path(created.get("file_path"))
    assert agent_path.exists(), f"Generated agent file does not exist: {agent_path}"

    # Check test verification
    test_verif = report.get("test_verification", {})
    assert test_verif.get("test_status") == "PASSED"
    assert test_verif.get("emails_processed") == 3

    breakdown = test_verif.get("breakdown", {})
    assert "enquiry" in breakdown
    assert "support" in breakdown
    assert "other" in breakdown
    assert sum(breakdown.values()) == 3

if __name__ == "__main__":
    test_tools_registry_structure()
    print("✓ test_tools_registry_structure passed")
    test_email_classifier_tool()
    print("✓ test_email_classifier_tool passed")
    test_master_agent_creates_new_agent()
    print("✓ test_master_agent_creates_new_agent passed")
    print("\n🎉 ALL TESTS PASSED SUCCESSFULLY!")
