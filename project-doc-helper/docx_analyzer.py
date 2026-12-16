"""
Reference DOCX Style & Format Analyzer for project-doc-helper.
Extracts page geometry, theme colors, fonts, heading/body typography,
table & code-block styling, headers/footers (including embedded header/footer logos),
and document structure from any uploaded `.docx` into a reusable `style_profile.json`.
"""
import base64
import io
import json
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional

_ROOT_DIR = Path(__file__).resolve().parent.parent
if str(_ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(_ROOT_DIR))

from llm_client import call_env_llm  # noqa: E402

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"

W = f"{{{W_NS}}}"
A = f"{{{A_NS}}}"
R = f"{{{R_NS}}}"

MONO_FONTS = {"courier new", "consolas", "menlo", "monaco", "fira code", "jetbrains mono", "source code pro"}


def _clean_hex(val: Optional[str]) -> str:
    if not val:
        return ""
    s = val.strip().lstrip("#").upper()
    if re.fullmatch(r"[0-9A-F]{6}", s):
        return s
    return ""


def _parse_theme(zf: zipfile.ZipFile) -> Dict[str, Any]:
    theme: Dict[str, Any] = {"colors": {}, "major_font": "", "minor_font": ""}
    if "word/theme/theme1.xml" not in zf.namelist():
        return theme
    try:
        root = ET.fromstring(zf.read("word/theme/theme1.xml"))
        clr_scheme = root.find(f".//{A}clrScheme")
        if clr_scheme is not None:
            for slot in ("dk1", "lt1", "dk2", "lt2", "accent1", "accent2", "accent3", "accent4", "accent5", "accent6"):
                el = clr_scheme.find(f"{A}{slot}")
                if el is not None:
                    srgb = el.find(f"{A}srgbClr")
                    sys_clr = el.find(f"{A}sysClr")
                    val = ""
                    if srgb is not None:
                        val = _clean_hex(srgb.attrib.get("val"))
                    elif sys_clr is not None:
                        val = _clean_hex(sys_clr.attrib.get("lastClr"))
                    if val:
                        theme["colors"][slot] = val

        major = root.find(f".//{A}majorFont/{A}latin")
        minor = root.find(f".//{A}minorFont/{A}latin")
        if major is not None and major.attrib.get("typeface"):
            theme["major_font"] = major.attrib["typeface"]
        if minor is not None and minor.attrib.get("typeface"):
            theme["minor_font"] = minor.attrib["typeface"]
    except Exception:
        pass
    return theme


def _extract_rpr(el: Optional[ET.Element]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    if el is None:
        return out
    rpr = el.find(f"{W}rPr") if el.tag != f"{W}rPr" else el
    if rpr is None:
        return out
    rfonts = rpr.find(f"{W}rFonts")
    if rfonts is not None:
        font = rfonts.attrib.get(f"{W}ascii") or rfonts.attrib.get(f"{W}hAnsi") or rfonts.attrib.get(f"{W}cs")
        if font:
            out["font"] = font
    sz = rpr.find(f"{W}sz")
    if sz is not None and sz.attrib.get(f"{W}val", "").isdigit():
        out["sz"] = int(sz.attrib[f"{W}val"])
    color = rpr.find(f"{W}color")
    if color is not None:
        c = _clean_hex(color.attrib.get(f"{W}val"))
        if c:
            out["color"] = c
    shd = rpr.find(f"{W}shd")
    if shd is not None:
        f = _clean_hex(shd.attrib.get(f"{W}fill"))
        if f and f != "FFFFFF":
            out["fill"] = f
    if rpr.find(f"{W}b") is not None:
        out["bold"] = True
    return out


def _parse_styles(zf: zipfile.ZipFile) -> Dict[str, Dict[str, Any]]:
    styles_info: Dict[str, Dict[str, Any]] = {}
    if "word/styles.xml" not in zf.namelist():
        return styles_info
    try:
        root = ET.fromstring(zf.read("word/styles.xml"))
        # DocDefaults
        doc_def_rpr = root.find(f".//{W}docDefaults/{W}rPrDefault/{W}rPr")
        if doc_def_rpr is not None:
            styles_info["DocDefaults"] = _extract_rpr(doc_def_rpr)

        for st in root.findall(f"{W}style"):
            sid = st.attrib.get(f"{W}styleId", "")
            name_el = st.find(f"{W}name")
            sname = name_el.attrib.get(f"{W}val", sid) if name_el is not None else sid
            info = _extract_rpr(st)
            if sid:
                styles_info[sid] = info
            if sname and sname not in styles_info:
                styles_info[sname] = info
    except Exception:
        pass
    return styles_info


def _parse_rels(zf: zipfile.ZipFile, rels_path: str) -> Dict[str, str]:
    mapping: Dict[str, str] = {}
    if rels_path not in zf.namelist():
        return mapping
    try:
        root = ET.fromstring(zf.read(rels_path))
        for rel in root.findall(f"{{{REL_NS}}}Relationship"):
            rid = rel.attrib.get("Id", "")
            target = rel.attrib.get("Target", "")
            if rid and target:
                mapping[rid] = target
    except Exception:
        pass
    return mapping


def _extract_hf_part(zf: zipfile.ZipFile, part_path: str) -> Dict[str, Any]:
    """Extract text, styling, field flags, and embedded logo media from a header or footer XML part."""
    result: Dict[str, Any] = {
        "text": "",
        "font": "",
        "sz": 17,
        "color": "",
        "has_page_numbers": False,
        "has_bottom_border": False,
        "has_top_border": False,
        "border_color": "",
        "logo_filename": "",
        "logo_base64": "",
    }
    if part_path not in zf.namelist():
        return result

    try:
        root = ET.fromstring(zf.read(part_path))
        texts: List[str] = []
        fonts: List[str] = []
        colors: List[str] = []
        sizes: List[int] = []

        for p in root.findall(f".//{W}p"):
            p_txt_parts: List[str] = []
            ppr = p.find(f"{W}pPr")
            if ppr is not None:
                pbdr = ppr.find(f"{W}pBdr")
                if pbdr is not None:
                    bot = pbdr.find(f"{W}bottom")
                    top = pbdr.find(f"{W}top")
                    if bot is not None:
                        result["has_bottom_border"] = True
                        bc = _clean_hex(bot.attrib.get(f"{W}color"))
                        if bc:
                            result["border_color"] = bc
                    if top is not None:
                        result["has_top_border"] = True
                        tc = _clean_hex(top.attrib.get(f"{W}color"))
                        if tc and not result["border_color"]:
                            result["border_color"] = tc

            for elem in p.iter():
                if elem.tag == f"{W}fldSimple":
                    instr = elem.attrib.get(f"{W}instr", "").upper()
                    if "PAGE" in instr or "NUMPAGES" in instr:
                        result["has_page_numbers"] = True
                elif elem.tag == f"{W}instrText" and elem.text:
                    if "PAGE" in elem.text.upper() or "NUMPAGES" in elem.text.upper():
                        result["has_page_numbers"] = True
                elif elem.tag == f"{W}t" and elem.text:
                    p_txt_parts.append(elem.text)
                elif elem.tag == f"{W}rPr":
                    rinfo = _extract_rpr(elem)
                    if rinfo.get("font"):
                        fonts.append(rinfo["font"])
                    if rinfo.get("color"):
                        colors.append(rinfo["color"])
                    if rinfo.get("sz"):
                        sizes.append(rinfo["sz"])

            line = "".join(p_txt_parts).strip()
            if line:
                texts.append(line)

        result["text"] = " | ".join(texts)
        if fonts:
            result["font"] = Counter(fonts).most_common(1)[0][0]
        if colors:
            result["color"] = Counter(colors).most_common(1)[0][0]
        if sizes:
            result["sz"] = Counter(sizes).most_common(1)[0][0]

        # Check for embedded logo/image in header or footer
        part_name = Path(part_path).name
        rels_path = f"word/_rels/{part_name}.rels"
        rels = _parse_rels(zf, rels_path)
        for blip in root.findall(f".//{A}blip"):
            rid = blip.attrib.get(f"{R}embed", "")
            target = rels.get(rid, "")
            if target:
                norm_target = target.lstrip("/")
                if not norm_target.startswith("word/"):
                    norm_target = f"word/{norm_target.lstrip('./')}"
                if norm_target in zf.namelist():
                    img_bytes = zf.read(norm_target)
                    if len(img_bytes) <= 2_000_000:
                        result["logo_filename"] = Path(norm_target).name
                        result["logo_base64"] = base64.b64encode(img_bytes).decode("ascii")
                        break
    except Exception:
        pass
    return result


def analyze_reference_docx(docx_bytes: bytes, filename: str = "reference.docx") -> Dict[str, Any]:
    """
    Parse a reference `.docx` file and extract a complete, reusable `style_profile` JSON
    covering page layout, fonts, colors, header/footer, table & code styles, and structure.
    """
    try:
        zf = zipfile.ZipFile(io.BytesIO(docx_bytes))
    except zipfile.BadZipFile as exc:
        raise ValueError("Uploaded file is not a valid .docx archive.") from exc

    if "word/document.xml" not in zf.namelist():
        raise ValueError("Invalid .docx file: missing word/document.xml.")

    theme = _parse_theme(zf)
    styles = _parse_styles(zf)
    doc_root = ET.fromstring(zf.read("word/document.xml"))
    doc_rels = _parse_rels(zf, "word/_rels/document.xml.rels")

    # 1. Page geometry
    page = {"width": 12240, "height": 15840, "top": 1152, "right": 1440, "bottom": 1152, "left": 1440, "header": 640, "footer": 640}
    sect = doc_root.find(f".//{W}sectPr")
    header_info: Dict[str, Any] = {}
    footer_info: Dict[str, Any] = {}

    if sect is not None:
        pg_sz = sect.find(f"{W}pgSz")
        if pg_sz is not None:
            for k in ("w", "h"):
                v = pg_sz.attrib.get(f"{W}{k}", "")
                if v.isdigit():
                    page["width" if k == "w" else "height"] = int(v)
        pg_mar = sect.find(f"{W}pgMar")
        if pg_mar is not None:
            for k in ("top", "right", "bottom", "left", "header", "footer"):
                v = pg_mar.attrib.get(f"{W}{k}", "")
                if v.isdigit():
                    page[k] = int(v)

        for href in sect.findall(f"{W}headerReference"):
            rid = href.attrib.get(f"{R}id", "")
            tgt = doc_rels.get(rid, "")
            if tgt:
                p = tgt if tgt.startswith("word/") else f"word/{tgt.lstrip('./')}"
                cand = _extract_hf_part(zf, p)
                if cand.get("text") or cand.get("logo_base64") or not header_info:
                    header_info = cand
        for fref in sect.findall(f"{W}footerReference"):
            rid = fref.attrib.get(f"{R}id", "")
            tgt = doc_rels.get(rid, "")
            if tgt:
                p = tgt if tgt.startswith("word/") else f"word/{tgt.lstrip('./')}"
                cand = _extract_hf_part(zf, p)
                if cand.get("text") or cand.get("has_page_numbers") or cand.get("logo_base64") or not footer_info:
                    footer_info = cand

    # 2. Scan paragraphs, fonts, colors, headings, tables & code blocks
    body_fonts: List[str] = []
    heading_fonts: List[str] = []
    mono_fonts_seen: List[str] = []
    text_colors: List[str] = []
    heading_colors: List[str] = []
    inline_code_bgs: List[str] = []
    headings_outline: List[Dict[str, Any]] = []
    sample_paragraphs: List[str] = []

    h1_sizes_seen: List[int] = []
    h2_sizes_seen: List[int] = []
    body_sizes_seen: List[int] = []

    for p in doc_root.findall(f".//{W}body/{W}p"):
        ppr = p.find(f"{W}pPr")
        pstyle = ""
        if ppr is not None:
            ps = ppr.find(f"{W}pStyle")
            if ps is not None:
                pstyle = ps.attrib.get(f"{W}val", "")

        p_text = "".join(t.text for t in p.findall(f".//{W}t") if t.text).strip()
        run_infos = [_extract_rpr(r) for r in p.findall(f".//{W}r")]
        p_sizes = [ri["sz"] for ri in run_infos if ri.get("sz")]
        max_sz = max(p_sizes) if p_sizes else 0
        is_heading = (
            "heading" in pstyle.lower()
            or "title" in pstyle.lower()
            or (max_sz >= 26 and len(p_text) <= 120)
        )

        if is_heading and max_sz:
            if max_sz >= 38 or "title" in pstyle.lower() or "heading1" in pstyle.lower():
                h1_sizes_seen.append(max_sz)
            else:
                h2_sizes_seen.append(max_sz)
        elif p_sizes and not is_heading:
            body_sizes_seen.extend(p_sizes)

        for rinfo in run_infos:
            f = rinfo.get("font", "")
            c = rinfo.get("color", "")
            sz = rinfo.get("sz")
            if f:
                if f.lower() in MONO_FONTS:
                    mono_fonts_seen.append(f)
                elif is_heading:
                    heading_fonts.append(f)
                else:
                    body_fonts.append(f)
            if c and c not in ("FFFFFF",):
                if is_heading or (sz and sz >= 26):
                    heading_colors.append(c)
                else:
                    text_colors.append(c)
            if rinfo.get("fill"):
                inline_code_bgs.append(rinfo["fill"])

        if is_heading and p_text:
            headings_outline.append({"style": pstyle or "Heading", "text": p_text[:120]})
        elif p_text and len(sample_paragraphs) < 8:
            sample_paragraphs.append(p_text[:180])

    # 3. Inspect tables for header fill, border colors, and single-cell code boxes
    table_header_fills: List[str] = []
    table_borders: List[str] = []
    code_bgs: List[str] = []
    code_borders: List[str] = []

    for tbl in doc_root.findall(f".//{W}tbl"):
        rows = tbl.findall(f"{W}tr")
        tbl_pr = tbl.find(f"{W}tblPr")
        border_col = ""
        if tbl_pr is not None:
            bdrs = tbl_pr.find(f"{W}tblBorders")
            if bdrs is not None:
                for edge in ("top", "insideH", "left"):
                    e = bdrs.find(f"{W}{edge}")
                    if e is not None:
                        bc = _clean_hex(e.attrib.get(f"{W}color"))
                        if bc:
                            border_col = bc
                            break

        # Detect 1x1 shaded code block vs multi-col data table
        if len(rows) == 1 and len(rows[0].findall(f"{W}tc")) == 1:
            tc = rows[0].find(f"{W}tc")
            shd = tc.find(f"{W}tcPr/{W}shd") if tc is not None else None
            fill = _clean_hex(shd.attrib.get(f"{W}fill")) if shd is not None else ""
            if fill and fill != "FFFFFF":
                code_bgs.append(fill)
            if border_col:
                code_borders.append(border_col)
        else:
            if border_col:
                table_borders.append(border_col)
            if rows:
                for tc in rows[0].findall(f"{W}tc"):
                    shd = tc.find(f"{W}tcPr/{W}shd")
                    if shd is not None:
                        fill = _clean_hex(shd.attrib.get(f"{W}fill"))
                        if fill and fill != "FFFFFF":
                            table_header_fills.append(fill)

    # Resolve dominant typography & colors
    norm_style = styles.get("Normal") or styles.get("DocDefaults") or {}
    title_style = styles.get("Title") or styles.get("Heading1") or {}
    h1_style = styles.get("Heading1") or {}
    h2_style = styles.get("Heading2") or {}
    h3_style = styles.get("Heading3") or {}

    heading_font = (
        h1_style.get("font")
        or (Counter(heading_fonts).most_common(1)[0][0] if heading_fonts else "")
        or theme.get("major_font")
        or norm_style.get("font")
        or "Calibri"
    )
    body_font = (
        norm_style.get("font")
        or (Counter(body_fonts).most_common(1)[0][0] if body_fonts else "")
        or theme.get("minor_font")
        or "Calibri"
    )
    mono_font = Counter(mono_fonts_seen).most_common(1)[0][0] if mono_fonts_seen else "Courier New"

    theme_clrs = theme.get("colors", {})
    title_color = (
        title_style.get("color")
        or h1_style.get("color")
        or (Counter(heading_colors).most_common(1)[0][0] if heading_colors else "")
        or theme_clrs.get("dk2")
        or theme_clrs.get("dk1")
        or "0D2953"
    )
    heading_color = (
        h2_style.get("color")
        or h1_style.get("color")
        or (Counter(heading_colors).most_common(1)[0][0] if heading_colors else "")
        or title_color
    )
    accent_color = (
        theme_clrs.get("accent1")
        or header_info.get("border_color")
        or heading_color
        or "FF9900"
    )
    body_color = (
        norm_style.get("color")
        or (Counter(text_colors).most_common(1)[0][0] if text_colors else "")
        or "1F2937"
    )
    table_header_fill = Counter(table_header_fills).most_common(1)[0][0] if table_header_fills else "F5F4F1"
    table_border = Counter(table_borders).most_common(1)[0][0] if table_borders else "DCDAD4"
    code_bg = Counter(code_bgs).most_common(1)[0][0] if code_bgs else "F7F6F3"
    code_border = Counter(code_borders).most_common(1)[0][0] if code_borders else "E5E3DC"
    inline_code_bg = Counter(inline_code_bgs).most_common(1)[0][0] if inline_code_bgs else "F3F2EE"

    profile: Dict[str, Any] = {
        "source_filename": filename,
        "style_name": Path(filename).stem,
        "style_summary": f"Extracted from {filename}",
        "tone": "structured, concise, technical",
        "page": page,
        "fonts": {
            "heading": heading_font,
            "body": body_font,
            "mono": mono_font,
            "h1_sz": title_style.get("sz") or h1_style.get("sz") or (max(h1_sizes_seen) if h1_sizes_seen else 44),
            "h2_sz": h2_style.get("sz") or (Counter(h2_sizes_seen).most_common(1)[0][0] if h2_sizes_seen else 30),
            "h3_sz": h3_style.get("sz") or 24,
            "body_sz": norm_style.get("sz") or (Counter(body_sizes_seen).most_common(1)[0][0] if body_sizes_seen else 21),
        },
        "colors": {
            "title": title_color,
            "heading": heading_color,
            "accent": accent_color,
            "body": body_color,
            "muted": header_info.get("color") or footer_info.get("color") or "6B7280",
            "table_header_fill": table_header_fill,
            "table_border": table_border,
            "code_bg": code_bg,
            "code_border": code_border,
            "inline_code_bg": inline_code_bg,
            "theme_palette": theme_clrs,
        },
        "header": {
            "enabled": bool(header_info),
            "text": header_info.get("text", ""),
            "font": header_info.get("font") or body_font,
            "sz": header_info.get("sz") or 17,
            "color": header_info.get("color") or "7A7A7A",
            "has_bottom_border": bool(header_info.get("has_bottom_border")),
            "border_color": header_info.get("border_color") or accent_color,
            "logo_filename": header_info.get("logo_filename", ""),
            "logo_base64": header_info.get("logo_base64", ""),
        },
        "footer": {
            "enabled": bool(footer_info) or True,
            "text": footer_info.get("text", ""),
            "font": footer_info.get("font") or body_font,
            "sz": footer_info.get("sz") or 17,
            "color": footer_info.get("color") or "7A7A7A",
            "has_page_numbers": footer_info.get("has_page_numbers", True),
            "has_top_border": bool(footer_info.get("has_top_border")),
            "border_color": footer_info.get("border_color") or table_border,
        },
        "outline_sections": [h["text"] for h in headings_outline[:20]],
        "ai_enriched": False,
    }

    # Optional AI enrichment via `.env` LLM to synthesize format conventions & tone
    try:
        summary_input = {
            "filename": filename,
            "fonts": profile["fonts"],
            "colors": {k: v for k, v in profile["colors"].items() if k != "theme_palette"},
            "header_text": profile["header"]["text"],
            "footer_text": profile["footer"]["text"],
            "outline_sections": profile["outline_sections"],
            "sample_paragraphs": sample_paragraphs[:5],
        }
        llm_res = call_env_llm(
            prompt=(
                "Analyze these extracted formatting & structural features from a user's reference Word (.docx) document "
                "and return JSON with keys: "
                '"style_summary" (1-2 sentences describing the visual format, theme, header/footer, and layout), '
                '"tone" (short writing style description), and '
                '"format_guidelines" (array of 3-5 short instructions for matching this document\'s structure when writing new docs).\n\n'
                f"Extracted Metadata:\n{json.dumps(summary_input, indent=2)}"
            ),
            system_prompt="You are a document design analyst. Always return valid JSON.",
            temperature=0.2,
            response_format="json",
            timeout=15,
        )
        if llm_res.get("ok") and llm_res.get("content"):
            parsed = json.loads(llm_res["content"])
            if parsed.get("style_summary"):
                profile["style_summary"] = str(parsed["style_summary"])
            if parsed.get("tone"):
                profile["tone"] = str(parsed["tone"])
            if isinstance(parsed.get("format_guidelines"), list):
                profile["format_guidelines"] = [str(x) for x in parsed["format_guidelines"][:6]]
            profile["ai_enriched"] = True
    except Exception:
        pass

    return profile
