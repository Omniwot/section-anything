"""Shared helpers: the document list, answer keys, printed rows, and saved outputs.

Standard library only, so that `score.py` runs with any Python 3.9+ and no packages.
"""
from __future__ import annotations

import csv
import json
import re
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
FAMILIES = ("uk-acts", "rfcs", "theses", "gnu-manuals")
TITLE_MAX = 120  # quoted strings in published files are cut to this many characters
ROW_TOL = 2.5    # pt: lines of one page whose baselines differ by at most this are one printed row
SEG_GAP = 6.0    # pt: lines of one row further apart than this are separate (column) segments


def documents(path: Path = HERE / "documents.tsv") -> list[dict]:
    """The documents in benchmark order (the order matters for the seeded bootstrap)."""
    with open(path, newline="", encoding="utf-8") as f:
        docs = list(csv.DictReader(f, delimiter="\t"))
    for d in docs:
        d["pages"], d["bookmarks"] = int(d["pages"]), int(d["bookmarks"])
    return docs


def load_key(doc_id: str, keys: Path = HERE / "keys") -> dict:
    return json.loads((keys / f"{doc_id}.json").read_text(encoding="utf-8"))


def load_rows(doc_id: str, rows: Path = HERE / "rows") -> dict:
    """{"line_starts": [...], "line_row": [...], "row_page": [...]} for one document (see rows.py)."""
    return json.loads((rows / f"{doc_id}.json").read_text(encoding="utf-8"))


def expand(ranges: list[list[int]]) -> set[int]:
    return {i for a, b in ranges for i in range(a, b + 1)}


def key(s: str) -> str:
    """Text normalised for matching: NFKC, case-folded, word characters and the section sign only."""
    s = unicodedata.normalize("NFKC", s).casefold()
    return re.sub(r"[^\w§]+|_", "", s)


def rows_of(ext) -> tuple[list[dict], list[int]]:
    """Printed rows of a Section Anything extraction, in visual order: lines of one page whose baselines differ by at
    most ROW_TOL, left to right; rows top to bottom per page. Returns (rows, row_of_line). The answer keys anchor every
    section to these rows, so the scorer does not depend on the extractor's reading order."""
    by_page: dict[int, list] = {}
    for ln in ext.lines:
        by_page.setdefault(ln.page, []).append(ln)
    rows: list[dict] = []
    row_of = [0] * len(ext.lines)
    for p in sorted(by_page):
        lns = sorted(by_page[p], key=lambda ln: (-ln.y0, ln.x0))
        cur: list = []
        ref = None
        groups = []
        for ln in lns:
            if ref is not None and abs(ln.y0 - ref) <= ROW_TOL:
                cur.append(ln)
            else:
                if cur:
                    groups.append(cur)
                cur, ref = [ln], ln.y0
        if cur:
            groups.append(cur)
        for g in groups:
            g.sort(key=lambda ln: ln.x0)
            r = len(rows)
            text = " ".join(ln.text.strip() for ln in g if ln.text.strip())
            segs, cur_s = [], [g[0]]
            for a_, b_ in zip(g, g[1:]):
                if b_.x0 - a_.x1 > SEG_GAP:
                    segs.append(cur_s)
                    cur_s = []
                cur_s.append(b_)
            segs.append(cur_s)
            seg_rows = [{"x0": min(x.x0 for x in sg), "x1": max(x.x1 for x in sg), "lines": [x.i for x in sg],
                         "text": " ".join(x.text.strip() for x in sg if x.text.strip())} for sg in segs] if len(segs) > 1 else []
            for sg in seg_rows:
                sg["key"] = key(sg["text"])
            rows.append({"r": r, "page": p, "lines": [ln.i for ln in g], "text": text, "key": key(text),
                         "x0": min(ln.x0 for ln in g), "x1": max(ln.x1 for ln in g), "y0": g[0].y0,
                         "size": max(ln.size for ln in g), "segs": seg_rows})
            for ln in g:
                row_of[ln.i] = r
    return rows, row_of


def rows_record(ext) -> dict:
    """The numbers the scorer needs from an extraction (no text): where each line starts in the extraction text,
    which printed row each line is on, and each row's page."""
    rows, row_of = rows_of(ext)
    return {"line_starts": [ln.start for ln in ext.lines], "line_row": row_of, "row_page": [r["page"] for r in rows]}


def load_outputs(path: Path) -> dict[str, dict]:
    """Saved outputs of one arm: a .jsonl file (one document per line) or a folder of <doc id>.json files."""
    path = Path(path)
    if path.is_dir():
        return {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted(path.glob("*.json"))}
    out = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                obj = json.loads(line)
                out[obj["doc"]] = obj
    return out


def write_jsonl(path: Path, objs: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for o in objs:
            f.write(json.dumps(o, ensure_ascii=False, separators=(",", ":")) + "\n")
