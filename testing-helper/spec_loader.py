"""
Swagger / OpenAPI Spec Loader & Input/Output JSON Contract Parser.
"""
import json
import re
import ssl
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlparse

TESTING_DIR = Path(__file__).resolve().parent
ROOT_DIR = TESTING_DIR.parent
DOC_HELPER_DIR = ROOT_DIR / "project-doc-helper"
if str(DOC_HELPER_DIR) not in sys.path:
    sys.path.insert(0, str(DOC_HELPER_DIR))

from scope_parser import extract_text_from_docx_bytes, extract_text_from_pdf_bytes  # noqa: E402


def _http_get_text(url: str, headers: Optional[Dict[str, str]] = None, timeout: int = 15) -> Tuple[int, str, str]:
    req_headers = {
        "Accept": "application/json, text/html, */*",
        "User-Agent": "ChassisInternal-TestingHelper/1.0",
        **(headers or {}),
    }
    req = urllib.request.Request(url, method="GET", headers=req_headers)
    ctx = ssl.create_default_context()
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            ctype = resp.headers.get("Content-Type", "")
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, ctype, raw
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        return exc.code, exc.headers.get("Content-Type", ""), body


def _resolve_ref(spec: Dict[str, Any], schema: Any, depth: int = 0) -> Any:
    if depth > 6 or not isinstance(schema, dict):
        return schema
    if "$ref" in schema:
        ref = str(schema["$ref"])
        if ref.startswith("#/"):
            node: Any = spec
            for part in ref[2:].split("/"):
                part = part.replace("~1", "/").replace("~0", "~")
                if isinstance(node, dict) and part in node:
                    node = node[part]
                else:
                    node = {}
                    break
            return _resolve_ref(spec, node, depth + 1)
    if "properties" in schema and isinstance(schema["properties"], dict):
        return {
            **schema,
            "properties": {k: _resolve_ref(spec, v, depth + 1) for k, v in schema["properties"].items()},
        }
    if "items" in schema and isinstance(schema["items"], dict):
        return {**schema, "items": _resolve_ref(spec, schema["items"], depth + 1)}
    return schema


def _sample_from_schema(schema: Any, depth: int = 0) -> Any:
    if depth > 4 or not isinstance(schema, dict):
        return None
    if "example" in schema:
        return schema["example"]
    if "default" in schema:
        return schema["default"]
    if "enum" in schema and isinstance(schema["enum"], list) and schema["enum"]:
        return schema["enum"][0]

    stype = schema.get("type")
    if not stype and "properties" in schema:
        stype = "object"
    if not stype and isinstance(schema.get("allOf"), list):
        merged: Dict[str, Any] = {}
        for part in schema["allOf"]:
            val = _sample_from_schema(part, depth + 1)
            if isinstance(val, dict):
                merged.update(val)
        return merged

    if stype == "object":
        out: Dict[str, Any] = {}
        props = schema.get("properties") or {}
        for k, v in props.items():
            out[k] = _sample_from_schema(v, depth + 1)
        return out
    if stype == "array":
        item = _sample_from_schema(schema.get("items") or {"type": "string"}, depth + 1)
        return [item] if item is not None else []
    if stype == "integer":
        return 1
    if stype == "number":
        return 10.5
    if stype == "boolean":
        return True
    fmt = schema.get("format", "")
    if fmt == "email":
        return "tester@algorizz.com"
    if fmt == "uuid":
        return "11111111-1111-1111-1111-111111111111"
    if fmt in ("date-time", "datetime"):
        return "2026-01-15T10:00:00Z"
    if fmt == "date":
        return "2026-01-15"
    return "sample_value"


def _extract_openapi_spec_from_url(swagger_url: str, headers: Optional[Dict[str, str]] = None) -> Tuple[Dict[str, Any], str]:
    url = (swagger_url or "").strip()
    if not url:
        raise ValueError("Swagger / OpenAPI URL is required.")
    if not url.startswith(("http://", "https://")):
        url = "http://" + url

    status, ctype, raw = _http_get_text(url, headers=headers)
    if status >= 400:
        raise ValueError(f"Failed to fetch Swagger URL ({status}): {raw[:240]}")

    # Direct JSON spec
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict) and ("paths" in parsed or "openapi" in parsed or "swagger" in parsed):
            return parsed, url
    except json.JSONDecodeError:
        pass

    # If Swagger UI HTML was provided, try extracting url/configUrl or probing standard paths
    candidates: List[str] = []
    for pat in (
        r'url\s*:\s*["\']([^"\']+)["\']',
        r'configUrl\s*:\s*["\']([^"\']+)["\']',
        r'spec-url\s*=\s*["\']([^"\']+)["\']',
    ):
        for match in re.findall(pat, raw, flags=re.IGNORECASE):
            candidates.append(urljoin(url, match))

    parsed_u = urlparse(url)
    origin = f"{parsed_u.scheme}://{parsed_u.netloc}"
    for suffix in ("/openapi.json", "/swagger.json", "/v3/api-docs", "/v2/api-docs", "/api/openapi.json", "/swagger/v1/swagger.json"):
        candidates.append(origin + suffix)
        if parsed_u.path and parsed_u.path != "/":
            base_dir = url.rsplit("/", 1)[0]
            candidates.append(base_dir + suffix)

    seen = set()
    for cand in candidates:
        if cand in seen or cand == url:
            continue
        seen.add(cand)
        try:
            st, _, txt = _http_get_text(cand, headers=headers, timeout=8)
            if st < 400:
                doc = json.loads(txt)
                if isinstance(doc, dict) and ("paths" in doc or "openapi" in doc or "swagger" in doc):
                    return doc, cand
        except Exception:
            continue

    raise ValueError(
        "Could not locate an OpenAPI/Swagger JSON specification at that URL. "
        "Please provide the direct openapi.json / swagger.json URL."
    )


def load_swagger_spec(swagger_url: str, base_url_override: str = "", headers: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    spec, resolved_spec_url = _extract_openapi_spec_from_url(swagger_url, headers=headers)
    parsed_spec_url = urlparse(resolved_spec_url)
    origin = f"{parsed_spec_url.scheme}://{parsed_spec_url.netloc}"

    base_url = (base_url_override or "").strip().rstrip("/")
    if not base_url:
        servers = spec.get("servers") or []
        if isinstance(servers, list) and servers and isinstance(servers[0], dict) and servers[0].get("url"):
            srv_url = str(servers[0]["url"]).strip()
            base_url = srv_url if srv_url.startswith(("http://", "https://")) else urljoin(origin + "/", srv_url).rstrip("/")
        elif spec.get("host"):
            scheme = (spec.get("schemes") or [parsed_spec_url.scheme or "https"])[0]
            bp = str(spec.get("basePath") or "").rstrip("/")
            base_url = f"{scheme}://{spec['host']}{bp}".rstrip("/")
        else:
            base_url = origin

    info = spec.get("info") or {}
    endpoints: List[Dict[str, Any]] = []
    http_methods = ("get", "post", "put", "patch", "delete")

    for path_str, path_item in (spec.get("paths") or {}).items():
        if not isinstance(path_item, dict):
            continue
        shared_params = path_item.get("parameters") or []
        for method in http_methods:
            op = path_item.get(method)
            if not isinstance(op, dict):
                continue
            params = []
            for p in list(shared_params) + list(op.get("parameters") or []):
                p_res = _resolve_ref(spec, p)
                if isinstance(p_res, dict) and p_res.get("name"):
                    p_schema = _resolve_ref(spec, p_res.get("schema") or {"type": p_res.get("type", "string")})
                    params.append({
                        "name": p_res["name"],
                        "in": p_res.get("in", "query"),
                        "required": bool(p_res.get("required", False)),
                        "schema": p_schema,
                        "sample": p_res.get("example", _sample_from_schema(p_schema)),
                    })

            req_schema: Dict[str, Any] = {}
            req_sample: Any = None
            req_body = op.get("requestBody")
            if isinstance(req_body, dict):
                req_body = _resolve_ref(spec, req_body)
                content = req_body.get("content") or {}
                json_media = content.get("application/json") or next(iter(content.values()), {})
                if isinstance(json_media, dict):
                    req_schema = _resolve_ref(spec, json_media.get("schema") or {})
                    if "example" in json_media:
                        req_sample = json_media["example"]
                    elif isinstance(json_media.get("examples"), dict) and json_media["examples"]:
                        first_ex = next(iter(json_media["examples"].values()))
                        req_sample = first_ex.get("value") if isinstance(first_ex, dict) else first_ex
                    else:
                        req_sample = _sample_from_schema(req_schema)
            else:
                for p in params:
                    if p["in"] == "body":
                        req_schema = p["schema"]
                        req_sample = p["sample"]

            responses_summary: Dict[str, Any] = {}
            for code, rdef in (op.get("responses") or {}).items():
                r_res = _resolve_ref(spec, rdef)
                if isinstance(r_res, dict):
                    rc = r_res.get("content") or {}
                    rj = rc.get("application/json") or {}
                    rsch = _resolve_ref(spec, rj.get("schema") or r_res.get("schema") or {})
                    responses_summary[str(code)] = {
                        "description": r_res.get("description", ""),
                        "sample": rj.get("example") or _sample_from_schema(rsch),
                    }

            endpoints.append({
                "id": f"{method.upper()} {path_str}",
                "method": method.upper(),
                "path": path_str,
                "summary": op.get("summary") or op.get("operationId") or path_str,
                "description": op.get("description") or "",
                "tags": op.get("tags") or [],
                "parameters": params,
                "request_schema": req_schema,
                "sample_input": req_sample,
                "responses": responses_summary,
                "requires_auth": bool(op.get("security") or spec.get("security")),
            })

    return {
        "title": info.get("title") or "Swagger API",
        "version": info.get("version") or "1.0",
        "spec_url": resolved_spec_url,
        "base_url": base_url,
        "endpoints": endpoints,
    }


def extract_io_doc_text(file_bytes: bytes, filename: str) -> str:
    ext = Path(filename or "contract.json").suffix.lower()
    if ext == ".pdf":
        return extract_text_from_pdf_bytes(file_bytes)
    if ext == ".docx":
        return extract_text_from_docx_bytes(file_bytes)
    return file_bytes.decode("utf-8", errors="replace")


def _extract_json_blocks(text: str) -> List[Any]:
    blocks: List[Any] = []
    stripped = (text or "").strip()
    if not stripped:
        return blocks

    # 1. Try whole document as JSON
    try:
        parsed = json.loads(stripped)
        blocks.append(parsed)
        return blocks
    except json.JSONDecodeError:
        pass

    # 2. Fenced ```json blocks
    for match in re.findall(r"```(?:json)?\s*([\s\S]*?)```", stripped, flags=re.IGNORECASE):
        try:
            blocks.append(json.loads(match.strip()))
        except json.JSONDecodeError:
            pass

    if blocks:
        return blocks

    # 3. Balanced brace/bracket scan for inline JSON objects/arrays
    decoder = json.JSONDecoder()
    idx = 0
    n = len(stripped)
    while idx < n:
        ch = stripped[idx]
        if ch in ("{", "["):
            try:
                obj, end = decoder.raw_decode(stripped, idx)
                if isinstance(obj, (dict, list)):
                    blocks.append(obj)
                idx = end
                continue
            except json.JSONDecodeError:
                pass
        idx += 1
    return blocks


def parse_io_contract_doc(
    doc_text: str = "",
    filename: str = "",
    file_bytes: Optional[bytes] = None,
    inline_input_json: str = "",
    inline_output_json: str = "",
) -> Dict[str, Any]:
    raw_text = doc_text or ""
    if file_bytes:
        raw_text = extract_io_doc_text(file_bytes, filename or "contract.txt")

    parsed_blocks = _extract_json_blocks(raw_text)
    contracts: List[Dict[str, Any]] = []

    for blk in parsed_blocks:
        if isinstance(blk, dict):
            if "cases" in blk and isinstance(blk["cases"], list):
                for item in blk["cases"]:
                    if isinstance(item, dict):
                        contracts.append(item)
            elif "endpoints" in blk and isinstance(blk["endpoints"], list):
                for item in blk["endpoints"]:
                    if isinstance(item, dict):
                        contracts.append(item)
            elif any(k in blk for k in ("input", "request", "body", "payload", "output", "expected_output", "response")):
                contracts.append({
                    "name": blk.get("name") or blk.get("endpoint") or blk.get("path") or "Uploaded Contract",
                    "method": str(blk.get("method") or "").upper(),
                    "path": blk.get("path") or blk.get("endpoint") or "",
                    "input": blk.get("input") if "input" in blk else (blk.get("request") or blk.get("body") or blk.get("payload")),
                    "expected_output": blk.get("expected_output") if "expected_output" in blk else (blk.get("output") or blk.get("response")),
                    "expected_status": blk.get("expected_status") or blk.get("status"),
                })
            else:
                contracts.append({
                    "name": "Uploaded JSON Object",
                    "method": "",
                    "path": "",
                    "input": blk,
                    "expected_output": None,
                })
        elif isinstance(blk, list):
            for item in blk:
                if isinstance(item, dict):
                    contracts.append({
                        "name": item.get("name") or item.get("path") or "Contract Case",
                        "method": str(item.get("method") or "").upper(),
                        "path": item.get("path") or item.get("endpoint") or "",
                        "input": item.get("input") if "input" in item else (item.get("request") or item.get("body")),
                        "expected_output": item.get("expected_output") if "expected_output" in item else (item.get("output") or item.get("response")),
                        "expected_status": item.get("expected_status") or item.get("status"),
                    })

    # If raw_text had 2 separate JSON blocks (e.g. first = Input JSON, second = Output JSON)
    if len(parsed_blocks) == 2 and all(isinstance(b, dict) for b in parsed_blocks) and not any(
        any(k in b for k in ("input", "output", "expected_output", "cases", "endpoints")) for b in parsed_blocks
    ):
        contracts = [{
            "name": "Doc Input -> Output Contract",
            "method": "",
            "path": "",
            "input": parsed_blocks[0],
            "expected_output": parsed_blocks[1],
        }]

    # Merge explicit inline overrides if provided
    parsed_inline_in = None
    parsed_inline_out = None
    if (inline_input_json or "").strip():
        try:
            parsed_inline_in = json.loads(inline_input_json)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid Input JSON: {exc}") from exc
    if (inline_output_json or "").strip():
        try:
            parsed_inline_out = json.loads(inline_output_json)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid Expected Output JSON: {exc}") from exc

    if parsed_inline_in is not None or parsed_inline_out is not None:
        contracts.insert(0, {
            "name": "Provided Input / Expected Output JSON",
            "method": "",
            "path": "",
            "input": parsed_inline_in,
            "expected_output": parsed_inline_out,
        })

    first_in = next((c.get("input") for c in contracts if c.get("input") is not None), None)
    first_out = next((c.get("expected_output") for c in contracts if c.get("expected_output") is not None), None)

    return {
        "filename": filename,
        "raw_text": raw_text[:12000],
        "json_blocks_count": len(parsed_blocks),
        "contracts": contracts,
        "sample_input_json": json.dumps(first_in, indent=2) if first_in is not None else "",
        "sample_output_json": json.dumps(first_out, indent=2) if first_out is not None else "",
    }
