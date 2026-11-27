"""SectionMiner in its documented heuristic-only mode (no model, no key), PyMuPDF backend (its default): the three
calls its CLI's `extract --heuristic-only` makes. This mode is SectionMiner's fallback; its normal mode asks a model
(OpenAI key) to build the tree and is not run here.

    python -I run_sectionminer.py PDF DOC_ID OUT_DIR   -> OUT_DIR/sectionminer-heur/DOC_ID.json

The page of each heading comes from `detect_headings()` (the list `build_sections()` is built from).
SectionMiner does not read bookmarks, so one run serves both conditions. Run in its own virtualenv
(requirements/sectionminer.txt: the LangChain stack pinned below 1.0, without which 0.1.16 did not import).
"""
import argparse
import json
import time
from importlib.metadata import version
from pathlib import Path

from sectionminer import SectionMiner

ap = argparse.ArgumentParser()
ap.add_argument("pdf")
ap.add_argument("doc_id")
ap.add_argument("out", type=Path)
a = ap.parse_args()
out = a.out / "sectionminer-heur" / f"{a.doc_id}.json"
t0 = time.monotonic()
err, heads = None, []
try:
    m = SectionMiner(a.pdf, api_key="")
    m.extract_blocks()
    m.build_full_text()
    secs = m.build_sections()
    hs = m.detect_headings()
    assert len(secs) == len(hs)
    for s, h in zip(secs, hs):
        assert s["start"] == h["start"]
        heads.append({"title": s["title"], "level": s["level"], "page": h["page"] + 1, "bbox": h.get("bbox")})
    m.close()
except Exception as e:
    err = f"{type(e).__name__}: {e}"[:500]
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(json.dumps({"tool": "sectionminer", "version": version("sectionminer"), "doc": a.doc_id,
                           "settings": "heuristic-only, extraction_backend=pymupdf", "seconds": round(time.monotonic() - t0, 2),
                           "error": err, "headings": heads}, ensure_ascii=False))
print(a.doc_id, "sectionminer", err or f"{len(heads)} headings", round(time.monotonic() - t0, 1), flush=True)
