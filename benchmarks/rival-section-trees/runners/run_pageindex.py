"""PageIndex Flash with no model: `page_index_flash(pdf, summary=False, ...)`, four settings in one process.

    python -I run_pageindex.py PDF DOC_ID OUT_DIR
    -> OUT_DIR/pageindex-{raw,merge}-{nobm,bm}/DOC_ID.json

raw = optimize=False (every detected node), merge = optimize="merge" (the deterministic half of the default tree
refinement); nobm = use_embedded_toc=False, bm = use_embedded_toc=True (the default). PageIndex's default,
optimize="full" with summary=True, asks a model to expand nodes and write summaries; it is not run here.
Run in PageIndex's own virtualenv (requirements/pageindex.txt) with no API key in the environment.
"""
import argparse
import json
import time
from importlib.metadata import version
from pathlib import Path

from pageindex.flash import page_index_flash

ap = argparse.ArgumentParser()
ap.add_argument("pdf")
ap.add_argument("doc_id")
ap.add_argument("out", type=Path)
a = ap.parse_args()
for opt_name, opt in (("raw", False), ("merge", "merge")):
    for bm_name, bm in (("nobm", False), ("bm", True)):
        out = a.out / f"pageindex-{opt_name}-{bm_name}" / f"{a.doc_id}.json"
        if out.exists():
            continue
        t0 = time.monotonic()
        try:
            r = page_index_flash(a.pdf, summary=False, optimize=opt, use_embedded_toc=bm)
            err = None
        except Exception as e:  # recorded, scored as no output
            r, err = {}, f"{type(e).__name__}: {e}"[:500]
        r.pop("page_texts", None)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({"tool": "pageindex", "version": version("pageindex"), "doc": a.doc_id,
                                   "settings": {"summary": False, "optimize": opt, "use_embedded_toc": bm},
                                   "seconds": round(time.monotonic() - t0, 2), "error": err, "result": r}, ensure_ascii=False))
        print(a.doc_id, out.parent.name, "err" if err else r.get("toc_source"), round(time.monotonic() - t0, 1), flush=True)
