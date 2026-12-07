#!/usr/bin/env python3
"""Render every document in facts.yaml into the mock-data folder.

Usage:
    python -I scripts/build_docs.py data/source/facts.yaml data/mock-data [DOC-ID ...]

Formats (document `format`): pdf (default, needs reportlab), txt, md, eml.
PDF body syntax: "## " heading, "### " subheading, "| a | b |" table rows ("| --- |" rows are
skipped), "- " bullets, "[[PAGE BREAK]]" new page, blank line = paragraph break.
Every PDF gets the fiction marker and page numbers in its footer. Output is deterministic for a
given reportlab version. Writes manifest.json (doc id -> file, title, date, format, pages).
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from xml.sax.saxutils import escape

import yaml

FICTION_MARK = "FICTIONAL - DEMO DATA ONLY"


def slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", text).strip("_")


def doc_filename(doc: dict) -> str:
    ext = {"pdf": ".pdf", "txt": ".txt", "md": ".md", "eml": ".eml"}[doc.get("format", "pdf")]
    return doc.get("file") or f"{slug(doc['id'])}{ext}"


def render_text(doc: dict, facts: dict) -> str:
    fmt = doc.get("format", "pdf")
    if fmt == "eml":
        h = doc.get("headers", {})
        head = [
            f"From: {h.get('from', '')}",
            f"To: {h.get('to', '')}",
            f"Date: {h.get('date', doc.get('date', ''))}",
            f"Subject: {h.get('subject', doc.get('title', ''))}",
            "",
        ]
        return "\n".join(head) + doc["body"].rstrip() + f"\n\n-- \n{FICTION_MARK}\n"
    return doc["body"].rstrip() + f"\n\n{FICTION_MARK}\n"


def render_pdf(doc: dict, facts: dict, path: Path) -> int:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import inch
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    ss = getSampleStyleSheet()
    body = ParagraphStyle("b", parent=ss["BodyText"], fontSize=9.5, leading=12.5, spaceAfter=5)
    h1 = ParagraphStyle("h1", parent=ss["Heading1"], fontSize=15, leading=18, spaceAfter=6)
    h2 = ParagraphStyle("h2", parent=ss["Heading2"], fontSize=11.5, leading=14, spaceBefore=8, spaceAfter=4)
    h3 = ParagraphStyle("h3", parent=ss["Heading3"], fontSize=10, leading=12, spaceBefore=6, spaceAfter=3)
    small = ParagraphStyle("s", parent=body, fontSize=8, leading=10)
    cell = ParagraphStyle("c", parent=body, fontSize=8.5, leading=11, spaceAfter=0)

    org = (facts.get("orgs") or {}).get(doc.get("org", ""), {})
    story: list = []
    if org:
        story.append(Paragraph(f"<b>{escape(org.get('name', ''))}</b>", h2))
        line = " · ".join(x for x in (org.get("address"), org.get("phone")) if x)
        if line:
            story.append(Paragraph(escape(line), small))
        story.append(Spacer(1, 8))
    story.append(Paragraph(escape(doc.get("title", doc["id"])), h1))
    meta = " · ".join(str(x) for x in (doc["id"], doc.get("date")) if x)
    story.append(Paragraph(escape(meta), small))
    story.append(Spacer(1, 6))

    table_rows: list[list[str]] = []

    def flush_table() -> None:
        if not table_rows:
            return
        width = max(len(r) for r in table_rows)
        rows = [r + [""] * (width - len(r)) for r in table_rows]
        t = Table([[Paragraph(escape(c), cell) for c in r] for r in rows], repeatRows=1)
        t.setStyle(
            TableStyle(
                [
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8ecf2")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ]
            )
        )
        story.append(t)
        story.append(Spacer(1, 6))
        table_rows.clear()

    para: list[str] = []

    def flush_para() -> None:
        if para:
            story.append(Paragraph(escape(" ".join(para)), body))
            para.clear()

    for raw in doc["body"].splitlines():
        line = raw.rstrip()
        if line.startswith("|"):
            flush_para()
            cells = [c.strip() for c in line.strip("|").split("|")]
            if all(re.fullmatch(r":?-{3,}:?", c) for c in cells):
                continue
            table_rows.append(cells)
            continue
        flush_table()
        if line.strip() == "[[PAGE BREAK]]":
            flush_para()
            story.append(PageBreak())
        elif line.startswith("### "):
            flush_para()
            story.append(Paragraph(escape(line[4:]), h3))
        elif line.startswith("## "):
            flush_para()
            story.append(Paragraph(escape(line[3:]), h2))
        elif line.startswith("- "):
            flush_para()
            story.append(Paragraph("• " + escape(line[2:]), body))
        elif not line.strip():
            flush_para()
        else:
            para.append(line.strip())
    flush_para()
    flush_table()

    pages = {"n": 0}

    def footer(c, d) -> None:
        pages["n"] = d.page
        c.saveState()
        c.setFont("Helvetica", 6.5)
        c.setFillColor(colors.grey)
        c.drawString(0.6 * inch, 0.4 * inch, f"{doc['id']}  |  {FICTION_MARK}")
        c.drawRightString(7.9 * inch, 0.4 * inch, f"Page {d.page}")
        c.restoreState()

    path.parent.mkdir(parents=True, exist_ok=True)
    pdf = SimpleDocTemplate(
        str(path),
        pagesize=letter,
        leftMargin=0.75 * inch,
        rightMargin=0.75 * inch,
        topMargin=0.7 * inch,
        bottomMargin=0.75 * inch,
        title=doc.get("title", doc["id"]),
        author=facts.get("pack", "mock data"),
        subject=FICTION_MARK,
        creator="build_docs.py",
        producer="build_docs.py",
        invariant=1,  # deterministic ids and dates
    )
    pdf.build(story, onFirstPage=footer, onLaterPages=footer)
    return pages["n"]


def main() -> None:
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    facts_path, out = Path(sys.argv[1]), Path(sys.argv[2])
    only = set(sys.argv[3:])
    facts = yaml.safe_load(facts_path.read_text(encoding="utf-8"))
    docs = facts.get("documents") or []
    ids = [d["id"] for d in docs]
    dupes = {i for i in ids if ids.count(i) > 1}
    if dupes:
        sys.exit(f"duplicate document ids: {sorted(dupes)}")

    manifest_path = out / "manifest.json"
    manifest = (
        json.loads(manifest_path.read_text(encoding="utf-8"))
        if only and manifest_path.is_file()
        else {"pack": facts.get("pack"), "documents": []}
    )
    entries = {e["id"]: e for e in manifest["documents"]}
    for doc in docs:
        if only and doc["id"] not in only:
            continue
        rel = Path(doc.get("folder", "documents")) / doc_filename(doc)
        path = out / rel
        fmt = doc.get("format", "pdf")
        if fmt == "pdf":
            pages = render_pdf(doc, facts, path)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(render_text(doc, facts), encoding="utf-8")
            pages = 1
        entries[doc["id"]] = {
            "id": doc["id"],
            "file": rel.as_posix(),
            "title": doc.get("title", ""),
            "date": str(doc.get("date", "")),
            "format": fmt,
            "pages": pages,
        }
        print(f"{doc['id']:<24} -> {rel.as_posix()} ({pages} p)")
    manifest["documents"] = [entries[i] for i in sorted(entries)]
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
