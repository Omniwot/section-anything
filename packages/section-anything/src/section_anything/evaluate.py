"""Score proposed sections against a gold annotation.

Gold files list headings as {"level", "title", "page"}; title includes any
numbering ("2.3 Cell Cycle"). A predicted section matches a gold heading when
its title (number + title) is ≥85% similar after normalization and it starts
within ±1 page (when either side has no page, as for a Docling document
without pages, the title alone decides). Each gold heading matches at most
one prediction.

Metrics: precision, recall, F1, and level agreement — the share of
consecutive matched pairs whose relative depth (deeper / same / shallower)
agrees with gold, which compares hierarchies without assuming both sides
number their levels the same way.

`score_sections` is a stricter, per-section report for answer keys that also give each section's parent path and
page span: for every gold section, whether it was found, whether its parent path is right and whether its first
and last page are right, plus the predicted sections that match no gold section.
"""

from __future__ import annotations

from rapidfuzz import fuzz

from section_anything.markers import canon

THRESHOLD = 85.0


def _sim(a: str, b: str) -> float:
    a, b = canon(a).replace(" ", ""), canon(b).replace(" ", "")
    if not a or not b:
        return 0.0
    score = fuzz.ratio(a, b)
    short, long_ = sorted((a, b), key=len)
    if len(short) >= 0.5 * len(long_):
        score = max(score, fuzz.partial_ratio(a, b))
    return score


def score(gold: list[dict], sections: list[dict]) -> dict:
    pred = [
        {"title": f"{s.get('number', '')} {s['title']}".strip(), "level": s["level"], "page": s["page_start"]}
        for s in sections
        if "front_matter" not in s.get("flags", [])  # a container, not a heading
    ]
    cands = []
    for gi, g in enumerate(gold):
        for pj, p in enumerate(pred):
            # A page is None on one side or both (a Docling document without pages): the title alone decides.
            off = 0 if p["page"] is None or g["page"] is None else abs(p["page"] - g["page"])
            if off <= 1:
                s = _sim(g["title"], p["title"])
                if s >= THRESHOLD:
                    cands.append((s, -off, gi, pj))
    pairs: dict[int, int] = {}
    used: set[int] = set()
    for _s, _d, gi, pj in sorted(cands, reverse=True):
        if gi not in pairs and pj not in used:
            pairs[gi] = pj
            used.add(pj)
    precision = len(used) / len(pred) if pred else 0.0
    recall = len(pairs) / len(gold) if gold else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0

    order = sorted(pairs)
    agree = total = 0
    for a, b in zip(order, order[1:], strict=False):
        g = (gold[b]["level"] > gold[a]["level"]) - (gold[b]["level"] < gold[a]["level"])
        p = (pred[pairs[b]]["level"] > pred[pairs[a]]["level"]) - (pred[pairs[b]]["level"] < pred[pairs[a]]["level"])
        agree += g == p
        total += 1
    return {
        "gold_headings": len(gold),
        "precision": round(precision, 3),
        "recall": round(recall, 3),
        "f1": round(f1, 3),
        "level_agreement": round(agree / total, 3) if total else None,
        "missed": [gold[i]["title"] for i in range(len(gold)) if i not in pairs][:50],
        "extra": [pred[j]["title"] for j in range(len(pred)) if j not in used][:50],
    }


def _same(text: str) -> str:
    return " ".join(str(text).lower().split())


def score_sections(gold: list[dict], sections: list[dict]) -> dict:
    """Per-section report against an answer key with parent paths and page spans.

    `gold` rows are {"title", "parent_path", "page_start", "page_end"}: the title as printed, with any number
    ("2.2 Lubrication"); the titles of the sections above it, outermost first; and the first and last page of the
    section's own text (its heading up to the line before the next heading of any level). `sections` are a result's
    sections (`tree.sections`), which carry `heading_path`.

    For each gold section:
    - found: a predicted section has the same number and title (letter case and spacing aside). When several do, the
      one that starts on the gold first page is taken, otherwise the first; each prediction is used once.
    - parent_path_right: its `heading_path` without its own title equals the gold parent path.
    - page_span_right: its `page_start` and `page_end` both equal the gold pages.

    A predicted section that is no gold section's match is a false section (the "Front matter" container is left
    out). Titles must be equal, so this suits answer keys written for the exact documents scored; `score` matches
    titles loosely and allows a page of slack.
    """
    preds = [s for s in sections if "front_matter" not in s.get("flags", [])]
    heads = [_same(f"{s.get('number') or ''} {s['title']}") for s in preds]
    used: set[int] = set()
    rows = []
    for g in gold:
        hits = [k for k, h in enumerate(heads) if h == _same(g["title"]) and k not in used]
        k = next((k for k in hits if preds[k]["page_start"] == g["page_start"]), hits[0] if hits else None)
        row = {"title": g["title"], "found": k is not None, "parent_path_right": False, "page_span_right": False,
               "predicted": None}
        if k is not None:
            used.add(k)
            s = preds[k]
            parents = list(s.get("heading_path") or [])[:-1]
            row["parent_path_right"] = [_same(t) for t in parents] == [_same(t) for t in g["parent_path"]]
            row["page_span_right"] = (s["page_start"], s["page_end"]) == (g["page_start"], g["page_end"])
            row["predicted"] = {"parent_path": parents, "page_start": s["page_start"], "page_end": s["page_end"]}
        rows.append(row)
    false = [
        {"title": f"{s.get('number') or ''} {s['title']}".strip(), "level": s["level"], "page_start": s["page_start"],
         "page_end": s["page_end"], "parent_path": list(s.get("heading_path") or [])[:-1]}
        for k, s in enumerate(preds) if k not in used
    ]
    return {
        "gold_sections": len(rows),
        "found": sum(r["found"] for r in rows),
        "parent_path_right": sum(r["parent_path_right"] for r in rows),
        "page_span_right": sum(r["page_span_right"] for r in rows),
        "false_sections": false,
        "sections": rows,
    }
