"""Arms B0, S9 and S9g: Claude Haiku 5.5 picks the section, from the base's full section list (B0) or from the lookup's
top-15 candidates (S9); S9g takes the lookup's own answer when its step is exact, parent or context with one section,
else S9's. Writes outputs/B0.jsonl, outputs/S9.jsonl and outputs/S9g.jsonl. Paid: about US$0.35 for all 1,723 rows.

    pip install anthropic==2.14.0                 # requirements/render-and-haiku-arms.txt
    ANTHROPIC_API_KEY=... python runners/haiku_arms.py TREE_DIR

Needs outputs/L.jsonl (the lookup's candidates and step). Runs on the targets labelled gold or gold_unverified. The
prompts, the list format and the answer parsing are the ones the published run used (same text, model and settings);
model answers vary from run to run, so a rerun will not match the saved outputs row for row."""
import json, re, sys, time
from pathlib import Path
import anthropic

HERE = Path(__file__).resolve().parent.parent
MODEL = "claude-haiku-5-5"
CAP_USD = 2.0
PRICE = {"in": 0.10 / 1e6, "out": 0.50 / 1e6, "cache_read": 0.01 / 1e6, "cache_write": 0.125 / 1e6}
SYSTEM_FULL = 'You map an instruction to the one section of a document it refers to.\nYou are given the document\'s complete section list, one line per section: [index] number  title.\nThen an instruction that cites a section by number, by name, or both.\nRules: pick the single stored section that contains what the instruction cites. If the instruction names a part deeper\nthan any stored section (for example 2.2.4.1(b) when only 2.2.4 is stored), answer the deepest stored section that\ncontains it. Label words vary (section, article, rule, paragraph, clause, subrule); go by the number and the structure.\n"Section 3 paragraph 2" means 3.2 when the document numbers that way. A context ("In article 2: ... rule 4") narrows\nthe choice to the part inside that context. Answer with the index only, as digits, nothing else. If no section fits,\nanswer NONE.'
SYSTEM_TOP = 'You map an instruction to the one section of a document it refers to.\nYou are given a short list of candidate sections, one line per section: [index] number  title  (path: the headings above it).\nThen an instruction that cites a section by number, by name, or both.\nRules: pick the single candidate that contains what the instruction cites. If the instruction names a part deeper\nthan any candidate (for example 2.2.4.1(b) when only 2.2.4 is listed), answer the deepest candidate that contains it.\nLabel words vary (section, article, rule, paragraph, clause, subrule); go by the number and the structure.\n"Section 3 paragraph 2" means 3.2 when the document numbers that way. A context ("In article 2: ... rule 4") narrows\nthe choice to the part inside that context. Answer with the index only, as digits, nothing else. If no candidate fits,\nanswer NONE.'
client = anthropic.Anthropic()
spent = 0.0


def call(system, blocks, max_tokens):
    global spent
    r = client.messages.create(model=MODEL, max_tokens=max_tokens, system=system, messages=[{"role": "user", "content": blocks}])
    u = r.usage
    tok = {"in": u.input_tokens, "out": u.output_tokens, "cache_read": getattr(u, "cache_read_input_tokens", 0) or 0,
           "cache_write": getattr(u, "cache_creation_input_tokens", 0) or 0}
    spent += sum(PRICE[k] * v for k, v in tok.items())
    return "".join(b.text for b in r.content if getattr(b, "type", "") == "text").strip()


def full_list(secs, instr):
    listing = "\n".join(f"[{i}] {s['number']}  {s['title']}".rstrip() for i, s in enumerate(secs))
    blocks = [{"type": "text", "text": "SECTION LIST\n" + listing, "cache_control": {"type": "ephemeral"}},
              {"type": "text", "text": "INSTRUCTION\n" + instr + "\n\nAnswer with the index only."}]
    text = call(SYSTEM_FULL, blocks, 2000)
    m = re.search(r"\d+", text)
    if not m or "NONE" in text.upper() and not text.strip().isdigit():
        return None
    i = int(m.group())
    return i if 0 <= i < len(secs) else None


def ancestors(secs, i):
    out = []
    while i is not None:
        out.append(i)
        i = secs[i]["parent"]
    return out[::-1]


def top_k(secs, instr, cands):
    lines = []
    for k, i in enumerate(cands):
        s = secs[i]
        path = " > ".join(secs[a]["number"] or secs[a]["title"][:40] for a in ancestors(secs, i)[:-1])
        lines.append(f"[{k}] {s['number']}  {s['title']}" + (f"  (path: {path})" if path else ""))
    blocks = [{"type": "text", "text": "CANDIDATES\n" + "\n".join(lines) + "\n\nINSTRUCTION\n" + instr + "\n\nAnswer with the index only."}]
    text = call(SYSTEM_TOP, blocks, 1000)
    m = re.search(r"\d+", text)
    if m and 0 <= int(m.group()) < len(cands) and not text.strip().upper().startswith("NONE"):
        return cands[int(m.group())]
    return None


trees = Path(sys.argv[1])
L = {json.loads(l)["row"]: json.loads(l) for l in (HERE / "outputs" / "L.jsonl").read_text().splitlines()}
out = {"B0": [], "S9": [], "S9g": []}
cache = {}
for line in (HERE / "targets.jsonl").read_text(encoding="utf-8").splitlines():
    t = json.loads(line)
    if t["label"] not in ("gold", "gold_unverified"):
        continue
    if spent > CAP_USD:
        print("cap reached, stopping"); break
    key = (t["family"], t["rfc"])
    if key not in cache:
        cache = {key: json.loads((trees / t["family"] / f"rfc{t['rfc']}.json").read_text())["sections"]}
    secs, lk = cache[key], L[t["row"]]
    b0 = full_list(secs, t["input"])
    s9 = top_k(secs, t["input"], lk["candidates"]) if lk["candidates"] else b0
    rules = lk["sections"][0] if len(lk["sections"]) == 1 else None
    s9g = rules if lk["step"] in ("exact", "parent", "context") and rules is not None else s9
    for a, p in (("B0", b0), ("S9", s9), ("S9g", s9g)):
        out[a].append({"row": t["row"], "pred": p})
for a, rows in out.items():
    (HERE / "outputs" / f"{a}.jsonl").write_text("".join(json.dumps(o) + "\n" for o in rows))
print(f"{len(out['B0'])} rows, US${spent:.3f}")
