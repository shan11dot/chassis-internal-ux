"""
Native Styled Excel (.xlsx) Exporter for project-doc-helper.
Builds a valid OOXML SpreadsheetML (.xlsx) workbook with:
- Sheet 1: "Project Tasks" (styled orange/navy header, frozen top row, auto-filter, column widths)
- Sheet 2: "Team & Scope" (project timeline summary, developer roster, and scope excerpt)
Zero external dependencies required.
"""
import io
import re
import zipfile
from typing import Any, Dict, List
from xml.sax.saxutils import escape

_XML_INVALID_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _clean(val: Any) -> str:
    return escape(_XML_INVALID_RE.sub("", str(val if val is not None else "")))


def _col_letter(idx_zero_based: int) -> str:
    res = ""
    n = idx_zero_based + 1
    while n > 0:
        n, rem = divmod(n - 1, 26)
        res = chr(65 + rem) + res
    return res


def _build_sheet_xml(
    rows: List[List[Any]],
    col_widths: List[int],
    freeze_first_row: bool = True,
    autofilter_cols: int = 0,
) -> str:
    cols_xml = "".join(
        f'<col min="{i + 1}" max="{i + 1}" width="{w}" customWidth="1"/>'
        for i, w in enumerate(col_widths)
    )

    sheet_rows: List[str] = []
    for r_idx, row in enumerate(rows, 1):
        style_id = "1" if r_idx == 1 else ("2" if r_idx % 2 == 0 else "0")
        cells_xml: List[str] = []
        for c_idx, val in enumerate(row):
            ref = f"{_col_letter(c_idx)}{r_idx}"
            if isinstance(val, (int, float)) and not isinstance(val, bool) and r_idx > 1:
                cells_xml.append(f'<c r="{ref}" s="{style_id}"><v>{val}</v></c>')
            else:
                cells_xml.append(f'<c r="{ref}" t="inlineStr" s="{style_id}"><is><t xml:space="preserve">{_clean(val)}</t></is></c>')
        ht = ' ht="24" customHeight="1"' if r_idx == 1 else ' ht="20" customHeight="1"'
        sheet_rows.append(f'<row r="{r_idx}"{ht}>{"".join(cells_xml)}</row>')

    pane_xml = '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>' if freeze_first_row else '<sheetViews><sheetView workbookViewId="0"/></sheetViews>'
    af_xml = f'<autoFilter ref="A1:{_col_letter(autofilter_cols - 1)}{max(1, len(rows))}"/>' if autofilter_cols > 0 else ""

    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  {pane_xml}
  <sheetFormatPr defaultRowHeight="20"/>
  <cols>{cols_xml}</cols>
  <sheetData>{"".join(sheet_rows)}</sheetData>
  {af_xml}
</worksheet>"""


def export_project_tasks_to_xlsx(project: Dict[str, Any]) -> bytes:
    """Build a 2-sheet Excel (.xlsx) workbook for the project's tasks, team, and scope."""
    tasks: List[Dict[str, Any]] = project.get("tasks", [])
    developers: List[Dict[str, Any]] = project.get("developers", [])

    # Sheet 1: Project Tasks
    task_headers = [
        "Task Key", "Title", "Description", "Phase", "Week",
        "Start Date", "Due Date", "Assigned To", "Role",
        "Required Skills", "Priority", "Status", "Est. Hours",
    ]
    task_rows: List[List[Any]] = [task_headers]
    for t in tasks:
        task_rows.append([
            t.get("task_key", ""),
            t.get("title", ""),
            t.get("description", ""),
            t.get("phase", ""),
            int(t.get("week_number") or 1),
            t.get("start_date", ""),
            t.get("due_date", ""),
            t.get("assigned_to", "") or "Unassigned",
            t.get("assigned_role", ""),
            t.get("required_skills", ""),
            t.get("priority", "MEDIUM"),
            t.get("status", "TODO"),
            int(t.get("estimated_hours") or 8),
        ])

    sheet1_xml = _build_sheet_xml(
        task_rows,
        col_widths=[12, 30, 44, 14, 8, 13, 13, 20, 20, 26, 12, 14, 12],
        freeze_first_row=True,
        autofilter_cols=len(task_headers),
    )

    # Sheet 2: Team & Scope
    team_rows: List[List[Any]] = [
        ["Field", "Value", "Notes", "Details"],
        ["Project Name", project.get("name", ""), "Phase", project.get("phase", "")],
        ["Start Date", project.get("start_date", ""), "Target End Date", project.get("target_end_date", "") or "Ongoing"],
        ["Repository", project.get("repo_name", ""), "Scope File", project.get("scope_filename", "") or "None"],
        ["", "", "", ""],
        ["Developer Name", "Role", "Skills", "Capacity"],
    ]
    for d in developers:
        team_rows.append([
            d.get("name", ""),
            d.get("role", ""),
            d.get("skills", ""),
            d.get("capacity", ""),
        ])
    if not developers:
        team_rows.append(["(No developers added)", "", "", ""])

    team_rows.append(["", "", "", ""])
    team_rows.append(["Scope Excerpt", (project.get("scope_text") or project.get("description") or "")[:3000], "", ""])

    sheet2_xml = _build_sheet_xml(
        team_rows,
        col_widths=[24, 34, 34, 22],
        freeze_first_row=False,
        autofilter_cols=0,
    )

    content_types = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/contenttypes">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-officedocument.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
  <Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>
  <Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
  <Override PartName="/xl/worksheets/sheet2.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
</Types>"""

    root_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>"""

    wb_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet2.xml"/>
  <Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>"""

    workbook_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"
          xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <sheets>
    <sheet name="Project Tasks" sheetId="1" r:id="rId1"/>
    <sheet name="Team and Scope" sheetId="2" r:id="rId2"/>
  </sheets>
</workbook>"""

    # Style 0: default, Style 1: header (orange fill #FF9900, white bold font), Style 2: zebra row (#FFF8EE)
    styles_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <fonts count="2">
    <font><sz val="11"/><name val="Calibri"/><color rgb="FF1F2937"/></font>
    <font><b/><sz val="11"/><name val="Calibri"/><color rgb="FFFFFFFF"/></font>
  </fonts>
  <fills count="4">
    <fill><patternFill patternType="none"/></fill>
    <fill><patternFill patternType="gray125"/></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFFF9900"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFFFF8EE"/></patternFill></fill>
  </fills>
  <borders count="2">
    <border><left/><right/><top/><bottom/><diagonal/></border>
    <border>
      <left style="thin"><color rgb="FFE2E6EE"/></left>
      <right style="thin"><color rgb="FFE2E6EE"/></right>
      <top style="thin"><color rgb="FFE2E6EE"/></top>
      <bottom style="thin"><color rgb="FFE2E6EE"/></bottom>
    </border>
  </borders>
  <cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
  <cellXfs count="3">
    <xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment vertical="center" wrapText="1"/></xf>
    <xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center"/></xf>
    <xf numFmtId="0" fontId="0" fillId="3" borderId="1" xfId="0" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" wrapText="1"/></xf>
  </cellXfs>
</styleSheet>"""

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        zf.writestr("xl/workbook.xml", workbook_xml)
        zf.writestr("xl/styles.xml", styles_xml)
        zf.writestr("xl/worksheets/sheet1.xml", sheet1_xml)
        zf.writestr("xl/worksheets/sheet2.xml", sheet2_xml)
    return buf.getvalue()
