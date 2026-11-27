"""node-chunker with its defaults: `chunk_document_by_toc_to_text_nodes(pdf)`. It reads the PDF's bookmarks only;
without bookmarks it returns the whole document as one node (scored as no sections).

    python -I run_nodechunker.py PDF DOC_ID OUT_DIR   -> OUT_DIR/nodechunker-bm/DOC_ID.json

Run in node-chunker's own virtualenv (requirements/node-chunker.txt).
"""
import argparse
import json
import time
from importlib.metadata import version
from pathlib import Path

from node_chunker.chunks import chunk_document_by_toc_to_text_nodes

ap = argparse.ArgumentParser()
ap.add_argument("pdf")
ap.add_argument("doc_id")
ap.add_argument("out", type=Path)
a = ap.parse_args()
out = a.out / "nodechunker-bm" / f"{a.doc_id}.json"
t0 = time.monotonic()
err, heads = None, []
try:
    for n in chunk_document_by_toc_to_text_nodes(a.pdf):
        md = n.metadata
        if md.get("level", 0) == 0 or md.get("title") == "Document Root":
            continue
        heads.append({"title": md.get("title"), "level": md.get("level"), "page": md.get("start_page_idx", 0) + 1})
except Exception as e:
    err = f"{type(e).__name__}: {e}"[:500]
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(json.dumps({"tool": "node-chunker", "version": version("node-chunker"), "doc": a.doc_id, "settings": "defaults",
                           "seconds": round(time.monotonic() - t0, 2), "error": err, "headings": heads}, ensure_ascii=False))
print(a.doc_id, "node-chunker", err or f"{len(heads)} nodes", round(time.monotonic() - t0, 1), flush=True)
