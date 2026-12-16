"""
Native Styled Word (.docx) Exporter for project-doc-helper.
Generates OOXML (.docx) documents using either the project's extracted
`style_profile.json` (from an uploaded reference .docx) or the clean default runbook theme:
- Custom fonts (heading, body, monospace) and font sizes
- Custom color theme (title, heading, accent, body, table header/borders, code block bg)
- Custom page geometry & margins
- Custom running header (including extracted logo image if present) & running footer ("Page X of Y")
Zero external dependencies required.
"""
import base64
import io
import re
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from xml.sax.saxutils import escape


_XML_INVALID_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _xml_clean(text: str) -> str:
    return escape(_XML_INVALID_RE.sub("", str(text or "")))


def _hex(val: Optional[str], default: str) -> str:
    if not val:
        return default
    s = str(val).strip().lstrip("#").upper()
    return s if re.fullmatch(r"[0-9A-F]{6}", s) else default


def _build_theme_cfg(style_profile: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    sp = style_profile if isinstance(style_profile, dict) else {}
    fonts = sp.get("fonts") or {}
    colors = sp.get("colors") or {}
    page = sp.get("page") or {}
    header = sp.get("header") or {}
    footer = sp.get("footer") or {}

    return {
        "heading_font": str(fonts.get("heading") or "Calibri"),
        "body_font": str(fonts.get("body") or "Calibri"),
        "mono_font": str(fonts.get("mono") or "Courier New"),
        "h1_sz": int(fonts.get("h1_sz") or 44),
        "h2_sz": int(fonts.get("h2_sz") or 30),
        "h3_sz": int(fonts.get("h3_sz") or 24),
        "body_sz": int(fonts.get("body_sz") or 21),
        "title_color": _hex(colors.get("title"), "0D2953"),
        "heading_color": _hex(colors.get("heading"), "111827"),
        "accent_color": _hex(colors.get("accent"), "FF9900"),
        "body_color": _hex(colors.get("body"), "1F2937"),
        "muted_color": _hex(colors.get("muted"), "6B7280"),
        "table_header_fill": _hex(colors.get("table_header_fill"), "F5F4F1"),
        "table_border": _hex(colors.get("table_border"), "DCDAD4"),
        "code_bg": _hex(colors.get("code_bg"), "F7F6F3"),
        "code_border": _hex(colors.get("code_border"), "E5E3DC"),
        "inline_code_bg": _hex(colors.get("inline_code_bg"), "F3F2EE"),
        "page_w": int(page.get("width") or 12240),
        "page_h": int(page.get("height") or 15840),
        "mar_top": int(page.get("top") or 1152),
        "mar_right": int(page.get("right") or 1440),
        "mar_bottom": int(page.get("bottom") or 1152),
        "mar_left": int(page.get("left") or 1440),
        "mar_header": int(page.get("header") or 640),
        "mar_footer": int(page.get("footer") or 640),
        "header": header,
        "footer": footer,
    }


def _render_inline_runs(text: str, cfg: Dict[str, Any], base_size_half_pt: Optional[int] = None) -> str:
    """Parse **bold** and `inline code` into WordprocessingML <w:r> elements using theme fonts & colors."""
    sz = base_size_half_pt or cfg["body_sz"]
    body_font = _xml_clean(cfg["body_font"])
    mono_font = _xml_clean(cfg["mono_font"])
    body_color = cfg["body_color"]
    inline_bg = cfg["inline_code_bg"]

    tokens = re.split(r"(`[^`]+`|\*\*[^*]+\*\*)", text)
    runs: List[str] = []
    for tok in tokens:
        if not tok:
            continue
        if tok.startswith("`") and tok.endswith("`") and len(tok) >= 2:
            inner = _xml_clean(tok[1:-1])
            code_sz = max(16, sz - 2)
            runs.append(
                f'<w:r><w:rPr>'
                f'<w:rFonts w:ascii="{mono_font}" w:hAnsi="{mono_font}" w:cs="{mono_font}"/>'
                f'<w:color w:val="{body_color}"/>'
                f'<w:sz w:val="{code_sz}"/><w:szCs w:val="{code_sz}"/>'
                f'<w:shd w:val="clear" w:color="auto" w:fill="{inline_bg}"/>'
                f'</w:rPr><w:t xml:space="preserve">{inner}</w:t></w:r>'
            )
        elif tok.startswith("**") and tok.endswith("**") and len(tok) >= 4:
            inner = _xml_clean(tok[2:-2])
            runs.append(
                f'<w:r><w:rPr>'
                f'<w:rFonts w:ascii="{body_font}" w:hAnsi="{body_font}"/>'
                f'<w:b/><w:color w:val="{body_color}"/>'
                f'<w:sz w:val="{sz}"/><w:szCs w:val="{sz}"/>'
                f'</w:rPr><w:t xml:space="preserve">{inner}</w:t></w:r>'
            )
        else:
            inner = _xml_clean(tok)
            runs.append(
                f'<w:r><w:rPr>'
                f'<w:rFonts w:ascii="{body_font}" w:hAnsi="{body_font}"/>'
                f'<w:color w:val="{body_color}"/>'
                f'<w:sz w:val="{sz}"/><w:szCs w:val="{sz}"/>'
                f'</w:rPr><w:t xml:space="preserve">{inner}</w:t></w:r>'
            )
    return "".join(runs)


def _para(runs_xml: str, before: int = 40, after: int = 100, line: int = 300, extra_ppr: str = "") -> str:
    return (
        f'<w:p><w:pPr>'
        f'<w:spacing w:before="{before}" w:after="{after}" w:line="{line}" w:lineRule="auto"/>'
        f'{extra_ppr}'
        f'</w:pPr>{runs_xml}</w:p>'
    )


def _heading_para(text: str, level: int, cfg: Dict[str, Any]) -> str:
    clean = _xml_clean(text)
    hfont = _xml_clean(cfg["heading_font"])
    if level == 1:
        sz, before, after, color = cfg["h1_sz"], 60, 100, cfg["title_color"]
    elif level == 2:
        sz, before, after, color = cfg["h2_sz"], 260, 100, cfg["heading_color"]
    else:
        sz, before, after, color = cfg["h3_sz"], 180, 60, cfg["heading_color"]

    accent_bdr = ""
    if level == 1:
        accent_bdr = f'<w:pBdr><w:bottom w:val="single" w:sz="12" w:space="6" w:color="{cfg["accent_color"]}"/></w:pBdr>'

    runs = (
        f'<w:r><w:rPr>'
        f'<w:rFonts w:ascii="{hfont}" w:hAnsi="{hfont}"/>'
        f'<w:b/><w:color w:val="{color}"/>'
        f'<w:sz w:val="{sz}"/><w:szCs w:val="{sz}"/>'
        f'</w:rPr><w:t xml:space="preserve">{clean}</w:t></w:r>'
    )
    return _para(runs, before=before, after=after, line=280, extra_ppr=f'<w:keepNext/>{accent_bdr}')


def _code_block_xml(lines: List[str], cfg: Dict[str, Any]) -> str:
    content_w = max(4000, cfg["page_w"] - cfg["mar_left"] - cfg["mar_right"])
    mono_font = _xml_clean(cfg["mono_font"])
    inner_paras: List[str] = []
    for raw_line in lines:
        clean = _xml_clean(raw_line) if raw_line else " "
        inner_paras.append(
            f'<w:p><w:pPr><w:spacing w:before="0" w:after="20" w:line="240" w:lineRule="auto"/></w:pPr>'
            f'<w:r><w:rPr>'
            f'<w:rFonts w:ascii="{mono_font}" w:hAnsi="{mono_font}" w:cs="{mono_font}"/>'
            f'<w:color w:val="{cfg["body_color"]}"/>'
            f'<w:sz w:val="18"/><w:szCs w:val="18"/>'
            f'</w:rPr><w:t xml:space="preserve">{clean}</w:t></w:r></w:p>'
        )
    content = "".join(inner_paras) or '<w:p/>'
    return (
        '<w:tbl>'
        '<w:tblPr>'
        f'<w:tblW w:w="{content_w}" w:type="dxa"/>'
        '<w:tblBorders>'
        f'<w:top w:val="single" w:sz="4" w:space="0" w:color="{cfg["code_border"]}"/>'
        f'<w:left w:val="single" w:sz="4" w:space="0" w:color="{cfg["code_border"]}"/>'
        f'<w:bottom w:val="single" w:sz="4" w:space="0" w:color="{cfg["code_border"]}"/>'
        f'<w:right w:val="single" w:sz="4" w:space="0" w:color="{cfg["code_border"]}"/>'
        '</w:tblBorders>'
        '<w:tblCellMar>'
        '<w:top w:w="120" w:type="dxa"/><w:left w:w="160" w:type="dxa"/>'
        '<w:bottom w:w="120" w:type="dxa"/><w:right w:w="160" w:type="dxa"/>'
        '</w:tblCellMar>'
        '</w:tblPr>'
        f'<w:tblGrid><w:gridCol w:w="{content_w}"/></w:tblGrid>'
        '<w:tr><w:tc>'
        f'<w:tcPr><w:tcW w:w="{content_w}" w:type="dxa"/>'
        f'<w:shd w:val="clear" w:color="auto" w:fill="{cfg["code_bg"]}"/>'
        '</w:tcPr>'
        f'{content}'
        '</w:tc></w:tr>'
        '</w:tbl>'
        '<w:p><w:pPr><w:spacing w:before="0" w:after="100"/></w:pPr></w:p>'
    )


def _table_xml(headers: List[str], rows: List[List[str]], cfg: Dict[str, Any]) -> str:
    content_w = max(4000, cfg["page_w"] - cfg["mar_left"] - cfg["mar_right"])
    cols = max(1, len(headers))
    col_w = int(content_w / cols)
    grid = "".join(f'<w:gridCol w:w="{col_w}"/>' for _ in range(cols))
    hdr_fill = cfg["table_header_fill"]
    bdr = cfg["table_border"]

    def _row_xml(cells: List[str], is_header: bool) -> str:
        tr_pr = '<w:trPr><w:cantSplit/>' + ('<w:tblHeader/>' if is_header else '') + '</w:trPr>'
        tcs: List[str] = []
        for idx in range(cols):
            val = cells[idx] if idx < len(cells) else ""
            shd = f'<w:shd w:val="clear" w:color="auto" w:fill="{hdr_fill}"/>' if is_header else ''
            runs = _render_inline_runs(
                f"**{val}**" if is_header and "**" not in val else val,
                cfg,
                base_size_half_pt=max(17, cfg["body_sz"] - 2),
            )
            p = f'<w:p><w:pPr><w:spacing w:before="20" w:after="20" w:line="250" w:lineRule="auto"/></w:pPr>{runs}</w:p>'
            tcs.append(f'<w:tc><w:tcPr><w:tcW w:w="{col_w}" w:type="dxa"/>{shd}</w:tcPr>{p}</w:tc>')
        return f'<w:tr>{tr_pr}{"".join(tcs)}</w:tr>'

    rows_xml = _row_xml(headers, True) + "".join(_row_xml(r, False) for r in rows)
    return (
        '<w:tbl>'
        '<w:tblPr>'
        f'<w:tblW w:w="{content_w}" w:type="dxa"/>'
        '<w:tblBorders>'
        f'<w:top w:val="single" w:sz="6" w:space="0" w:color="{bdr}"/>'
        f'<w:left w:val="single" w:sz="6" w:space="0" w:color="{bdr}"/>'
        f'<w:bottom w:val="single" w:sz="6" w:space="0" w:color="{bdr}"/>'
        f'<w:right w:val="single" w:sz="6" w:space="0" w:color="{bdr}"/>'
        f'<w:insideH w:val="single" w:sz="4" w:space="0" w:color="{bdr}"/>'
        f'<w:insideV w:val="single" w:sz="4" w:space="0" w:color="{bdr}"/>'
        '</w:tblBorders>'
        '<w:tblCellMar>'
        '<w:top w:w="90" w:type="dxa"/><w:left w:w="120" w:type="dxa"/>'
        '<w:bottom w:w="90" w:type="dxa"/><w:right w:w="120" w:type="dxa"/>'
        '</w:tblCellMar>'
        '</w:tblPr>'
        f'<w:tblGrid>{grid}</w:tblGrid>'
        f'{rows_xml}'
        '</w:tbl>'
        '<w:p><w:pPr><w:spacing w:before="0" w:after="100"/></w:pPr></w:p>'
    )


def _list_para(text: str, ordered: bool, cfg: Dict[str, Any]) -> str:
    num_id = "2" if ordered else "1"
    runs = _render_inline_runs(text, cfg)
    ppr = f'<w:numPr><w:ilvl w:val="0"/><w:numId w:val="{num_id}"/></w:numPr>'
    return _para(runs, before=20, after=50, line=280, extra_ppr=ppr)


def _markdown_to_word_body(doc: Dict[str, Any], md_text: str, cfg: Dict[str, Any]) -> str:
    lines = str(md_text or "").replace("\r\n", "\n").split("\n")
    blocks: List[str] = []

    idx = 0
    doc_title = doc.get("title") or "Project Document"
    if lines and lines[0].startswith("# "):
        doc_title = lines[0][2:].strip() or doc_title
        idx = 1

    blocks.append(_heading_para(doc_title, 1, cfg))
    date_label = datetime.now().strftime("%b %d, %Y")
    meta_text = f"{date_label}  ·  {doc.get('project_name', 'Chassis Internal')}  ·  {doc.get('doc_label', 'Document')}  ·  Week {doc.get('week_number', 1)}"
    bfont = _xml_clean(cfg["body_font"])
    meta_run = (
        f'<w:r><w:rPr>'
        f'<w:rFonts w:ascii="{bfont}" w:hAnsi="{bfont}"/>'
        f'<w:color w:val="{cfg["muted_color"]}"/><w:sz w:val="19"/><w:szCs w:val="19"/>'
        f'<w:shd w:val="clear" w:color="auto" w:fill="{cfg["table_header_fill"]}"/>'
        f'</w:rPr><w:t xml:space="preserve"> {_xml_clean(meta_text)} </w:t></w:r>'
    )
    blocks.append(_para(meta_run, before=0, after=160, line=260))

    in_code = False
    code_lines: List[str] = []
    table_lines: List[str] = []

    def _flush_table() -> None:
        if not table_lines:
            return
        parsed_rows: List[List[str]] = []
        for tl in table_lines:
            cells = [c.strip() for c in tl.strip().strip("|").split("|")]
            if all(re.match(r"^:?-{2,}:?$", c) for c in cells if c):
                continue
            parsed_rows.append(cells)
        if parsed_rows:
            blocks.append(_table_xml(parsed_rows[0], parsed_rows[1:], cfg))
        table_lines.clear()

    while idx < len(lines):
        raw = lines[idx]
        stripped = raw.strip()
        idx += 1

        if stripped.startswith("```"):
            _flush_table()
            if not in_code:
                in_code = True
                code_lines = []
            else:
                in_code = False
                blocks.append(_code_block_xml(code_lines, cfg))
                code_lines = []
            continue

        if in_code:
            code_lines.append(raw)
            continue

        if stripped.startswith("|") and stripped.endswith("|"):
            table_lines.append(stripped)
            continue
        else:
            _flush_table()

        if not stripped:
            continue

        if stripped == "---":
            blocks.append(
                f'<w:p><w:pPr>'
                f'<w:pBdr><w:bottom w:val="single" w:sz="6" w:space="4" w:color="{cfg["code_border"]}"/></w:pBdr>'
                f'<w:spacing w:before="80" w:after="120"/>'
                f'</w:pPr></w:p>'
            )
            continue

        if raw.startswith("### "):
            blocks.append(_heading_para(raw[4:].strip(), 3, cfg))
        elif raw.startswith("## "):
            blocks.append(_heading_para(raw[3:].strip(), 2, cfg))
        elif raw.startswith("# "):
            blocks.append(_heading_para(raw[2:].strip(), 2, cfg))
        elif re.match(r"^[-*]\s+", stripped):
            blocks.append(_list_para(re.sub(r"^[-*]\s+", "", stripped), ordered=False, cfg=cfg))
        elif re.match(r"^\d+\.\s+", stripped):
            blocks.append(_list_para(re.sub(r"^\d+\.\s+", "", stripped), ordered=True, cfg=cfg))
        else:
            blocks.append(_para(_render_inline_runs(stripped, cfg)))

    _flush_table()
    if in_code and code_lines:
        blocks.append(_code_block_xml(code_lines, cfg))

    return "".join(blocks)


def export_markdown_to_docx_bytes(
    doc: Dict[str, Any],
    md_text: str,
    style_profile: Optional[Dict[str, Any]] = None,
) -> bytes:
    """
    Build a complete, valid Word .docx ZIP buffer applying the project's
    extracted `style_profile.json` (fonts, colors, margins, header/footer, logo).
    """
    cfg = _build_theme_cfg(style_profile)
    title = _xml_clean(doc.get("title") or "Project Document")
    body_xml = _markdown_to_word_body(doc, md_text, cfg)

    hdr_cfg = cfg["header"]
    ftr_cfg = cfg["footer"]
    hdr_font = _xml_clean(hdr_cfg.get("font") or cfg["body_font"])
    hdr_color = _hex(hdr_cfg.get("color"), cfg["muted_color"])
    hdr_sz = int(hdr_cfg.get("sz") or 17)
    hdr_text = _xml_clean(hdr_cfg.get("text") or title)

    ftr_font = _xml_clean(ftr_cfg.get("font") or cfg["body_font"])
    ftr_color = _hex(ftr_cfg.get("color"), cfg["muted_color"])
    ftr_sz = int(ftr_cfg.get("sz") or 17)
    ftr_text = _xml_clean(ftr_cfg.get("text") or title)
    # Strip trailing "Page X of Y" if copied literally from reference footer text
    ftr_text = re.sub(r"\s*\|\s*Page\s*\d*\s*of\s*\d*$", "", ftr_text, flags=re.IGNORECASE).strip() or title
    show_pages = bool(ftr_cfg.get("has_page_numbers", True))

    content_w = max(4000, cfg["page_w"] - cfg["mar_left"] - cfg["mar_right"])

    # Optional logo extracted from reference header
    logo_b64 = hdr_cfg.get("logo_base64") or ""
    logo_name = Path(hdr_cfg.get("logo_filename") or "logo.png").name
    logo_ext = Path(logo_name).suffix.lstrip(".").lower() or "png"
    has_logo = False
    logo_bytes = b""
    if logo_b64:
        try:
            logo_bytes = base64.b64decode(logo_b64)
            has_logo = len(logo_bytes) > 0
        except Exception:
            has_logo = False

    hdr_border_xml = ""
    if hdr_cfg.get("has_bottom_border"):
        hb_col = _hex(hdr_cfg.get("border_color"), cfg["accent_color"])
        hdr_border_xml = f'<w:pBdr><w:bottom w:val="single" w:sz="6" w:space="4" w:color="{hb_col}"/></w:pBdr>'

    ftr_border_xml = ""
    if ftr_cfg.get("has_top_border"):
        fb_col = _hex(ftr_cfg.get("border_color"), cfg["table_border"])
        ftr_border_xml = f'<w:pBdr><w:top w:val="single" w:sz="4" w:space="4" w:color="{fb_col}"/></w:pBdr>'

    logo_run_xml = ""
    if has_logo:
        logo_run_xml = (
            '<w:r><w:drawing>'
            '<wp:inline distT="0" distB="0" distL="0" distR="0" '
            'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing">'
            '<wp:extent cx="914400" cy="228600"/>'
            '<wp:docPr id="1" name="HeaderLogo"/>'
            '<a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
            '<a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
            '<pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">'
            '<pic:nvPicPr><pic:cNvPr id="1" name="HeaderLogo"/><pic:cNvPicPr/></pic:nvPicPr>'
            '<pic:blipFill>'
            '<a:blip r:embed="rIdLogo" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"/>'
            '<a:stretch><a:fillRect/></a:stretch>'
            '</pic:blipFill>'
            '<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="914400" cy="228600"/></a:xfrm>'
            '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>'
            '</pic:pic>'
            '</a:graphicData></a:graphic>'
            '</wp:inline></w:drawing></w:r>'
            '<w:r><w:t xml:space="preserve">  </w:t></w:r>'
        )

    header_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:hdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:p>
    <w:pPr><w:spacing w:before="0" w:after="40"/>{hdr_border_xml}</w:pPr>
    {logo_run_xml}
    <w:r>
      <w:rPr><w:rFonts w:ascii="{hdr_font}" w:hAnsi="{hdr_font}"/><w:color w:val="{hdr_color}"/><w:sz w:val="{hdr_sz}"/><w:szCs w:val="{hdr_sz}"/></w:rPr>
      <w:t>{hdr_text}</w:t>
    </w:r>
  </w:p>
</w:hdr>"""

    page_fields_xml = ""
    if show_pages:
        page_fields_xml = (
            f'<w:r><w:tab/></w:r>'
            f'<w:r><w:rPr><w:rFonts w:ascii="{ftr_font}" w:hAnsi="{ftr_font}"/><w:color w:val="{ftr_color}"/><w:sz w:val="{ftr_sz}"/><w:szCs w:val="{ftr_sz}"/></w:rPr>'
            f'<w:t xml:space="preserve">Page </w:t></w:r>'
            f'<w:fldSimple w:instr="PAGE"/>'
            f'<w:r><w:rPr><w:rFonts w:ascii="{ftr_font}" w:hAnsi="{ftr_font}"/><w:color w:val="{ftr_color}"/><w:sz w:val="{ftr_sz}"/><w:szCs w:val="{ftr_sz}"/></w:rPr>'
            f'<w:t xml:space="preserve"> of </w:t></w:r>'
            f'<w:fldSimple w:instr="NUMPAGES"/>'
        )

    footer_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:ftr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:p>
    <w:pPr>
      <w:tabs><w:tab w:val="right" w:pos="{content_w}"/></w:tabs>
      <w:spacing w:before="40" w:after="0"/>{ftr_border_xml}
    </w:pPr>
    <w:r>
      <w:rPr><w:rFonts w:ascii="{ftr_font}" w:hAnsi="{ftr_font}"/><w:color w:val="{ftr_color}"/><w:sz w:val="{ftr_sz}"/><w:szCs w:val="{ftr_sz}"/></w:rPr>
      <w:t>{ftr_text}</w:t>
    </w:r>
    {page_fields_xml}
  </w:p>
</w:ftr>"""

    img_default = ""
    if has_logo:
        mime_ext = "jpeg" if logo_ext in ("jpg", "jpeg") else logo_ext
        img_default = f'\n  <Default Extension="{logo_ext}" ContentType="image/{mime_ext}"/>'

    content_types = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/contenttypes">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>{img_default}
  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
  <Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
  <Override PartName="/word/numbering.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"/>
  <Override PartName="/word/header1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/>
  <Override PartName="/word/footer1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/>
</Types>"""

    root_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""

    doc_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/numbering" Target="numbering.xml"/>
  <Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" Target="header1.xml"/>
  <Relationship Id="rId4" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer" Target="footer1.xml"/>
</Relationships>"""

    numbering_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:numbering xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:abstractNum w:abstractNumId="1">
    <w:lvl w:ilvl="0">
      <w:start w:val="1"/>
      <w:numFmt w:val="bullet"/>
      <w:lvlText w:val="•"/>
      <w:lvlJc w:val="left"/>
      <w:pPr><w:ind w:left="420" w:hanging="220"/></w:pPr>
    </w:lvl>
  </w:abstractNum>
  <w:abstractNum w:abstractNumId="2">
    <w:lvl w:ilvl="0">
      <w:start w:val="1"/>
      <w:numFmt w:val="decimal"/>
      <w:lvlText w:val="%1."/>
      <w:lvlJc w:val="left"/>
      <w:pPr><w:ind w:left="420" w:hanging="240"/></w:pPr>
    </w:lvl>
  </w:abstractNum>
  <w:num w:numId="1"><w:abstractNumId w:val="1"/></w:num>
  <w:num w:numId="2"><w:abstractNumId w:val="2"/></w:num>
</w:numbering>"""

    bfont = _xml_clean(cfg["body_font"])
    styles_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:style w:type="paragraph" w:default="1" w:styleId="Normal">
    <w:name w:val="Normal"/>
    <w:rPr>
      <w:rFonts w:ascii="{bfont}" w:hAnsi="{bfont}"/>
      <w:color w:val="{cfg['body_color']}"/>
      <w:sz w:val="{cfg['body_sz']}"/><w:szCs w:val="{cfg['body_sz']}"/>
    </w:rPr>
  </w:style>
</w:styles>"""

    document_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
            xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <w:body>
    {body_xml}
    <w:sectPr>
      <w:headerReference w:type="default" r:id="rId3"/>
      <w:footerReference w:type="default" r:id="rId4"/>
      <w:pgSz w:w="{cfg['page_w']}" w:h="{cfg['page_h']}"/>
      <w:pgMar w:top="{cfg['mar_top']}" w:right="{cfg['mar_right']}" w:bottom="{cfg['mar_bottom']}" w:left="{cfg['mar_left']}" w:header="{cfg['mar_header']}" w:footer="{cfg['mar_footer']}" w:gutter="0"/>
    </w:sectPr>
  </w:body>
</w:document>"""

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("word/_rels/document.xml.rels", doc_rels)
        zf.writestr("word/document.xml", document_xml)
        zf.writestr("word/styles.xml", styles_xml)
        zf.writestr("word/numbering.xml", numbering_xml)
        zf.writestr("word/header1.xml", header_xml)
        zf.writestr("word/footer1.xml", footer_xml)
        if has_logo:
            media_name = f"header_logo.{logo_ext}"
            hdr_rels = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rIdLogo" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/{media_name}"/>
</Relationships>"""
            zf.writestr("word/_rels/header1.xml.rels", hdr_rels)
            zf.writestr(f"word/media/{media_name}", logo_bytes)
    return buf.getvalue()
