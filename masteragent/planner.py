"""
Plan-First Master Agent Planner.
Reads connected GitHub Tools Repo + Pre-Built Agent Repos manifests (.md / .json)
and generates a structured Build Plan (tools to reuse, existing agents to reuse/compose,
proposed structure, and a ready-to-paste Claude / Antigravity build prompt).
"""
import json
import re
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

MASTER_DIR = Path(__file__).resolve().parent
ROOT_DIR = MASTER_DIR.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from llm_client import call_env_llm  # noqa: E402
from masteragent.github_catalog import get_catalog_summary, save_plan  # noqa: E402
from masteragent.tools import load_tools_registry  # noqa: E402


def _keyword_score(prompt_lower: str, text: str) -> int:
    tokens = [w for w in re.findall(r"[a-z0-9_]+", (text or "").lower()) if len(w) >= 3]
    return sum(1 for tok in set(tokens) if tok in prompt_lower)


def _build_deterministic_plan(
    prompt: str,
    available_tools: List[Dict[str, Any]],
    prebuilt_agents: List[Dict[str, Any]],
) -> Dict[str, Any]:
    lower = prompt.lower()

    scored_tools = sorted(
        available_tools,
        key=lambda t: _keyword_score(lower, f"{t.get('name')} {t.get('category')} {t.get('description')}"),
        reverse=True,
    )
    tools_to_reuse = [
        {
            "name": t["name"],
            "source_repo": t.get("source_repo") or "local/tools.json",
            "why_reuse": t.get("description") or f"Matches '{t.get('category', 'general')}' capability for this agent.",
        }
        for t in scored_tools[:4]
    ]

    scored_agents = sorted(
        prebuilt_agents,
        key=lambda a: _keyword_score(lower, f"{a.get('agent_name')} {a.get('purpose')} {' '.join(a.get('tools_used') or [])}"),
        reverse=True,
    )
    agents_to_reuse = [
        {
            "agent_name": a["agent_name"],
            "source_repo": a.get("source_repo") or "",
            "tools_used": a.get("tools_used") or [],
            "how_to_reuse": f"Reuse pattern/sub-flow from {a['agent_name']} ({a.get('purpose') or 'existing workflow'}).",
        }
        for a in scored_agents[:3]
    ]

    words = [w.capitalize() for w in re.findall(r"[a-zA-Z0-9]+", prompt) if len(w) > 2][:4]
    title = ("".join(words) or "NewAutonomous") + "Agent"

    return {
        "title": title,
        "summary": f"Build plan for '{prompt.strip()}' reusing connected GitHub tools and pre-built agent patterns.",
        "tools_to_reuse": tools_to_reuse,
        "new_tools_needed": [],
        "agents_to_reuse": agents_to_reuse,
        "proposed_structure": {
            "folder_layout": [
                f"{title.lower()}/",
                "  agent.py",
                "  graph.py",
                "  state.py",
                "  tools_adapter.py",
                "  agent.md",
                "  tests/test_agent.py",
            ],
            "state_schema": "AgentState(TypedDict): input_payload, retrieved_context, tool_outputs, decision, errors, final_output",
            "nodes": [
                {"name": "ingest_and_validate", "role": "Parse incoming trigger/payload and validate required fields", "tools": [t["name"] for t in tools_to_reuse[:1]]},
                {"name": "orchestrate_tools", "role": "Invoke reused tools and pre-built agent sub-flows", "tools": [t["name"] for t in tools_to_reuse[1:3]]},
                {"name": "synthesize_and_emit", "role": "Format structured output, log audit trail, and return result", "tools": [t["name"] for t in tools_to_reuse[3:4]]},
            ],
            "edges": [
                "START -> ingest_and_validate",
                "ingest_and_validate -> orchestrate_tools (or error_handler on missing fields)",
                "orchestrate_tools -> synthesize_and_emit -> END",
            ],
        },
        "build_steps": [
            "Initialize the agent folder structure and define AgentState in state.py.",
            "Wire reused tools from the GitHub Tools Repo into tools_adapter.py.",
            "Adapt reusable nodes/logic from the matched pre-built GitHub agent repos.",
            "Assemble the LangGraph StateGraph in graph.py with validation and fallback routing.",
            "Document the new agent in agent.md (purpose + tools_used) and verify with unit/API tests.",
        ],
    }


def _render_plan_markdown(plan: Dict[str, Any]) -> str:
    tools_reuse = plan.get("tools_to_reuse") or []
    new_tools = plan.get("new_tools_needed") or []
    agents_reuse = plan.get("agents_to_reuse") or []
    struct = plan.get("proposed_structure") or {}
    nodes = struct.get("nodes") or []
    edges = struct.get("edges") or []
    layout = struct.get("folder_layout") or []
    steps = plan.get("build_steps") or []

    lines = [
        f"# Agent Build Plan: {plan.get('title', 'New Agent')}",
        "",
        f"**Goal / Prompt:** {plan.get('prompt', '')}",
        "",
        f"## Architecture Summary",
        plan.get("summary", ""),
        "",
        "## 1. Tools to Reuse (from GitHub Tools Repo)",
    ]
    if tools_reuse:
        lines.extend(["| Tool | Source Repo | Why Reuse |", "|---|---|---|"])
        for t in tools_reuse:
            lines.append(f"| `{t.get('name')}` | `{t.get('source_repo', '')}` | {t.get('why_reuse', '')} |")
    else:
        lines.append("_No existing tools matched._")

    if new_tools:
        lines.extend(["", "### New Tools Needed (Gaps to Implement)"])
        for nt in new_tools:
            lines.append(f"- `{nt.get('name')}`: {nt.get('purpose', '')}")

    lines.extend(["", "## 2. Existing Pre-Built Agents to Reuse / Compose"])
    if agents_reuse:
        for a in agents_reuse:
            t_list = ", ".join(f"`{x}`" for x in (a.get("tools_used") or [])) or "none listed"
            lines.append(f"- **{a.get('agent_name')}** (`{a.get('source_repo', '')}`) — Uses: {t_list}")
            lines.append(f"  - Reuse strategy: {a.get('how_to_reuse', '')}")
    else:
        lines.append("_No pre-built agent repositories matched; building from scratch using tools._")

    lines.extend([
        "",
        "## 3. Proposed Structure & LangGraph Topology",
        f"**State Schema:** `{struct.get('state_schema', '')}`",
        "",
        "```text",
        *layout,
        "```",
        "",
        "### Graph Nodes",
    ])
    for n in nodes:
        ntools = ", ".join(f"`{x}`" for x in (n.get("tools") or [])) or "internal"
        lines.append(f"- **{n.get('name')}** (tools: {ntools}) — {n.get('role', '')}")

    if edges:
        lines.extend(["", "### Edges / Routing"])
        for e in edges:
            lines.append(f"- `{e}`")

    lines.extend(["", "## 4. Implementation Steps"])
    for idx, st in enumerate(steps, 1):
        lines.append(f"{idx}. {st}")

    lines.extend([
        "",
        "---",
        "## Ready-to-Paste Prompt for Claude / Antigravity",
        "```text",
        f"Build the `{plan.get('title', 'NewAgent')}` agent following the architecture plan above.",
        f"Requirement: {plan.get('prompt', '')}",
        "Reuse these tools: " + (", ".join(t.get("name", "") for t in tools_reuse) or "none") + ".",
        "Reuse patterns/components from these existing agents: " + (", ".join(f"{a.get('agent_name')} ({a.get('source_repo')})" for a in agents_reuse) or "none") + ".",
        "Follow the proposed folder layout, StateGraph nodes/edges, and also generate an `agent.md` manifest listing what the agent does and what tools it uses.",
        "```",
    ])
    return "\n".join(lines)


def create_agent_build_plan(prompt: str, use_llm: bool = True) -> Dict[str, Any]:
    clean_prompt = (prompt or "").strip()
    if not clean_prompt:
        raise ValueError("Agent prompt is required to create a build plan.")

    catalog = get_catalog_summary()
    github_tools = catalog.get("github_tools") or []
    local_tools = [
        {**t, "source_repo": "local/masteragent/tools.json"}
        for t in load_tools_registry()
    ]
    # Prioritize GitHub Tools Repo, supplement with local tools if GitHub Tools Repo isn't connected yet
    combined_tools = github_tools if github_tools else local_tools
    prebuilt_agents = catalog.get("prebuilt_agents") or []

    plan_core: Dict[str, Any] = {}
    used_llm = False
    model_used = ""

    if use_llm:
        llm_input = {
            "new_agent_requirement": clean_prompt,
            "tools_repo": catalog["tools_repo"]["full_name"] if catalog.get("tools_repo") else "local/tools.json",
            "available_tools": combined_tools[:60],
            "prebuilt_agents_from_github": prebuilt_agents[:30],
        }
        sys_prompt = (
            "You are a Principal AI Agent Architect. Given a user's requirement for a new agent, "
            "a list of available tools from their GitHub Tools Repo, and summaries of their pre-built agents "
            "from connected GitHub Agent Repos, design a concrete build plan.\n"
            "Return strict JSON matching:\n"
            "{\n"
            "  \"title\": \"PascalCaseAgentName\",\n"
            "  \"summary\": \"concise overview\",\n"
            "  \"tools_to_reuse\": [{\"name\": str, \"source_repo\": str, \"why_reuse\": str}],\n"
            "  \"new_tools_needed\": [{\"name\": str, \"purpose\": str}],\n"
            "  \"agents_to_reuse\": [{\"agent_name\": str, \"source_repo\": str, \"tools_used\": [str], \"how_to_reuse\": str}],\n"
            "  \"proposed_structure\": {\n"
            "    \"folder_layout\": [str],\n"
            "    \"state_schema\": str,\n"
            "    \"nodes\": [{\"name\": str, \"role\": str, \"tools\": [str]}],\n"
            "    \"edges\": [str]\n"
            "  },\n"
            "  \"build_steps\": [str]\n"
            "}"
        )
        llm_res = call_env_llm(
            prompt=json.dumps(llm_input, indent=2),
            system_prompt=sys_prompt,
            temperature=0.2,
            max_tokens=2600,
            response_format="json",
            timeout=35,
        )
        if llm_res.get("ok"):
            try:
                plan_core = json.loads(llm_res["content"])
                used_llm = True
                model_used = llm_res.get("model", "")
            except Exception:
                plan_core = {}

    if not plan_core or not isinstance(plan_core, dict) or not plan_core.get("proposed_structure"):
        plan_core = _build_deterministic_plan(clean_prompt, combined_tools, prebuilt_agents)

    plan_record: Dict[str, Any] = {
        "id": f"plan-{uuid.uuid4().hex[:8]}",
        "prompt": clean_prompt,
        "title": plan_core.get("title") or "NewAgentPlan",
        "summary": plan_core.get("summary") or "",
        "tools_repo": catalog["tools_repo"]["full_name"] if catalog.get("tools_repo") else "local/tools.json",
        "agent_repos_count": len(catalog.get("agent_repos") or []),
        "tools_to_reuse": plan_core.get("tools_to_reuse") or [],
        "new_tools_needed": plan_core.get("new_tools_needed") or [],
        "agents_to_reuse": plan_core.get("agents_to_reuse") or [],
        "proposed_structure": plan_core.get("proposed_structure") or {},
        "build_steps": plan_core.get("build_steps") or [],
        "used_llm": used_llm,
        "model": model_used,
        "created_at": datetime.now().isoformat(timespec="seconds"),
    }
    plan_record["plan_markdown"] = _render_plan_markdown(plan_record)
    return save_plan(plan_record)
