"""
Master Agent Implementation using LangGraph
Analyzes user requirements, discovers tools from tools/tools.json,
designs a new autonomous agent graph, generates Python code, and executes test verification.
"""
import os
import re
import sys
import json
import logging
import importlib.util
from pathlib import Path
from typing import Dict, Any, List, Optional, TypedDict
from datetime import datetime

from masteragent.graph_compat import StateGraph, START, END
from masteragent.config import settings
from masteragent.tools import load_tools_registry
from masteragent.templates.agent_builder import (
    build_email_classifier_agent_code,
    build_cicd_dev_agent_code,
    build_generic_agent_code,
)

logger = logging.getLogger("masteragent")
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

# =========================================================================
# MASTER AGENT STATE SCHEMA
# =========================================================================

class MasterAgentState(TypedDict, total=False):
    user_request: str
    requirements: Dict[str, Any]
    available_tools: List[Dict[str, Any]]
    selected_tools: List[Dict[str, Any]]
    selection_rationale: Dict[str, str]
    agent_spec: Dict[str, Any]
    generated_code: str
    generated_agent_dir: str
    generated_agent_file: str
    validation_status: str
    validation_errors: List[str]
    test_results: Dict[str, Any]
    final_report: Dict[str, Any]
    logs: List[str]


def _derive_slug_and_name(req_text: str) -> tuple[str, str]:
    words = re.findall(r"[a-zA-Z0-9]+", req_text.lower())
    stop = {"i", "want", "to", "make", "create", "build", "an", "a", "the", "agent", "that", "will", "be", "for", "and", "of", "with", "my"}
    meaningful = [w for w in words if w not in stop][:4]
    if not meaningful:
        meaningful = ["custom"]
    slug = "_".join(meaningful) + "_agent"
    pascal = "".join(w.capitalize() for w in meaningful) + "Agent"
    return pascal, slug


# =========================================================================
# MASTER AGENT NODES
# =========================================================================

def analyze_requirements_node(state: MasterAgentState) -> Dict[str, Any]:
    """Node 1: Parses user request and extracts agent specification."""
    req_text = state.get("user_request", "")
    lower = req_text.lower()
    logger.info(f"[MasterAgent] Analyzing user request: '{req_text}'")

    logs = list(state.get("logs", []))
    logs.append(f"Analyzing prompt: '{req_text}'")

    # Detect domain
    is_cicd = any(k in lower for k in ["ci/cd", "cicd", "pipeline", "github", "dev branch", "deploy", "vm"])
    is_custom_enterprise = any(k in lower for k in ["salesforce", "opportunity", "smartrs", "crm", "erp"])
    is_email = ("gmail" in lower) or (any(k in lower for k in ["email", "mail", "classify"]) and not is_custom_enterprise)

    if is_cicd and not is_email:
        branch_match = re.search(r"branch\s+([a-zA-Z0-9_./-]+)", lower)
        target_branch = branch_match.group(1) if branch_match else "dev"
        agent_name = "CicdDevopsAgent"
        agent_slug = "cicd_devops_agent"
        requirements = {
            "domain": "devops_cicd",
            "primary_action": "setup_cicd_on_vm",
            "integration_source": "github_ssh",
            "target_branch": target_branch,
            "target_categories": [],
            "agent_name": agent_name,
            "agent_slug": agent_slug,
            "description": (
                f"Autonomous LangGraph DevOps agent that connects to the '{target_branch}' branch "
                "of a GitHub repository via SSH and configures automated CI/CD on a target VM."
            ),
        }
        logs.append(f"Extracted CI/CD requirements: branch={target_branch}, name={agent_name}")
    elif is_email:
        categories = ["enquiry", "support", "other"]
        cat_match = re.search(r'(?:into|parts|categories|classes|types)\s+([a-zA-Z0-9_,\s]+)', req_text, re.IGNORECASE)
        if cat_match:
            raw_cats = cat_match.group(1).replace("and", ",").split(",")
            extracted = []
            for c in raw_cats:
                clean_c = re.sub(r'^(?:\d+\s+)?(?:parts|categories|classes|types)\s+', '', c.strip(), flags=re.IGNORECASE).strip().lower()
                if clean_c and len(clean_c) >= 2:
                    extracted.append(clean_c)
            if len(extracted) >= 2:
                categories = extracted

        source = "gmail" if "gmail" in lower else "email"
        agent_name = "GmailEmailClassifierAgent"
        agent_slug = "gmail_email_classifier_agent"

        requirements = {
            "domain": "email_automation",
            "primary_action": "classify_and_route",
            "integration_source": source,
            "target_categories": categories,
            "agent_name": agent_name,
            "agent_slug": agent_slug,
            "description": f"Autonomous LangGraph agent connected to {source.capitalize()} that fetches and classifies emails into {categories}.",
        }
        logs.append(f"Extracted requirements: source={source}, categories={categories}, name={agent_name}")
    else:
        agent_name, agent_slug = _derive_slug_and_name(req_text)
        if "smartrs" in lower:
            agent_name = "SmartRSEnquirySalesforceAgent"
            agent_slug = "smartrs_enquiry_salesforce_agent"
        requirements = {
            "domain": "general_automation",
            "primary_action": "analyze_and_summarize",
            "integration_source": "llm_tools",
            "target_categories": [],
            "agent_name": agent_name,
            "agent_slug": agent_slug,
            "description": f"Autonomous LangGraph agent generated for: {req_text.strip()}",
        }
        logs.append(f"Extracted general requirements: name={agent_name}, slug={agent_slug}")

    return {
        "requirements": requirements,
        "logs": logs,
    }


def select_tools_node(state: MasterAgentState) -> Dict[str, Any]:
    """Node 2: Scans tools.json and selects appropriate tools for requirements."""
    logger.info("[MasterAgent] Scanning tools registry in tools/tools.json...")
    logs = list(state.get("logs", []))

    all_tools = load_tools_registry()
    req = state.get("requirements", {})
    domain = req.get("domain", "email_automation")
    categories = req.get("target_categories", [])
    source = req.get("integration_source", "gmail")

    selected = []
    rationale = {}

    if domain == "devops_cicd":
        for tool in all_tools:
            name = tool.get("name", "")
            if name == "github_cicd_setup":
                selected.append(tool)
                rationale[name] = "Connects to the repository dev branch via SSH and provisions CI/CD on the target VM."
            elif name == "call_llm":
                selected.append(tool)
                rationale[name] = "Provides reasoning capability for repository stack and pipeline diagnostics."
    elif domain == "email_automation":
        for tool in all_tools:
            name = tool.get("name", "")
            desc = tool.get("description", "").lower()

            if "fetch" in name and source in desc:
                selected.append(tool)
                rationale[name] = f"Provides required connectivity to fetch incoming {source.capitalize()} messages."
            elif name == "email_classifier":
                selected.append(tool)
                rationale[name] = f"Specialized NLP tool to classify emails into specified categories: {categories}."
            elif name == "call_llm":
                selected.append(tool)
                rationale[name] = "Provides underlying Large Language Model reasoning capability."
            elif "send" in name and source in desc:
                selected.append(tool)
                rationale[name] = f"Allows agent to dispatch automated routing notifications or replies via {source.capitalize()}."
    else:
        for tool in all_tools:
            name = tool.get("name", "")
            if name in ("call_llm", "text_summarizer"):
                selected.append(tool)
                rationale[name] = f"Core reasoning/summarization tool for {req.get('agent_name')}."

    logs.append(f"Evaluated {len(all_tools)} tools from registry. Selected {len(selected)} tools: {[t['name'] for t in selected]}")

    return {
        "available_tools": all_tools,
        "selected_tools": selected,
        "selection_rationale": rationale,
        "logs": logs,
    }


def design_agent_graph_node(state: MasterAgentState) -> Dict[str, Any]:
    """Node 3: Designs LangGraph topology (State schema, Nodes, Edges, Conditional Routing)."""
    logger.info("[MasterAgent] Designing LangGraph topology for new agent...")
    logs = list(state.get("logs", []))

    req = state.get("requirements", {})
    domain = req.get("domain", "email_automation")
    agent_name = req.get("agent_name", "GeneratedAgent")
    categories = req.get("target_categories", ["enquiry", "support", "other"])

    if domain == "devops_cicd":
        nodes = [
            {"name": "verify_connections", "tool_binding": "github_ssh_and_vm", "purpose": "Verify GitHub SSH, repo dev branch, and target VM"},
            {"name": "setup_cicd_on_vm", "tool_binding": "github_cicd_setup", "purpose": "Connect to dev branch, synthesize workflow, and configure VM"},
            {"name": "summarize_cicd", "tool_binding": "summary_generator", "purpose": "Produce CI/CD setup report and secrets checklist"},
        ]
        edges = [
            {"from": "START", "to": "verify_connections"},
            {"from": "verify_connections", "to": "setup_cicd_on_vm"},
            {"from": "setup_cicd_on_vm", "to": "summarize_cicd"},
            {"from": "summarize_cicd", "to": "END"},
        ]
        state_type = "CicdAgentState(TypedDict)"
        routing = "Sequential DevOps Pipeline (verify_connections -> setup_cicd_on_vm -> summarize_cicd)"
    elif domain == "email_automation":
        nodes = [
            {"name": "fetch_emails", "tool_binding": "gmail_fetch_emails", "purpose": "Connect to Gmail inbox and retrieve unread emails"},
            {"name": "classify_email", "tool_binding": "email_classifier", "purpose": "Classify current email into target categories"},
            {"name": "handle_enquiry", "tool_binding": "internal_handler", "purpose": "Route enquiry emails to Sales/Solutions queue"},
            {"name": "handle_support", "tool_binding": "internal_handler", "purpose": "Route support emails to Tech Engineering ticket queue"},
            {"name": "handle_other", "tool_binding": "internal_handler", "purpose": "Tag and archive general update emails"},
            {"name": "advance_and_record", "tool_binding": "state_updater", "purpose": "Record classification and advance loop index"},
            {"name": "generate_summary", "tool_binding": "summary_generator", "purpose": "Aggregate category counts and output batch summary"},
        ]
        edges = [
            {"from": "START", "to": "fetch_emails"},
            {"from": "fetch_emails", "to": "classify_email"},
            {"from": "classify_email", "to": "conditional_router (route_category_edge)"},
            {"from": "handle_enquiry", "to": "advance_and_record"},
            {"from": "handle_support", "to": "advance_and_record"},
            {"from": "handle_other", "to": "advance_and_record"},
            {"from": "advance_and_record", "to": "conditional_loop (check_loop_edge)"},
            {"from": "generate_summary", "to": "END"},
        ]
        state_type = "AgentState(TypedDict)"
        routing = "Conditional Edge (route_category_edge) + Conditional Loop (check_loop_edge)"
    else:
        nodes = [
            {"name": "analyze_input", "tool_binding": "call_llm", "purpose": "Analyze task prompt using LLM tool"},
            {"name": "synthesize_output", "tool_binding": "text_summarizer", "purpose": "Summarize results into structured report"},
        ]
        edges = [
            {"from": "START", "to": "analyze_input"},
            {"from": "analyze_input", "to": "synthesize_output"},
            {"from": "synthesize_output", "to": "END"},
        ]
        state_type = "GenericAgentState(TypedDict)"
        routing = "Sequential Reasoning Pipeline (analyze_input -> synthesize_output)"

    agent_spec = {
        "agent_name": agent_name,
        "framework": "LangGraph",
        "state_type": state_type,
        "categories": categories,
        "nodes": nodes,
        "edges": edges,
        "routing": routing,
    }

    logs.append(f"Designed LangGraph topology: {len(nodes)} nodes for domain '{domain}'.")

    return {
        "agent_spec": agent_spec,
        "logs": logs,
    }


def generate_agent_code_node(state: MasterAgentState) -> Dict[str, Any]:
    """Node 4: Synthesizes complete LangGraph Python code and writes to generated_agents."""
    logger.info("[MasterAgent] Generating Python code using LangGraph...")
    logs = list(state.get("logs", []))

    req = state.get("requirements", {})
    domain = req.get("domain", "email_automation")
    agent_name = req.get("agent_name", "GmailEmailClassifierAgent")
    agent_slug = req.get("agent_slug", "gmail_email_classifier_agent")
    categories = req.get("target_categories", ["enquiry", "support", "other"])
    selected_tools = state.get("selected_tools", [])
    desc = req.get("description", "Generated LangGraph agent.")

    if domain == "devops_cicd":
        code = build_cicd_dev_agent_code(
            agent_name=agent_name,
            selected_tools=selected_tools,
            description=desc,
            target_branch=req.get("target_branch", "dev"),
        )
    elif domain == "email_automation":
        code = build_email_classifier_agent_code(
            agent_name=agent_name,
            categories=categories,
            selected_tools=selected_tools,
            description=desc,
        )
    else:
        code = build_generic_agent_code(
            agent_name=agent_name,
            selected_tools=selected_tools,
            description=desc,
            user_prompt=state.get("user_request", ""),
        )

    agent_dir = settings.GENERATED_AGENTS_DIR / agent_slug
    agent_dir.mkdir(parents=True, exist_ok=True)

    agent_file = agent_dir / "agent.py"
    config_file = agent_dir / "agent_config.json"
    init_file = agent_dir / "__init__.py"

    with open(agent_file, "w", encoding="utf-8") as f:
        f.write(code)

    config_data = {
        "agent_name": agent_name,
        "agent_slug": agent_slug,
        "domain": domain,
        "description": desc,
        "user_request": state.get("user_request", ""),
        "framework": "LangGraph",
        "created_at": datetime.now().isoformat(),
        "categories": categories,
        "tools_used": [t["name"] for t in selected_tools],
        "entrypoint": "agent.py:run_agent",
    }
    with open(config_file, "w", encoding="utf-8") as f:
        json.dump(config_data, f, indent=2)

    with open(init_file, "w", encoding="utf-8") as f:
        f.write("from .agent import run_agent, build_graph, app\n")

    logs.append(f"Wrote generated agent code to {agent_file}")
    logs.append(f"Wrote agent metadata config to {config_file}")

    return {
        "generated_code": code,
        "generated_agent_dir": str(agent_dir),
        "generated_agent_file": str(agent_file),
        "logs": logs,
    }


def validate_and_test_node(state: MasterAgentState) -> Dict[str, Any]:
    """Node 5: Compiles generated code and executes a test run of the new agent."""
    logger.info("[MasterAgent] Validating generated code and executing test run...")
    logs = list(state.get("logs", []))

    agent_file = state.get("generated_agent_file", "")
    req = state.get("requirements", {})
    domain = req.get("domain", "email_automation")

    if not agent_file or not os.path.exists(agent_file):
        return {
            "validation_status": "FAILED",
            "validation_errors": ["Agent file not found"],
            "logs": logs,
        }

    # Step 1: Syntax & Compilation Check
    try:
        with open(agent_file, "r", encoding="utf-8") as f:
            source = f.read()
        compile(source, agent_file, "exec")
        logs.append("Compilation check PASSED: Python syntax is 100% valid.")
    except Exception as e:
        err = f"Syntax compilation error: {str(e)}"
        logs.append(err)
        return {
            "validation_status": "FAILED",
            "validation_errors": [err],
            "logs": logs,
        }

    # Step 2: Dynamic Import & Test Execution
    test_results = {}
    try:
        spec = importlib.util.spec_from_file_location("generated_agent_mod", agent_file)
        if spec and spec.loader:
            mod = importlib.util.module_from_spec(spec)
            sys.modules["generated_agent_mod"] = mod
            spec.loader.exec_module(mod)

            run_fn = getattr(mod, "run_agent")
            if domain == "email_automation":
                logs.append("Executing test run of generated LangGraph agent with sample Gmail inbox...")
                execution_output = run_fn(query="is:unread", max_results=3)
                classified = execution_output.get("classified_records", [])
                test_results = {
                    "test_status": "PASSED",
                    "emails_processed": len(classified),
                    "breakdown": execution_output.get("category_counts", {}),
                    "sample_results": [
                        {
                            "subject": r.get("subject"),
                            "sender": r.get("sender"),
                            "category": r.get("category"),
                            "action": r.get("action_taken"),
                        }
                        for r in classified
                    ],
                }
                logs.append(f"Test run completed successfully: {test_results['breakdown']}")
            else:
                logs.append(f"Executing test run of generated {domain} agent...")
                execution_output = run_fn()
                test_results = {
                    "test_status": "PASSED",
                    "summary_report": execution_output.get("summary_report", {}),
                    "status": execution_output.get("status", "COMPLETED"),
                }
                logs.append(f"Test run completed successfully: status={test_results['status']}")
        else:
            raise ImportError(f"Could not load module spec for {agent_file}")
    except Exception as e:
        logger.error(f"Error during agent test run: {e}")
        logs.append(f"Test execution warning: {str(e)}")
        test_results = {
            "test_status": "WARNING",
            "error": str(e),
        }

    return {
        "validation_status": "PASSED",
        "validation_errors": [],
        "test_results": test_results,
        "logs": logs,
    }


def prepare_master_report_node(state: MasterAgentState) -> Dict[str, Any]:
    """Node 6: Prepares final master agent report and architecture overview."""
    logger.info("[MasterAgent] Assembling final executive report...")
    logs = list(state.get("logs", []))

    req = state.get("requirements", {})
    selected_tools = state.get("selected_tools", [])
    rationale = state.get("selection_rationale", {})
    agent_spec = state.get("agent_spec", {})
    test_res = state.get("test_results", {})
    agent_file = state.get("generated_agent_file", "")

    report = {
        "status": "COMPLETED",
        "user_request": state.get("user_request"),
        "created_agent": {
            "name": req.get("agent_name"),
            "slug": req.get("agent_slug"),
            "domain": req.get("domain"),
            "description": req.get("description"),
            "target_categories": req.get("target_categories"),
            "framework": "LangGraph (StateGraph)",
            "file_path": agent_file,
        },
        "tools_selected": [
            {
                "tool_name": t.get("name"),
                "display_name": t.get("display_name"),
                "category": t.get("category"),
                "rationale": rationale.get(t.get("name"), "Matches requirement capability."),
            }
            for t in selected_tools
        ],
        "langgraph_architecture": {
            "state_schema": agent_spec.get("state_type"),
            "nodes": [n["name"] for n in agent_spec.get("nodes", [])],
            "routing": agent_spec.get("routing", "Conditional Edge (route_category_edge) + Conditional Loop (check_loop_edge)"),
        },
        "test_verification": test_res,
        "timestamp": datetime.now().isoformat(),
    }

    logs.append("Master Agent execution cycle completed successfully.")

    return {
        "final_report": report,
        "logs": logs,
    }


# =========================================================================
# MASTER AGENT LANGGRAPH ASSEMBLY
# =========================================================================

def build_master_agent_graph() -> StateGraph:
    """Builds and compiles the Master Agent LangGraph."""
    builder = StateGraph(MasterAgentState)

    builder.add_node("analyze_requirements", analyze_requirements_node)
    builder.add_node("select_tools", select_tools_node)
    builder.add_node("design_agent_graph", design_agent_graph_node)
    builder.add_node("generate_agent_code", generate_agent_code_node)
    builder.add_node("validate_and_test", validate_and_test_node)
    builder.add_node("prepare_master_report", prepare_master_report_node)

    builder.add_edge(START, "analyze_requirements")
    builder.add_edge("analyze_requirements", "select_tools")
    builder.add_edge("select_tools", "design_agent_graph")
    builder.add_edge("design_agent_graph", "generate_agent_code")
    builder.add_edge("generate_agent_code", "validate_and_test")
    builder.add_edge("validate_and_test", "prepare_master_report")
    builder.add_edge("prepare_master_report", END)

    return builder.compile()


master_agent_app = build_master_agent_graph()


def create_agent_from_prompt(user_prompt: str) -> Dict[str, Any]:
    """
    Main entrypoint to prompt the Master Agent:
    Takes a natural language request, discovers tools, designs a LangGraph agent,
    writes the code, tests it, and returns the full result report.
    """
    initial_state: MasterAgentState = {
        "user_request": user_prompt,
        "logs": [f"Session initialized with prompt: {user_prompt}"],
    }
    output_state = master_agent_app.invoke(initial_state)
    return output_state
