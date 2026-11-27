"""Score saved outputs against the answer keys and write the result tables. Standard library only; no PDFs needed.

    python score.py                                   # original run: Section Anything 0.1.10 as the baseline
    python score.py --sa 0.1.12 --out results/rerun-0.1.12

Inputs: keys/, rows/, outputs/raw/sa-<version>-free-{nobm,bm}.jsonl (Section Anything's sections, with character
offsets) and outputs/mapped/<arm>.jsonl (the other tools' sections after adapt.py).
Writes per-doc.jsonl, results.json, tables.txt and posthoc.txt into --out.

Scorer (strict). A predicted section's start is the extraction line that holds its character offset, and that line's
printed row. It matches a key section when that row is inside the key section's start block (its first printed row
through the last row of its printed heading). Matching is one to one, nearest row first, then document order.
Left out on both sides: predictions Section Anything itself flags as front matter, predictions matched to optional
key items (front matter, the document title, run-in paragraph headings in theses, ...), and unmatched predictions
that start in the front-matter zone or on a contents-title line. Everything else that does not match is a false
section. Per document: precision, recall, F1, and level agreement: over matched pairs whose key parent is none or
also matched, the share whose predicted parent (the nearest earlier prediction of a lower level that is matched) is
matched to the key parent. Means are over documents; a document with no output scores 0. Paired differences use a
bootstrap over documents (10,000 draws, seed 7), 95% interval.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from bisect import bisect_right
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # this folder, also under python -I
import common as C  # noqa: E402

RIVALS = ("pageindex-raw-nobm", "pageindex-merge-nobm", "pdfstructx", "sectionminer-heur",
          "pageindex-raw-bm", "pageindex-merge-bm", "nodechunker-bm")
BOTH_CONDITIONS = ("pdfstructx", "sectionminer-heur")  # they ignore bookmarks: one run, compared in both conditions
METRICS = ("precision", "recall", "f1")


def score_doc(key: dict, rows: dict, sections: list[dict]) -> dict:
    starts, row_of = rows["line_starts"], rows["line_row"]
    zone = C.expand(key["front_matter_lines"]) | set(key["contents_title_lines"])
    secs = key["sections"]
    items = [s for s in secs if s["anchor"]]
    blocks: dict[int, set[int]] = {}
    start_row: dict[int, int] = {}
    for s in items:
        a = s["anchor"]
        blocks[s["k"]] = set(range(a["row"], a["row_end"] + 1))
        start_row[s["k"]] = a["row"]
    row_items: dict[int, list[int]] = {}
    for k, b in blocks.items():
        for r in b:
            row_items.setdefault(r, []).append(k)
    preds = []
    for j, s in enumerate(sections):
        if "front_matter" in (s.get("flags") or []):
            continue
        li = max(0, bisect_right(starts, int(s.get("start", 0))) - 1)
        preds.append({"j": j, "line": li, "row": row_of[li], "level": s.get("level", 1)})
    cands = []
    for p in preds:
        for k in row_items.get(p["row"], []):
            cands.append((abs(p["row"] - start_row[k]), k, p["j"]))
    cands.sort()
    p_of_k: dict[int, int] = {}
    k_of_p: dict[int, int] = {}
    for _d, k, j in cands:
        if k not in p_of_k and j not in k_of_p:
            p_of_k[k], k_of_p[j] = j, k
    optional = {s["k"] for s in secs if s["optional"]}
    scored_items = [s["k"] for s in items if not s["optional"]]
    ignored = set()
    for p in preds:
        k = k_of_p.get(p["j"])
        if k is not None and k in optional:
            ignored.add(p["j"])
        elif k is None and p["line"] in zone:
            ignored.add(p["j"])
    counted = [p for p in preds if p["j"] not in ignored]
    tp = sum(1 for p in counted if p["j"] in k_of_p)
    n_key = len(scored_items)
    prec = tp / len(counted) if counted else 0.0
    rec = tp / n_key if n_key else 0.0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    # level agreement (tree agreement)
    by_k = {s["k"]: s for s in secs}
    anchored_scored = set(scored_items)

    def key_parent(k: int):
        q = by_k[k]["parent"]
        while q is not None and q not in anchored_scored:
            q = by_k[q]["parent"]
        return q

    stack: list[dict] = []
    pred_parent: dict[int, int | None] = {}
    for p in preds:
        while stack and stack[-1]["level"] >= p["level"]:
            stack.pop()
        pred_parent[p["j"]] = stack[-1]["j"] if stack else None
        stack.append(p)

    def eff_pred_parent(j: int):
        q = pred_parent.get(j)
        while q is not None and not (q in k_of_p and k_of_p[q] in anchored_scored):
            q = pred_parent.get(q)
        return q

    agree = total = 0
    for k, j in p_of_k.items():
        if k not in anchored_scored:
            continue
        kp = key_parent(k)
        if kp is not None and kp not in p_of_k:
            continue
        total += 1
        pp = eff_pred_parent(j)
        if (kp is None and pp is None) or (kp is not None and pp is not None and k_of_p.get(pp) == kp):
            agree += 1
    return {"n_key": n_key, "n_pred": len(counted), "n_ignored": len(ignored), "tp": tp,
            "precision": round(prec, 4), "recall": round(rec, 4), "f1": round(f1, 4),
            "tree_agree": agree, "tree_total": total}


def boot(diffs, n=10_000, seed=7):
    rng = random.Random(seed)
    m = sum(diffs) / len(diffs)
    means = sorted(sum(rng.choice(diffs) for _ in diffs) / len(diffs) for _ in range(n))
    return m, means[int(0.025 * n)], means[int(0.975 * n) - 1]


def tree_rate(r):
    return r["tree_agree"] / r["tree_total"] if r["tree_total"] else None


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sa", default="0.1.10", help="Section Anything version whose Free outputs are the baseline")
    ap.add_argument("--others", nargs="*", default=[], help="more Section Anything versions to list beside it")
    ap.add_argument("--outputs", type=Path, default=C.HERE / "outputs")
    ap.add_argument("--out", type=Path, default=C.HERE / "results" / "original")
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)

    docs = C.documents()
    DOCS = [d["id"] for d in docs]
    fam = {d["id"]: d["family"] for d in docs}
    SA = (f"sa-{a.sa}-free-nobm", f"sa-{a.sa}-free-bm")
    OTHER_SA = tuple(f"sa-{v}-free-{c}" for v in a.others for c in ("nobm", "bm"))
    BASE = {arm: SA[1] if arm.endswith("-bm") else SA[0] for arm in RIVALS + OTHER_SA}
    raw = {arm: C.load_outputs(a.outputs / "raw" / f"{arm}.jsonl") for arm in SA + OTHER_SA}
    mapped = {arm: C.load_outputs(a.outputs / "mapped" / f"{arm}.jsonl") for arm in RIVALS}

    rows = []
    for doc in DOCS:
        key, rr = C.load_key(doc), C.load_rows(doc)
        assert key["complete"], doc
        empty = score_doc(key, rr, [])
        for arm in SA + OTHER_SA + RIVALS:
            base = {"doc": doc, "family": fam[doc], "arm": arm}
            if arm in raw:
                obj = raw[arm].get(doc)
                if obj is None:
                    rows.append(base | {"variant": "primary", "status": "not run"})
                    continue
                secs = obj["sections"]
                rows.append(base | {"variant": "primary", "status": "ok", "seconds": obj.get("seconds")} | score_doc(key, rr, secs))
                noflag = [dict(s, flags=[f for f in s.get("flags") or [] if f != "front_matter"]) for s in secs]
                rows.append(base | {"variant": "noselfflag", "status": "ok"} | score_doc(key, rr, noflag))
                continue
            obj = mapped[arm].get(doc)
            if obj is None:
                rows.append(base | {"variant": "primary", "status": "not run"})
                continue
            extra = {"status": obj["status"], "n_items": obj["n_items"]}
            for variant in ("primary", "oracle"):
                secs, st = obj[variant], obj[f"stats_{variant}"]
                sc = score_doc(key, rr, secs) if secs else empty
                rows.append(base | {"variant": variant, "seconds": obj.get("seconds")} | extra |
                            {"unmapped": st["unmapped"], "page_top": st["page_top"]} | sc)
                if variant == "primary":
                    text_only = [s for s in secs if s["rank"] != 9]
                    rows.append(base | {"variant": "textonly"} | extra | {"unmapped": st["unmapped"], "page_top": st["page_top"]} |
                                (score_doc(key, rr, text_only) if text_only else empty))

    C.write_jsonl(a.out / "per-doc.jsonl", rows)
    get = {(r["arm"], r["variant"], r["doc"]): r for r in rows if r.get("status") != "not run"}

    def summarize(arm, variant, ds):
        rs = [get[(arm, variant, d)] for d in ds if (arm, variant, d) in get]
        if not rs:
            return None
        out = {"n": len(rs), "with_output": sum(1 for r in rs if r["n_pred"] > 0)}
        for m in METRICS:
            out[m] = round(sum(r[m] for r in rs) / len(rs), 4)
        tr = [tree_rate(r) for r in rs if tree_rate(r) is not None]
        out["level_agree_mean"] = round(sum(tr) / len(tr), 4) if tr else None
        out["level_agree_n"] = len(tr)
        ag, t = sum(r["tree_agree"] for r in rs), sum(r["tree_total"] for r in rs)
        out["level_agree_pooled"] = [ag, t, round(ag / t, 4) if t else None]
        tp, npred, nkey = sum(r["tp"] for r in rs), sum(r["n_pred"] for r in rs), sum(r["n_key"] for r in rs)
        out["pooled"] = {"tp": tp, "n_pred": npred, "n_key": nkey, "precision": round(tp / npred, 4) if npred else 0.0,
                         "recall": round(tp / nkey, 4)}
        return out

    def paired(arm, variant, base, base_variant, ds):
        ds = [d for d in ds if (arm, variant, d) in get and (base, base_variant, d) in get]
        if not ds:
            return None
        out = {"n": len(ds)}
        for m in METRICS:
            diffs = [get[(arm, variant, d)][m] - get[(base, base_variant, d)][m] for d in ds]
            mean, lo, hi = boot(diffs)
            out[m] = {"diff": round(mean, 4), "ci": [round(lo, 4), round(hi, 4)],
                      "tool_higher_same_lower": [sum(x > 0 for x in diffs), sum(x == 0 for x in diffs), sum(x < 0 for x in diffs)]}
        td = [(tree_rate(get[(arm, variant, d)]), tree_rate(get[(base, base_variant, d)])) for d in ds]
        diffs = [x - y for x, y in td if x is not None and y is not None]
        if diffs:
            mean, lo, hi = boot(diffs)
            out["level_agree"] = {"n": len(diffs), "diff": round(mean, 4), "ci": [round(lo, 4), round(hi, 4)],
                                  "tool_higher_same_lower": [sum(x > 0 for x in diffs), sum(x == 0 for x in diffs), sum(x < 0 for x in diffs)]}
        return out

    groups = {"all": DOCS} | {f: [d for d in DOCS if fam[d] == f] for f in C.FAMILIES}
    res = {"section_anything_baseline": a.sa, "docs": len(DOCS), "summary": {}, "paired_vs_free": {}, "mapping_totals": {}}
    for arm in SA + OTHER_SA + RIVALS:
        for variant in ("primary", "oracle", "textonly", "noselfflag"):
            for g, ds in groups.items():
                s = summarize(arm, variant, ds)
                if s:
                    res["summary"][f"{arm}/{variant}/{g}"] = s
    for arm in RIVALS + OTHER_SA:
        pairs = [BASE[arm]] + ([SA[1]] if arm in BOTH_CONDITIONS else [])
        variants = (("primary", "primary"),) if arm in OTHER_SA else \
            (("primary", "primary"), ("oracle", "primary"), ("textonly", "primary"), ("primary", "noselfflag"))
        for base in pairs:
            for variant, bv in variants:
                for g, ds in groups.items():
                    pz = paired(arm, variant, base, bv, ds)
                    if pz:
                        res["paired_vs_free"][f"{arm}/{variant} - {base}/{bv}/{g}"] = pz
        if arm in mapped:
            ms = [o["stats_primary"] | {"error": o.get("error")} for o in mapped[arm].values()]
            res["mapping_totals"][arm] = {k: sum(m[k] for m in ms) for k in ("n", "mapped", "rank0", "rank1", "rank2", "adjacent", "page_top", "unmapped", "ambiguous")} | \
                {"docs": len(ms), "docs_error": sum(1 for m in ms if m.get("error")), "docs_no_sections": sum(1 for m in ms if m["n"] == 0)}
    (a.out / "results.json").write_text(json.dumps(res, indent=1) + "\n")

    L = [f"Section Anything baseline: {a.sa} (Free). Strict section scorer, keys/ ({len(DOCS)} documents)."]

    def fmt(x):
        return "  n/a" if x is None else f"{x:.3f}"
    for g in groups:
        L.append(f"\n== {g} (primary variant; means over documents; a document with no output scores 0) ==")
        L.append(f"{'arm':24s} {'n':>3s} {'out':>3s} {'P':>6s} {'R':>6s} {'F1':>6s} {'level':>6s} {'(n)':>4s} {'pooled P':>8s} {'pooled R':>8s}")
        for arm in SA + OTHER_SA + RIVALS:
            s = res["summary"].get(f"{arm}/primary/{g}")
            if s:
                L.append(f"{arm:24s} {s['n']:3d} {s['with_output']:3d} {s['precision']:6.3f} {s['recall']:6.3f} {s['f1']:6.3f} "
                         f"{fmt(s['level_agree_mean']):>6s} {s['level_agree_n']:4d} {s['pooled']['precision']:8.3f} {s['pooled']['recall']:8.3f}")
    L.append("\n== paired, arm minus Section Anything Free (bootstrap over documents, 10,000 draws, seed 7; 95% CI; higher/same/lower) ==")
    for k, pz in res["paired_vs_free"].items():
        parts = [f"{m} {pz[m]['diff']:+.3f} ({pz[m]['ci'][0]:+.3f}, {pz[m]['ci'][1]:+.3f}) {'/'.join(map(str, pz[m]['tool_higher_same_lower']))}" for m in METRICS]
        if "level_agree" in pz:
            la = pz["level_agree"]
            parts.append(f"level {la['diff']:+.3f} ({la['ci'][0]:+.3f}, {la['ci'][1]:+.3f}) n={la['n']}")
        L.append(f"{k} [n={pz['n']}]: " + "; ".join(parts))
    L.append("\n== mapping (primary) ==")
    for arm, m in res["mapping_totals"].items():
        L.append(f"{arm}: {m}")
    (a.out / "tables.txt").write_text("\n".join(L) + "\n")

    # Post hoc (not in the pre-registration): condition B on the 28 documents whose PDF has bookmarks; sections
    # listed and matched.
    P = ["POST HOC 1: condition B, the documents whose PDF has bookmarks; arm minus Free with bookmarks"]
    bm = {d["id"]: d["bookmarks"] for d in docs}
    ds = [d for d in DOCS if bm[d] > 0]
    for label, sub in ((f"{len(ds)} with bookmarks", ds),) + tuple((f, [d for d in ds if fam[d] == f]) for f in C.FAMILIES[1:]):
        b = [get[(SA[1], "primary", d)] for d in sub]
        P.append(f" {label} n={len(sub)}: Free bm  P {sum(x['precision'] for x in b)/len(b):.3f} R {sum(x['recall'] for x in b)/len(b):.3f} "
                 f"F1 {sum(x['f1'] for x in b)/len(b):.3f} level {sum(tree_rate(x) for x in b)/len(b):.3f}")
        for arm in ("nodechunker-bm", "pageindex-raw-bm", "pageindex-merge-bm", "pdfstructx", "sectionminer-heur") + OTHER_SA[1::2]:
            if (arm, "primary", sub[0]) not in get:
                continue
            x_ = [get[(arm, "primary", d)] for d in sub]
            s = f"   {arm:20s} P {sum(x['precision'] for x in x_)/len(x_):.3f} R {sum(x['recall'] for x in x_)/len(x_):.3f} F1 {sum(x['f1'] for x in x_)/len(x_):.3f}"
            for m in METRICS:
                diffs = [x[m] - y[m] for x, y in zip(x_, b)]
                mm, lo, hi = boot(diffs)
                s += f" | d{m} {mm:+.3f} ({lo:+.3f}, {hi:+.3f}) {sum(v > 0 for v in diffs)}/{sum(v == 0 for v in diffs)}/{sum(v < 0 for v in diffs)}"
            td = [tree_rate(x) - tree_rate(y) for x, y in zip(x_, b) if tree_rate(x) is not None and tree_rate(y) is not None]
            if td:
                mm, lo, hi = boot(td)
                s += f" | dlevel {mm:+.3f} ({lo:+.3f}, {hi:+.3f}) n={len(td)}"
            P.append(s)
    P.append(f"\nPOST HOC 2: sections listed and matched (pooled over {len(DOCS)} documents; key sections "
             f"{sum(get[(SA[0], 'primary', d)]['n_key'] for d in DOCS)})")
    for arm in SA + OTHER_SA + RIVALS:
        rs = [get[(arm, "primary", d)] for d in DOCS if (arm, "primary", d) in get]
        P.append(f"   {arm:24s} counted predictions {sum(r['n_pred'] for r in rs):5d}, matched {sum(r['tp'] for r in rs):5d}, "
                 f"ignored (front matter / contents / optional) {sum(r['n_ignored'] for r in rs):5d}")
    (a.out / "posthoc.txt").write_text("\n".join(P) + "\n")
    print("\n".join(L[:14]))
    print(f"\nwritten: {a.out}/tables.txt, results.json, per-doc.jsonl, posthoc.txt")


if __name__ == "__main__":
    main()
