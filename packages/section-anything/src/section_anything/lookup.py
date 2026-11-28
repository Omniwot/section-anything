"""Number-first section lookup: which stored section an instruction refers to.

An instruction such as "Refer to section 2.2.4.1(b) paragraph 3", "In chapter 2: see item 4" or
"Check the 'Storage conditions' section" names one part of a long document. `lookup_section` finds
the stored section that contains it with rules only: the number is read with a generic pattern,
looked up in a table keyed by section number (exact printed form first, then the normalised form,
then the longest stored parent), and whatever is deeper than the stored section ("(b) paragraph 3")
is located in that section's text as a character span. Label words (section, article, clause,
item ...) are not matched by name: the document's own headings say which word names which depth.
A reference with no number is found by its title. Several candidates are ranked by the stated
context, by the depth and label word of the heading, and a number that is unique in the document
wins; what is still ambiguous is returned as candidates, or handed to an optional `choose`
callable (the place for a model call). No model is called by default (research finding F178).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, TypedDict

from section_anything.references import TITLE_LABEL, TITLE_NUMBER
from section_anything.titles import fold

__all__ = ["Lookup", "SectionIndex", "lookup_section", "number_path"]

STEPS = ("exact", "parent", "context", "title", "choice", "fallback", "ambiguous", "none")


class Lookup(TypedDict):
    """What `lookup_section` and `SectionTree.lookup` return."""

    sections: list[int]  # the section found (one index); several when `step` is "ambiguous"; empty when "none"
    step: str  # which step answered: one of `STEPS`
    number: str  # the cited number as the instruction writes it, or ""
    remainder: str  # the part of the citation deeper than the stored section ("(b)", "paragraph 3"), or ""
    remainder_start: int | None  # character span of the remainder in the section's own text, when it was found
    remainder_end: int | None
    candidates: list[int]  # ranked candidate sections, best first, up to `limit`
    note: str  # why nothing or several: "no number", "no such number", "no title match", ...


# Words an instruction may put in front of a number. They are never matched to a heading by name: the
# document's headings decide which word names which depth.
LABEL_WORDS = ("subsection", "sub-section", "subparagraph", "sub-paragraph", "subclause", "sub-clause", "subrule",
               "sub-rule", "subitem", "subpart", "section", "sections", "sec", "s", "ss", "§", "clause", "article", "art",
               "rule", "regulation", "reg", "paragraph", "para", "chapter", "ch", "part", "item", "point", "appendix",
               "annex", "annexure", "schedule", "title", "division", "book", "exhibit", "attachment", "lesson",
               "unit", "module")
# The label words a heading may print with its number, in a rough outer-to-inner order (the number is a
# hint only: the document's own headings say which depth a word names).
GENERIC_DEPTH = {"title": 0, "division": 0, "part": 0, "chapter": 0, "appendix": 0, "annex": 0, "annexure": 0,
                 "schedule": 0, "book": 0, "exhibit": 0, "attachment": 0, "unit": 0, "module": 0, "lesson": 1,
                 "article": 1, "art": 1, "section": 1, "sections": 1, "sec": 1, "s": 1, "ss": 1, "§": 1, "rule": 1, "ch": 0,
                 "regulation": 1, "reg": 1, "subpart": 1,
                 "subsection": 2, "sub-section": 2, "subrule": 2, "sub-rule": 2, "paragraph": 2, "para": 2, "clause": 2,
                 "point": 2, "item": 2, "subparagraph": 3, "sub-paragraph": 3, "subclause": 3, "sub-clause": 3,
                 "subitem": 3}
ALIASES = {"sections": "section", "sec": "section", "s": "section", "ss": "section", "§": "section", "art": "article",
           "reg": "regulation", "para": "paragraph", "ch": "chapter", "sub-section": "subsection", "sub-rule": "subrule",
           "sub-paragraph": "subparagraph", "sub-clause": "subclause"}
_LW = "|".join(sorted((re.escape(w) for w in LABEL_WORDS), key=len, reverse=True))
# A number: 3, 3.1, 3.1.2, A, A.2, IV, 2(a)(1), 2a, 587BB(f), 3-1, 1240L–2(e), (a)(1). A letter suffix of two or three letters
# must be upper case ("587BB"), so that "2nd" and "3rd" are not numbers.
NUM = r"(?:(?:[0-9]+(?:[A-Z]{1,3}|[a-z])?|[A-Z]|[IVXLC]+)(?:[.\-–][0-9A-Za-z]+)*(?:\([0-9A-Za-z]{1,4}\))*|(?:\([0-9A-Za-z]{1,4}\))+)"
# A single lower-case letter counts as a number only after an inner word and a space ("item a", "point b"; not
# the "s" of "rules", not "the item a customer brings"). A number may carry its own word ("§ Part IIIC",
# "see Appendix A"): that word is the label, the rest the number.
_INNER = "|".join(w for w in LABEL_WORDS if GENERIC_DEPTH.get(w, 0) >= 2)
MENTION = re.compile(rf"(?:(?<![\w])(?:(?P<label>(?i:{_LW})\.?)\s*(?:(?P<inner>(?i:{_LW}))\s+)?(?P<num>{NUM})"
                     rf"|(?P<label3>(?i:{_INNER}))\s+(?P<num3>[a-z])(?![\w'’]))|(?<![\w.(])(?P<num2>{NUM}))(?![\w])")
PARAGRAPH = re.compile(r"\b(?:paragraph|para\.?)\s+(\d{1,3})\b", re.I)
QUOTED = re.compile(r"(?:[\"“”]([^\"“”]{3,120})[\"“”]|(?<!\w)['‘]([^'‘’]{3,120})['’](?!\w))")  # not the apostrophe of "company's"
OF = re.compile(r"\s*,?\s*(?:of|in|under|within)\s+(?:the\s+)?", re.I)  # "Division 3 of Part 2": what follows is the scope
PARA_BREAK = re.compile(r"\n\s*\n|\n(?=\S)")
_ROMAN = re.compile(r"[ivxlc]+")
PLAIN_NUMBER = re.compile(r"^(?P<id>\d{1,3}|[A-Z])[.:]\s+\S")  # "3. Method", "A: Notation"


def number_path(number: str) -> tuple[str, ...]:
    """The components of a number, lower case, with letter suffixes and parentheses folded to one form:
    "2.2.4" -> ("2", "2", "4"); "2(a)(1)" -> ("2", "a", "1"); "2a" -> ("2", "a"); "A.2" -> ("a", "2");
    "Appendix A" -> ("a",); "Title III" -> ("iii",). A label word printed inside the number is not a component."""
    s = number.strip().rstrip(".:").lower()
    if not s:
        return ()
    parts = re.findall(r"\d+|[a-z]+", s)
    if len(parts) > 1 and parts[0].isalpha() and len(parts[0]) > 1 and not _ROMAN.fullmatch(parts[0]):
        parts = parts[1:]
    return tuple(parts)


def _exact_key(number: str) -> str:
    """The printed form, case and spacing folded but parentheses and dots kept: "298C" and "298(c)" differ."""
    return re.sub(r"\s+", "", number.strip().rstrip(".:").lower())


def _signature(number: str) -> str:
    """How the components are joined: "2.2(a)" -> ".(" ; "2a" -> "s"; "298C" -> "s"; "298(c)" -> "(".
    Two forms of one path are told apart by their signature."""
    s = re.sub(r"^[A-Za-z]{2,}\s+", "", number.strip().rstrip(".:"))  # a label word inside the number
    out, prev = [], ""
    for m in re.finditer(r"\d+|[A-Za-z]+|[.\-–(]", s):
        tok = m.group()
        if tok in ".-–(":
            out.append("." if tok in ".-–" else "(")
        elif prev and prev not in ".-(":
            out.append("s")  # glued on to the previous component
        prev = tok
    return "".join(out)


def _label_word(number: str, title: str) -> str:
    """The label word a heading prints with its number: "Chapter 4" -> "chapter"; "4.2 Storage" -> ""."""
    m = re.match(r"^([^\W\d_]{2,})\s+\S", number.strip())
    if m and m.group(1).lower() in GENERIC_DEPTH:
        return ALIASES.get(m.group(1).lower(), m.group(1).lower())
    if not number.strip():
        t = TITLE_LABEL.match(title.strip())
        if t and t.group("word").lower() in GENERIC_DEPTH:
            return ALIASES.get(t.group("word").lower(), t.group("word").lower())
    return ""


def _title_number(title: str) -> tuple[str, str]:
    """A number printed at the start of an unnumbered heading's title: "Chapter 4 Storage" -> ("Chapter 4",
    "Storage"); "4.2 Storage" -> ("4.2", "Storage"); "3. Method" -> ("3", "Method"); else ("", title)."""
    t = title.strip()
    m = TITLE_NUMBER.match(t) or PLAIN_NUMBER.match(t)
    if m:
        return m.group("id"), t[m.end("id"):].lstrip(".:—–- ").strip()
    m = TITLE_LABEL.match(t)
    if m and m.group("word").lower() in GENERIC_DEPTH:
        return t[:m.end("id")], t[m.end("id"):].lstrip(".:—–- ").strip()
    return "", t


@dataclass
class Mention:
    label: str | None  # the label word as written, lower case, without its dot
    num: str  # the number as written
    path: tuple[str, ...]
    start: int
    end: int


def mentions(text: str) -> list[Mention]:
    """Every labelled or bare number in `text`, in order."""
    out = []
    for m in MENTION.finditer(text):
        label = (m.group("inner") or m.group("label") or m.group("label3") or "").rstrip(".").lower() or None
        num = m.group("num") or m.group("num2") or m.group("num3")
        p = number_path(num)
        if p:
            out.append(Mention(label, num, p, m.start(), m.end()))
    return out


@dataclass
class _Entry:
    index: int
    number: str  # as stored, or parsed off the title
    title: str
    label: str  # label word of the heading, or ""
    parent: int | None
    own: tuple[str, ...]
    full: tuple[str, ...] = ()
    text: str = ""


@dataclass
class _Found:
    ids: list[int]
    step: str
    remainder: tuple[str, ...] = ()
    note: str = ""
    extra: list[int] = field(default_factory=list)  # other sections worth listing as candidates
    used_end: int = 0  # where the last number the lookup consumed ends in the instruction
    number: str = ""  # the cited number, as the mention that answered writes it


class SectionIndex:
    """The sections of one document as a lookup table, built once: numbers in their exact printed form and
    normalised, full paths (parent chain plus own number), which label word names which depth, and the
    titles. `sections` are dicts with `number`, `title`, `level`, `flags`, optional `parent` (index) and
    `text` (its own text, for the remainder span). Front matter and the document title are not targets."""

    def __init__(self, sections: Sequence[dict[str, Any]]) -> None:
        secs = [dict(s) for s in sections]
        if any("parent" not in s for s in secs):
            from section_anything.api import link_sections

            link_sections(secs)
        self.entries: dict[int, _Entry] = {}
        self.by_exact: dict[str, list[int]] = {}
        self.by_path: dict[tuple[str, ...], list[int]] = {}
        self.label_depth: dict[str, dict[int, int]] = {}
        self.children: dict[int | None, list[int]] = {}
        for i, s in enumerate(secs):
            flags = s.get("flags") or []
            if "doc_title" in flags or "front_matter" in flags:
                continue
            number = str(s.get("number") or "").strip()
            title = str(s.get("title") or "").strip()
            if not number:
                number, title = _title_number(title)
            e = _Entry(i, number, title, _label_word(number, title), s.get("parent"), number_path(number),
                       text=str(s.get("text") or ""))
            par = self.entries.get(e.parent) if e.parent is not None else None
            e.full = e.own
            if par is not None and par.full and e.own and not (len(e.own) > len(par.full) and e.own[:len(par.full)] == par.full):
                e.full = par.full + e.own  # "2" under "Schedule 2" -> ("2", "2"); "2.4" under "Article 2" carries its path
            self.entries[i] = e
            self.children.setdefault(e.parent, []).append(i)
            if number:
                for key in {_exact_key(number), _exact_key(re.sub(r"^[^\W\d_]{2,}\s+", "", number))}:
                    self.by_exact.setdefault(key, []).append(i)
            if e.full:
                self.by_path.setdefault(e.full, []).append(i)
                if e.own != e.full:
                    self.by_path.setdefault(e.own, []).append(i)
                if e.label:
                    d = self.label_depth.setdefault(e.label, {})
                    d[len(e.full)] = d.get(len(e.full), 0) + 1
        self.titles = [(i, e.title, fold(e.title)) for i, e in self.entries.items() if e.title]
        self.title_words = {i: len(e.title.split()) for i, e in self.entries.items()}

    # ---- tables

    def exact(self, num: str) -> list[int]:
        return self.by_exact.get(_exact_key(num), [])

    def path(self, p: tuple[str, ...]) -> list[int]:
        return self.by_path.get(p, [])

    def parent_fallback(self, p: tuple[str, ...]) -> tuple[list[int], tuple[str, ...]]:
        """The sections at the longest stored prefix of `p`, and the rest of `p`."""
        for k in range(len(p), 0, -1):
            ids = self.path(p[:k])
            if ids:
                return ids, p[k:]
        return [], p

    def depth_of(self, label: str | None) -> int | None:
        """The depth (components in the full path) the document's headings give a label word; the generic
        order when the headings never print it."""
        if not label:
            return None
        word = ALIASES.get(label, label)
        if word in self.label_depth:
            return max(self.label_depth[word].items(), key=lambda kv: (kv[1], -kv[0]))[0]
        return None

    def under(self, i: int, anc: int) -> bool:
        e = self.entries.get(i)
        while e is not None:
            if e.index == anc:
                return True
            e = self.entries.get(e.parent) if e.parent is not None else None
        return False

    def descendants(self, anc: int) -> list[int]:
        out, todo = [], list(self.children.get(anc, []))
        while todo:
            i = todo.pop(0)
            out.append(i)
            todo.extend(self.children.get(i, []))
        return out

    def heading_path(self, i: int) -> list[str]:
        out, e = [], self.entries.get(i)
        while e is not None:
            out.append(f"{e.number} {e.title}".strip())
            e = self.entries.get(e.parent) if e.parent is not None else None
        return out[::-1]

    # ---- resolution

    def _narrow(self, ids: list[int], m: Mention, ctx: int | None) -> tuple[list[int], str]:
        """Several sections carry the number: keep the ones with the mention's printed form, then its label
        word, then the depth that word names here, then the stated context. Returns (ids, step)."""
        step = "exact"
        if len(ids) > 1:
            same = [i for i in ids if _signature(self.entries[i].number) == _signature(m.num)]
            if 0 < len(same) < len(ids):
                ids = same
        if len(ids) > 1 and m.label:
            word = ALIASES.get(m.label, m.label)
            same = [i for i in ids if self.entries[i].label == word]
            if not same:  # "section 3" is not "Division 3": a heading with a different word gives way to a bare "3"
                same = [i for i in ids if not self.entries[i].label]
            if 0 < len(same) < len(ids):
                ids = same
            depth = self.depth_of(m.label)
            if len(ids) > 1 and depth is not None:
                same = [i for i in ids if len(self.entries[i].full) == depth]
                if 0 < len(same) < len(ids):
                    ids = same
        if len(ids) > 1 and ctx is not None:
            inside = [i for i in ids if self.under(i, ctx)]
            if 0 < len(inside) < len(ids):
                ids, step = inside, "context"
        return ids, step

    def _context(self, ms: list[Mention], skip: set[int]) -> int | None:
        """The section an earlier mention names uniquely (a context such as "In article 2: ...")."""
        for k, m in enumerate(ms):
            if k in skip:
                continue
            c = self.exact(m.num) or self.path(m.path)
            if len(c) > 1:
                c, _how = self._narrow(c, m, None)
            if len(c) == 1:
                return c[0]
        return None

    def _find(self, instr: str, ctx_ms: list[Mention]) -> _Found:
        ms = mentions(instr)
        quoted = [(q.start(q.lastindex), q.end(q.lastindex)) for q in QUOTED.finditer(instr) if q.lastindex]
        # A number inside a quoted phrase belongs to the phrase (a title), not to the citation.
        outside = [m for m in ms if not any(a <= m.start < b for a, b in quoted)]
        labelled = [m for m in outside if m.label]
        cands = labelled or [m for m in outside if "." in m.num or "(" in m.num or len(m.path) > 1] or outside
        if not cands:
            return self._title(instr, quoted)
        # A stored title of three or more words written out in the instruction wins over a number that is part of it.
        key = fold(instr)
        written = [i for i, _t, k in self.titles if self.title_words[i] >= 3 and k and k in key]
        if len(written) == 1 and all(
                re.search(rf"(?<![\w.]){re.escape(m.num)}(?![\w])", self.entries[written[0]].title) for m in cands):
            return _Found(written, "title", used_end=len(instr))
        all_ms = ctx_ms + ms
        target = cands[0]
        path, joined = target.path, None
        skip = {all_ms.index(target)}
        # "Division 3 of Part 2", "paragraph 2 in Schedule 1": the second number is the context, not a deeper part
        scoped = [k for k in range(1, len(cands)) if OF.fullmatch(instr[cands[k - 1].end:cands[k].start])]
        chain = cands[:scoped[0]] if scoped else cands
        scope = self._context(cands[scoped[0]:], set()) if scoped else None
        if scope is not None:
            # "paragraph 2 of section 2.1": the number is read under its scope first
            for b in chain:
                full = self.entries[scope].full + b.path
                if self.path(full):
                    return self._finish(self.path(full), "exact", (), b, all_ms, {all_ms.index(b)})
            ids_s, rem_s = self.parent_fallback(self.entries[scope].full + chain[0].path)
            if ids_s == [scope] and rem_s:
                return self._finish(ids_s, "parent", rem_s, chain[0], all_ms, {all_ms.index(chain[0])})
        for b in chain[1:]:
            a_path = path
            both = a_path + b.path
            if b.path[:len(a_path)] == a_path and len(b.path) > len(a_path):
                path = b.path  # "In article 2: rule 2.4" already carries the path
            elif self.path(both):
                path = both  # "section 3 paragraph 2" -> 3.2
            else:
                ids_j, rem_j = self.parent_fallback(both)
                if ids_j and len(both) - len(rem_j) > len(a_path):
                    path = both
                elif joined is None and not self.path(a_path) and not self.exact(target.num) and (self.path(b.path) or self.exact(b.num)):
                    path, target = b.path, b  # "Since 2019, follow 3": the first number is no section
                else:
                    path = both  # a exists: the parent fallback lands on a with b as the remainder
            joined = b
            skip.add(all_ms.index(b))
        if joined is None and ctx_ms:
            # a context given separately ("In article 2") and a relative number in the instruction
            c = self._context(ctx_ms, set())
            if c is not None and not self.path(target.path) and not self.exact(target.num):
                full = self.entries[c].full + target.path
                if self.path(full):
                    path = full
        ids: list[int] = []
        rem: tuple[str, ...] = ()
        step = "exact"
        if joined is None and len(cands) == 1:
            ids = self.exact(target.num)  # the printed form first: "298C" is not "298(c)"
            if len(ids) == 1:
                return self._finish(ids, "exact", (), target, all_ms, skip)
        if not ids:
            ids = self.path(path)
            if ids and joined is None and _signature(target.num).endswith("(") and len(path) > 1 and self.path(path[:-1]) \
                    and all(_signature(self.entries[i].number).endswith("s") for i in ids):
                # "298(c)" when the document has "298C" and "298": a part of 298, not the section 298C
                ids, rem, step = self.path(path[:-1]), path[-1:], "parent"
        if not ids:
            ids, rem = self.parent_fallback(path)
            step = "parent" if ids else "none"
            if ids and joined is not None and rem:
                # "In part 2: item 3" when the stored child is numbered 3.3, not 2.3: the child of the context
                # whose own number ends in the stated leaf
                anchor = ids if len(ids) == 1 else []
                leaf = joined.path[-1] if joined.path else None
                kids = [k for a in anchor for k in self.descendants(a) if leaf and self.entries[k].own[-1:] == (leaf,)]
                if len(kids) == 1:
                    return self._finish(kids, "parent", (), target, all_ms, skip)
        if not ids and joined is None and len(cands) >= 2:
            for m in cands[1:]:
                ids2, rem2 = self.parent_fallback(m.path)
                if ids2:
                    ids, rem, step, target = ids2, rem2, ("parent" if rem2 else "exact"), m
                    break
        if not ids:
            found = self._title(instr, quoted)
            if found.ids:
                return found
            return _Found([], "none", note="no such number", extra=self._near(path), number=target.num)
        return self._finish(ids, step, rem, target, all_ms, skip)

    def _finish(self, ids: list[int], step: str, rem: tuple[str, ...], target: Mention, all_ms: list[Mention],
                skip: set[int]) -> _Found:
        extra: list[int] = []
        if len(ids) > 1:
            ctx = self._context(all_ms, skip)
            ids, how = self._narrow(ids, target, ctx)
            if how == "context":
                step = how
            if len(ids) > 1:
                extra = list(ids)
                return _Found(ids, "ambiguous", rem, note="several sections carry this number", extra=extra,
                              number=target.num)
        used = max([target.end] + [m.end for k, m in enumerate(all_ms) if k in skip and m.end > target.end])
        return _Found(ids, step, rem, extra=extra, used_end=used, number=target.num)

    def _near(self, path: tuple[str, ...]) -> list[int]:
        """Candidates for a number that does not exist: sections sharing its head component."""
        if not path:
            return []
        return [i for i, e in self.entries.items() if e.full[:1] == path[:1]][:15]

    def _title(self, instr: str, quoted: list[tuple[int, int]], strict: bool = False) -> _Found:
        """The section whose title the instruction writes out: a quoted phrase equal to a title first, then a
        title found inside the instruction (rapidfuzz partial ratio). Of two titles with the same score, the
        longer explains more of the instruction and wins."""
        from rapidfuzz import fuzz

        phrases = [instr[a:b] for a, b in quoted]
        for ph in phrases:
            key = fold(ph)
            same = [i for i, _t, k in self.titles if k == key and key]
            if len(same) == 1:
                return _Found(same, "title")
            if len(same) > 1:
                return _Found(same, "ambiguous", note="several sections carry this title", extra=same)
        q = QUOTED.sub(lambda m: " " + (m.group(m.lastindex) if m.lastindex else "") + " ", instr).lower()
        scored: list[tuple[float, int, int]] = []
        for i, title, _k in self.titles:
            if len(title) < 6:
                continue
            best = fuzz.ratio(title.lower(), max(phrases, key=len).lower()) if phrases else 0.0
            best = max(best, fuzz.partial_ratio(title.lower(), q))
            scored.append((best, len(title), i))
        scored.sort(key=lambda t: (-t[0], -t[1], t[2]))
        bar = 95 if strict else 90
        if scored and scored[0][0] >= bar:
            top = [t for t in scored if t[0] >= scored[0][0] - 2]
            best = max(top, key=lambda t: (t[1], -t[2]))
            twins = [t for t in top if t[1] == best[1] and self.entries[t[2]].title.lower() == self.entries[best[2]].title.lower()]
            if len(twins) > 1:
                return _Found([t[2] for t in twins], "ambiguous", note="several sections carry this title",
                              extra=[t[2] for t in scored[:15]])
            return _Found([best[2]], "title", extra=[t[2] for t in scored[:15]])
        return _Found([], "none", note="no number, no title match", extra=[t[2] for t in scored[:15]])

    # ---- ranking

    def rank(self, instr: str, found: _Found, limit: int) -> list[int]:
        """Candidates best first: the answer, then the sections that carry the cited number or its parents,
        then the section's own children and parent, then the closest titles."""
        from rapidfuzz import fuzz

        order: list[int] = []

        def add(items: Sequence[int]) -> None:
            for i in items:
                if i not in order and i in self.entries:
                    order.append(i)

        add(found.ids)
        add(found.extra)
        for m in mentions(instr):
            add(self.exact(m.num))
            add(self.path(m.path))
            ids, _rem = self.parent_fallback(m.path)
            add(ids)
        for i in list(order):
            if len(order) >= limit:
                break
            add(self.children.get(i, []))
            if self.entries[i].parent is not None:
                add([self.entries[i].parent])
        if len(order) < limit:
            q = QUOTED.sub(lambda m: " " + (m.group(m.lastindex) if m.lastindex else "") + " ", instr).lower()
            scored = sorted(((fuzz.partial_ratio(t.lower(), q), i) for i, t, _k in self.titles if len(t) >= 4),
                            key=lambda t: (-t[0], t[1]))
            add([i for _s, i in scored[:limit]])
        return order[:limit]

    # ---- entry point

    def lookup(self, instruction: str, context: str | None = None, *,
               choose: Callable[[str, list[dict[str, Any]]], int | None] | None = None, limit: int = 15) -> Lookup:
        """See `lookup_section`."""
        ctx_ms = mentions(context) if context else []
        found = self._find(instruction, ctx_ms)
        if choose is not None and found.step in ("ambiguous", "none"):
            pool = found.ids if found.step == "ambiguous" else [i for i in self.entries]
            picked = choose(instruction, [self.candidate(i) for i in pool])
            if picked is not None and picked in self.entries and (found.step == "none" or picked in found.ids):
                found = _Found([picked], "choice" if found.step == "ambiguous" else "fallback", found.remainder,
                               extra=found.ids + found.extra, used_end=found.used_end, number=found.number)
        out: Lookup = {"sections": list(found.ids), "step": found.step, "number": found.number, "remainder": "",
                       "remainder_start": None, "remainder_end": None,
                       "candidates": self.rank(instruction, found, limit), "note": found.note}
        if len(found.ids) == 1:
            out["remainder"], out["remainder_start"], out["remainder_end"] = self._remainder(
                instruction, self.entries[found.ids[0]], found.remainder, found.used_end)
        return out

    def candidate(self, i: int) -> dict[str, Any]:
        e = self.entries[i]
        return {"index": i, "number": e.number, "title": e.title, "heading_path": self.heading_path(i)}

    def _remainder(self, instr: str, e: _Entry, rem: tuple[str, ...], used_end: int) -> tuple[str, int | None, int | None]:
        """The part of the citation deeper than the stored section, and where it starts in the section's text:
        "(b)" is the marker "(b)" or "b." at a line or sentence start; "paragraph 3" is the third paragraph."""
        text = e.text
        body = _heading_end(text, e)
        p = PARAGRAPH.search(instr, used_end)  # "paragraph 3" after the number that was looked up
        if p is None and len(rem) == 1 and rem[0].isdigit():
            p = PARAGRAPH.search(instr)  # "section 2, paragraph 3" with no stored 2.3: the third paragraph of 2
            if p and p.group(1) != rem[0]:
                p = None
        if p and (not rem or (len(rem) == 1 and rem[0] == p.group(1))):
            k = int(p.group(1))
            paras = [m for m in _paragraphs(text, body) if len(text[m[0]:m[1]].strip()) > 40]
            if 1 <= k <= len(paras):
                return f"paragraph {k}", paras[k - 1][0], paras[k - 1][1]
            return f"paragraph {k}", None, None
        if not rem:
            return "", None, None
        written = "".join(f"({c})" for c in rem)
        first = rem[0]
        marker = rf"(?:\({re.escape(first)}\)|{re.escape(first)}[.)](?=\s))"
        # the marker at a line start or after a sentence end first ("(b) report monthly"), then anywhere
        for pat in (rf"(?m)(?:^[ \t]*|(?<=[.;:]\s)){marker}", rf"(?<![\w.]){marker}"):
            m = re.search(pat, text[body:], re.I)
            if m:
                return written, body + m.start(), body + m.end()
        return written, None, None


def _heading_end(text: str, e: _Entry) -> int:
    """Where the section's body starts: after a first line that is its heading."""
    first = text.split("\n", 1)[0]
    if 0 < len(first) <= 200 and (fold(e.title) and fold(e.title) in fold(first) or (e.number and fold(e.number) == fold(first))):
        return min(len(first) + 1, len(text))
    return 0


def _paragraphs(text: str, start: int = 0) -> list[tuple[int, int]]:
    out = []
    for m in PARA_BREAK.finditer(text, start):
        out.append((start, m.start()))
        start = m.end()
    out.append((start, len(text)))
    return out


def lookup_section(sections: Sequence[dict[str, Any]], instruction: str, context: str | None = None, *,
                   choose: Callable[[str, list[dict[str, Any]]], int | None] | None = None,
                   limit: int = 15) -> Lookup:
    """The stored section an instruction refers to (`Lookup`).

    `sections` are section dicts as in `SectionTree.sections` or `to_dict(text=True)`; `text` (the section's
    own text) is needed only for the remainder span. The instruction cites a part by number ("Refer to
    section 2.2.4.1(b) paragraph 3", "In chapter 2: see item 4", "sec. 3A", "§4(b)") or by title ("Check the
    'Storage conditions' section"). `context` is text that sets the scope but is not the citation (the heading
    the instruction sits under, "Within part 2"); its numbers narrow the choice and are never the answer.

    The answer is the deepest stored section that contains the cited part. `step` says what answered:
    ``exact`` (the number is stored), ``parent`` (a deeper number; the stored parent, with `remainder`),
    ``context`` (several sections carry the number; the stated context chose), ``title``, ``choice`` or
    ``fallback`` (the `choose` callable picked), ``ambiguous`` (several sections, listed in `sections` and
    `candidates`) or ``none``. `remainder_start` and `remainder_end` give where the remainder's first marker
    (or the cited paragraph) is in the section's own text, when it was found.

    No model is called. `choose(instruction, candidates)` is optional: it is called with the few candidates
    when the rules leave several, and with every section when they find none, and returns the chosen
    section's index or None. Any callable will do (a model call, a prompt to the user); the library does not
    call its own model settings here, so that the lookup stays free and deterministic by default.
    `limit` caps `candidates`. For a tree, build the index once with `SectionIndex` or use
    `SectionTree.lookup`, which keeps it."""
    return SectionIndex(sections).lookup(instruction, context, choose=choose, limit=limit)
