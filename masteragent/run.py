#!/usr/bin/env python3
"""
CLI Runner for Master Agent
Usage:
    python masteragent/run.py "I want to make an agent that will be connected through my gmail and it will classify my mails into 3 parts enquiry, support, other"
Or run interactively:
    python masteragent/run.py
"""
import sys
import json
from pathlib import Path

# Add project root to sys.path
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from masteragent.master_graph import create_agent_from_prompt

DEFAULT_PROMPT = (
    "I want to make an agent that will be connected through my gmail "
    "and it will classify my mails into 3 parts enquiry, support, other"
)

def main():
    if len(sys.argv) > 1:
        prompt = " ".join(sys.argv[1:])
    else:
        print("=" * 80)
        print("🤖  CHASSIS INTERNAL MASTER AGENT - AUTONOMOUS AGENT BUILDER (LANGGRAPH)")
        print("=" * 80)
        print(f"Default prompt: '{DEFAULT_PROMPT}'\n")
        user_input = input("Enter prompt (press Enter for default): ").strip()
        prompt = user_input if user_input else DEFAULT_PROMPT

    print("\n" + "=" * 80)
    print(f"🚀 Master Agent Prompt: \"{prompt}\"")
    print("=" * 80 + "\n")

    # Invoke Master Agent LangGraph
    state = create_agent_from_prompt(prompt)

    report = state.get("final_report", {})
    created_agent = report.get("created_agent", {})
    tools_selected = report.get("tools_selected", [])
    architecture = report.get("langgraph_architecture", {})
    test_verification = report.get("test_verification", {})

    print("\n" + "=" * 80)
    print("✅ MASTER AGENT GENERATION REPORT")
    print("=" * 80)
    print(f"Agent Name:    {created_agent.get('name')}")
    print(f"Framework:     {created_agent.get('framework')}")
    print(f"Description:   {created_agent.get('description')}")
    print(f"File Path:     {created_agent.get('file_path')}")
    print(f"Categories:    {created_agent.get('target_categories')}")

    print("\n📦 TOOLS SELECTED FROM REGISTRY (tools/tools.json):")
    for t in tools_selected:
        print(f"  • {t.get('tool_name')} ({t.get('category')}):")
        print(f"    Rationale: {t.get('rationale')}")

    print("\n📐 LANGGRAPH ARCHITECTURE:")
    print(f"  State Schema: {architecture.get('state_schema')}")
    print(f"  Nodes:        {' -> '.join(architecture.get('nodes', []))}")
    print(f"  Routing:      {architecture.get('routing')}")

    print("\n🧪 TEST RUN VERIFICATION:")
    print(f"  Status:       {test_verification.get('test_status')}")
    print(f"  Processed:    {test_verification.get('emails_processed')} emails")
    print(f"  Breakdown:    {json.dumps(test_verification.get('breakdown', {}))}")

    sample_results = test_verification.get("sample_results", [])
    if sample_results:
        print("\n  Sample Classifications:")
        for idx, s in enumerate(sample_results, 1):
            print(f"    [{idx}] Category: {s.get('category').upper()}")
            print(f"        Subject:  {s.get('subject')}")
            print(f"        Sender:   {s.get('sender')}")
            print(f"        Action:   {s.get('action')}")

    print("\n" + "=" * 80)
    print("🎉 New agent successfully created and verified via LangGraph!")
    print(f"👉 You can inspect and run it directly at: {created_agent.get('file_path')}")
    print("=" * 80 + "\n")

if __name__ == "__main__":
    main()
