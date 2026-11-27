"""Section Anything, Free mode (no model, no key), on one PDF: without bookmarks and with the PDF's bookmarks.

    python -I run_section_anything.py PDF DOC_ID OUT_DIR [--check-public]
    -> OUT_DIR/sa-<version>-free-nobm/DOC_ID.json and OUT_DIR/sa-<version>-free-bm/DOC_ID.json

The PDF is extracted once (in a worker process, as `section()` does). "nobm" runs Free on that extraction with the
bookmarks removed: the condition the answer keys and the primary comparison use. "bm" runs it with the bookmarks the
PDF has (what `section(pdf)` does by default). Both go through `pipeline.run(ext, "rules", ...)`, the call `section()`
makes in Free mode. `--check-public` also calls `section_anything.section(pdf, "free")` and records whether its
sections equal the "bm" run (on the fields both have).
The output records whether this extraction's rows equal rows/DOC_ID.json (the text the keys are anchored to); if not,
the scores are not comparable. Run in a virtualenv with requirements/section-anything.txt.
"""
import argparse
import asyncio
import copy
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import common as C  # noqa: E402

import section_anything  # noqa: E402
from section_anything import Settings, pipeline  # noqa: E402
from section_anything.api import _public  # noqa: E402
from section_anything.extract import Extraction  # noqa: E402
from section_anything.isolate import extract_pdf  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("pdf")
ap.add_argument("doc_id")
ap.add_argument("out", type=Path)
ap.add_argument("--check-public", action="store_true")
a = ap.parse_args()
ver = section_anything.__version__

t0 = time.monotonic()
ext0 = extract_pdf(a.pdf)
t_extract = round(time.monotonic() - t0, 2)
try:
    rows_match = C.rows_record(ext0) == C.load_rows(a.doc_id)
except FileNotFoundError:
    rows_match = None
outline = list(ext0.outline)
results = {}
for variant in ("nobm", "bm"):
    # A fresh Extraction object per run, so that nothing computed for one variant is reused by the other.
    ext = Extraction(copy.deepcopy(ext0.pages), copy.deepcopy(ext0.lines), ext0.text, ext0.version,
                     outline=copy.deepcopy(outline) if variant == "bm" else [])
    t1 = time.monotonic()
    _raw, resolved, _m = asyncio.run(pipeline.run(ext, "rules", "", 0.0, settings=Settings()))
    secs = [dict(_public(x)) for x in resolved]
    results[variant] = secs
    out = a.out / f"sa-{ver}-free-{variant}" / f"{a.doc_id}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    rec = {"tool": "section-anything", "version": ver, "doc": a.doc_id, "settings": f"Free, {variant}",
           "outline_entries": len(ext.outline), "seconds": round(time.monotonic() - t1, 2),
           "extract_seconds": t_extract, "rows_match": rows_match, "sections": secs}
    if variant == "bm" and a.check_public:
        tree = section_anything.section(a.pdf, "free")
        # section() adds tree fields (parent, heading_path, heading_bbox); compare the fields both have.
        rec["public_section_equal"] = (len(tree.sections) == len(secs) and
                                       [{k: s[k] for k in x} for s, x in zip(tree.sections, secs)] == secs)
    out.write_text(json.dumps(rec, ensure_ascii=False))
    print(a.doc_id, out.parent.name, len(secs), "sections", rec["seconds"], "s", "rows_match", rows_match,
          rec.get("public_section_equal", ""), flush=True)
