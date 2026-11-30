"""Arm L: Section Anything's lookup, rules only (no model), on every target. Writes outputs/L.jsonl.

    python runners/run_lookup.py TREE_DIR

lookup = SectionIndex(sections).lookup(input) with defaults; sections = the tree's sections with number, title, level,
flags, parent and text."""
import json, sys
from pathlib import Path
from section_anything.lookup import SectionIndex
HERE = Path(__file__).resolve().parent.parent
trees = Path(sys.argv[1])
cache, out = {}, []
for line in (HERE / "targets.jsonl").read_text(encoding="utf-8").splitlines():
    t = json.loads(line)
    key = (t["family"], t["rfc"])
    if key not in cache:
        secs = json.loads((trees / t["family"] / f"rfc{t['rfc']}.json").read_text())["sections"]
        lib = [{k: s.get(k) for k in ("number", "title", "level", "flags", "parent", "text")} for s in secs]
        cache = {key: SectionIndex(lib)}
    r = cache[key].lookup(t["input"])
    out.append({"row": t["row"], "pred": r["sections"][0] if len(r["sections"]) == 1 else None, "sections": r["sections"],
                "step": r["step"], "candidates": r["candidates"]})
(HERE / "outputs" / "L.jsonl").write_text("".join(json.dumps(o) + "\n" for o in out))
print(len(out), "lookups")
