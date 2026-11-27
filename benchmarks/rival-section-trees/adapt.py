"""Adapter: put each section another tool reports (a title and a page) on a printed row of that page, so that the
scorer can compare it with the answer key. Section Anything's own sections carry character offsets and need no
adapter; this step adds error for the other tools only (see README, "Caveats").

    python adapt.py --pdfs PDF_DIR                        # every arm in outputs/raw/ -> outputs/mapped/
    python adapt.py --pdfs PDF_DIR --arms pdfstructx --raw runs --mapped my-mapped

Needs `section-anything==0.1.12` and `rapidfuzz` (requirements/section-anything.txt): the rows come from Section
Anything's text extraction of the PDF, and page furniture (running headers and footers) from its
`structure.furniture_of`. The rule was frozen before any tool's output was scored:

  k = key(title). Candidates on the tool's page, best rank first:
    0  a row, a column segment of a row, or 2-4 consecutive rows joined, whose key equals k
    1  k starts with the row's key (first row of a longer title; row key >= 6 chars), or the key of the row, of a
       column segment or of 2-4 joined rows starts or ends with k (the title plus a number, a label row or a side
       note; k >= 6 chars); for a shorter k (a bare number "3.2.2", "Data"): the title's words are the first or the
       last words of the row or of a column segment
    2  fuzzy ratio(k, key of 1-4 joined rows) >= 90 with lengths within 15% (k >= 6 chars)
  Among candidates of the best rank: rows that are not page furniture first, then the first row after the previous
  section's row, else the first on the page.
  No candidate on the page -> the same test on the page before and the page after.
  Still none -> "page_top": the first non-furniture row of the tool's page (the tools give a page, not a position, and
  a bookmark title often differs from the printed heading). Kept in the primary analysis, dropped in the "textonly"
  sensitivity analysis. A section with no page or a page outside the document is unmapped (dropped, counted).
  oracle=True (sensitivity analysis, the only place the adapter reads the answer key): among the best-rank
  candidates a row inside a key section's start block is preferred, and a page_top section goes to the first key
  start row of its page if there is one. An upper bound for the tool.

PageIndex's synthetic nodes (a parent's "(intro)" node, the "Preface" node for pages before the first heading, the
one-node-per-page fallback) are not sections; they are left out and counted.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # this folder, also under python -I
import common as C  # noqa: E402

RIVALS = ("pageindex-raw-nobm", "pageindex-merge-nobm", "pdfstructx", "sectionminer-heur",
          "pageindex-raw-bm", "pageindex-merge-bm", "nodechunker-bm")


class Mapper:
    def __init__(self, ext, key=None):
        from section_anything.structure import furniture_of

        self.ext = ext
        self.rows, self.row_of = C.rows_of(ext)
        self.by_page: dict[int, list[int]] = {}
        for r in self.rows:
            self.by_page.setdefault(r["page"], []).append(r["r"])
        furn = furniture_of(ext)
        self.furn_rows = {r["r"] for r in self.rows if all(i in furn for i in r["lines"])}
        self.key_rows: set[int] = set()
        self.key_start_rows: set[int] = set()
        if key is not None:
            for s in key["sections"]:
                if s["anchor"]:
                    self.key_rows |= set(range(s["anchor"]["row"], s["anchor"]["row_end"] + 1))
                    self.key_start_rows.add(s["anchor"]["row"])

    @staticmethod
    def _toks(text: str) -> list[str]:
        return [t for t in (C.key(w) for w in text.split()) if t]

    def _cands(self, k: str, page: int, toks: list[str] | None = None) -> list[tuple[int, int]]:
        from rapidfuzz import fuzz

        out = []
        rs = self.by_page.get(page, [])
        long = len(k) >= 6
        for n, r in enumerate(rs):
            row = self.rows[r]
            rk = row["key"]
            if not rk:
                continue
            joined = [rk]
            for m in range(1, 4):
                if n + m < len(rs):
                    joined.append(joined[-1] + self.rows[rs[n + m]]["key"])
            if k in joined or any(sg["key"] == k for sg in row["segs"]):
                out.append((0, r))
            elif long and ((len(rk) >= 6 and k.startswith(rk)) or rk.startswith(k) or rk.endswith(k)
                           or any(sg["key"] and (sg["key"].startswith(k) or sg["key"].endswith(k)
                                                 or (len(sg["key"]) >= 6 and k.startswith(sg["key"]))) for sg in row["segs"])):
                out.append((1, r))
            elif long and any((j.startswith(k) and len(k) > len(joined[m])) or (j.endswith(k) and len(k) > len(j) - len(rk))
                              for m, j in enumerate(joined[1:])):  # the title starts in this row and runs into the next
                out.append((1, r))
            elif not long and toks and any(tt[:len(toks)] == toks or tt[-len(toks):] == toks
                                           for tt in [self._toks(row["text"])] + [self._toks(sg["text"]) for sg in row["segs"]]):
                out.append((1, r))
            elif long and any(abs(len(j) - len(k)) <= 0.15 * len(k) and fuzz.ratio(j, k) >= 90 for j in joined):
                out.append((2, r))
        return out

    def map(self, items: list[dict], oracle: bool = False) -> tuple[list[dict], dict]:
        """items: [{"title", "page" (1-based), "level"}] -> (scorer sections, stats)."""
        secs, stats, prev = [], {"n": len(items), "mapped": 0, "rank0": 0, "rank1": 0, "rank2": 0, "adjacent": 0,
                                 "page_top": 0, "unmapped": 0, "ambiguous": 0}, -1
        for it in items:
            k = C.key(it.get("title") or "")
            page = it.get("page")
            cands, adj = [], False
            if k and page is not None:
                toks = self._toks(it.get("title") or "")
                cands = self._cands(k, page, toks)
                if not cands:
                    cands, adj = self._cands(k, page - 1, toks) + self._cands(k, page + 1, toks), True
            if not cands:
                prs = self.by_page.get(page) or []
                if not prs:
                    stats["unmapped"] += 1
                    continue
                body = [r for r in prs if r not in self.furn_rows] or prs
                r = body[0]
                if oracle:
                    r = next((x for x in prs if x in self.key_start_rows), r)
                prev = r
                stats["page_top"] += 1
                secs.append({"start": self.ext.lines[self.rows[r]["lines"][0]].start, "level": int(it.get("level") or 1),
                             "flags": [], "title": (it.get("title") or "")[:C.TITLE_MAX], "page": page, "row": r, "rank": 9})
                continue
            best = min(c[0] for c in cands)
            rows = [r for rank, r in cands if rank == best]
            if len(rows) > 1:
                stats["ambiguous"] += 1

            def pref(r):
                return (0 if (oracle and r in self.key_rows) else 1 if oracle else 0,
                        r in self.furn_rows, 0 if r > prev else 1, r)
            r = min(rows, key=pref)
            prev = r
            stats["mapped"] += 1
            stats[f"rank{best}"] += 1
            stats["adjacent"] += adj
            line = self.rows[r]["lines"][0]
            secs.append({"start": self.ext.lines[line].start, "level": int(it.get("level") or 1), "flags": [],
                         "title": (it.get("title") or "")[:C.TITLE_MAX], "page": page, "row": r, "rank": best})
        return secs, stats


def pageindex_items(obj: dict) -> tuple[list[dict], dict]:
    """Flatten a PageIndex tree to sections in tree order; level = depth. Left out, and counted: the synthetic nodes
    PageIndex adds and the one-node-per-page fallback (toc_source "pages": no structure found, so no sections)."""
    res = obj.get("result") or {}
    info = {"toc_source": res.get("toc_source"), "intro_nodes": 0, "preface_node": 0, "page_nodes": 0}
    st = res.get("structure") or []
    if res.get("toc_source") in ("pages", "unreadable"):
        info["page_nodes"] = len(st)
        return [], info
    items: list[dict] = []
    if len(st) > 1 and st[0].get("title") == "Preface" and st[0].get("start_index") == 1 and not st[0].get("nodes") \
            and st[1].get("start_index", 1) > 1:
        info["preface_node"] = 1
        st = st[1:]

    def walk(nodes, depth, parent):
        for n in nodes:
            t = (n.get("title") or "").strip()
            pt = (parent.get("title") or "").strip() if parent is not None else ""
            if parent is not None and n.get("start_index") == parent.get("start_index") and \
                    t == (pt + " (intro)" if not pt.endswith(" (intro)") else pt):
                info["intro_nodes"] += 1
            elif t.endswith(" (intro)") or t == "Intro":
                info["intro_nodes"] += 1
            else:
                items.append({"title": t, "page": n.get("start_index"), "level": depth})
            walk(n.get("nodes") or [], depth + 1, n)
    walk(st, 1, None)
    return items, info


def items_of(arm: str, obj: dict) -> tuple[list[dict], dict]:
    return pageindex_items(obj) if arm.startswith("pageindex") else (obj.get("headings") or [], {})


def load_extraction(doc_id: str, pdfs: Path, cache: Path | None):
    """Section Anything's extraction of the PDF, without bookmarks (the text the answer keys are anchored to)."""
    from section_anything.extract import Extraction
    from section_anything.isolate import extract_pdf

    if cache is not None and (cache / f"{doc_id}.json").exists():
        return Extraction.load(cache / f"{doc_id}.json")
    ext = extract_pdf(pdfs / f"{doc_id}.pdf")
    ext.outline = []
    if cache is not None:
        cache.mkdir(parents=True, exist_ok=True)
        ext.save(cache / f"{doc_id}.json")
    return ext


def raw_path(raw: Path, arm: str) -> Path:
    return raw / f"{arm}.jsonl" if (raw / f"{arm}.jsonl").exists() else raw / arm


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pdfs", type=Path, required=True, help="folder with <doc id>.pdf (from fetch.py)")
    ap.add_argument("--cache", type=Path, help="optional folder to keep extractions in between runs")
    ap.add_argument("--raw", type=Path, default=C.HERE / "outputs" / "raw",
                    help="raw outputs: <arm>.jsonl or <arm>/<doc id>.json")
    ap.add_argument("--mapped", type=Path, default=C.HERE / "outputs" / "mapped", help="where <arm>.jsonl is written")
    ap.add_argument("--arms", nargs="*", default=list(RIVALS))
    ap.add_argument("--docs", nargs="*", help="only these document ids")
    a = ap.parse_args()

    raws = {arm: C.load_outputs(raw_path(a.raw, arm)) for arm in a.arms}
    out: dict[str, list[dict]] = {arm: [] for arm in a.arms}
    bad_rows = []
    for d in C.documents():
        doc = d["id"]
        if a.docs and doc not in a.docs:
            continue
        ext = load_extraction(doc, a.pdfs, a.cache)
        if C.rows_record(ext) != C.load_rows(doc):
            bad_rows.append(doc)  # your extraction differs from the one the keys are anchored to
        key = C.load_key(doc)
        mp = Mapper(ext, key)
        for arm in a.arms:
            obj = raws[arm].get(doc)
            if obj is None:
                continue
            items, info = items_of(arm, obj)
            status = "error" if obj.get("error") else "ok" if items else "no sections"
            rec = {"doc": doc, "arm": arm, "status": status, "error": obj.get("error"), "seconds": obj.get("seconds"),
                   "n_items": len(items), "info": info}
            for variant, oracle in (("primary", False), ("oracle", True)):
                secs, st = mp.map(items, oracle=oracle)
                # what the scorer reads: the character offset, the level, the row and how it was placed
                rec[variant] = [{"start": x["start"], "level": x["level"], "row": x["row"], "rank": x["rank"]} for x in secs]
                rec[f"stats_{variant}"] = st
            out[arm].append(rec)
        print(doc, "mapped", flush=True)
    order = [d["id"] for d in C.documents()]
    for arm, recs in out.items():
        dest = a.mapped / f"{arm}.jsonl"
        if a.docs and dest.exists():  # update only these documents in an existing file
            old = C.load_outputs(dest)
            old.update({r["doc"]: r for r in recs})
            recs = [old[d] for d in order if d in old]
        C.write_jsonl(dest, recs)
    if bad_rows:
        print("WARNING: these extractions differ from rows/ (scores would not be comparable):", bad_rows)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
