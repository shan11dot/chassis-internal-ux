"""
Project Scope Parser (PDF & DOCX) for project-doc-helper.
Extracts structured text from uploaded `.pdf` (via `pdftotext` with fallback)
and `.docx` (via OOXML parsing) scope documents.
"""
import io
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List

from doc_store import save_project_scope_file

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W = f"{{{W_NS}}}"


def extract_text_from_docx_bytes(docx_bytes: bytes) -> str:
    try:
        zf = zipfile.ZipFile(io.BytesIO(docx_bytes))
    except zipfile.BadZipFile as exc:
        raise ValueError("Uploaded scope .docx is not a valid Word archive.") from exc

    if "word/document.xml" not in zf.namelist():
        raise ValueError("Invalid .docx file: missing word/document.xml.")

    root = ET.fromstring(zf.read("word/document.xml"))
    lines: List[str] = []
    body = root.find(f"{W}body")
    if body is None:
        return ""

    for child in body:
        if child.tag == f"{W}p":
            txt = "".join(t.text for t in child.findall(f".//{W}t") if t.text).strip()
            if txt:
                lines.append(txt)
        elif child.tag == f"{W}tbl":
            for tr in child.findall(f"{W}tr"):
                row_cells: List[str] = []
                for tc in tr.findall(f"{W}tc"):
                    cell_txt = " ".join(
                        "".join(t.text for t in p.findall(f".//{W}t") if t.text).strip()
                        for p in tc.findall(f"{W}p")
                    ).strip()
                    if cell_txt:
                        row_cells.append(cell_txt)
                if row_cells:
                    lines.append(" | ".join(row_cells))

    return "\n".join(lines).strip()


def extract_text_from_pdf_bytes(pdf_bytes: bytes) -> str:
    if not pdf_bytes.startswith(b"%PDF"):
        raise ValueError("Uploaded file does not appear to be a valid PDF.")

    pdftotext_bin = shutil.which("pdftotext") or (
        "/opt/homebrew/bin/pdftotext" if os.path.exists("/opt/homebrew/bin/pdftotext") else None
    )
    if pdftotext_bin:
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tf:
            tf.write(pdf_bytes)
            tmp_path = Path(tf.name)
        try:
            res = subprocess.run(
                [pdftotext_bin, "-layout", str(tmp_path), "-"],
                capture_output=True,
                text=True,
                timeout=20,
            )
            if res.returncode == 0 and res.stdout.strip():
                return res.stdout.strip()
        finally:
            tmp_path.unlink(missing_ok=True)

    # Pure-Python fallback: extract literal strings inside PDF text objects
    decoded = pdf_bytes.decode("latin-1", errors="ignore")
    chunks = re.findall(r"\(([^()]{2,200})\)\s*Tj", decoded)
    cleaned = [re.sub(r"\\([()\\])", r"\1", c).strip() for c in chunks]
    text = "\n".join(c for c in cleaned if c)
    if not text:
        raise RuntimeError("Could not extract readable text from the PDF.")
    return text


def extract_scope_text(file_bytes: bytes, filename: str) -> str:
    ext = Path(filename).suffix.lower()
    if ext == ".pdf":
        return extract_text_from_pdf_bytes(file_bytes)
    if ext == ".docx":
        return extract_text_from_docx_bytes(file_bytes)
    raise ValueError("Unsupported scope file type. Please upload a .pdf or .docx file.")


def upload_project_scope(project_id: str, file_bytes: bytes, filename: str) -> Dict[str, Any]:
    text = extract_scope_text(file_bytes, filename)
    project = save_project_scope_file(
        project_id=project_id,
        file_bytes=file_bytes,
        filename=filename,
        scope_text=text,
        append_to_context=True,
    )
    return {
        "project": project,
        "scope_filename": project.get("scope_filename", filename),
        "characters_extracted": len(text),
        "preview": text[:600],
    }
