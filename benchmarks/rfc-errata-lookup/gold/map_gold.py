"""Answer key, step 3 of README.md (Answer key): map each printed heading (gold check output) to its own section in the Free tree,
from the tree listing, the section texts and the .txt only (never any lookup, naive or Haiku output).
usage: python map_gold.py <gold_check.jsonl> <trees_dir> <txt_dir> <out mapping.jsonl>   (gold_check.py and
mapping_decisions.json are read from this folder)

The gold section is the tree section that is the printed heading's own section. Steps, in order; the first step with
any candidate decides:
 (i)   number + title: the section's number (its stored number, or the number printed at the start of its title when the
       stored number is empty) equals the printed number, and its title equals the printed title or one begins with the
       other (a wrapped or cut title);
 (ii)  title only: the title equals the printed title (no number, or another number) AND the section stands at the
       heading's place (below);
 (iii) number only: the number equals the printed number, another title (a merged or cut heading), AND the section
       stands at the heading's place.
"At the heading's place": the section's own text holds the first body text that follows the heading in the .txt (its
first line of 30+ characters, or its first two lines) and that text occurs only once in the RFC; when there is no such
text (none, or repeated elsewhere, as when an appendix repeats definitions), only a section with no number whose text
starts with the printed title qualifies. Titles and numbers are compared after NFKC, lower
case, punctuation to spaces; numbers without a leading Appendix/Annex/Section word and a final period.
Contents entries are never gold: a "Table of Contents"/"Contents" heading, the sections under it, sections whose title
or first line has dot leaders before a page number, and the document title. When a step has several candidates, the
one at the heading's place is chosen; if that does not single one out, the row is decided by hand (from the tree listing
and the .txt) and recorded in mapping_decisions.json. No candidate: missingtree, with
the reason "merged" (the heading's text sits inside another section's text) or "absent"."""
import importlib.util
import json
import os
import re
import sys
import unicodedata

GC, TREES, TXT, OUT = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("gc", os.path.join(HERE, "gold_check.py"))
gc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gc)
DEC_P = os.path.join(HERE, "mapping_decisions.json")
decisions = json.load(open(DEC_P)) if os.path.exists(DEC_P) else {}


def norm(s):
    s = unicodedata.normalize("NFKC", s or "").lower()
    s = re.sub(r"[^\w\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def nnum(s):
    s = re.sub(r"^(?:appendix|annex|section)\s+", "", (s or "").strip().lower())
    return re.sub(r"\s+", "", s).rstrip(".:")


LEAD = re.compile(r"^\s*(?:(appendix|annex|section)\s+)?(\d+(?:\.\d+)*|[A-Z](?:\.\d+)*)[.:]?(?:\s+-{0,2}\s*|$)(.*)$", re.I)
CONTENTS = re.compile(r"^(?:table of )?contents$", re.I)


def own_number_title(s):
    num, title = (s.get("number") or "").strip(), (s.get("title") or "").strip()
    if num:
        return nnum(num), title
    m = LEAD.match(title)
    if m and (m.group(1) or m.group(2)[0].isdigit() or "." in m.group(2)):
        return nnum(m.group(2)), m.group(3).strip()
    return "", title


def titles_match(a, b):
    a, b = norm(a), norm(b)
    return bool(a) and bool(b) and (a == b or a.startswith(b) or b.startswith(a))


def first_body_line(doc, line):
    """The first body text after the heading: its first non-heading line of 30+ characters, or its first two lines
    joined when the first is shorter; normalised, first 60 characters."""
    j, got = doc.next_line(line), []
    while j < len(doc.lines) and len(got) < 2:
        s = " ".join(doc.lines[j].split())
        m = gc.GEN.match(doc.lines[j])
        heading = bool(m and m.group("rest") and gc.is_heading_form(m) and doc.standalone(j)[0])
        if s and not doc.hf[j] and not heading:
            got.append(s)
            if len(got) == 1 and len(s) >= 30:
                break
        j = doc.next_line(j)
    return norm(" ".join(got))[:60] if got and len(" ".join(got)) >= 20 else ""


def at_place(sec, body, body_unique, ptitle):
    """The section holds the heading's first body text, when that text occurs once in the RFC; otherwise (no body text,
    or body text repeated elsewhere, as in an appendix that repeats definitions) only a section with no number whose text
    starts with the printed title qualifies."""
    t = norm(sec.get("text") or "")
    if body and body_unique:
        return body in t
    pt = norm(ptitle)[:30]
    return not (sec.get("number") or "").strip() and bool(pt) and pt in t[:len(pt) + 20]


def main():
    recs = [json.loads(l) for l in open(GC)]
    trees, doc_cache = {}, {}
    out = open(OUT, "w")
    for r in recs:
        res = {"row": r["row"], "family": r["family"], "rfc": r["rfc"], "target": r["target"]}
        if r.get("label_pre") in ("noheading", "nobase") or not r.get("heading"):
            res["map"] = None
            out.write(json.dumps(res) + "\n")
            continue
        k = (r["family"], r["rfc"])
        if k not in trees:
            p = os.path.join(TREES, r["family"], f"rfc{r['rfc']}.json")
            trees.clear()
            trees[k] = json.load(open(p))["sections"] if os.path.exists(p) else None
        secs = trees[k]
        if secs is None:
            res["map"] = {"step": "notree"}
            out.write(json.dumps(res) + "\n")
            continue
        if r["rfc"] not in doc_cache:
            doc_cache.clear()
            doc_cache[r["rfc"]] = gc.Doc(os.path.join(TXT, f"rfc{r['rfc']}.txt"))
        doc = doc_cache[r["rfc"]]
        h = r["heading"]
        pn, pt = nnum(h["printed_number"]), h["printed_title"]
        body = first_body_line(doc, h["line"])
        if "_normfull" not in doc.__dict__:
            doc._normfull = norm(doc.full)
        body_unique = bool(body) and doc._normfull.count(body) == 1
        roots = {i for i, s in enumerate(secs) if CONTENTS.match((s.get("title") or "").strip())}
        bad = set(roots)
        for i, s in enumerate(secs):
            first = (s.get("text") or "").split("\n", 1)[0]
            if "doc_title" in (s.get("flags") or []) or gc.TOC_DOTS.search(s.get("title") or "") or gc.TOC_DOTS.search(first):
                bad.add(i)
            a = s.get("parent")
            while a is not None:
                if a in roots:
                    bad.add(i)
                    break
                a = secs[a].get("parent")
        nt = [own_number_title(s) for s in secs]
        ok = [i for i in range(len(secs)) if i not in bad]
        steps = [
            ("number+title", [i for i in ok if nt[i][0] == pn and titles_match(nt[i][1], pt)], False),
            ("title", [i for i in ok if norm(nt[i][1]) == norm(pt) and norm(pt)], True),
            ("number", [i for i in ok if nt[i][0] == pn], True),
        ]
        chosen, step, how = None, None, None
        for name, cs, need_place in steps:
            if need_place:
                cs = [i for i in cs if at_place(secs[i], body, body_unique, pt)]
            if not cs:
                continue
            step = name
            if len(cs) == 1:
                chosen, how = cs[0], "single"
            else:
                hit = [i for i in cs if at_place(secs[i], body, body_unique, pt)]
                if len(hit) == 1:
                    chosen, how = hit[0], "at the heading's place"
                elif r["row"] in decisions:
                    chosen, how = decisions[r["row"]]["gold"], "by hand: " + decisions[r["row"]]["why"]
                else:
                    chosen, how = None, "REVIEW: candidates " + ",".join(map(str, cs))
            break
        if step is None:
            head = norm(f"{h['printed_number']} {pt}")
            inside = [i for i, s in enumerate(secs) if head and head in norm(s.get("text") or "")]
            if r["row"] in decisions:
                chosen, step, how = decisions[r["row"]]["gold"], "by hand", decisions[r["row"]]["why"]
            res["map"] = {"step": step or "missingtree", "gold": chosen, "how": how,
                          "missing": None if chosen is not None else ("merged" if inside else "absent"), "inside_of": inside[:3]}
        else:
            res["map"] = {"step": step, "gold": chosen, "how": how}
        if chosen is not None:
            s = secs[chosen]
            res["map"].update({"tree_number": s.get("number"), "tree_title": s.get("title"), "tree_level": s.get("level"),
                               "front_matter": "front_matter" in (s.get("flags") or [])})
        out.write(json.dumps(res, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
