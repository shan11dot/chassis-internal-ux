"""
Timeline-based Documentation Advisor for project-doc-helper.
Determines the current week, project progress, and recommends which doc
(Architecture Doc, Technical Doc, Weekly Report, or Context Snapshot)
the developer should create right now, along with tailored AI prompts.
"""
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

_ROOT_DIR = Path(__file__).resolve().parent.parent
if str(_ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(_ROOT_DIR))

from doc_store import find_project, load_doc_state, now_iso, save_project_ai_suggestions
from llm_client import call_env_llm
from prompt_library import DOC_TYPE_LABELS, build_prompt_for_ai


def _parse_iso_date(value: str) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value[:19])
    except Exception:
        try:
            return datetime.strptime(value[:10], "%Y-%m-%d")
        except Exception:
            return None


def compute_timeline_metrics(project: Dict[str, Any], documents: List[Dict[str, Any]]) -> Dict[str, Any]:
    now = datetime.now()
    start_dt = _parse_iso_date(project.get("start_date", "")) or now
    end_dt = _parse_iso_date(project.get("target_end_date", ""))

    days_elapsed = max(0, (now - start_dt).days)
    week_number = max(1, (days_elapsed // 7) + 1)

    total_days = None
    progress_pct = None
    days_remaining = None
    if end_dt and end_dt > start_dt:
        total_days = max(1, (end_dt - start_dt).days)
        days_remaining = (end_dt - now).days
        progress_pct = min(100, max(0, round((days_elapsed / total_days) * 100)))

    proj_docs = [d for d in documents if d.get("project_id") == project.get("id")]

    def latest_for(doc_type: str) -> Optional[Dict[str, Any]]:
        matches = [d for d in proj_docs if d.get("doc_type") == doc_type]
        if not matches:
            return None
        matches.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        return matches[0]

    def days_since(doc: Optional[Dict[str, Any]]) -> Optional[int]:
        if not doc:
            return None
        dt = _parse_iso_date(doc.get("created_at", ""))
        return max(0, (now - dt).days) if dt else None

    last_arch = latest_for("arch")
    last_tech = latest_for("tech")
    last_weekly = latest_for("weekly")
    last_runbook = latest_for("runbook")

    return {
        "days_elapsed": days_elapsed,
        "week_number": week_number,
        "total_days": total_days,
        "days_remaining": days_remaining,
        "progress_pct": progress_pct,
        "phase": project.get("phase", "kickoff"),
        "context_entries_count": len(project.get("context_entries", [])),
        "has_context": bool((project.get("merged_context") or "").strip()),
        "docs_count": len(proj_docs),
        "last_arch_days": days_since(last_arch),
        "last_tech_days": days_since(last_tech),
        "last_weekly_days": days_since(last_weekly),
        "last_runbook_days": days_since(last_runbook),
        "last_arch_at": last_arch.get("created_at") if last_arch else None,
        "last_tech_at": last_tech.get("created_at") if last_tech else None,
        "last_weekly_at": last_weekly.get("created_at") if last_weekly else None,
        "last_runbook_at": last_runbook.get("created_at") if last_runbook else None,
    }


def evaluate_doc_recommendations(
    project: Dict[str, Any],
    documents: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    Evaluate project timeline + existing docs and return prioritized
    recommendations for which document to create next.
    """
    m = compute_timeline_metrics(project, documents)
    phase = m["phase"]
    week = m["week_number"]
    recs: List[Dict[str, Any]] = []

    # 1. Context check
    if not m["has_context"]:
        recs.append({
            "doc_type": "context",
            "label": DOC_TYPE_LABELS["context"],
            "priority": "HIGH",
            "due_status": "Recommended First Step",
            "reason": "No project context is stored yet. Run this prompt in Antigravity or Claude first so all subsequent docs stay grounded.",
            "suggested_prompt": build_prompt_for_ai(project, "context", week_number=week),
        })

    # 2. Architecture Doc cadence
    if m["last_arch_days"] is None:
        arch_prio = "HIGH" if phase in ("kickoff", "build", "pre_release", "launch") else "MEDIUM"
        recs.append({
            "doc_type": "arch",
            "label": DOC_TYPE_LABELS["arch"],
            "priority": arch_prio,
            "due_status": "Due Now (Not Created Yet)",
            "reason": f"Project is in Week {week} ({phase} phase) with no Architecture Document yet. Lock in system boundaries and data flows early.",
            "suggested_prompt": build_prompt_for_ai(project, "arch", week_number=week),
        })
    elif m["last_arch_days"] >= 14 or (phase in ("pre_release", "launch") and m["last_arch_days"] >= 7):
        recs.append({
            "doc_type": "arch",
            "label": DOC_TYPE_LABELS["arch"],
            "priority": "MEDIUM",
            "due_status": f"Refresh Recommended ({m['last_arch_days']}d old)",
            "reason": f"Architecture Doc is {m['last_arch_days']} days old; update it to reflect current components in {phase} phase.",
            "suggested_prompt": build_prompt_for_ai(project, "arch", week_number=week),
        })
    else:
        recs.append({
            "doc_type": "arch",
            "label": DOC_TYPE_LABELS["arch"],
            "priority": "LOW",
            "due_status": f"Up to date ({m['last_arch_days']}d ago)",
            "reason": "Architecture Doc was created recently. Refresh only after major structural changes.",
            "suggested_prompt": build_prompt_for_ai(project, "arch", week_number=week),
        })

    # 3. Technical Doc cadence
    if m["last_tech_days"] is None:
        tech_prio = "HIGH" if (phase in ("build", "pre_release", "launch") or week >= 2) else "MEDIUM"
        due_msg = "Due Now (Missing Tech Spec)" if tech_prio == "HIGH" else "Upcoming (Build Phase)"
        recs.append({
            "doc_type": "tech",
            "label": DOC_TYPE_LABELS["tech"],
            "priority": tech_prio,
            "due_status": due_msg,
            "reason": f"Week {week} ({phase}): document module interfaces, API contracts, env vars, and runbook while code is fresh.",
            "suggested_prompt": build_prompt_for_ai(project, "tech", week_number=week),
        })
    elif m["last_tech_days"] >= 10 or (phase == "pre_release" and m["last_tech_days"] >= 5):
        recs.append({
            "doc_type": "tech",
            "label": DOC_TYPE_LABELS["tech"],
            "priority": "MEDIUM",
            "due_status": f"Update Suggested ({m['last_tech_days']}d old)",
            "reason": f"Technical Doc hasn't been updated in {m['last_tech_days']} days. Sync new endpoints and setup steps.",
            "suggested_prompt": build_prompt_for_ai(project, "tech", week_number=week),
        })
    else:
        recs.append({
            "doc_type": "tech",
            "label": DOC_TYPE_LABELS["tech"],
            "priority": "LOW",
            "due_status": f"Up to date ({m['last_tech_days']}d ago)",
            "reason": "Technical Documentation is current.",
            "suggested_prompt": build_prompt_for_ai(project, "tech", week_number=week),
        })

    # 4. Weekly Report cadence
    if m["last_weekly_days"] is None:
        weekly_prio = "HIGH" if m["days_elapsed"] >= 5 or week >= 1 else "MEDIUM"
        recs.append({
            "doc_type": "weekly",
            "label": DOC_TYPE_LABELS["weekly"],
            "priority": weekly_prio,
            "due_status": f"Week {week} Report Due",
            "reason": f"Week {week} is active and no Weekly Report has been logged yet. Capture deliverables, risks, and next-week goals.",
            "suggested_prompt": build_prompt_for_ai(project, "weekly", week_number=week),
        })
    elif m["last_weekly_days"] >= 7:
        recs.append({
            "doc_type": "weekly",
            "label": DOC_TYPE_LABELS["weekly"],
            "priority": "HIGH",
            "due_status": f"Overdue ({m['last_weekly_days']}d since last)",
            "reason": f"{m['last_weekly_days']} days have passed since the last Weekly Report. Generate Week {week}'s report now.",
            "suggested_prompt": build_prompt_for_ai(project, "weekly", week_number=week),
        })
    else:
        next_in = max(1, 7 - m["last_weekly_days"])
        recs.append({
            "doc_type": "weekly",
            "label": DOC_TYPE_LABELS["weekly"],
            "priority": "LOW",
            "due_status": f"Logged ({m['last_weekly_days']}d ago, next in {next_in}d)",
            "reason": f"Weekly cadence is on track. Next weekly report due in ~{next_in} day(s).",
            "suggested_prompt": build_prompt_for_ai(project, "weekly", week_number=week),
        })

    # 5. Dev Deployment Runbook cadence
    if m["last_runbook_days"] is None:
        rb_prio = "HIGH" if phase in ("build", "pre_release", "launch") else "MEDIUM"
        recs.append({
            "doc_type": "runbook",
            "label": DOC_TYPE_LABELS["runbook"],
            "priority": rb_prio,
            "due_status": "Dev Runbook Missing",
            "reason": f"Generate the standardized Dev Deployment Runbook (Docker, Compose, GitHub Actions, Nginx, Certbot) for {phase} phase.",
            "suggested_prompt": build_prompt_for_ai(project, "runbook", week_number=week),
        })

    priority_rank = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
    recs.sort(key=lambda r: priority_rank.get(r["priority"], 3))

    return {
        "project_id": project.get("id"),
        "project_name": project.get("name"),
        "metrics": m,
        "recommendations": recs,
        "ai_suggestions": project.get("ai_suggestions", []),
        "prompts": {
            "context": build_prompt_for_ai(project, "context", week_number=week),
            "arch": build_prompt_for_ai(project, "arch", week_number=week),
            "tech": build_prompt_for_ai(project, "tech", week_number=week),
            "weekly": build_prompt_for_ai(project, "weekly", week_number=week),
            "runbook": build_prompt_for_ai(project, "runbook", week_number=week),
        },
    }


def generate_ai_suggestions(project_id: str) -> Dict[str, Any]:
    """
    Use the LLM configured in `.env` to analyze the project's timeline, phase,
    stored context, and existing documents, producing tailored actionable suggestions
    saved directly to PostgreSQL.
    """
    state = load_doc_state()
    project = find_project(state, project_id)
    if not project:
        raise ValueError(f"Project '{project_id}' not found.")

    documents = state.get("documents", [])
    baseline = evaluate_doc_recommendations(project, documents)
    m = baseline["metrics"]
    proj_docs = [d for d in documents if d.get("project_id") == project["id"]]
    existing_doc_summary = [
        {
            "doc_type": d.get("doc_type"),
            "title": d.get("title"),
            "week": d.get("week_number"),
            "created_at": d.get("created_at"),
        }
        for d in proj_docs[:12]
    ]

    context_text = (project.get("merged_context") or "").strip()[-3500:]
    prompt = f"""Analyze this software project's timeline and stored context, and recommend the most valuable documentation & engineering actions right now.

Project Name: {project.get('name')}
Description: {project.get('description') or 'N/A'}
Repository: {project.get('repo_name') or 'N/A'}
Tech Stack: {project.get('tech_stack') or 'Not specified'}
Timeline: Start={project.get('start_date')}, Target End={project.get('target_end_date') or 'Ongoing'}, Current Week={m['week_number']}, Days Elapsed={m['days_elapsed']}, Phase={m['phase']}
Existing Documents: {json.dumps(existing_doc_summary)}

Stored Project Context:
\"\"\"
{context_text or 'No project context captured yet.'}
\"\"\"

Return strict JSON with key "suggestions", an array of 3 to 5 items. Each item must have:
- "doc_type": one of "arch", "tech", "weekly", "runbook", "context"
- "priority": one of "HIGH", "MEDIUM", "LOW"
- "title": short actionable title (e.g. "Create System Architecture Document")
- "due_status": short timeline label (e.g. "Due Week 2", "Recommended Now")
- "reason": 1-2 concrete sentences referencing the project's phase, context, or timeline
- "suggested_prompt": a tailored prompt the developer can paste into Antigravity or Claude to gather info if needed
"""

    llm_res = call_env_llm(
        prompt=prompt,
        system_prompt="You are an expert technical program manager and software architect. Always return valid JSON.",
        temperature=0.3,
        response_format="json",
        timeout=25,
    )

    suggestions: List[Dict[str, Any]] = []
    used_llm = False
    model_used = llm_res.get("model", "")

    if llm_res.get("ok") and llm_res.get("content"):
        try:
            parsed = json.loads(llm_res["content"])
            raw_list = parsed.get("suggestions") or []
            for item in raw_list:
                dtype = str(item.get("doc_type", "arch")).lower().strip()
                if dtype not in ("arch", "tech", "weekly", "runbook", "context"):
                    dtype = "arch"
                prio = str(item.get("priority", "MEDIUM")).upper().strip()
                if prio not in ("HIGH", "MEDIUM", "LOW"):
                    prio = "MEDIUM"
                suggestions.append({
                    "doc_type": dtype,
                    "label": DOC_TYPE_LABELS.get(dtype, "Document"),
                    "title": str(item.get("title") or DOC_TYPE_LABELS.get(dtype, "Document")),
                    "priority": prio,
                    "due_status": str(item.get("due_status") or "AI Recommended"),
                    "reason": str(item.get("reason") or ""),
                    "suggested_prompt": str(item.get("suggested_prompt") or build_prompt_for_ai(project, dtype, week_number=m["week_number"])),
                    "generated_by": model_used or "env-llm",
                    "generated_at": now_iso(),
                })
            if suggestions:
                used_llm = True
        except Exception:
            suggestions = []

    if not suggestions:
        suggestions = [
            {
                **r,
                "title": r["label"],
                "generated_by": "timeline-advisor-fallback",
                "generated_at": now_iso(),
            }
            for r in baseline["recommendations"]
        ]

    save_project_ai_suggestions(project["id"], suggestions)
    updated_advice = evaluate_doc_recommendations(
        {**project, "ai_suggestions": suggestions},
        documents,
    )
    return {
        "used_llm": used_llm,
        "model": model_used if used_llm else "timeline-advisor-fallback",
        "llm_error": "" if used_llm else llm_res.get("error", ""),
        "suggestions": suggestions,
        "advisor": updated_advice,
    }
