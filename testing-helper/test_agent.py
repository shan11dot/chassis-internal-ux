"""
Autonomous API Testing Helper Agent.
Generates multi-use-case API tests from a Swagger/OpenAPI spec + uploaded
Input/Output JSON contract doc, executes them against the live API, and
produces an interactive + downloadable test report.
"""
import copy
import html as html_lib
import json
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

TESTING_DIR = Path(__file__).resolve().parent
ROOT_DIR = TESTING_DIR.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from llm_client import call_env_llm  # noqa: E402
from spec_loader import load_swagger_spec, parse_io_contract_doc  # noqa: E402
from test_store import save_test_run  # noqa: E402


def _parse_auth_header(auth_header_raw: str) -> Dict[str, str]:
    raw = (auth_header_raw or "").strip()
    if not raw:
        return {}
    if ":" in raw and not raw.lower().startswith(("bearer ", "basic ", "token ")):
        k, v = raw.split(":", 1)
        return {k.strip(): v.strip()}
    return {"Authorization": raw}


def _match_contract_for_endpoint(endpoint: Dict[str, Any], contracts: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    ep_method = endpoint.get("method", "").upper()
    ep_path = endpoint.get("path", "")
    for c in contracts:
        cm = str(c.get("method") or "").upper()
        cp = str(c.get("path") or "").strip()
        if cm and cp and cm == ep_method and cp == ep_path:
            return c
    for c in contracts:
        cp = str(c.get("path") or "").strip()
        if cp and (cp == ep_path or ep_path.endswith(cp)):
            return c
    if len(contracts) == 1:
        return contracts[0]
    return contracts[0] if contracts else None


def _build_deterministic_cases(
    endpoints: List[Dict[str, Any]],
    contracts: List[Dict[str, Any]],
    categories: List[str],
) -> List[Dict[str, Any]]:
    cases: List[Dict[str, Any]] = []
    cats = set(categories or ["happy_path", "validation", "boundary", "invalid_types", "auth_not_found"])

    for ep in endpoints[:12]:
        method = ep.get("method", "GET").upper()
        path = ep.get("path", "/")
        contract = _match_contract_for_endpoint(ep, contracts) or {}
        base_input = copy.deepcopy(
            contract.get("input") if contract.get("input") is not None else ep.get("sample_input")
        )
        expected_out = contract.get("expected_output")
        if expected_out is None:
            ok_resp = (ep.get("responses") or {}).get("200") or (ep.get("responses") or {}).get("201") or {}
            expected_out = ok_resp.get("sample")

        path_params: Dict[str, Any] = {}
        query_params: Dict[str, Any] = {}
        for p in ep.get("parameters") or []:
            if p.get("in") == "path":
                path_params[p["name"]] = p.get("sample", "1")
            elif p.get("in") == "query":
                query_params[p["name"]] = p.get("sample", "test")

        # 1. Happy Path
        if "happy_path" in cats:
            cases.append({
                "id": f"tc-{uuid.uuid4().hex[:6]}",
                "endpoint_id": ep.get("id"),
                "method": method,
                "path": path,
                "category": "Happy Path",
                "name": f"Valid contract request ({method} {path})",
                "description": "Tests expected success response using the provided/schema-derived input payload.",
                "path_params": dict(path_params),
                "query_params": dict(query_params),
                "body": copy.deepcopy(base_input) if method in ("POST", "PUT", "PATCH") else None,
                "expected_status": [int(contract["expected_status"])] if contract.get("expected_status") else [200, 201, 202, 204],
                "expected_output": expected_out,
                "skip_auth": False,
            })

        # 2. Missing Required Fields / Empty Body (for write ops or required query params)
        if "validation" in cats:
            if method in ("POST", "PUT", "PATCH"):
                cases.append({
                    "id": f"tc-{uuid.uuid4().hex[:6]}",
                    "endpoint_id": ep.get("id"),
                    "method": method,
                    "path": path,
                    "category": "Validation (4xx)",
                    "name": f"Empty payload validation ({method} {path})",
                    "description": "Sends an empty JSON body to verify required-field validation.",
                    "path_params": dict(path_params),
                    "query_params": dict(query_params),
                    "body": {},
                    "expected_status": [400, 422],
                    "expected_output": None,
                    "skip_auth": False,
                })
            elif any(p.get("in") == "query" and p.get("required") for p in (ep.get("parameters") or [])):
                cases.append({
                    "id": f"tc-{uuid.uuid4().hex[:6]}",
                    "endpoint_id": ep.get("id"),
                    "method": method,
                    "path": path,
                    "category": "Validation (4xx)",
                    "name": f"Missing required query param ({method} {path})",
                    "description": "Omits required query parameters to verify 400/422 handling.",
                    "path_params": dict(path_params),
                    "query_params": {},
                    "body": None,
                    "expected_status": [400, 422],
                    "expected_output": None,
                    "skip_auth": False,
                })

        # 3. Boundary / Edge Case
        if "boundary" in cats and method in ("POST", "PUT", "PATCH") and isinstance(base_input, dict) and base_input:
            edge_body = copy.deepcopy(base_input)
            first_key = next(iter(edge_body.keys()))
            val = edge_body[first_key]
            if isinstance(val, (int, float)):
                edge_body[first_key] = -1
            elif isinstance(val, str):
                edge_body[first_key] = ""
            elif isinstance(val, list):
                edge_body[first_key] = []
            cases.append({
                "id": f"tc-{uuid.uuid4().hex[:6]}",
                "endpoint_id": ep.get("id"),
                "method": method,
                "path": path,
                "category": "Boundary / Edge",
                "name": f"Boundary value on '{first_key}' ({method} {path})",
                "description": f"Tests edge/empty/negative value on '{first_key}' to verify defensive handling.",
                "path_params": dict(path_params),
                "query_params": dict(query_params),
                "body": edge_body,
                "expected_status": [200, 201, 400, 422],
                "expected_output": None,
                "skip_auth": False,
            })

        # 4. Invalid Field Type
        if "invalid_types" in cats and method in ("POST", "PUT", "PATCH") and isinstance(base_input, dict) and base_input:
            bad_body = copy.deepcopy(base_input)
            first_key = next(iter(bad_body.keys()))
            bad_body[first_key] = 999999 if isinstance(bad_body[first_key], str) else {"unexpected": "object"}
            cases.append({
                "id": f"tc-{uuid.uuid4().hex[:6]}",
                "endpoint_id": ep.get("id"),
                "method": method,
                "path": path,
                "category": "Invalid Types",
                "name": f"Type mismatch on '{first_key}' ({method} {path})",
                "description": f"Sends wrong JSON type for '{first_key}' to check strict schema parsing.",
                "path_params": dict(path_params),
                "query_params": dict(query_params),
                "body": bad_body,
                "expected_status": [400, 422],
                "expected_output": None,
                "skip_auth": False,
            })

        # 5. Not Found / Auth Gate
        if "auth_not_found" in cats:
            if path_params:
                nf_params = {k: "nonexistent-id-999999" for k in path_params}
                cases.append({
                    "id": f"tc-{uuid.uuid4().hex[:6]}",
                    "endpoint_id": ep.get("id"),
                    "method": method,
                    "path": path,
                    "category": "Not Found / Auth",
                    "name": f"Nonexistent resource ID ({method} {path})",
                    "description": "Requests a nonexistent path parameter ID to confirm clean 404/400 response.",
                    "path_params": nf_params,
                    "query_params": dict(query_params),
                    "body": copy.deepcopy(base_input) if method in ("POST", "PUT", "PATCH") else None,
                    "expected_status": [404, 400, 422],
                    "expected_output": None,
                    "skip_auth": False,
                })
            elif ep.get("requires_auth"):
                cases.append({
                    "id": f"tc-{uuid.uuid4().hex[:6]}",
                    "endpoint_id": ep.get("id"),
                    "method": method,
                    "path": path,
                    "category": "Not Found / Auth",
                    "name": f"Missing authorization check ({method} {path})",
                    "description": "Calls secured endpoint without auth header to verify 401/403 enforcement.",
                    "path_params": dict(path_params),
                    "query_params": dict(query_params),
                    "body": copy.deepcopy(base_input) if method in ("POST", "PUT", "PATCH") else None,
                    "expected_status": [401, 403],
                    "expected_output": None,
                    "skip_auth": True,
                })

    return cases


def _try_llm_cases(
    spec_summary: Dict[str, Any],
    endpoints: List[Dict[str, Any]],
    contract_info: Dict[str, Any],
    categories: List[str],
) -> Tuple[List[Dict[str, Any]], str, bool]:
    prompt_payload = {
        "api_title": spec_summary.get("title"),
        "base_url": spec_summary.get("base_url"),
        "categories": categories,
        "endpoints": [
            {
                "id": e["id"],
                "method": e["method"],
                "path": e["path"],
                "summary": e.get("summary"),
                "parameters": e.get("parameters", [])[:6],
                "sample_input": e.get("sample_input"),
                "responses": e.get("responses"),
            }
            for e in endpoints[:8]
        ],
        "uploaded_contracts": contract_info.get("contracts", [])[:6],
        "doc_excerpt": (contract_info.get("raw_text") or "")[:3000],
    }

    sys_prompt = (
        "You are an expert API QA Engineer. Given OpenAPI endpoints and uploaded Input/Output JSON contracts, "
        "generate realistic API test cases across the requested categories. "
        "Return strict JSON: {\"cases\": [{\"endpoint_id\": str, \"method\": str, \"path\": str, "
        "\"category\": str, \"name\": str, \"description\": str, \"path_params\": {}, "
        "\"query_params\": {}, \"body\": any_or_null, \"expected_status\": [int], \"expected_output\": any_or_null}]}. "
        "Generate 2 to 4 meaningful use cases per endpoint (happy path using uploaded input JSON, negative validation, boundary, type mismatch)."
    )

    llm_res = call_env_llm(
        prompt=json.dumps(prompt_payload, indent=2),
        system_prompt=sys_prompt,
        temperature=0.2,
        max_tokens=2800,
        response_format="json",
        timeout=30,
    )
    if not llm_res.get("ok"):
        return [], llm_res.get("model", ""), False

    try:
        parsed = json.loads(llm_res["content"])
        raw_cases = parsed.get("cases") or []
        valid: List[Dict[str, Any]] = []
        allowed_ids = {e["id"] for e in endpoints}
        for c in raw_cases:
            if not isinstance(c, dict):
                continue
            method = str(c.get("method") or "GET").upper()
            path = str(c.get("path") or "/")
            ep_id = c.get("endpoint_id") or f"{method} {path}"
            if ep_id not in allowed_ids and endpoints:
                continue
            exp_st = c.get("expected_status") or [200, 201]
            if isinstance(exp_st, int):
                exp_st = [exp_st]
            valid.append({
                "id": f"tc-{uuid.uuid4().hex[:6]}",
                "endpoint_id": ep_id,
                "method": method,
                "path": path,
                "category": str(c.get("category") or "AI Generated"),
                "name": str(c.get("name") or f"{method} {path}"),
                "description": str(c.get("description") or ""),
                "path_params": c.get("path_params") if isinstance(c.get("path_params"), dict) else {},
                "query_params": c.get("query_params") if isinstance(c.get("query_params"), dict) else {},
                "body": c.get("body"),
                "expected_status": [int(x) for x in exp_st if str(x).isdigit()],
                "expected_output": c.get("expected_output"),
                "skip_auth": bool(c.get("skip_auth", False)),
            })
        return valid, llm_res.get("model", ""), bool(valid)
    except Exception:
        return [], llm_res.get("model", ""), False


def _compare_expected_output(expected: Any, actual: Any) -> Tuple[bool, List[str]]:
    """Compare actual JSON against expected output shape/keys/values cleanly."""
    if expected is None:
        return True, []
    notes: List[str] = []
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return False, [f"Expected JSON object, got {type(actual).__name__}."]
        missing = [k for k in expected.keys() if k not in actual]
        if missing:
            notes.append(f"Missing expected keys: {', '.join(missing)}")
        for k, exp_v in expected.items():
            if k in actual and exp_v is not None:
                act_v = actual[k]
                if isinstance(exp_v, bool) and not isinstance(act_v, bool):
                    notes.append(f"Key '{k}' expected bool, got {type(act_v).__name__}")
                elif isinstance(exp_v, (int, float)) and not isinstance(exp_v, bool) and not isinstance(act_v, (int, float)):
                    notes.append(f"Key '{k}' expected number, got {type(act_v).__name__}")
                elif isinstance(exp_v, list) and not isinstance(act_v, list):
                    notes.append(f"Key '{k}' expected array, got {type(act_v).__name__}")
                elif isinstance(exp_v, dict) and not isinstance(act_v, dict):
                    notes.append(f"Key '{k}' expected object, got {type(act_v).__name__}")
        return len(notes) == 0, notes
    if isinstance(expected, list) and not isinstance(actual, list):
        return False, [f"Expected JSON array, got {type(actual).__name__}."]
    return True, []


def _execute_case(base_url: str, case: Dict[str, Any], auth_headers: Dict[str, str], timeout: int = 12) -> Dict[str, Any]:
    path = case["path"]
    for pk, pv in (case.get("path_params") or {}).items():
        path = path.replace("{" + str(pk) + "}", urllib.parse.quote(str(pv), safe=""))
    # Replace any leftover {param} placeholders
    path = re.sub(r"\{[^}]+\}", "1", path)

    url = base_url.rstrip("/") + "/" + path.lstrip("/")
    qparams = case.get("query_params") or {}
    if qparams:
        qs = urllib.parse.urlencode({k: v for k, v in qparams.items() if v is not None})
        if qs:
            url = f"{url}?{qs}"

    headers = {
        "Accept": "application/json, text/plain, */*",
        "User-Agent": "ChassisInternal-TestingHelper/1.0",
    }
    if not case.get("skip_auth"):
        headers.update(auth_headers)

    body_bytes = None
    if case.get("body") is not None and case["method"] in ("POST", "PUT", "PATCH", "DELETE"):
        headers["Content-Type"] = "application/json"
        body_bytes = json.dumps(case["body"]).encode("utf-8")

    req = urllib.request.Request(url, data=body_bytes, method=case["method"], headers=headers)
    ctx = ssl.create_default_context()

    started = time.perf_counter()
    actual_status = 0
    raw_resp = ""
    err_msg = ""
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            actual_status = resp.status
            raw_resp = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        actual_status = exc.code
        raw_resp = exc.read().decode("utf-8", errors="replace")
    except Exception as exc:
        err_msg = str(exc)

    latency_ms = round((time.perf_counter() - started) * 1000, 1)

    parsed_resp: Any = raw_resp
    try:
        parsed_resp = json.loads(raw_resp) if raw_resp.strip() else None
    except json.JSONDecodeError:
        pass

    expected_statuses = case.get("expected_status") or [200]
    if err_msg:
        verdict = "ERROR"
        notes = [f"Connection/request error: {err_msg}"]
    else:
        status_ok = actual_status in expected_statuses
        contract_ok, diff_notes = _compare_expected_output(case.get("expected_output"), parsed_resp)
        if status_ok and contract_ok:
            verdict = "PASS"
            notes = [f"Status {actual_status} matched expected {expected_statuses}."]
            if case.get("expected_output") is not None:
                notes.append("Output JSON contract structure verified.")
        elif status_ok and not contract_ok:
            verdict = "WARN"
            notes = [f"Status {actual_status} matched, but output contract differed:"] + diff_notes
        else:
            verdict = "FAIL"
            notes = [f"Expected status {expected_statuses}, received {actual_status}."] + diff_notes

    return {
        **case,
        "request_url": url,
        "actual_status": actual_status,
        "latency_ms": latency_ms,
        "verdict": verdict,
        "notes": notes,
        "actual_response": parsed_resp if isinstance(parsed_resp, (dict, list)) else raw_resp[:2000],
    }


def _build_markdown_report(run: Dict[str, Any]) -> str:
    s = run.get("summary") or {}
    lines = [
        f"# API Testing Helper Report — {run.get('api_title', 'Swagger API')}",
        "",
        f"- **Run ID:** `{run.get('id')}`",
        f"- **Executed At:** {run.get('created_at')}",
        f"- **Swagger Spec URL:** `{run.get('swagger_url')}`",
        f"- **Base URL:** `{run.get('base_url')}`",
        f"- **Uploaded Contract Doc:** `{run.get('doc_filename') or 'Inline / Swagger Schema'}`",
        f"- **Case Generation:** {'LLM (' + run.get('model', 'gpt-4o') + ')' if run.get('used_llm') else 'Deterministic Contract Engine'}",
        "",
        "## Execution Summary",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Total Use Cases | {s.get('total', 0)} |",
        f"| Passed | {s.get('passed', 0)} |",
        f"| Warnings (Schema Diff) | {s.get('warned', 0)} |",
        f"| Failed | {s.get('failed', 0)} |",
        f"| Errors | {s.get('errors', 0)} |",
        f"| Pass Rate | {s.get('pass_rate', 0)}% |",
        f"| Avg Latency | {s.get('avg_latency_ms', 0)} ms |",
        "",
        "## Test Case Results",
        "",
        "| Verdict | Category | Endpoint | Expected | Actual | Latency | Notes |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in run.get("results", []):
        note_str = "; ".join(r.get("notes") or []).replace("|", "/")
        lines.append(
            f"| **{r.get('verdict')}** | {r.get('category')} | `{r.get('method')} {r.get('path')}` "
            f"| {r.get('expected_status')} | {r.get('actual_status') or 'ERR'} | {r.get('latency_ms')} ms | {note_str} |"
        )

    failures = [r for r in run.get("results", []) if r.get("verdict") in ("FAIL", "ERROR", "WARN")]
    if failures:
        lines.extend(["", "## Diagnostics & Contract Mismatches", ""])
        for r in failures:
            lines.append(f"### [{r.get('verdict')}] {r.get('name')}")
            lines.append(f"- **URL:** `{r.get('method')} {r.get('request_url')}`")
            lines.append(f"- **Diagnostics:** {' '.join(r.get('notes') or [])}")
            if r.get("body") is not None:
                lines.append(f"- **Request Payload:** `{json.dumps(r['body'])[:400]}`")
            lines.append("")
    return "\n".join(lines)


def render_report_html(run: Dict[str, Any]) -> str:
    s = run.get("summary") or {}
    rows_html = []
    for r in run.get("results", []):
        rows_html.append(
            f"<tr><td><strong>{html_lib.escape(str(r.get('verdict')))}</strong></td>"
            f"<td>{html_lib.escape(str(r.get('category')))}</td>"
            f"<td><code>{html_lib.escape(str(r.get('method')))} {html_lib.escape(str(r.get('path')))}</code></td>"
            f"<td>{html_lib.escape(str(r.get('expected_status')))}</td>"
            f"<td>{html_lib.escape(str(r.get('actual_status') or 'ERR'))}</td>"
            f"<td>{r.get('latency_ms')} ms</td>"
            f"<td>{html_lib.escape('; '.join(r.get('notes') or []))}</td></tr>"
        )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<title>API Test Report — {html_lib.escape(str(run.get('api_title', 'Swagger API')))}</title>
<style>
  body {{ font-family: 'Poppins', -apple-system, sans-serif; color: #1e293b; max-width: 1100px; margin: 32px auto; padding: 0 20px; }}
  h1 {{ color: #0d2953; border-bottom: 3px solid #ff9900; padding-bottom: 8px; }}
  .meta {{ background: #f9fafb; border: 1px solid #e5e7eb; border-radius: 10px; padding: 14px 18px; margin-bottom: 20px; font-size: 13px; }}
  .kpis {{ display: grid; grid-template-columns: repeat(5, 1fr); gap: 12px; margin-bottom: 20px; }}
  .kpi {{ border: 1px solid #e5e7eb; border-radius: 10px; padding: 12px; }}
  .kpi span {{ font-size: 11px; color: #6b7280; text-transform: uppercase; font-weight: 700; display: block; }}
  .kpi strong {{ font-size: 22px; color: #0d2953; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 12.5px; }}
  th, td {{ border: 1px solid #e5e7eb; padding: 8px 10px; text-align: left; }}
  th {{ background: #fff8ec; color: #0d2953; }}
  code {{ background: #fff8ec; padding: 2px 5px; border-radius: 4px; }}
</style>
</head>
<body>
  <h1>API Testing Helper Report — {html_lib.escape(str(run.get('api_title', 'Swagger API')))}</h1>
  <div class="meta">
    <div><strong>Swagger URL:</strong> <code>{html_lib.escape(str(run.get('swagger_url')))}</code></div>
    <div><strong>Base URL:</strong> <code>{html_lib.escape(str(run.get('base_url')))}</code></div>
    <div><strong>Run ID:</strong> <code>{html_lib.escape(str(run.get('id')))}</code> &bull; <strong>Executed:</strong> {html_lib.escape(str(run.get('created_at')))}</div>
  </div>
  <div class="kpis">
    <div class="kpi"><span>Total Cases</span><strong>{s.get('total', 0)}</strong></div>
    <div class="kpi"><span>Passed</span><strong style="color:#047857">{s.get('passed', 0)}</strong></div>
    <div class="kpi"><span>Warnings</span><strong style="color:#b45309">{s.get('warned', 0)}</strong></div>
    <div class="kpi"><span>Failed / Err</span><strong style="color:#dc2626">{s.get('failed', 0) + s.get('errors', 0)}</strong></div>
    <div class="kpi"><span>Pass Rate</span><strong>{s.get('pass_rate', 0)}%</strong></div>
  </div>
  <table>
    <thead><tr><th>Verdict</th><th>Category</th><th>Endpoint</th><th>Expected</th><th>Actual</th><th>Latency</th><th>Notes</th></tr></thead>
    <tbody>{''.join(rows_html)}</tbody>
  </table>
</body>
</html>"""


def inspect_swagger_and_doc(
    swagger_url: str,
    base_url_override: str = "",
    auth_header: str = "",
    doc_bytes: Optional[bytes] = None,
    doc_filename: str = "",
    inline_input_json: str = "",
    inline_output_json: str = "",
) -> Dict[str, Any]:
    auth_headers = _parse_auth_header(auth_header)
    spec_info = load_swagger_spec(swagger_url, base_url_override=base_url_override, headers=auth_headers)
    contract_info = parse_io_contract_doc(
        filename=doc_filename,
        file_bytes=doc_bytes,
        inline_input_json=inline_input_json,
        inline_output_json=inline_output_json,
    )
    return {
        "spec": spec_info,
        "contract": contract_info,
    }


def run_testing_helper_agent(
    swagger_url: str,
    base_url_override: str = "",
    auth_header: str = "",
    doc_bytes: Optional[bytes] = None,
    doc_filename: str = "",
    inline_input_json: str = "",
    inline_output_json: str = "",
    selected_endpoint_ids: Optional[List[str]] = None,
    categories: Optional[List[str]] = None,
    use_llm: bool = True,
) -> Dict[str, Any]:
    auth_headers = _parse_auth_header(auth_header)
    spec_info = load_swagger_spec(swagger_url, base_url_override=base_url_override, headers=auth_headers)
    contract_info = parse_io_contract_doc(
        filename=doc_filename,
        file_bytes=doc_bytes,
        inline_input_json=inline_input_json,
        inline_output_json=inline_output_json,
    )

    endpoints = spec_info.get("endpoints") or []
    if selected_endpoint_ids:
        sel = set(selected_endpoint_ids)
        filtered = [e for e in endpoints if e.get("id") in sel]
        if filtered:
            endpoints = filtered

    if not endpoints:
        raise ValueError("No testable HTTP endpoints were found in the Swagger specification.")

    cats = categories or ["happy_path", "validation", "boundary", "invalid_types", "auth_not_found"]
    cases: List[Dict[str, Any]] = []
    model_used = ""
    used_llm = False

    if use_llm:
        cases, model_used, used_llm = _try_llm_cases(spec_info, endpoints, contract_info, cats)

    if not cases:
        cases = _build_deterministic_cases(endpoints, contract_info.get("contracts") or [], cats)

    base_url = spec_info["base_url"]
    results = [_execute_case(base_url, c, auth_headers) for c in cases]

    total = len(results)
    passed = sum(1 for r in results if r["verdict"] == "PASS")
    warned = sum(1 for r in results if r["verdict"] == "WARN")
    failed = sum(1 for r in results if r["verdict"] == "FAIL")
    errors = sum(1 for r in results if r["verdict"] == "ERROR")
    avg_latency = round(sum(r.get("latency_ms", 0) for r in results) / total, 1) if total else 0.0
    pass_rate = round((passed / total) * 100, 1) if total else 0.0

    run_record: Dict[str, Any] = {
        "id": f"testrun-{uuid.uuid4().hex[:8]}",
        "api_title": spec_info.get("title", "Swagger API"),
        "api_version": spec_info.get("version", "1.0"),
        "swagger_url": spec_info.get("spec_url") or swagger_url,
        "base_url": base_url,
        "doc_filename": doc_filename or ("inline_json" if (inline_input_json or inline_output_json) else ""),
        "used_llm": used_llm,
        "model": model_used,
        "status": "PASSED" if failed == 0 and errors == 0 else "ISSUES_FOUND",
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "endpoints_tested": len({r["endpoint_id"] for r in results}),
        "summary": {
            "total": total,
            "passed": passed,
            "warned": warned,
            "failed": failed,
            "errors": errors,
            "pass_rate": pass_rate,
            "avg_latency_ms": avg_latency,
        },
        "results": results,
    }
    run_record["report_markdown"] = _build_markdown_report(run_record)
    return save_test_run(run_record)
