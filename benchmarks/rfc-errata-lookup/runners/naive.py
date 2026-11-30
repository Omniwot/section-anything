"""Arm N0: the naive first-number baseline. Writes outputs/N0.jsonl.

    python runners/naive.py TREE_DIR

The first token of the input that is a dotted number (4.1.2) or an appendix id (A, A.2), final period dropped; the
answer is the first tree section, in tree order, whose stored number (lower case, without a leading appendix, annex or
section word and without a final period) equals it. No title match, no parent, no number recovered from a title."""
import json, re, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent.parent
trees = Path(sys.argv[1])
TOK = re.compile(r"(?<![\w.])(\d+(?:\.\d+)*|[A-Z](?:\.\d+)*)(?![\w])")
def normnum(s):
    s = re.sub(r"^(?:appendix|annex|section)\s+", "", (s or "").strip().lower())
    return re.sub(r"\s+", "", s).rstrip(".")
cache, out = {}, []
for line in (HERE / "targets.jsonl").read_text(encoding="utf-8").splitlines():
    t = json.loads(line)
    key = (t["family"], t["rfc"])
    if key not in cache:
        cache = {key: json.loads((trees / t["family"] / f"rfc{t['rfc']}.json").read_text())["sections"]}
    secs = cache[key]
    m = TOK.search(t["input"]); tok = m.group(1).lower() if m else None
    pred = next((i for i, s in enumerate(secs) if normnum(s["number"]) == tok), None) if tok else None
    out.append({"row": t["row"], "pred": pred})
(HERE / "outputs" / "N0.jsonl").write_text("".join(json.dumps(o) + "\n" for o in out))
print(len(out), "targets")
