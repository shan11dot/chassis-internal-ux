"""
Native Styled Word (.docx) Exporter for project-doc-helper.
Generates OOXML (.docx) documents matching the clean runbook format:
- Running header with document title & running footer with "Page X of Y"
- Clean title, date/author metadata line, and section headings
- Shaded warm-gray tables (#F5F4F1 headers, #E0DFDC borders, repeating header rows)
- Shaded monospace code blocks (#F7F6F3)
- Inline bold, code spans, bulleted lists, and numbered lists
Zero external dependencies required.
"""
import io
import re
import zipfile
from datetime import datetime
from typing import Any, Dict, List, Tuple
from xml.sax.saxutils import escape


_XML_INVALID_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _xml_clean(text: str) -> str:
    return escape(_XML_INVALID_RE.sub("", str(text or "")))


def _render_inline_runs(text: str, base_color: str = "1F2937", base_size_half_pt: int = 21) -> str:
    """Parse **bold** and `inline code` into WordprocessingML <w:r> elements."""
    tokens = re.split(r"(`[^`]+`|\*\*[^*]+\*\*)", text)
    runs: List[str] = []
    for tok in tokens:
        if not tok:
            continue
        if tok.startswith("`") and tok.endswith("`") and len(tok) >= 2:
            inner = _xml_clean(tok[1:-1])
            runs.append(
                f'<w:r><w:rPr>'
                f'<w:rFonts w:ascii="Courier New" w:hAnsi="Courier New" w:cs="Courier New"/>'
                f'<w:color w:val="1F2937"/>'
                f'<w:sz w:val="{base_size_half_pt - 2}"/><w:szCs w:val="{base_size_half_pt - 2}"/>'
                f'<w:shd w:val="clear" w:color="auto" w:fill="F3F2EE"/>'
                f'</w:rPr><w:t xml:space="preserve">{inner}</w:t></w:r>'
            )
        elif tok.startswith("**") and tok.endswith("**") and len(tok) >= 4:
            inner = _xml_clean(tok[2:-2])
            runs.append(
                f'<w:r><w:rPr>'
                f'<w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/>'
                f'<w:b/><w:color w:val="{base_color}"/>'
                f'<w:sz w:val="{base_size_half_pt}"/><w:szCs w:val="{base_size_half_pt}"/>'
                f'</w:rPr><w:t xml:space="preserve">{inner}</w:t></w:r>'
            )
        else:
            inner = _xml_clean(tok)
            runs.append(
                f'<w:r><w:rPr>'
                f'<w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/>'
                f'<w:color w:val="{base_color}"/>'
                f'<w:sz w:val="{base_size_half_pt}"/><w:szCs w:val="{base_size_half_pt}"/>'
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


def _heading_para(text: str, level: int) -> str:
    clean = _xml_clean(text)
    if level == 1:
        sz, before, after, color = 44, 60, 100, "0D2953"
    elif level == 2:
        sz, before, after, color = 30, 260, 100, "111827"
    else:
        sz, before, after, color = 24, 180, 60, "1F2937"
    runs = (
        f'<w:r><w:rPr>'
        f'<w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/>'
        f'<w:b/><w:color w:val="{color}"/>'
        f'<w:sz w:val="{sz}"/><w:szCs w:val="{sz}"/>'
        f'</w:rPr><w:t xml:space="preserve">{clean}</w:t></w:r>'
    )
    return _para(runs, before=before, after=after, line=280, extra_ppr='<w:keepNext/>')


def _code_block_xml(lines: List[str]) -> str:
    """Render a shaded light-gray monospace code block matching the runbook PDF style."""
    inner_paras: List[str] = []
    for raw_line in lines:
        clean = _xml_clean(raw_line) if raw_line else " "
        inner_paras.append(
            f'<w:p><w:pPr><w:spacing w:before="0" w:after="20" w:line="240" w:lineRule="auto"/></w:pPr>'
            f'<w:r><w:rPr>'
            f'<w:rFonts w:ascii="Courier New" w:hAnsi="Courier New" w:cs="Courier New"/>'
            f'<w:color w:val="1F2937"/>'
            f'<w:sz w:val="18"/><w:szCs w:val="18"/>'
            f'</w:rPr><w:t xml:space="preserve">{clean}</w:t></w:r></w:p>'
        )
    content = "".join(inner_paras) or '<w:p/>'
    return (
        '<w:tbl>'
        '<w:tblPr>'
        '<w:tblW w:w="9360" w:type="dxa"/>'
        '<w:tblBorders>'
        '<w:top w:val="single" w:sz="4" w:space="0" w:color="E5E3DC"/>'
        '<w:left w:val="single" w:sz="4" w:space="0" w:color="E5E3DC"/>'
        '<w:bottom w:val="single" w:sz="4" w:space="0" w:color="E5E3DC"/>'
        '<w:right w:val="single" w:sz="4" w:space="0" w:color="E5E3DC"/>'
        '</w:tblBorders>'
        '<w:tblCellMar>'
        '<w:top w:w="120" w:type="dxa"/><w:left w:w="160" w:type="dxa"/>'
        '<w:bottom w:w="120" w:type="dxa"/><w:right w:w="160" w:type="dxa"/>'
        '</w:tblCellMar>'
        '</w:tblPr>'
        '<w:tblGrid><w:gridCol w:w="9360"/></w:tblGrid>'
        '<w:tr><w:tc>'
        '<w:tcPr><w:tcW w:w="9360" w:type="dxa"/>'
        '<w:shd w:val="clear" w:color="auto" w:fill="F7F6F3"/>'
        '</w:tcPr>'
        f'{content}'
        '</w:tc></w:tr>'
        '</w:tbl>'
        '<w:p><w:pPr><w:spacing w:before="0" w:after="100"/></w:pPr></w:p>'
    )


def _table_xml(headers: List[str], rows: List[List[str]]) -> str:
    cols = max(1, len(headers))
    col_w = int(9360 / cols)
    grid = "".join(f'<w:gridCol w:w="{col_w}"/>' for _ in range(cols))

    def _row_xml(cells: List[str], is_header: bool) -> str:
        tr_pr = '<w:trPr><w:cantSplit/>' + ('<w:tblHeader/>' if is_header else '') + '</w:trPr>'
        tcs: List[str] = []
        for idx in range(cols):
            val = cells[idx] if idx < len(cells) else ""
            shd = '<w:shd w:val="clear" w:color="auto" w:fill="F5F4F1"/>' if is_header else ''
            runs = _render_inline_runs(f"**{val}**" if is_header and "**" not in val else val, base_size_half_pt=19)
            p = f'<w:p><w:pPr><w:spacing w:before="20" w:after="20" w:line="250" w:lineRule="auto"/></w:pPr>{runs}</w:p>'
            tcs.append(f'<w:tc><w:tcPr><w:tcW w:w="{col_w}" w:type="dxa"/>{shd}</w:tcPr>{p}</w:tc>')
        return f'<w:tr>{tr_pr}{"".join(tcs)}</w:tr>'

    rows_xml = _row_xml(headers, True) + "".join(_row_xml(r, False) for r in rows)
    return (
        '<w:tbl>'
        '<w:tblPr>'
        '<w:tblW w:w="9360" w:type="dxa"/>'
        '<w:tblBorders>'
        '<w:top w:val="single" w:sz="6" w:space="0" w:color="DCDAD4"/>'
        '<w:left w:val="single" w:sz="6" w:space="0" w:color="DCDAD4"/>'
        '<w:bottom w:val="single" w:sz="6" w:space="0" w:color="DCDAD4"/>'
        '<w:right w:val="single" w:sz="6" w:space="0" w:color="DCDAD4"/>'
        '<w:insideH w:val="single" w:sz="4" w:space="0" w:color="E4E2DD"/>'
        '<w:insideV w:val="single" w:sz="4" w:space="0" w:color="E4E2DD"/>'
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


def _list_para(text: str, ordered: bool) -> str:
    num_id = "2" if ordered else "1"
    runs = _render_inline_runs(text)
    ppr = f'<w:numPr><w:ilvl w:val="0"/><w:numId w:val="{num_id}"/></w:numPr>'
    return _para(runs, before=20, after=50, line=280, extra_ppr=ppr)


def _markdown_to_word_body(doc: Dict[str, Any], md_text: str) -> str:
    lines = str(md_text or "").replace("\r\n", "\n").split("\n")
    blocks: List[str] = []

    # Check if markdown starts with # Title; emit styled runbook title + metadata badge line
    idx = 0
    doc_title = doc.get("title") or "Project Document"
    if lines and lines[0].startswith("# "):
        doc_title = lines[0][2:].strip() or doc_title
        idx = 1

    blocks.append(_heading_para(doc_title, 1))
    date_label = datetime.now().strftime("%b %d, %Y")
    meta_text = f"{date_label}  ·  {doc.get('project_name', 'Chassis Internal')}  ·  {doc.get('doc_label', 'Document')}  ·  Week {doc.get('week_number', 1)}"
    meta_run = (
        f'<w:r><w:rPr>'
        f'<w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/>'
        f'<w:color w:val="6B7280"/><w:sz w:val="19"/><w:szCs w:val="19"/>'
        f'<w:shd w:val="clear" w:color="auto" w:fill="F5F4F1"/>'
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
            blocks.append(_table_xml(parsed_rows[0], parsed_rows[1:]))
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
                blocks.append(_code_block_xml(code_lines))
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
                '<w:p><w:pPr>'
                '<w:pBdr><w:bottom w:val="single" w:sz="6" w:space="4" w:color="E5E3DC"/></w:pBdr>'
                '<w:spacing w:before="80" w:after="120"/>'
                '</w:pPr></w:p>'
            )
            continue

        if raw.startswith("### "):
            blocks.append(_heading_para(raw[4:].strip(), 3))
        elif raw.startswith("## "):
            blocks.append(_heading_para(raw[3:].strip(), 2))
        elif raw.startswith("# "):
            blocks.append(_heading_para(raw[2:].strip(), 2))
        elif re.match(r"^[-*]\s+", stripped):
            blocks.append(_list_para(re.sub(r"^[-*]\s+", "", stripped), ordered=False))
        elif re.match(r"^\d+\.\s+", stripped):
            blocks.append(_list_para(re.sub(r"^\d+\.\s+", "", stripped), ordered=True))
        else:
            blocks.append(_para(_render_inline_runs(stripped)))

    _flush_table()
    if in_code and code_lines:
        blocks.append(_code_block_xml(code_lines))

    return "".join(blocks)


def export_markdown_to_docx_bytes(doc: Dict[str, Any], md_text: str) -> bytes:
    """Build a complete, valid Word .docx ZIP buffer matching the reference runbook template style."""
    title = _xml_clean(doc.get("title") or "Dev Deployment Runbook")
    body_xml = _markdown_to_word_body(doc, md_text)

    content_types = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/contenttypes">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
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

    header_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:hdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:p>
    <w:pPr><w:spacing w:before="0" w:after="40"/></w:pPr>
    <w:r>
      <w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/><w:color w:val="7A7A7A"/><w:sz w:val="17"/><w:szCs w:val="17"/></w:rPr>
      <w:t>{title}</w:t>
    </w:r>
  </w:p>
</w:hdr>"""

    footer_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:ftr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:p>
    <w:pPr>
      <w:tabs><w:tab w:val="right" w:pos="9360"/></w:tabs>
      <w:spacing w:before="40" w:after="0"/>
    </w:pPr>
    <w:r>
      <w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/><w:color w:val="7A7A7A"/><w:sz w:val="17"/><w:szCs w:val="17"/></w:rPr>
      <w:t>{title}</w:t>
    </w:r>
    <w:r><w:tab/></w:r>
    <w:r>
      <w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/><w:color w:val="7A7A7A"/><w:sz w:val="17"/><w:szCs w:val="17"/></w:rPr>
      <w:t xml:space="preserve">Page </w:t>
    </w:r>
    <w:fldSimple w:instr="PAGE"/>
    <w:r>
      <w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/><w:color w:val="7A7A7A"/><w:sz w:val="17"/><w:szCs w:val="17"/></w:rPr>
      <w:t xml:space="preserve"> of </w:t>
    </w:r>
    <w:fldSimple w:instr="NUMPAGES"/>
  </w:p>
</w:ftr>"""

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

    styles_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:style w:type="paragraph" w:default="1" w:styleId="Normal">
    <w:name w:val="Normal"/>
    <w:rPr>
      <w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/>
      <w:color w:val="1F2937"/>
      <w:sz w:val="21"/><w:szCs w:val="21"/>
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
      <w:pgSz w:w="12240" w:h="15840"/>
      <w:pgMar w:top="1152" w:right="1440" w:bottom="1152" w:left="1440" w:header="640" w:footer="640" w:gutter="0"/>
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
    return buf.getvalue()
