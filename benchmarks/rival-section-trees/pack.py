"""Pack one arm's per-document outputs (a runner's folder <out>/<arm>/<doc>.json) into one .jsonl file, keeping only
what the adapter and the scorer read and cutting every quoted string to 120 characters.

    python pack.py runs/pdfstructx outputs/raw/pdfstructx.jsonl
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # this folder, also under python -I
import common as C  # noqa: E402

T = C.TITLE_MAX


def _cut(s):
    return s[:T] if isinstance(s, str) else s


def _pageindex_nodes(nodes: list[dict]) -> list[dict]:
    out = []
    for n in nodes:
        t = n.get("title")
        if isinstance(t, str) and len(t) > T and t.endswith(" (intro)"):
            t = t[:T - 8] + " (intro)"  # keep the marker of PageIndex's synthetic intro nodes (left out by adapt.py)
        m = {"title": _cut(t), "node_id": n.get("node_id"), "start_index": n.get("start_index"),
             "end_index": n.get("end_index")}
        if n.get("nodes"):
            m["nodes"] = _pageindex_nodes(n["nodes"])
        out.append(m)
    return out


def pack(obj: dict) -> dict:
    keep = {k: obj[k] for k in ("doc", "tool", "version", "settings", "seconds", "error", "outline_entries",
                                "first_page_number", "tree_headings", "extract_seconds", "rows_match",
                                "public_section_equal") if k in obj}
    if "sections" in obj:  # Section Anything
        keep["sections"] = [{"number": _cut(s.get("number")), "title": _cut(s.get("title")), "level": s.get("level"),
                             "page_start": s.get("page_start"), "page_end": s.get("page_end"), "start": s["start"],
                             "end": s.get("end"), "flags": s.get("flags") or [], "confidence": s.get("confidence")}
                            for s in obj["sections"]]
    if "headings" in obj:  # pdfstructx, SectionMiner, node-chunker
        keep["headings"] = [{"title": _cut(h.get("title")), "level": h.get("level"), "page": h.get("page")}
                            for h in obj["headings"] or []]
    if "result" in obj:  # PageIndex
        r = obj.get("result") or {}
        keep["result"] = {"toc_source": r.get("toc_source"), "optimize": r.get("optimize"),
                          "structure": _pageindex_nodes(r.get("structure") or [])}
    return keep


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src", type=Path, help="folder of <doc id>.json from one runner and one arm")
    ap.add_argument("dest", type=Path, help=".jsonl file to write")
    a = ap.parse_args()
    objs = C.load_outputs(a.src)
    order = [d["id"] for d in C.documents()]
    C.write_jsonl(a.dest, [pack(objs[d]) for d in order if d in objs])
    print(a.dest, len(objs), "documents")


if __name__ == "__main__":
    main()
