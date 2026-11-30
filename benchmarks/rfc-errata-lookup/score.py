"""Score the RFC errata lookup benchmark from the saved outputs. Standard library only; no PDFs, trees or models needed.

    python score.py                 # tables to stdout, results/tables.txt and results/results.json
    python score.py --misses        # also list L's misses on the headline set

Inputs (this folder): targets.jsonl (labels; for each gold section the number Section Anything reports for it and its
tree title, from the version that built the trees: 0.1.15rc1 here, 0.1.14 in runs/0.1.14/) and outputs/<arm>.jsonl
for whichever of L, N0, B0, S9 and S9g are present.
(a) right section: exactly one section returned and it is the gold one. (b) HEADLINE: (a) and the section's number and
title as printed (the number Section Anything reports for the gold section, the same for every arm). Per family: Wilson
95% on targets; cluster bootstrap over RFCs (primary): 10,000 draws, seed 7, percentile 95%; paired differences on the
same draws. Same rules as the pre-registered scorer of the published run (README.md, Answer key)."""
import collections
import json
import math
import os
import random
import re
import sys
import unicodedata

W = os.path.dirname(os.path.abspath(__file__))
B, SEED = 10000, 7
ARMS = ("L", "N0", "B0", "S9", "S9g")


def norm(s):
    s = unicodedata.normalize("NFKC", s or "").lower()
    s = re.sub(r"[^\w\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


LABELW = r"^(article|art|regulation|reg|rule|section|s|paragraph|para|part|chapter|annex|schedule|appendix|§)\s+"


def norm_num(s):
    s = norm(s)
    s = re.sub(LABELW, "", s)
    return re.sub(r"\s+", "", s)


def wilson(k, n, z=1.96):
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (max(0.0, (c - h) / d), min(1.0, (c + h) / d))


labels = [json.loads(l) for l in open(os.path.join(W, "targets.jsonl"))]
arms = {}
for a in ARMS:
    p = os.path.join(W, "outputs", f"{a}.jsonl")
    if os.path.exists(p):
        arms[a] = {r["row"]: r for r in (json.loads(l) for l in open(p))}


def reported(l, i):
    return l["gold_reported_number"] or ""  # (b) is only ever read at the gold section


def title_wo(l, i, num):
    nt, nn = norm(l["tree_title"]), norm(num)
    return nt[len(nn):].strip() if nn and nt.startswith(nn) else nt


def a_ok(l, r):
    return r is not None and r.get("pred") is not None and r["pred"] == l["gold"]


def b_ok(l, r):
    if not a_ok(l, r):
        return False
    i = l["gold"]
    num = reported(l, i)
    return norm_num(num) == norm_num(l["printed_number"]) and norm(l["printed_title"]) == title_wo(l, i, num)


def heading_ok(l):
    """The gold section's reported number and tree title equal the printed ones (what (b) needs beyond (a))."""
    return b_ok(l, {"pred": l["gold"]})


def draws_for(rows):
    rfcs = sorted({l["rfc"] for l in rows})
    rng = random.Random(SEED)
    return rfcs, [[rng.randrange(len(rfcs)) for _ in rfcs] for _ in range(B)]


def boot(rows, ys_list, rfcs, draws):
    """ys_list: list of per-row value lists (0/1 or differences). Returns [(lo, hi)] per list, percentile 95%."""
    pos = {r: k for k, r in enumerate(rfcs)}
    n_c = [0] * len(rfcs)
    for l in rows:
        n_c[pos[l["rfc"]]] += 1
    out = []
    for ys in ys_list:
        s_c = [0.0] * len(rfcs)
        for l, y in zip(rows, ys):
            s_c[pos[l["rfc"]]] += y
        vals = []
        for d in draws:
            num = sum(s_c[k] for k in d)
            den = sum(n_c[k] for k in d)
            vals.append(num / den if den else float("nan"))
        vals.sort()
        out.append((vals[int(0.025 * B)], vals[int(0.975 * B) - 1]))
    return out


def icc_anova(groups):
    groups = [g for g in groups if g]
    N, k = sum(len(g) for g in groups), len(groups)
    if k < 2 or N <= k:
        return float("nan")
    grand = sum(sum(g) for g in groups) / N
    ssb = sum(len(g) * (sum(g) / len(g) - grand) ** 2 for g in groups)
    ssw = sum(sum((x - sum(g) / len(g)) ** 2 for x in g) for g in groups)
    msb, msw = ssb / (k - 1), ssw / (N - k)
    n0 = (N - sum(len(g) ** 2 for g in groups) / N) / (k - 1)
    den = msb + (n0 - 1) * msw
    return (msb - msw) / den if den else float("nan")


def fmt(x):
    return f"{x:.3f}"


report = {"families": {}}
out_lines = []


def P(*a):
    s = " ".join(str(x) for x in a)
    out_lines.append(s)
    print(s)


def score_set(rows, title, primary):
    rfcs, draws = draws_for(rows)
    res = {"n": len(rows), "rfcs": len(rfcs), "arms": {}, "diffs": {}}
    P(f"\n== {title}: n={len(rows)} targets on {len(rfcs)} RFCs ==")
    P(f"{'arm':4} {'(a)':>6} {'Wilson':>16} {'cluster boot':>16} {'(b)':>6} {'Wilson':>16} {'cluster boot':>16} {'answered':>8}")
    present = [a for a in arms if all(l["row"] in arms[a] for l in rows)]
    ya = {a: [int(a_ok(l, arms[a].get(l["row"]))) for l in rows] for a in present}
    yb = {a: [int(b_ok(l, arms[a].get(l["row"]))) for l in rows] for a in present}
    for a in present:
        n = len(rows)
        ka, kb = sum(ya[a]), sum(yb[a])
        (bal, bah), (bbl, bbh) = boot(rows, [ya[a], yb[a]], rfcs, draws)
        wa, wb = wilson(ka, n), wilson(kb, n)
        ans = sum(1 for l in rows if arms[a][l["row"]].get("pred") is not None) / n
        P(f"{a:4} {ka/n:6.3f} [{wa[0]:.3f}, {wa[1]:.3f}] [{bal:.3f}, {bah:.3f}] {kb/n:6.3f} [{wb[0]:.3f}, {wb[1]:.3f}] [{bbl:.3f}, {bbh:.3f}] {ans:8.3f}")
        res["arms"][a] = {"a": ka / n, "a_k": ka, "a_wilson": wa, "a_boot": (bal, bah), "b": kb / n, "b_k": kb, "b_wilson": wb,
                          "b_boot": (bbl, bbh), "answered": ans}
    for x, y in (("L", "B0"), ("L", "S9g"), ("L", "N0"), ("L", "S9"), ("B0", "N0")):
        if x in present and y in present:
            for m, Y in (("(a)", ya), ("(b)", yb)):
                d = [p - q for p, q in zip(Y[x], Y[y])]
                (lo, hi), = boot(rows, [d], rfcs, draws)
                pt = sum(d) / len(d)
                better = sum(1 for v in d if v > 0)
                worse = sum(1 for v in d if v < 0)
                P(f"{x} - {y} on {m}: {pt:+.3f}  cluster 95% [{lo:+.3f}, {hi:+.3f}]  rows {x} right/{y} wrong {better}, reverse {worse}")
                res["diffs"][f"{x}-{y}{m}"] = {"point": pt, "boot": (lo, hi), "x_only": better, "y_only": worse}
    if primary and "L" in present and "B0" in present:
        kb = res["arms"]["L"]["b"]
        lo = res["arms"]["L"]["b_boot"][0]
        dlo = res["diffs"]["L-B0(b)"]["boot"][0]
        verdict = "PASS" if kb >= 0.90 and lo >= 0.85 and dlo > -0.03 else "FAIL"
        P(f"PASS check: L (b)={kb:.3f} (>=0.90? {kb >= 0.90}); cluster lower={lo:.3f} (>=0.85? {lo >= 0.85}); "
          f"Wilson lower={res['arms']['L']['b_wilson'][0]:.3f}; L-B0 (b) cluster lower={dlo:+.3f} (>-0.03? {dlo > -0.03}) => {verdict}")
        res["verdict"] = verdict
    if "L" in present:
        g = collections.defaultdict(list)
        for l, y in zip(rows, yb["L"]):
            g[l["rfc"]].append(y)
        icc = icc_anova(list(g.values()))
        m = len(rows) / max(1, len(g))
        deff = 1 + (m - 1) * icc if icc == icc else float("nan")
        P(f"ICC of L (b) between RFCs: {icc:.3f}; mean targets per RFC {m:.2f}; design effect {deff:.2f}; effective n {len(rows)/deff:.0f}")
        res["icc_L_b"] = icc
        res["design_effect"] = deff
    return res


fams = sorted({l["family"] for l in labels})
for fam in fams:
    F = [l for l in labels if l["family"] == fam]
    gold = [l for l in F if l["label"] == "gold"]
    fr = {"labels": dict(collections.Counter(l["label"] for l in F))}
    P(f"\n######## family {fam}: {len(F)} selected targets; labels {fr['labels']}")
    fr["headline"] = score_set(gold, f"family {fam}, headline set (gold)", True)
    sec = [l for l in F if l["label"] in ("gold", "gold_unverified")]
    fr["secondary"] = score_set(sec, f"family {fam}, secondary set (gold + gold_unverified)", False)
    # coverage and end to end
    nm = sum(1 for l in F if l["label"] == "missingtree")
    nmu = sum(1 for l in F if l["label"] == "missingtree_unverified")
    ng, ngu = len(gold), sum(1 for l in F if l["label"] == "gold_unverified")
    cov = ng / (ng + nm) if ng + nm else float("nan")
    cov2 = (ng + ngu) / (ng + ngu + nm + nmu) if ng + ngu + nm + nmu else float("nan")
    P(f"tree coverage (verified): {ng}/{ng + nm} = {cov:.3f}, Wilson [{wilson(ng, ng + nm)[0]:.3f}, {wilson(ng, ng + nm)[1]:.3f}]; "
      f"with unverifiable: {ng + ngu}/{ng + ngu + nm + nmu} = {cov2:.3f}")
    fr["coverage"] = {"verified": [ng, ng + nm, cov], "with_unverified": [ng + ngu, ng + ngu + nm + nmu, cov2]}
    if "L" in arms:
        e2e = [l for l in F if l["label"] in ("gold", "missingtree")]
        ys = [int(l["label"] == "gold" and b_ok(l, arms["L"].get(l["row"]))) for l in e2e]
        rfcs, draws = draws_for(e2e)
        (lo, hi), = boot(e2e, [ys], rfcs, draws)
        k = sum(ys)
        P(f"end to end, L (b) over gold + missingtree: {k}/{len(e2e)} = {k/len(e2e):.3f}, Wilson [{wilson(k, len(e2e))[0]:.3f}, "
          f"{wilson(k, len(e2e))[1]:.3f}], cluster [{lo:.3f}, {hi:.3f}]")
        fr["end_to_end_L_b"] = {"k": k, "n": len(e2e), "boot": (lo, hi)}
        # gold headings whose reported number and title are as printed
        hk = sum(heading_ok(l) for l in gold)
        P(f"gold sections whose reported number + tree title are as printed: {hk}/{len(gold)}")
        fr["heading_as_printed"] = [hk, len(gold)]
        # by form and depth
        P("by target form and depth (headline set): L (a), L (b), B0 (b), N0 (b)")
        groups = collections.defaultdict(list)
        for l in gold:
            form = "appendix" if l["target"][0].isalpha() else "number"
            groups[(form, min(l["target"].count(".") + 1, 4))].append(l)
        for k2 in sorted(groups):
            rows = groups[k2]
            s = f"  {k2[0]:8} depth {k2[1]}{'+' if k2[1] == 4 else ' '} n={len(rows):4}"
            for a, fn in (("L", a_ok), ("L", b_ok), ("B0", b_ok), ("N0", b_ok)):
                if a in arms and all(l["row"] in arms[a] for l in rows):
                    s += f"  {a}{'(a)' if fn is a_ok else '(b)'}={sum(fn(l, arms[a][l['row']]) for l in rows)/len(rows):.3f}"
            P(s)
        st = collections.Counter(arms["L"][l["row"]]["step"] for l in gold)
        sr = collections.Counter(arms["L"][l["row"]]["step"] for l in gold if b_ok(l, arms["L"][l["row"]]))
        P("L steps on the headline set:", {s: f"{st[s]} ({sr[s]/st[s]:.2f} right on (b))" for s in st})
        fr["L_steps"] = {s: [st[s], sr[s]] for s in st}
        allrows = [l for l in F]
        for a in ("L", "N0"):
            if a in arms:
                ans = sum(1 for l in allrows if (arms[a].get(l["row"]) or {}).get("pred") is not None)
                P(f"answer rate on all {len(allrows)} selected targets, {a}: {ans/len(allrows):.3f}")
    report["families"][fam] = fr

# overall (equal family weights, no bar)
if all("L" in report["families"][f]["headline"]["arms"] for f in fams):
    m = sum(report["families"][f]["headline"]["arms"]["L"]["b"] for f in fams) / len(fams)
    P(f"\noverall, unweighted mean of the families' L (b): {m:.3f} (no bar; rows never pooled)")
    report["overall_mean_L_b"] = m
# quote-check counts
qc = collections.Counter()
for l in labels:
    for e in l.get("errata_check") or []:
        qc[(l["family"], e["status"])] += 1
P("\nquote check, errata by status:", dict(sorted(qc.items())))
report["quote_check"] = {f"{k[0]}/{k[1]}": v for k, v in qc.items()}

if "--misses" in sys.argv and "L" in arms:
    P("\n== L misses on (b), headline set ==")
    for l in labels:
        if l["label"] != "gold":
            continue
        r = arms["L"][l["row"]]
        if not b_ok(l, r):
            i = l["gold"]
            P(f"{'A' if not a_ok(l, r) else 'B'} {l['row']:18} in={l['input']!r:20} gold={i} rep=[{reported(l, i)}] tree=[{l['tree_number']}] "
              f"{(l['tree_title'] or '')[:30]!r} printed=[{l['printed_number']}] {l['printed_title'][:30]!r} | pred={r.get('pred')} "
              f"[{r.get('pred_number')}] {(r.get('pred_title') or '')[:30]!r} step={r.get('step')} n_sec={len(r.get('sections') or [])} note={str(r.get('note') or '')[:40]!r}")

os.makedirs(os.path.join(W, "results"), exist_ok=True)
json.dump(report, open(os.path.join(W, "results", "results.json"), "w"), indent=1, default=str)
open(os.path.join(W, "results", "tables.txt"), "w").write("\n".join(out_lines) + "\n")
