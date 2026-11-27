"""pdfstructx with its defaults: `pdfstruct.parse(pdf)`.

    python -I run_pdfstructx.py PDF DOC_ID OUT_DIR   -> OUT_DIR/pdfstructx/DOC_ID.json

Sections are the tree `doc.sections`; a Section carries no usable page (its page_number stays 0), so the page of each
heading is read from the heading paragraphs of `doc.pages` (the objects the tree is built from, in the same order).
pdfstructx does not read bookmarks, so one run serves both conditions.
Run in pdfstructx's own virtualenv (requirements/pdfstructx.txt).
"""
import argparse
import json
import time
from importlib.metadata import version
from pathlib import Path

import pdfstruct

ap = argparse.ArgumentParser()
ap.add_argument("pdf")
ap.add_argument("doc_id")
ap.add_argument("out", type=Path)
a = ap.parse_args()
out = a.out / "pdfstructx" / f"{a.doc_id}.json"
t0 = time.monotonic()
err, heads, tree_n = None, [], 0
try:
    doc = pdfstruct.parse(a.pdf)
    for page in doc.pages:
        for p in page.paragraphs:
            if p.is_heading:
                heads.append({"title": p.text, "level": p.heading_level.value if p.heading_level else None,
                              "page": page.number, "bbox": [p.bbox.x0, p.bbox.y0, p.bbox.x1, p.bbox.y1] if p.bbox else None})

    def walk(secs):
        n = 0
        for s in secs:
            n += (1 if s.heading else 0) + walk(s.subsections)
        return n
    tree_n = walk(doc.sections)
    first_page = doc.pages[0].number if doc.pages else None
except Exception as e:
    err, first_page = f"{type(e).__name__}: {e}"[:500], None
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(json.dumps({"tool": "pdfstructx", "version": version("pdfstructx"), "doc": a.doc_id, "settings": "parse() defaults",
                           "seconds": round(time.monotonic() - t0, 2), "error": err, "first_page_number": first_page,
                           "tree_headings": tree_n, "headings": heads}, ensure_ascii=False))
print(a.doc_id, "pdfstructx", err or f"{len(heads)} headings (tree {tree_n})", round(time.monotonic() - t0, 1), flush=True)
