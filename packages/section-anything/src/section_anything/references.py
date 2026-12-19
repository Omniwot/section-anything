"""Internal cross-references: phrases in a section's text that point at another part of the same
document ("see Section 4.2", "Sections 3 to 5", "paragraphs (a) to (c)", "this Part"), each
linked to the section it names. Rules only: no model, nothing leaves the machine.

    >>> for ref in tree.references():
    ...     print(ref["source"], ref["text"], ref["status"], ref["targets"])

Two stages, kept apart:

- **Detection** (`detect`) reads a text with a small grammar and returns `Mention`s: the structural
  word ("section", "Appendix", "§"), its items (a single number, the members of a list, a range with
  its two ends, a nested path such as 12(3)(a)(ii), or a relative path such as "(2)" after
  "subsection"), a qualifier ("of Appendix B", "of this Part") and what the words around it say about
  the document meant ("hereof", the running head's name: this one; "of [RFC7230]", "of RFC 7841": another).
- **Resolution** (`find_references`, which runs both stages) maps each item to a section of the
  tree, or says why it did not.

The vocabulary is the document's own (`Vocabulary`): the labels its headings carry ("Part 2",
"Appendix B", "Annex IV", "Lesson 3") and its bare numbering ("4.2", "12"), which the unit words
(section, clause, article, paragraph, ...) refer to. Nothing depends on the type of document.

Every reference gets a status, and nothing is dropped:

- ``resolved``: one target (`targets`; for a range, the two ends in `range_start` / `range_end` and
  every covered section in `targets`). `partial` is true when the exact target is deeper than the
  tree ("section 12(3)(a)" where the tree stops at 12): the link is to the nearest section that
  exists and `remainder` holds the rest of the path.
- ``ambiguous``: several sections carry the number and nothing in the text says which
  (`candidates`, nearest first; ``several_candidates``), or the referring section has a numbered
  list of its own with that number (``local_numbering``). Never the first match.
- ``unresolved``: no target, with `reason`: ``no_such_number``, ``no_such_title`` (no section has the
  title a reference names), ``no_such_label`` (the document has no heading of that kind), ``no_enclosing_label`` ("this Part" outside every Part),
  ``external_context`` (text that changes another document, or another document was named last),
  ``quoted_text``, ``target_document_unclear`` ("of that specification"), ``direction_mismatch`` ("section 9 above", but 9
  comes later), ``range_out_of_order``, ``target_deeper_than_tree`` (the cited part is deeper than the tree and
  no section above it can be linked).
- A ``resolved`` link with `partial` true has the reason ``target_deeper_than_tree``.
- ``external``: the words around it name another document (``named_document``, ``citation``);
  never linked.

Text in headings, contents lists and running headers and footers is not read: `SectionTree.references`
leaves those lines out, and a line that only prints a label ("Chapter 3: Using the build tool") is skipped.

`find_references(sections, review=...)` is the seam for a later model pass: `review` gets the finished
list and may return a changed one (for example with the ambiguous and unresolved ones retried).
"""

from __future__ import annotations

import bisect
import re
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from typing_extensions import TypedDict

from section_anything.export import heading_text
from section_anything.titles import fold

STATUSES = ("resolved", "ambiguous", "unresolved", "external")


class Reference(TypedDict):
    """One reference found in a section's text (`SectionTree.references`, `find_references`)."""

    source: int  # index of the section whose text holds the reference
    start: int  # character range in that section's text (`tree.text[sec["start"]:sec["end"]]`)
    end: int
    text: str  # the matched words, whitespace collapsed: "Section 4.2", "(b)" for a later list member
    expression_start: int  # range of the whole expression the item is part of ("clauses 3, 5 and 9")
    expression_end: int
    page: int | None  # 1-based page the reference starts on; None for sections without pages
    kind: str  # "single", "range" or "relative" (read from where it stands: "this Part", "subsection (2)")
    label: str  # the structural word, singular and lower case: "section", "schedule", "paragraph"
    number: str  # the number as written, lists and prefixes filled in: "12(3)(b)", "4 to 7", "" for "this Part"
    status: str  # "resolved", "ambiguous", "unresolved" or "external"
    reason: str | None  # why it is not a plain resolved link (also set on a partial link)
    targets: list[int]  # resolved: the target section; for a range every covered section, in order
    candidates: list[int]  # ambiguous: the sections that carry the number, nearest first
    range_start: int | None  # range: the sections of its two ends
    range_end: int | None
    partial: bool  # the target is deeper than the tree: `targets` is the nearest section that exists
    remainder: str  # partial: the part of the path below the target, "(3)(a)"


# --------------------------------------------------------------------------- vocabulary


@dataclass(frozen=True)
class Kind:
    """A structural word. `role`: "unit" (a numbered provision: also names bare numbers such as
    "4.2"), "minor" (a provision inside a unit: read from the referring section outwards),
    "container" (a division that holds units) or "attachment" (schedule, annex, appendix).
    `core` kinds are always read; the others only when the document's headings carry them or it
    calls its own provisions by them. `capital`: the word must be capitalised to count."""

    name: str
    role: str
    singular: tuple[str, ...]
    plural: tuple[str, ...] = ()
    core: bool = True
    capital: bool = False


LEXICON: tuple[Kind, ...] = (
    Kind("section", "unit", ("section", "sec.", "sect.", "s.", "§"), ("sections", "secs.", "sects.", "ss.", "§§")),
    Kind("subsection", "minor", ("subsection", "sub-section", "subsec."), ("subsections", "sub-sections")),
    Kind("clause", "unit", ("clause", "cl."), ("clauses", "cls.")),
    Kind("subclause", "minor", ("subclause", "sub-clause"), ("subclauses", "sub-clauses")),
    Kind("article", "unit", ("article", "art."), ("articles", "arts.")),
    Kind("paragraph", "minor", ("paragraph", "para.", "¶"), ("paragraphs", "paras.", "¶¶")),
    Kind("subparagraph", "minor", ("subparagraph", "sub-paragraph", "subpara.", "sub-para."),
         ("subparagraphs", "sub-paragraphs")),
    Kind("chapter", "unit", ("chapter", "chap.", "ch."), ("chapters", "chaps.")),
    Kind("part", "container", ("part",), ("parts",), capital=True),
    Kind("schedule", "attachment", ("schedule", "sched.", "sch."), ("schedules",)),
    Kind("annex", "attachment", ("annex", "annexe", "annexure"), ("annexes", "annexures")),
    Kind("appendix", "attachment", ("appendix", "app."), ("appendices", "appendixes"), capital=True),
    Kind("exhibit", "attachment", ("exhibit",), ("exhibits",), core=False, capital=True),
    Kind("attachment", "attachment", ("attachment",), ("attachments",), core=False, capital=True),
    Kind("title", "container", ("title",), ("titles",), core=False, capital=True),
    Kind("book", "container", ("book",), ("books",), core=False, capital=True),
    Kind("division", "container", ("division",), ("divisions",), core=False, capital=True),
    Kind("subdivision", "container", ("subdivision",), ("subdivisions",), core=False, capital=True),
    Kind("subpart", "container", ("subpart",), ("subparts",), core=False, capital=True),
    Kind("subchapter", "container", ("subchapter",), ("subchapters",), core=False, capital=True),
    Kind("rule", "unit", ("rule",), ("rules",), core=False),
    Kind("regulation", "unit", ("regulation", "reg."), ("regulations", "regs."), core=False),
)
BY_NAME = {k.name: k for k in LEXICON}
FORMS = {form: k for k in LEXICON for form in (*k.singular, *k.plural)}
# Outermost first: a container ends where one of its own kind or an outer kind starts.
RANK = {"schedule": 0, "annex": 0, "appendix": 0, "exhibit": 0, "attachment": 0, "book": 1, "part": 2, "subpart": 3,
        "title": 3, "chapter": 4, "subchapter": 5, "division": 5, "subdivision": 6}
UNIT_WORDS = ("section", "clause", "article", "paragraph", "rule", "regulation")  # what a document calls its provisions
SELF_WORD = re.compile(r"\bthis\s+(section|clause|article|paragraph|rule|regulation)\b(?!\s*\d)", re.I)

# A heading's number: a label and its number ("Chapter 3", "SCHEDULE 1", "§ 12", "Annexe IV"), or a bare one.
_ID = r"\d+[A-Za-z]{0,3}(?:[.-]\d+[A-Za-z]{0,2})*(?:\([0-9A-Za-z]{1,4}\))*|[IVXLC]+|[A-Z](?:\.\d+)*"
LABELLED = re.compile(rf"^(?P<word>§+|[^\W\d_]{{2,}}\.?)\s*(?P<id>{_ID})?\s*[.:—–-]?\s*$")
BARE = re.compile(rf"^(?P<id>{_ID})\s*[.:—–-]?\s*$")
PAREN = re.compile(r"^\((?P<id>\d{1,3}[A-Za-z]{0,3}|[a-zA-Z]{1,4})\)$")
INSIDE = "()"  # the kind of a section numbered "(2)" or "(a)": a part of the provision it is under
TITLE_LABEL = re.compile(r"^(?P<word>[^\W\d_]{3,})\s+(?P<id>\d+[A-Z]{0,3}|[IVXLC]+|[A-Z])\b(?!\.\d)")
TITLE_NUMBER = re.compile(r"^(?P<id>(?:[A-Z]|\d{1,3})(?:\.\d{1,3})+)\.?\s+\S")  # dotted only: not "3D printing"
CONTENTS_TITLE = re.compile(
    r"^\W*(?:(?:table of )?contents|list of [a-z ]{3,30}|arrangement of (?:sections|provisions|regulations)"
    r"|table of provisions)\W*$", re.I)
_ROMAN = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100}
# The name of a dated instrument: "... Act 1998", "... REGULATIONS 2004", "Regulation (EU) 2099/123".
_NOUNS = ("Act", "Order", "Regulation", "Regulations", "Rules", "Code", "Directive", "Convention", "Treaty", "Measure",
          "Ordinance", "Law", "Statute", "Agreement", "Protocol", "Charter")
_NOUN = "(?:" + "|".join(n for word in _NOUNS for n in (word, word.upper())) + ")"
INSTRUMENT = re.compile(
    rf"\b{_NOUN}\s+(?:of\s+|OF\s+)?\(?(?:1[6-9]|20)\d\d\b|\b(?:Regulation|Directive|Decision)\s+(?:\([A-Z]+\)\s+)?(?:No\.?\s*)?\d+/\d+")



def _components(number: str) -> tuple[str, ...]:
    """"12A.3(2)(a)" -> ("12a", "3", "2", "a"): the parts of a number, lower case."""
    return tuple(t.lower() for t in re.findall(r"[^.()\s-]+", number.strip().rstrip(".:—–-")))


def _roman(text: str) -> int | None:
    if not text or any(ch not in _ROMAN for ch in text):
        return None
    vals = [_ROMAN[ch] for ch in text]
    return sum(-v if v < nxt else v for v, nxt in zip(vals, [*vals[1:], 0], strict=True))


def _key(text: str) -> str:
    return fold(text)  # ligatures spelled out: result titles spell them out, the printed lines may not


def _flags(sec: dict[str, Any]) -> list[str]:
    return sec.get("flags") or []


@dataclass
class Target:
    """A section a reference can point at: its label kind (None for a bare number) and number parts."""

    index: int
    kind: str | None
    comps: tuple[str, ...]
    title_key: str
    run: int | None = None  # bare numbers: which run of the numbering it belongs to


class Targets:
    """The sections of a tree as reference targets: their labels and numbers, the runs of the bare
    numbering (a run ends where the numbering restarts), how far each labelled division reaches,
    and what the document calls the provisions of each run ("this section", "this paragraph")."""

    def __init__(self, sections: Sequence[dict[str, Any]], texts: Sequence[str] | None = None,
                 skip: set[int] | None = None, own_names: Sequence[str] = ()) -> None:
        self.sections = sections
        self.n = len(sections)
        self.texts = list(texts or ())
        self.own_names = {_key(n) for n in own_names if len(_key(n)) >= 4}  # what the running head calls the document
        self._self_words: dict[int, set[str]] = {}
        self.by_index: dict[int, Target] = {}
        self.by_key: dict[tuple[str | None, tuple[str, ...]], list[int]] = {}
        self.dynamic: dict[str, Kind] = {}
        self.title_words = self._title_words()
        skipped = set(skip or ()) | self._contents_like()
        self.skipped = skipped
        for i, sec in enumerate(sections):
            if i in skipped or {"front_matter", "doc_title"} & set(_flags(sec)):
                continue
            kind, comps = self._parse(sec)
            if kind is None and not comps:
                continue
            self.by_index[i] = Target(i, kind, comps, _key(str(sec.get("title") or "").lstrip(" —–-:")))
        self._drop_strays()
        self.labelled: set[str] = {t.kind for t in self.by_index.values() if t.kind not in (None, INSIDE)}  # type: ignore[misc]
        roman = {k for k in self.labelled if any(
            t.kind == k and len(t.comps) == 1 and len(t.comps[0]) > 1 and _roman(t.comps[0]) for t in self.by_index.values())}
        for t in self.by_index.values():
            self.by_key.setdefault((t.kind, t.comps), []).append(t.index)
            value = _roman(t.comps[0]) if t.kind in roman and len(t.comps) == 1 else None
            if value is not None:  # "Part III" is also Part 3
                self.by_key.setdefault((t.kind, (str(value),)), []).append(t.index)
        self.order = sorted(self.by_index)
        self._runs()
        self.unit: dict[int, str | None] = self._units(texts) if texts is not None else {}
        self.foreign = self._foreign(texts or ())
        self.self_words: Counter[str] = Counter()
        for text in texts or ():
            self.self_words.update(m.group(1).lower() for m in SELF_WORD.finditer(text))

    def _drop_strays(self) -> None:
        """A bare number that other numbers continue ("2" where "2.1" exists) is a section only where
        the next number continues it: a list item "2." in the middle of chapter 1, or a contents
        entry taken for a heading, is not a target."""
        bare = [i for i in sorted(self.by_index) if self.by_index[i].kind is None]
        longer = {self.by_index[i].comps[:n] for i in bare for n in range(1, len(self.by_index[i].comps))}
        for k, i in enumerate(bare):
            comps = self.by_index[i].comps
            nxt = self.by_index[bare[k + 1]].comps if k + 1 < len(bare) else ()
            if comps in longer and not (len(nxt) > len(comps) and nxt[:len(comps)] == comps):
                del self.by_index[i]

    def below(self, anchor: int, path: tuple[str, ...]) -> tuple[list[int], int]:
        """Follow parenthesised parts ("(2)", "(a)") down from `anchor` through sections numbered that
        way: (the sections reached, how many parts were matched)."""
        cur, depth = [anchor], 0
        for part in path:
            nxt = [c for c in self.by_key.get((INSIDE, (part,)), ()) if self._under(c, cur)]
            if not nxt:
                break
            cur, depth = nxt, depth + 1
        return cur, depth

    def _under(self, i: int, anchors: list[int]) -> bool:
        seen = 0
        parent = self.sections[i].get("parent")
        while parent is not None and seen < 12:
            if parent in anchors:
                return True
            if parent in self.by_index and self.by_index[parent].kind != INSIDE:
                return False  # another provision in between
            parent, seen = self.sections[parent].get("parent"), seen + 1
        return False

    def named_elsewhere(self, text: str) -> list[int]:
        """Where `text` names a dated instrument other than this document (the end of each name)."""
        out = []
        for start, end in _instrument_names(text):  # the matches of INSTRUMENT_NAME
            words = set(re.findall(r"\w+", text[start:end].lower())) - {"the", "of", "and", "for", "c", "to", "in", "on", "at"}
            if not (words <= self.title_words):
                out.append(end)
        return out

    def own_name(self, name: str, whole: bool = False) -> bool:
        """`name` is this document: every word of it is in the document's title (with `whole`, it is
        the whole title), or it is printed in the running head ("RFC 9716" on every page of RFC 9716)."""
        words = set(re.findall(r"\w+", name.lower())) - {"the", "of", "and", "for", "c"}
        if words and (words == self.title_words if whole else words <= self.title_words):
            return True
        key = _key(name)
        return len(key) >= 6 and any(key in own for own in self.own_names)

    def other_instrument(self, text: str) -> bool:
        """`text` names a dated instrument other than this document ("Widget Standards Act 1971 (c. 77)")."""
        m = INSTRUMENT.search(text)
        if m is None:
            return False
        words = set(re.findall(r"\w+", text[:m.end()].lower())) - {"the", "of", "and", "for", "c", "to", "in", "amendments"}
        return not (words <= self.title_words)

    def _foreign(self, texts: Sequence[str]) -> set[int]:
        """Sections whose bare references are to another document: those from a heading that names
        another dated instrument ("Widget Standards Act 1971 (c. 77)", "Part 7A of the Sample Records Act
        1986") or says it changes another text ("Amendments of ...", "Repeals", on a heading that
        is not a numbered section) up to the next numbered section or division of this document.
        Levels are not used: the unnumbered headings in between (inserted provisions,
        cross-headings) stay with it."""
        out: set[int] = set()
        foreign = False
        for i, sec in enumerate(self.sections):
            t = self.by_index.get(i)
            title = str(sec.get("title") or "")
            if self.other_instrument(title) or (AMENDING_TITLE.match(title) and not (t is not None and t.kind is None)):
                foreign = True
            elif t is not None and (t.kind is None or self._division(i)):
                foreign = False
            if foreign:
                out.add(i)
        return out

    def _title_words(self) -> set[str]:
        """The words of the document's own title: "section 5 of the Act" is this document when its
        title is an Act."""
        for i, sec in enumerate(self.sections):
            if "doc_title" in _flags(sec) or (i == 0 and not sec.get("number") and "front_matter" not in _flags(sec)):
                return set(re.findall(r"\w+", str(sec.get("title") or "").lower()))
        return set()

    def _contents_like(self) -> set[int]:
        """Sections under a contents or list heading ("List of Figures"): their entries are not targets."""
        out: set[int] = set()
        for i, sec in enumerate(self.sections):
            parent = sec.get("parent")
            listing = not sec.get("number") and CONTENTS_TITLE.match(str(sec.get("title") or ""))
            if listing or (parent is not None and parent in out):
                out.add(i)
        return out

    def _parse(self, sec: dict[str, Any]) -> tuple[str | None, tuple[str, ...]]:
        number = str(sec.get("number") or "").strip()
        if number:
            m = PAREN.match(number)
            if m:
                return INSIDE, _components(m.group("id"))
            m = BARE.match(number)
            if m:
                return None, _components(m.group("id"))
            m = LABELLED.match(number)
            if m:
                return self._kind_of(m.group("word")), _components(m.group("id") or "")
            return None, ()
        title = str(sec.get("title") or "")
        m = TITLE_LABEL.match(title)
        if m:  # the label is in the title: "Chapter 1 Introduction"
            kind = FORMS.get(m.group("word").lower())
            if kind is not None and (kind.role in ("container", "attachment") or kind.name == "chapter"):
                return kind.name, _components(m.group("id"))
        m = TITLE_NUMBER.match(title)
        if m:  # the number is in the title: "H.1. Finding Z"
            return None, _components(m.group("id"))
        return None, ()

    def _kind_of(self, word: str) -> str:
        w = word.lower()
        if w.startswith("§"):
            return "section"
        known = FORMS.get(w) or FORMS.get(w.rstrip(".")) or FORMS.get(w.rstrip(".") + ".")
        if known is not None:
            return known.name
        w = w.rstrip(".")
        if w not in self.dynamic:  # a label of the document's own: "Lesson 3", "Teil 2"
            plural = w + ("es" if w.endswith(("s", "x")) else "s")
            self.dynamic[w] = Kind(w, "container", (w,), (plural,), core=False)
        return w

    def kind(self, name: str) -> Kind:
        return BY_NAME.get(name) or self.dynamic.get(name) or Kind(name, "minor", ())

    def _runs(self) -> None:
        """Number the runs of each numbering in document order (the bare numbers, and each label's
        own: "Part 1, 2, 3"): a new run starts where the first part of a number goes back (1, 2, 3,
        then 1 again), repeats as a whole, or changes between digits and letters."""
        self.bare_order = [i for i in self.order if self.by_index[i].kind is None]
        state: dict[str | None, tuple[int, tuple[int, int], tuple[str, ...], int]] = {}
        runs = 0
        for i in self.order:
            t = self.by_index[i]
            if t.kind == INSIDE or not t.comps:
                continue
            head = t.comps[0]
            m = re.match(r"\d+", head)
            roman = _roman(head) if t.kind is not None and len(head) > 1 else None
            value = (0, int(m.group())) if m else (0, roman) if roman is not None else (1, ord(head[0]))
            prev = state.get(t.kind)
            again = prev is not None and t.comps == prev[2] and not self._same_title(t, self.by_index[prev[3]])
            if prev is None or value[0] != prev[1][0] or value < prev[1] or again:
                runs += 1
                t.run = runs
            else:
                t.run = prev[0]
            state[t.kind] = (t.run, value, t.comps, i)

    def _units(self, texts: Sequence[str]) -> dict[int, str | None]:
        """Per run of single numbers (1, 2, 3, ...): the word its sections call themselves by ("this
        section"), when one word clearly leads. Runs with dotted numbers have none."""
        counts: dict[int, Counter[str]] = {}
        dotted: set[int] = set()
        run: int | None = None
        for i in range(self.n):
            t = self.by_index.get(i)
            if t is not None and t.kind is None:
                run = t.run
                if len(t.comps) > 1:
                    dotted.add(run)
            elif t is not None and self._division(i):
                run = None  # text under a division heading belongs to no run until the numbering resumes
            if run is not None and i < len(texts):
                counts.setdefault(run, Counter()).update(m.group(1).lower() for m in SELF_WORD.finditer(texts[i]))
        out: dict[int, str | None] = {}
        for r, c in counts.items():
            top = c.most_common(2)
            lead = bool(top) and top[0][1] >= 3 and (len(top) == 1 or top[0][1] >= 4 * top[1][1])
            out[r] = top[0][0] if lead and r not in dotted else None
        return out

    # ---- lookups

    def lookup(self, kind: str | None, comps: tuple[str, ...]) -> list[int]:
        found = self.by_key.get((kind, comps))
        if found is None and kind is not None and len(comps) == 1:
            value = _roman(comps[0])  # "Chapter III" for a heading "Chapter 3"
            if value is not None and len(comps[0]) > 1:
                found = self.by_key.get((kind, (str(value),)))
        return list(found or ())

    def extends(self, i: int) -> bool:
        """The next bare-numbered section continues `i`'s number ("2" then "2.1"): `i` really is a
        section that holds others, not a stray list item."""
        comps = self.by_index[i].comps
        k = bisect.bisect_right(self.bare_order, i)
        if k >= len(self.bare_order):
            return False
        nxt = self.by_index[self.bare_order[k]].comps
        return len(nxt) > len(comps) and nxt[:len(comps)] == comps

    def extent_end(self, i: int) -> int:
        """Index just past the sections `i` holds, in document order: a labelled division runs to the
        next heading of its kind or of an outer kind, a bare number to the next number that does not
        continue it (or the next division)."""
        t = self.by_index[i]
        rank = RANK.get(t.kind) if t.kind is not None else None
        for j in self.order[bisect.bisect_right(self.order, i):]:
            o = self.by_index[j]
            if t.kind is None:
                if o.kind is None and o.comps[:len(t.comps)] != t.comps:
                    return j
                if self._division(j):
                    return j
            elif o.kind == t.kind:
                if o.comps != t.comps or not self._same_title(t, o):
                    return j
            elif o.kind is not None and rank is not None and RANK.get(o.kind, 99) < rank:
                return j
            elif o.kind is not None and rank == 0 and RANK.get(o.kind) == 0:
                return j
            elif t.kind == INSIDE and o.kind != INSIDE:
                return j
        return self.n

    def enclosing(self, source: int, kind: str) -> int | None:
        """The division of `kind` that `source` is in (or is)."""
        for j in reversed(self.order[:bisect.bisect_right(self.order, source)]):
            if self.by_index[j].kind == kind:
                return self.distinct([j, *self.lookup(kind, self.by_index[j].comps)], near=j) if self.extent_end(j) > source else None
        return None

    def in_attachment(self, i: int) -> int | None:
        """The schedule, annex or appendix that section `i` is in, if any."""
        for j in reversed(self.order[:bisect.bisect_right(self.order, i)]):
            k = self.by_index[j].kind
            if k is not None and RANK.get(k) == 0:
                return j if self.extent_end(j) > i else None
        return None

    def calls_itself(self, division: int, word: str) -> bool:
        """The text inside `division` uses "this <word>" for its own provisions."""
        if division not in self._self_words:
            found: set[str] = set()
            for i in range(division, min(self.extent_end(division), len(self.texts))):
                found.update(m.group(1).lower() for m in SELF_WORD.finditer(self.texts[i]))
            self._self_words[division] = found
        return word in self._self_words[division]

    def run_at(self, source: int, kind: str | None = None) -> int | None:
        """The run of bare numbers `source` stands in: its own, or the run that goes on around it.
        With `kind`, the run of that label's numbers: that of the last heading of the kind before
        `source`, unless a schedule or annex starts in between."""
        t = self.by_index.get(source)
        if kind is not None:
            for j in reversed(self.order[:bisect.bisect_right(self.order, source)]):
                if self.by_index[j].kind == kind:
                    return self.by_index[j].run if self.in_attachment(j) == self.in_attachment(source) else None
            return None
        if t is not None and t.kind is None:
            return t.run
        k = bisect.bisect_left(self.bare_order, source)
        prev = self.by_index[self.bare_order[k - 1]] if k > 0 else None
        nxt = self.by_index[self.bare_order[k]] if k < len(self.bare_order) else None
        if prev is not None and nxt is not None and prev.run == nxt.run:
            return prev.run
        low = prev.index if prev is not None else -1
        heads = [j for j in self.order if low < j <= source and self._division(j)]
        if not heads:
            return prev.run if prev is not None else None
        # under a division heading: the run that starts inside that division
        return nxt.run if nxt is not None and nxt.index < self.extent_end(heads[-1]) else None

    def _division(self, i: int) -> bool:
        kind = self.by_index[i].kind
        return kind not in (None, INSIDE) and self.kind(kind).role in ("container", "attachment")

    @staticmethod
    def _same_title(a: Target, b: Target) -> bool:
        x, y = a.title_key, b.title_key
        if not x or not y:
            return x == y
        return x == y or (min(len(x), len(y)) >= 8 and (x.startswith(y) or y.startswith(x)))

    def _reach(self, i: int) -> int:
        """Characters from `i` to the next section of its kind and depth with another number: a
        contents entry or a running head that was taken for a heading reaches a short way only."""
        t = self.by_index[i]
        start = int(self.sections[i].get("start") or 0)
        for j in self.order[bisect.bisect_right(self.order, i):]:
            o = self.by_index[j]
            if o.kind == t.kind and len(o.comps) == len(t.comps) and o.comps != t.comps:
                return int(self.sections[j].get("start") or 0) - start
        last = self.sections[-1]
        return int(last.get("end") or 0) - start

    def distinct_all(self, cands: list[int]) -> list[int]:
        """One section per real target: the same number with the same title is one heading printed
        more than once (a contents entry, a running head), and the copy that reaches furthest stands
        for it."""
        groups: list[list[int]] = []
        for c in sorted(set(cands)):
            for g in groups:
                if self._same_title(self.by_index[g[0]], self.by_index[c]):
                    g.append(c)
                    break
            else:
                groups.append([c])
        return [max(g, key=lambda i: (self._reach(i), -i)) if len(g) > 1 else g[0] for g in groups]

    def distinct(self, cands: list[int], near: int) -> int:
        """The copy that stands for `near` among `cands`."""
        mine = [c for c in set(cands) if self._same_title(self.by_index[near], self.by_index[c])]
        return max(mine, key=lambda i: (self._reach(i), -i)) if mine else near


class Vocabulary:
    """The structural words to read in one document, from its tree: the labels its headings carry,
    the unit words for its bare numbering, and the core words (so that a reference to a part that
    does not exist is reported, not missed)."""

    def __init__(self, targets: Targets) -> None:
        self.targets = targets
        kinds: dict[str, Kind] = {k.name: k for k in LEXICON if k.core or k.name in targets.labelled
                                  or (k.role == "unit" and targets.self_words[k.name] >= 2)}
        kinds.update(targets.dynamic)
        self.kinds = kinds
        self.forms: dict[str, tuple[Kind, bool]] = {}
        for k in kinds.values():
            for form in k.singular:
                self.forms[form] = (k, False)
            for form in k.plural:
                self.forms[form] = (k, True)
        words = sorted(self.forms, key=len, reverse=True)
        alt = "|".join(re.escape(w) + ("" if not w[-1].isalnum() else r"(?![\w-])") for w in words)
        self.keyword = re.compile(rf"(?<![\w§¶-])(?:(?P<det>this|these|the)\s+)?(?P<kw>{alt})", re.I)
        heads = {t.comps[0] for t in targets.by_index.values() if t.comps}
        self.letter_heads = {h for h in heads if not h[0].isdigit()}
        # How the document writes a unit word inside a sentence: "under section 5" or "in Section 5".
        style: Counter[bool] = Counter()
        for text in targets.texts:
            style.update(m.group(1)[0].isupper() for m in MID_SENTENCE.finditer(text))
        self.lower_case_units = style[False] >= 5 and style[False] >= 4 * style[True]

    def form(self, word: str) -> tuple[Kind, bool] | None:
        """(kind, plural) of a matched word, or None when its spelling rules it out ("part 2" in
        lower case, "S. 5" as initials)."""
        found = self.forms.get(word.lower())
        if found is None:
            return None
        kind, plural = found
        if kind.capital and not word[0].isupper():
            return None
        if word.lower() in ("s.", "ss.") and word != word.lower():
            return None
        return kind, plural


# --------------------------------------------------------------------------- detection


@dataclass
class Item:
    """One member of an expression: a path, or a range from `path` to `to`. `head` counts the leading
    parts written as a number ("12.3" is two); the rest came in parentheses."""

    start: int
    end: int
    path: tuple[str, ...]
    head: int
    to: tuple[str, ...] | None = None
    written: str = ""


@dataclass
class Mention:
    """A detected expression: `kind` with its `items`; `of` is the expression after "of" ("paragraph 3
    of Schedule 2"), `scope` a division named without a number ("of this Part": ("this", "part")).
    `marker` says which document the words around it mean: "own" (this document by name),
    "internal" ("of this Act", "hereof"), "external" or "unclear", with `why`. An expression with no items is "this Part" or "the Schedule" on its own."""

    start: int
    end: int  # of the expression itself
    stop: int  # of everything read, qualifier and tail included
    kind: Kind
    plural: bool
    det: str
    items: list[Item] = field(default_factory=list)
    of: Mention | None = None
    scope: tuple[str, str] | None = None
    marker: str | None = None
    why: str | None = None
    direction: str | None = None  # "above" or "below"
    title: str | None = None  # the section is named by a quoted title, not a number


_SUB = r"\((?:\d{1,3}[A-Za-z]{0,3}|[a-z]{1,3}|[A-Z]\d{0,2}|[IVXLC]{1,5})\)"
HEAD = re.compile(
    r"(?P<num>\d{1,4}(?:[A-Z]{1,3}|[a-z](?![a-z]))?(?:\.\d{1,4}[A-Z]{0,2})*(?:\.[a-z](?!\w))?)(?![\w%])"
    r"|(?P<let>[A-Z](?:\.\d{1,3})+)(?!\w)|(?P<rom>[IVXLC]{2,7})(?!\w)|(?P<one>[A-Z])(?!\w)")
SUBS = re.compile(rf"(?:{_SUB})+")
GAP = re.compile(r"[ \t]*\n?[ \t]*")
RANGE = re.compile(r"\s+(?:to|through|thru)\s+|[ \t]?[-–][ \t]?")  # not "—": "In subsection (2)— (a) ..." opens a list
LIST = re.compile(r"\s*,\s*(?:and|or)\s+|\s*,\s*|\s+(?:and|or|and/or)\s+|\s*&\s*")
MEASURE = re.compile(r"\s*(?:%|per\s?cent|days?|weeks?|months?|years?|hours?|minutes?|seconds?|times|working|business"
                     r"|or more|or fewer|or less)\b", re.I)
CHAIN = re.compile(r"\s*,?\s*(?P<w>of|in|to)\s+")
THIS_TAIL = re.compile(r"\s*,?\s*(?:of|in|to|under)\s+(?:this|these)\s+(?P<w>[A-Za-z][\w-]*)")
THE_TAIL = re.compile(r"\s*,?\s*(?:of|in|to)\s+the\s+(?P<w>[A-Z][a-z]+)\b(?!\s+(?:\d|[IVXLC]+\b|[A-Z]\b))")
HERE_TAIL = re.compile(r"\s*,?\s+(?:above|below|hereof|herein|hereto|hereunder)\b", re.I)
CITED_TAIL = re.compile(r"\s*,?\s*(?:of|in|to|from)\s+\[[^\]\n]{1,40}\]")
NAMED_TAIL = re.compile(r"\s*,?\s*(?P<w>of|to),?\s+(?P<det>the|that|those|said|such|an?)\s+(?:said\s+)?")
DIRECT_TAIL = re.compile(r"\s*,?\s*(?:of|to),?\s+(?=[A-Z][\w/.()-]*)(?!This\b|These\b)")
# "Section 5.6 of )": the name after "of" is not in the text (a PDF can print a link's words elsewhere on
# the page), and "Section 3 of draft-x": a name that is not capitalised. Either way, another document.
OF_NOTHING = re.compile(r"\s+of\s*(?=[).,;:\]\"“]|$)")
THEIRS = re.compile(r"\b(?:its|their)\s+$")
OF_OTHER = re.compile(r"\s+of\s+(?!(?:which|whom|each|all|both|any|some|its|their|our|it|them|those|these|this|that|the|a|an|said"
                      r"|such|same|one|two|three|four|five)\b)[a-z]")
ALSO_LISTED = re.compile(r"(?:\s*(?:,|,?\s*and|,?\s*or)\s+(?:Figures?|Tables?|Figs?\.|Equations?|Eqs?\.)\s+[\w.-]+)+")
GLOSS = re.compile(r"\s*\([^)\n]{1,60}\)")
DANGLING_TAIL = re.compile(r"\s+of,\s")  # "section 55 of, and Schedule 5 to, the 1992 Act"
# A citation before the reference: "[RFC7230], Section 3.1" (a key in brackets, then a comma) or "RFC 7230, Section 3.1".
CITED_BEFORE = re.compile(r"(?:\[[^\]\s]{1,40}\]\s*,|(?P<name>\b[A-Z]{2,}[- ]?\d[\w./:-]*)\s*,?)\s*\(?$")
NAME_TOKEN = re.compile(r"\s*(?:(?:1[6-9]|20)\d\d|[A-Z](?:[\w’'/-]|\.(?=\w))*\.?|\([^)\n]{1,30}\))")
NAME_NUMBER = re.compile(r"\s*\d(?:[\w/:-]|\.(?=\w))*")  # "RFC 7841", "ISO 9001:2015"
NAME_JOIN = re.compile(r"\s*,?\s+(?:of|and|for|on|in|to|the|&|etc\.?)(?=\s+(?:[A-Z]|\())")
PLAIN_NOUN = re.compile(r"(?:[a-z]+\s+){0,2}(?=(?:(?:1[6-9]|20)\d\d\s+)?[A-Z])")
MID_SENTENCE = re.compile(r"(?<=[a-z,] )((?:[Ss]ection|[Cc]lause|[Aa]rticle|[Pp]aragraph|[Rr]ule|[Rr]egulation)s?) \d")
LABEL_LINE = re.compile(r"[ \t]*(?:[:—–]|-\s)")


def detect(text: str, vocabulary: Vocabulary) -> list[Mention]:
    """The reference expressions in `text`, in order (stage one: no tree lookups beyond the vocabulary)."""
    out: list[Mention] = []
    pos = 0
    for m in vocabulary.keyword.finditer(text):
        if m.start() < pos:
            continue
        mention = _mention_at(text, m, vocabulary)
        if mention is None:
            continue
        if _label_line(text, mention, vocabulary):  # a label with its title: the rest of the line is not read either
            end = text.find("\n", mention.end)
            pos = len(text) if end < 0 else end
            continue
        out.append(mention)
        pos = mention.stop
    return out


def _label_line(text: str, mention: Mention, vocab: Vocabulary) -> bool:
    """The expression is a label, not a reference: a division's label alone on its line ("PART 5",
    "Chapter 9"; a unit word alone, "Section 4.2", is a table cell and is read, unless it is
    capitalised in a document that writes "section 4" in its sentences), or one opening a
    line and followed by a title ("Chapter 3: Using the build tool", "Schedule 12 — Keeping sample records")."""
    line_start = text.rfind("\n", 0, mention.start) + 1
    line_end = text.find("\n", mention.end)
    line_end = len(text) if line_end < 0 else line_end
    if text[line_start:mention.start].strip(" \t0123456789.-–—") or len(mention.items) != 1 or mention.of is not None \
            or mention.plural or mention.items[0].to is not None:
        return False  # a label is one number; only a number may stand before it ("2007 CHAPTER 15")
    rest = text[mention.end:line_end]
    if LABEL_LINE.match(rest):
        return True
    word = text[mention.start:mention.end].split()[0]
    heading_like = (mention.kind.role in ("container", "attachment") or mention.kind.name == "chapter" or word.isupper()
                    or (word[0].isupper() and vocab.lower_case_units))
    return not rest.strip() and heading_like  # "PART 5", "Chapter 9", "SECTION 3"; "Section 4.2" alone is a table cell


def _mention_at(text: str, m: re.Match[str], vocab: Vocabulary) -> Mention | None:
    found = vocab.form(m.group("kw"))
    if found is None:
        return None
    kind, plural = found
    det = (m.group("det") or "").lower()
    start = m.start("kw")
    word_end = m.end("kw")
    gap = GAP.match(text, word_end)
    tight = not m.group("kw")[-1].isalnum()  # "§4", "Sec.3"
    items: list[Item] = []
    if gap.end() > word_end or tight:
        first = _item(text, gap.end(), kind, plural, vocab, None, start)
        if first is not None and (m.group("kw").lower() not in ("s.", "ss.") or text[gap.end()].isdigit()):
            items.append(first)
    if not items:
        return _titled_mention(text, m, kind, plural, vocab) or _bare_mention(text, m, kind, plural, det, vocab)
    pos = items[-1].end
    while True:  # list members
        sep = LIST.match(text, pos)
        if sep is None:
            break
        nxt = _item(text, sep.end(), kind, plural, vocab, items[-1], sep.end())
        if nxt is None:
            break
        if nxt.head and not _listed(text, nxt, items[0], plural):
            break
        items.append(nxt)
        pos = nxt.end
    mention = Mention(start, pos, pos, kind, plural, det, items)
    _tail(text, mention, vocab)
    if mention.marker is None and THEIRS.search(text, max(0, start - 8), start):
        mention.marker, mention.why = "external", "named_document"  # "RFC 7252 describes this in its Section 11.3"
    cited = CITED_BEFORE.search(text[max(0, start - 48):start]) if mention.marker is None else None
    if cited is not None:
        if cited.group("name") and vocab.targets.own_name(cited.group("name")):
            mention.marker = "own"  # "RFC 9176, Section 9.4" inside RFC 9176
        else:
            mention.marker, mention.why = "external", "citation"
    return mention


TITLED = re.compile(r"\s+[“\"](?P<title>[^”\"\n]{3,90})[”\"]")
TITLED_IN = re.compile(r"\s*,?\s+(?:in|of)\s+(?:the\s+)?(?=[A-Z\[])")


def _titled_mention(text: str, m: re.Match[str], kind: Kind, plural: bool, vocab: Vocabulary) -> Mention | None:
    """A section named by its title in quotation marks: 'Section "Overview" in the Regex manual'
    (another document's), 'Section "Security Considerations"' (looked up by title)."""
    if plural or kind.role != "unit" or not m.group("kw")[0].isupper() or m.group("det"):
        return None  # 'a section "Entitled XYZ"' and 'In this Chapter "landlord" means' are not references
    t = TITLED.match(text, m.end("kw"))
    if t is None:
        return None
    mention = Mention(m.start("kw"), t.end(), t.end(), kind, False, "", title=" ".join(t.group("title").split()))
    tail = TITLED_IN.match(text, t.end())
    if THIS_TAIL.match(text, t.end()):
        mention.marker = "internal"
    elif tail is not None:
        end = _name_end(text, tail.end()) or tail.end()
        if vocab.targets.own_name(text[tail.end():end], whole=True):
            mention.marker = "own"
        else:
            mention.marker, mention.why = "external", "citation" if text[tail.end()] == "[" else "named_document"
        mention.stop = end
    elif not any(t.title_key == _key(mention.title or "") for t in vocab.targets.by_index.values()):
        return None  # quoted words that are no heading of this document and name no other
    return mention


def _bare_mention(text: str, m: re.Match[str], kind: Kind, plural: bool, det: str, vocab: Vocabulary) -> Mention | None:
    """"this Part", "this Schedule" (a division the document has), or "the Schedule" on its own."""
    word = m.group("kw")
    division = kind.role in ("container", "attachment") or kind.name == "chapter"
    if plural or kind.name not in vocab.targets.labelled or not division or not word[-1].isalnum():
        return None
    if det == "this" or (det == "the" and kind.role == "attachment" and word[0].isupper()):
        return Mention(m.start(), m.end(), m.end(), kind, False, det)
    return None


def _item(text: str, pos: int, kind: Kind, plural: bool, vocab: Vocabulary, prev: Item | None, start: int) -> Item | None:
    """A path at `pos`, with the end of a range when one follows. `prev` is the list member before
    it: a path given only in parentheses fills its leading parts in from `prev`. A hyphen makes a
    range after a plural word, between dotted numbers or before a part in parentheses; "Section 4-7"
    is one number."""
    path = _path(text, pos, kind, vocab, prev)
    if path is None:
        return None
    comps, head, end = path
    item = Item(start, end, comps, head, written=text[pos:end])
    sep = RANGE.match(text, end)
    if sep is None:
        return item
    to = _path(text, sep.end(), kind, vocab, Item(pos, end, comps, head))
    if to is None or to[0] == comps or (to[1] and MEASURE.match(text, to[2])) or not _same_class(to[0][-1], comps[-1]):
        return item  # the two ends of a range are of one kind: "(a) to (c)", "4 to 7"
    hyphen = not sep.group().strip().isalpha()
    inherited = text[sep.end()] == "("
    if not hyphen or inherited or plural or (head > 1 and to[1] == head):
        if inherited or (head > 0 and len(to[0]) == len(comps)):
            item.to, item.end, item.written = to[0], to[2], text[pos:to[2]]
    elif head == 1 and to[1] == 1 and len(comps) == 1 and len(to[0]) == 1:
        item.path, item.head, item.end, item.written = (*comps, *to[0]), 2, to[2], text[pos:to[2]]
    return item


def _class(part: str) -> str:
    """Digits, a roman numeral of several letters, a lower-case label or a capital one."""
    if part[0].isdigit():
        return "d"
    if len(part) > 1 and _roman(part) is not None:
        return "r"
    return "a"


def _same_class(a: str, b: str) -> bool:
    x, y = _class(a), _class(b)
    return x == y or ("d" not in (x, y) and (len(a) == 1 and a in _ROMAN or len(b) == 1 and b in _ROMAN))


def _path(text: str, pos: int, kind: Kind, vocab: Vocabulary, prev: Item | None) -> tuple[tuple[str, ...], int, int] | None:
    """(parts, how many of them are the written number, end) of the path at `pos`."""
    m = HEAD.match(text, pos)
    if m is not None:
        if text[m.end():m.end() + 1] in ("/", ":") and text[m.end() + 1:m.end() + 2].isdigit():
            return None  # 2099/123, 10:30
        if m.group("num") is None:
            if kind.role in ("unit", "minor") and m.group().split(".")[0].lower() not in vocab.letter_heads:
                return None  # "Section A" only where the document numbers with letters
            if m.group("one") == "I" and re.match(r"\s+[a-z]", text[m.end():]) and kind.role != "attachment":
                return None  # "Part I show"
        head = _components(m.group())
        subs = SUBS.match(text, m.end())
        if subs is None:
            return head, len(head), m.end()
        return (*head, *_components(subs.group())), len(head), subs.end()
    subs = SUBS.match(text, pos)
    if subs is None:
        return None
    comps = _components(subs.group())
    if prev is None:
        return (comps, 0, subs.end()) if kind.role == "minor" else None
    if len(prev.path) - len(comps) < prev.head:
        return None  # "section 5 and (2)": nothing to fill in from
    cut = len(prev.path) - len(comps)
    for p in range(cut, prev.head - 1, -1):  # "(b)" after 12(3)(a)(ii) replaces from the "(a)"
        if _same_class(prev.path[p], comps[0]):
            cut = p
            break
    return (*prev.path[:cut], *comps), prev.head, subs.end()


def _listed(text: str, item: Item, first: Item, plural: bool) -> bool:
    """A numbered list member counts: after a plural word, or shaped like the first member, and not
    a quantity ("section 5 and 12 months")."""
    if MEASURE.match(text, item.end):
        return False
    return plural or (item.head == first.head and item.path[0][0].isdigit() == first.path[0][0].isdigit())


def _tail(text: str, mention: Mention, vocab: Vocabulary) -> None:
    """Read what follows the items: "of this Part", "of Schedule 2", "of the 1998 Act", "of [RFC7230]", "above"."""
    pos = mention.end
    wide = mention.kind.role in ("container", "attachment")  # "Schedule 2 to the 1998 Act"
    m = THIS_TAIL.match(text, pos)
    if m is not None:
        found = vocab.form(m.group("w"))
        mention.marker, mention.stop = "internal", m.end()
        if found is not None and found[0].role != "minor" and found[0].name in vocab.targets.labelled:
            mention.scope = ("this", found[0].name)
        return
    m = CHAIN.match(text, pos)
    if m is not None and (m.group("w") != "to" or wide):
        kw = vocab.keyword.match(text, m.end())
        inner = _mention_at(text, kw, vocab) if kw is not None and not kw.group("det") else None
        if inner is not None and len(inner.items) == 1 and _holds(inner.kind, mention.kind, m.group("w")):
            mention.of, mention.stop = inner, inner.stop
            if inner.marker is not None:
                mention.marker, mention.why = inner.marker, inner.why
            return
    m = THE_TAIL.match(text, pos)
    if m is not None:
        found = vocab.form(m.group("w"))
        if found is not None and found[0].role == "attachment" and found[0].name in vocab.targets.labelled:
            mention.scope, mention.stop = ("the", found[0].name), m.end()
            return
    # "Section 3 and Figure 2 of RFC 4187", "Section 7.1 (RSAES-OAEP) of RFC 8017": the name comes after them
    also = ALSO_LISTED.match(text, pos)
    starts = [pos] if also is None else [also.end()]
    gloss = GLOSS.match(text, starts[0])
    if gloss is not None:
        starts.append(gloss.end())
    for at in starts:
        if _document_tail(text, at, mention, vocab, wide):
            return
    m = HERE_TAIL.match(text, pos)
    if m is not None:
        word = m.group().strip(" ,\n\t").lower()
        mention.stop = m.end()
        if word in ("above", "below"):  # says where to look, not which document: quoted text says "above" too
            mention.direction = word
        else:
            mention.marker = "internal"


def _document_tail(text: str, pos: int, mention: Mention, vocab: Vocabulary, wide: bool) -> bool:
    """A document named at `pos`: "of [RFC7230]", "of the 1998 Act", "of RFC 7841", "to, WSA 1979"."""
    m = CITED_TAIL.match(text, pos)
    if m is not None:
        mention.marker, mention.why, mention.stop = "external", "citation", m.end()
        return True
    m = NAMED_TAIL.match(text, pos)
    if m is not None and (m.group("w") == "of" or wide):
        plain = PLAIN_NOUN.match(text, m.end())
        name_end = _name_end(text, plain.end()) if plain is not None else None
        if plain is not None and name_end is not None:
            again = m.group("det") != "the" or bool(re.search(r"\b(?:same|said|principal|former|latter)\b", plain.group()))
            _named(text[plain.end():name_end], again, mention, vocab)
            mention.stop = name_end
            return True
    if DANGLING_TAIL.match(text, pos):
        mention.marker, mention.why = "unclear", "target_document_unclear"
        return True
    m = DIRECT_TAIL.match(text, pos)
    if m is not None and ("of" in m.group() or wide):
        name_end = _name_end(text, m.end()) or m.end()
        name = text[m.end():name_end]
        if name.strip().lower() in FORMS:
            mention.marker, mention.why = "unclear", "target_document_unclear"  # "of Schedule" with no number
        elif vocab.targets.own_name(name, whole=True):
            mention.marker = "own"
        else:
            mention.marker, mention.why = "external", "named_document"
        mention.stop = name_end
        return True
    if OF_NOTHING.match(text, pos) or OF_OTHER.match(text, pos):
        mention.marker, mention.why = "external", "named_document"
        return True
    return False


def _holds(outer: Kind, inner: Kind, word: str) -> bool:
    """"<inner> of <outer>" names a place inside `outer`: a division holds provisions and the
    divisions that rank below it ("Part 2 of Schedule 5", never "Schedule 5 of Part 2"), a unit
    holds the minor kinds ("subsection (2) of section 5"), a minor kind only another minor one."""
    if outer.role in ("container", "attachment"):
        if inner.role not in ("container", "attachment"):
            return True
        return RANK.get(outer.name, 50) < RANK.get(inner.name, 50)
    if word != "of" or inner.role != "minor":
        return False
    return outer.role in ("unit", "minor")


def _named(name: str, again: bool, mention: Mention, vocab: Vocabulary) -> None:
    """Which document a name after "of the" means. The document's own title ("of the Act" in an
    Act): this one. One general word that is not in the title, or comes with "that" or "the same"
    ("of that Act", "of the Schedule" where no schedule was found): unclear. Any other name: another."""
    words = set(re.findall(r"\w+", name.lower())) - {"the", "of", "and", "for", "c"}
    own = vocab.targets.own_name(name)
    plain = len(words) == 1 and not re.search(r"\d", name)
    if own and not again:
        mention.marker = "own"
    elif plain and (again or not vocab.targets.title_words or next(iter(words)) in FORMS):
        mention.marker, mention.why = "unclear", "target_document_unclear"
    else:
        mention.marker, mention.why = "external", "named_document"


def _name_end(text: str, pos: int) -> int | None:
    """End of a name starting at `pos`: capitalised words and brackets, joined by "of", "and", ...,
    up to a year ("the Sample Records Act 2018 (c. 12)"). A structural word after a joiner starts
    the next reference, not more of the name ("the 1998 Act and Section 3")."""
    m = NAME_TOKEN.match(text, pos)
    if m is None:
        return None
    end, words = m.end(), 1
    number = NAME_NUMBER.match(text, end)
    if number is not None and "\n" not in number.group() and not re.fullmatch(r"\s*(?:1[6-9]|20)\d\d", number.group()):
        return number.end()  # a designation: "RFC 7841"
    while words < 16:
        year = bool(re.fullmatch(r"\s*\d{4}", m.group())) and words > 1
        j = NAME_JOIN.match(text, end)
        m = NAME_TOKEN.match(text, j.end() if j is not None else end)
        if m is None or (year and not m.group().strip().startswith("(")):
            return end
        if j is not None and m.group().strip().lower() in FORMS:
            return end
        end, words = m.end(), words + 1
    return end


# --------------------------------------------------------------------------- resolution


@dataclass
class _Found:
    status: str
    reason: str | None = None
    targets: list[int] = field(default_factory=list)
    candidates: list[int] = field(default_factory=list)
    partial: bool = False
    remainder: str = ""


# The whole name, for telling this document's own from another's: "the Sample Records Act 2018", "the 1998 Act".
# Its words are capitalised or bracketed, joined by lower-case words only: "OF", "AND", "FOR" and "THE" are read as
# capitalised words ("CODE OF PRACTICE"), not also as joining words. Read both ways, each of them doubled the work on a
# run of capitals with no name at its end (hours on a long table of upper-case control names). The matches are the
# same: wherever a joining "OF" fits, the word "OF" fits too.
_INSTRUMENT_STEP = r"(?:[A-Z][\w’'.-]*|\([^)\n]{1,30}\))(?:,?\s+(?:(?:of|and|for|the|on|in|to|at|etc\.?|&)\s+)*)"
_INSTRUMENT_END = rf"{_NOUN}\s+(?:of\s+|OF\s+)?\(?(?:1[6-9]|20)\d\d\b"
_INSTRUMENT_OTHER = (r"\b(?:1[6-9]|20)\d\d\s+(?:Act|Order|Regulations|Rules|Code)\b"
                     r"|\b(?:Regulation|Directive|Decision)\s+(?:\([A-Z]+\)\s+)?(?:No\.?\s*)?\d+/\d+")
INSTRUMENT_NAME = re.compile(rf"(?:{_INSTRUMENT_STEP})*{_INSTRUMENT_END}|{_INSTRUMENT_OTHER}")
INSTRUMENT_STEP = re.compile(_INSTRUMENT_STEP)  # a word and what joins it to the next one
INSTRUMENT_END = re.compile(_INSTRUMENT_END)  # "Act 2018", "REGULATIONS 2004", "Act of 1998"
INSTRUMENT_OTHER = re.compile(_INSTRUMENT_OTHER)  # "1998 Act", "Regulation (EU) 2099/123"
INSTRUMENT_START = re.compile(r"[A-Z(]|\b[12]")  # where a match of INSTRUMENT_NAME can begin


def _instrument_names(text: str) -> list[tuple[int, int]]:
    """The spans of `INSTRUMENT_NAME.finditer(text)`, found in time linear in the text. The regex reads the rest of a
    run of capitalised words again from each capital letter in it, which costs the square of the run's length when no
    name ends the run (seconds for a few thousand words). A run is read in one way only, a word and its joining words at
    a time (`INSTRUMENT_STEP`), and the regex takes the furthest name end it reaches: from a position, that is the one
    reached from the next word, or else a name ending right there. Each position is worked out once."""
    if INSTRUMENT_END.search(text) is None:  # no name ends anywhere: only the other two forms can match
        return [m.span() for m in INSTRUMENT_OTHER.finditer(text)]
    reach: dict[int, int | None] = {}  # position -> end of the furthest name read from it

    def furthest(pos: int) -> int | None:
        path = []
        while pos not in reach:
            path.append(pos)
            step = INSTRUMENT_STEP.match(text, pos)
            if step is None:
                break
            pos = step.end()
        end = reach.get(pos)
        for p in reversed(path):
            if end is None:
                m = INSTRUMENT_END.match(text, p)
                end = m.end() if m else None
            reach[p] = end
        return end

    out: list[tuple[int, int]] = []
    pos = 0
    for c in INSTRUMENT_START.finditer(text):
        start = c.start()
        if start < pos:
            continue
        end = furthest(start)
        if end is None:
            other = INSTRUMENT_OTHER.match(text, start)
            end = other.end() if other else None
        if end is not None:
            out.append((start, end))
            pos = end
    return out


THIS_DOCUMENT = re.compile(r"\bthis\s+[A-Z][a-z]+\b|\bhere(?:of|in|to|under)\b")
# What follows a reference that is being amended ("after Schedule 3 insert", "in section 4, the words ...",
# "section 23 (...) is amended") and what stands before one ("Omit sections 16 to 19").
AMENDING = re.compile(r"\s*(?:\([^)\n]{1,80}\)\s*)?(?:,?\s*(?:there\s+(?:is|are|shall\s+be)\s+)?(?:insert(?:ed)?|substitut(?:e|ed)|omit(?:ted)?"
                      r"|repeal(?:ed)?)\b|\s*(?:is|are)\s+(?:amended|repealed|omitted)\b|,\s+the\s+words?\b)")
# Later in the same sentence: the reference names the provision an amendment is made in.
AMENDING_LATER = re.compile(r"\b(?:substitute|insert)\s*(?:[—–-]|“)|\bthere\s+(?:is|are|shall\s+be)\s+(?:inserted|substituted|added)\b"
                            r"|\b(?:is|are)\s+(?:amended|repealed|omitted|substituted)\b|\bshall\s+cease\s+to\s+have\s+effect\b")
# A heading that says its section makes changes to another text.
AMENDING_TITLE = re.compile(r"^\W*(?:(?:minor|consequential|further|other|related)\s+(?:and\s+\w+\s+)?)?"
                            r"(?:amendments?|repeals?|revocations?|insertion|substitution|extent\s+of\s+repeal)\b", re.I)
AMENDING_BEFORE = re.compile(r"\b(?:Omit|Repeal|omit|repeal)\s+$")
NAMED_REACH = 800  # characters a named instrument stays the subject of the numbered references after it
AMENDED = re.compile(r"\b(?:is|are|shall be|is hereby|are hereby)\s+(?:further\s+)?amended\b"
                     r"|\b(?:insert(?:ed)?|substitut(?:e|ed))\s*[—–-]|\b(?:insert|substitute)\s+“")
LEANS = re.compile(r"[\s,;]*(?:and|or|and/or)?[\s,]*(?:in|see|also|under|to|by|with)?\s*")
FULL_STOP = re.compile(r"\.\s+(?=[A-Z(“\"])")
SENTENCE_END = re.compile(r"[.;]\s+(?=[A-Z(“\"])|\n\s*\(\w{1,4}\)\s")


def _written(path: tuple[str, ...], head: int) -> str:
    return ".".join(path[:head]) + "".join(f"({p})" for p in path[head:])


class _Resolver:
    """Stage two for one referring section: each item of each mention to a `_Found`."""

    def __init__(self, targets: Targets, source: int, body: _Body, quoted: list[tuple[int, int]]) -> None:
        self.t = targets
        self.source = source
        self.body = body
        self.text = body.text
        self.foreign = source in targets.foreign or self._foreign_heading()
        amended = AMENDED.search(self.text)
        self.amended_from = amended.start() if amended is not None else None
        self.last_external: int | None = None
        self.quoted = quoted  # spans of the section's own text inside quotation marks
        self.local = self._local_numbers()
        self.named = targets.named_elsewhere(self.text)
        self.last_attachment: int | None = None

    def _foreign_heading(self) -> bool:
        """A section the referring one is under is headed by the name of another dated instrument."""
        i: int | None = self.t.sections[self.source].get("parent")
        seen = 0
        while i is not None and seen < 8:
            if self.t.other_instrument(str(self.t.sections[i].get("title") or "")):
                return True
            i, seen = self.t.sections[i].get("parent"), seen + 1
        return False

    def _local_numbers(self) -> set[str]:
        """The numbers of a long numbered list of worded items in the referring section's own text
        ("1. APPLICABILITY", "2. VERBATIM COPYING", ... at line starts, five or more in a row; not
        the steps of a calculation): "section 3" there may mean the list's (an embedded licence)."""
        found = sorted({int(n) for n in re.findall(r"(?m)^\s*(\d{1,3})[.)]\s+[A-Z][A-Za-z]", self.text)})
        out: set[str] = set()
        for k, n in enumerate(found):
            run = [n]
            while k + len(run) < len(found) and found[k + len(run)] == run[-1] + 1:
                run.append(found[k + len(run)])
            if len(run) >= 5:
                out.update(str(x) for x in run)
        return out

    def _context(self, mention: Mention, marked: bool) -> str | None:
        """A reason not to link a mention. `marked`: it says "of this Act" or "hereof", which settles
        everything except quoted text (where "this Act" is the quoted document's)."""
        at = self.body.at(mention.start)
        if any(a < at < b for a, b in self.quoted):
            return "quoted_text"
        if marked:
            return None
        if self.foreign:
            return "external_context"
        if self.amended_from is not None and mention.start > self.amended_from:
            return "external_context"
        if self.last_external is not None and mention.start - self.last_external <= 200 \
                and not SENTENCE_END.search(self.text, self.last_external, mention.start + 1):
            relative = not (mention.items and mention.items[0].head)
            if relative or LEANS.fullmatch(self.text, self.last_external, mention.start):
                return "external_context"  # "section 5 of the 1998 Act, subsection (2)", "... of the 1998 Act or section 7"
        if AMENDING.match(self.text, mention.stop) or AMENDING_BEFORE.search(self.text, max(0, mention.start - 12), mention.start):
            return "external_context"  # "after Schedule 3 insert", "in section 4, the words ... are repealed"
        cue = AMENDING_LATER.search(self.text, mention.stop, min(len(self.text), mention.stop + 300))
        if cue is not None and not FULL_STOP.search(self.text, mention.stop, cue.start() + 1):
            return "external_context"  # "In paragraph 8 of Schedule 7 (...)— (a) for “x” substitute “y”"
        if mention.items and mention.items[0].head:
            k = bisect.bisect_left(self.named, mention.start) - 1
            if k >= 0 and mention.start - self.named[k] <= NAMED_REACH \
                    and not THIS_DOCUMENT.search(self.text, self.named[k], mention.start):
                return "external_context"  # another instrument was named last
        return None

    def resolve(self, mention: Mention) -> list[tuple[Mention, Item | None, _Found]]:
        """(mention, item, result) for every item, the "of ..." expression's items first."""
        out: list[tuple[Mention, Item | None, _Found]] = []
        # "In Schedule 5, Part 1 ...": a division named just after a schedule or annex may be that one's
        self.after_attachment = (mention.kind.role == "container" and self.last_attachment is not None
                                 and mention.start - self.last_attachment <= 300)
        if mention.kind.role == "attachment" and mention.items:
            self.last_attachment = mention.stop
        inner: _Found | None = None
        if mention.of is not None:
            out.extend(self.resolve(mention.of))
            inner = out[-1][2]  # the qualifier has one item (`_tail`)
        if mention.marker == "external":
            found = [_Found("external", mention.why) for _ in mention.items or [None]]
            self.last_external = mention.stop
        elif mention.marker == "unclear":
            found = [_Found("unresolved", mention.why) for _ in mention.items or [None]]
        else:
            context = None if mention.marker == "own" else self._context(mention, mention.marker == "internal")
            if context is not None:
                found = [_Found("unresolved", context) for _ in mention.items or [None]]
            else:
                found = self._items(mention, inner)
        out.extend((mention, item, f) for item, f in zip(mention.items or [None], found, strict=True))
        return out

    def _items(self, mention: Mention, inner: _Found | None) -> list[_Found]:
        kind = mention.kind
        scope: int | None = None
        if mention.scope is not None:
            how, name = mention.scope
            if how == "this":
                scope = self.t.enclosing(self.source, name)
            else:
                only = self.t.distinct_all([i for i, t in self.t.by_index.items() if t.kind == name])
                scope = only[0] if len(only) == 1 else None
            if scope is None:
                return [_Found("unresolved", "no_enclosing_label" if how == "this" else "target_document_unclear")
                        for _ in mention.items or [None]]
        elif inner is not None:
            if inner.status != "resolved":
                return [_Found(inner.status, inner.reason, candidates=list(inner.candidates)) for _ in mention.items]
            scope = inner.targets[0]
        if mention.title is not None:  # by title: the one section headed so
            key = _key(mention.title)
            named = self.t.distinct_all([i for i, t in self.t.by_index.items() if t.title_key == key])
            return [_Found("resolved", targets=named) if len(named) == 1 else
                    _Found("ambiguous", "several_candidates", candidates=named) if named else _Found("unresolved", "no_such_title")]
        if not mention.items:  # "this Part", "the Schedule"
            if mention.det == "this":
                here = self.t.enclosing(self.source, kind.name)
                return [_Found("resolved", targets=[here]) if here is not None else _Found("unresolved", "no_enclosing_label")]
            only = self.t.distinct_all([i for i, t in self.t.by_index.items() if t.kind == kind.name])
            return [_Found("resolved", targets=only) if len(only) == 1 else _Found("unresolved", "target_document_unclear")]
        out = []
        for item in mention.items:
            first = self._path(kind, item.path, item.head, scope, inner)
            found = first if item.to is None else self._range(first, self._path(kind, item.to, item.head, scope, inner))
            if found.status == "resolved" and mention.direction is not None and found.targets[0] != self.source \
                    and (found.targets[0] > self.source) == (mention.direction == "above"):
                found = _Found("unresolved", "direction_mismatch", candidates=found.targets)  # "section 3 above", but 3 comes later
            out.append(found)
        return out

    def _range(self, first: _Found, last: _Found) -> _Found:
        for end in (first, last):
            if end.status != "resolved":
                return _Found(end.status, end.reason, candidates=list(end.candidates))
        a, b = first.targets[0], last.targets[0]
        if a == b:  # both ends inside one section: "subsections (2) to (4)"
            return _Found("resolved", first.reason, [a], partial=first.partial or last.partial, remainder=first.remainder)
        if b < a:
            return _Found("unresolved", "range_out_of_order", candidates=[a, b])
        ta, tb = self.t.by_index.get(a), self.t.by_index.get(b)
        covered = [a]
        if ta is not None and tb is not None:
            for j in self.t.order[bisect.bisect_right(self.t.order, a):bisect.bisect_left(self.t.order, b)]:
                o = self.t.by_index[j]
                if o.kind == ta.kind and len(o.comps) == len(ta.comps) and o.comps[:-1] == ta.comps[:-1] and o.run == ta.run \
                        and self.t.distinct(self.t.lookup(o.kind, o.comps), near=j) == j:
                    covered.append(j)
        covered.append(b)
        partial = first.partial or last.partial
        return _Found("resolved", "target_deeper_than_tree" if partial else None, covered, candidates=[a, b], partial=partial,
                      remainder=first.remainder)

    def _pools(self, kind: Kind, path: tuple[str, ...]) -> list[str | None]:
        """Where a kind's numbers live: under its own label when the document has one, and among the
        bare numbers for a unit word (and for an appendix or annex numbered by a bare letter)."""
        pools: list[str | None] = [kind.name] if kind.name in self.t.labelled else []
        if kind.role in ("unit", "minor") or (kind.role == "attachment" and not path[0][0].isdigit()):
            pools.append(None)
        return pools

    def _path(self, kind: Kind, path: tuple[str, ...], head: int, scope: int | None, inner: _Found | None) -> _Found:
        t = self.t
        if head == 0:  # "(2)", "(b)(ii)": below the section named after "of", or below the referring section
            anchor = scope if scope is not None else self.source
            lead = inner.remainder if inner is not None and inner.partial else ""
            if anchor in t.skipped or {"front_matter", "doc_title"} & set(_flags(t.sections[anchor])):
                return _Found("unresolved", "target_deeper_than_tree")
            return self._descend(_Found("resolved", targets=[anchor]), path, lead)
        pools = self._pools(kind, path)
        lo, hi = (scope, t.extent_end(scope)) if scope is not None and scope in t.by_index else (0, t.n)
        if scope is not None and scope in t.by_index and t.by_index[scope].kind is None:
            joined = [c for c in t.lookup(None, (*t.by_index[scope].comps, *path)) if lo <= c < hi]
            if joined and head == len(path):  # "paragraph 2 of clause 5" is 5.2
                return self._choose(joined, kind, len(path), True)
        cands: list[int] = []
        n = len(path)
        while n > 0 and not cands:
            for pool in pools:
                cands = [c for c in t.lookup(pool, path[:n]) if lo <= c < hi]
                if n < len(path) and n < head:  # "3.2.5" under "3.2": only a section that holds others
                    cands = [c for c in cands if t.by_index[c].kind is not None or t.extends(c)]
                if cands:
                    break
            else:
                n -= 1
        rest = f"{kind.name} {_written(path, head)}"
        if not cands:
            if scope is not None:
                return _Found("resolved", "target_deeper_than_tree", [scope], partial=True, remainder=rest)
            return self._in_attachment(kind, rest) or _Found("unresolved", "no_such_number" if pools else "no_such_label")
        found = self._choose(cands, kind, n, scope is not None)
        if found.status == "unresolved" and found.reason == "no_such_number" and scope is None:
            return self._in_attachment(kind, rest) or found
        if n < len(path) and found.status == "resolved":
            if n >= head:
                return self._descend(found, path[n:], "")
            found.partial, found.reason = True, "target_deeper_than_tree"
            found.remainder = _written(path, head)[len(_written(path[:n], n)):]
        return found

    def _in_attachment(self, kind: Kind, rest: str) -> _Found | None:
        """"paragraph 5" in a schedule whose paragraphs are not sections of the tree: the schedule
        itself, as a partial link."""
        home = self.t.in_attachment(self.source) if kind.role == "minor" else None
        word = {"subparagraph": "paragraph"}.get(kind.name, kind.name)
        if home is None or not self.t.calls_itself(home, word):
            return None  # only where the schedule's own text says "this paragraph"
        return _Found("resolved", "target_deeper_than_tree", [home], partial=True, remainder=rest)

    def _descend(self, found: _Found, parts: tuple[str, ...], lead: str) -> _Found:
        """From a found section down its parenthesised parts: to the section numbered that way when
        the tree has it, else a partial link to the deepest section that exists."""
        reached, depth = (self.t.below(found.targets[0], parts) if not lead else ([found.targets[0]], 0))
        if len(reached) > 1:
            return _Found("ambiguous", "several_candidates", candidates=reached)
        if depth == len(parts):
            return _Found("resolved", targets=reached)
        return _Found("resolved", "target_deeper_than_tree", reached, partial=True, remainder=lead + _written(parts[depth:], 0))

    def _choose(self, cands: list[int], kind: Kind, depth: int, scoped: bool = False) -> _Found:
        """One target among the sections that carry the number, or `ambiguous`. `scoped`: the
        candidates are already limited to the division the text names ("of Schedule 2")."""
        t = self.t
        distinct = t.distinct_all(cands)
        first = t.by_index[distinct[0]]
        bare = first.kind is None
        word = kind.name if kind.name in UNIT_WORDS else {"subparagraph": "paragraph"}.get(kind.name)
        srun = t.run_at(self.source, first.kind)
        home = t.in_attachment(self.source)

        def unit(c: int) -> str | None:
            run = t.by_index[c].run
            return t.unit.get(run) if run is not None and bare and depth == 1 else None

        if home is not None and not scoped:
            near_home = [c for c in distinct if t.in_attachment(c) in (None, home, c)]  # `c`: an annex itself
            if not near_home:  # "Section 2" inside Annex C is not Annex F's section 2
                return _Found("unresolved", "no_such_number")
            distinct = near_home
            first = t.by_index[distinct[0]]
        outside = home is not None or srun is None or all(t.by_index[c].run != srun for c in distinct)
        if bare and depth == 1 and first.comps[0] in self.local and self.source not in distinct and outside:
            # the referring section has a numbered list of its own with this number (an embedded document)
            return _Found("ambiguous", "local_numbering", candidates=distinct)
        if len(distinct) == 1:
            c = distinct[0]
            if bare and kind.role == "minor" and depth == 1 and not scoped:
                other_word = unit(c) is not None and unit(c) != word
                apart = t.by_index[c].run != srun and home != t.in_attachment(c)
                if other_word or apart:  # "paragraph 3" in a schedule is not section 3 of the body
                    return _Found("unresolved", "no_such_number")
            return _Found("resolved", targets=[c])
        pool = distinct
        settled = kind.role == "minor"
        if bare and word is not None:
            named = [c for c in distinct if unit(c) == word]
            if len(named) == 1:
                return _Found("resolved", targets=named)
            pool = named or [c for c in distinct if unit(c) is None] or distinct
            settled = settled or bool(named)
        # The referring section's own run of numbers comes first ("section 3" in a Part that restarts at
        # 1, "Part 2" among the Parts the section is in), except for a word that is not a minor one
        # inside a schedule or annex: "section 3" there is more likely the body's, so it stays
        # ambiguous unless the document's own words settle it.
        same = [c for c in pool if srun is not None and t.by_index[c].run == srun]
        if len(same) == 1 and (settled or (home is None and not self.after_attachment)):
            return _Found("resolved", targets=same)
        near = sorted(pool, key=lambda c: (t.by_index[c].run != srun or srun is None, abs(c - self.source)))
        return _Found("ambiguous", "several_candidates", candidates=near)


# --------------------------------------------------------------------------- entry points


@dataclass
class _Body:
    """The text of a section that is read for references: `text` joins the kept pieces of the
    section's own text with newlines; `at` maps an offset in it back to the section's text."""

    text: str
    starts: list[int]  # offsets of the pieces in `text`
    raw: list[int]  # their offsets in the section's text
    pages: list[int | None]

    def at(self, pos: int) -> int:
        k = max(bisect.bisect_right(self.starts, pos) - 1, 0)
        return self.raw[k] + (pos - self.starts[k]) if self.starts else pos

    def span(self, start: int, end: int) -> tuple[int, int]:
        """[start, end) of the read text as a range of the section's text. When the pieces it runs
        over are not in the section's order (a row put back together), the range of its first piece."""
        a, b = self.at(start), self.at(end - 1) + 1
        if a < b <= a + 3 * (end - start) + 200:
            return a, b
        k = max(bisect.bisect_right(self.starts, start) - 1, 0)
        nxt = self.starts[k + 1] - 1 if k + 1 < len(self.starts) else len(self.text)
        return a, a + (min(end, nxt) - start)

    def page(self, pos: int) -> int | None:
        return self.pages[max(bisect.bisect_right(self.starts, pos) - 1, 0)] if self.pages else None


def _body(text: str, pieces: Sequence[tuple[int, int, int | None]]) -> _Body:
    """The pieces of `text` joined by newlines. A piece that ends in a hyphenated word ("see Sec-")
    before one that starts in lower case ("tion 4.10") is joined to it without the hyphen."""
    parts, starts, raw, pages = [], [], [], []
    pos = 0
    glue = False  # the piece before ended in a hyphen that was dropped
    for k, (a, b, page) in enumerate(pieces):
        a, b = max(0, a), min(len(text), b)
        if b <= a:
            continue
        if parts and not glue:
            parts.append("\n")
            pos += 1
        nxt = pieces[k + 1] if k + 1 < len(pieces) else None
        glue = (nxt is not None and b - a >= 3 and text[b - 1] == "-" and text[b - 2].isalpha()
                and text[max(0, nxt[0]):nxt[1]][:1].islower())
        if glue:
            b -= 1
        starts.append(pos)
        raw.append(a)
        pages.append(page)
        parts.append(text[a:b])
        pos += b - a
    return _Body("".join(parts), starts, raw, pages)


def _heading_end(sec: dict[str, Any], text: str) -> int:
    """Offset in `text` just past the line(s) that print the section's heading (0 when it has none)."""
    head = _key(heading_text(sec))
    if not head or "front_matter" in _flags(sec):
        return 0
    acc, pos = "", 0
    for line in text.split("\n")[:3]:
        acc += _key(line)
        if acc.startswith(head):
            return min(len(text), pos + len(line) + 1) if len(acc) - len(head) <= 3 else pos
        if not head.startswith(acc):
            break
        pos += len(line) + 1
    return 0


QUOTE_MAX = 20000  # a quoted block with no closing mark stops counting after this many characters
QUOTE_INLINE = 400  # a quotation opened in the middle of a line closes within this many characters, or is a stray mark


def _quoted(text: str, state: tuple[int, int] | None) -> tuple[list[tuple[int, int]], tuple[int, int] | None]:
    """Spans of `text` inside curly quotation marks. A quotation that opens a line after a dash or a
    colon ("insert—", "as follows:") is a block (inserted or quoted provisions): it runs to its
    closing mark, nested quotations counted, over section boundaries. Any other is a phrase and must
    close within a few hundred characters, so that one stray mark does not hide the rest of the
    document. `state`: (depth,
    characters since it opened) of a block still open from the sections before. Returns the spans
    and the state at the end of `text`."""
    spans: list[tuple[int, int]] = []
    depth, open_at = (state[0], -state[1]) if state is not None else (0, 0)
    marks = list(re.finditer("[“”]", text))
    k = 0
    while k < len(marks):
        m = marks[k]
        k += 1
        if depth and m.start() - open_at > QUOTE_MAX:
            spans.append((max(open_at, 0), min(len(text), open_at + QUOTE_MAX)))
            depth = 0
        if depth:
            depth += 1 if m.group() == "“" else -1
            if depth == 0:
                spans.append((max(open_at, 0), m.end()))
        elif m.group() == "“":
            if text[:m.start()].rstrip()[-1:] in ("—", "–", ":", "-") and "\n" in text[:m.start()][-3:]:
                depth, open_at = 1, m.start()  # a block
                continue
            level = 1
            for j in range(k, len(marks)):  # a phrase: its own closing mark, close by
                if marks[j].start() - m.start() > QUOTE_INLINE:
                    break
                level += 1 if marks[j].group() == "“" else -1
                if level == 0:
                    spans.append((m.start(), marks[j].end()))
                    k = j + 1
                    break
    if depth == 0:
        return spans, None
    spans.append((max(open_at, 0), min(len(text), open_at + QUOTE_MAX)))
    return spans, ((depth, len(text) - open_at) if len(text) - open_at <= QUOTE_MAX else None)


Review = Callable[[list[Reference], Sequence[dict[str, Any]]], list[Reference]]


def find_references(sections: Sequence[dict[str, Any]], *,
                    keep: Sequence[Sequence[tuple[int, int, int | None]] | None] | None = None,
                    skip: set[int] | None = None, own_names: Sequence[str] = (),
                    review: Review | None = None) -> list[Reference]:
    """Every internal cross-reference in `sections`, in reading order (`Reference`).

    `sections` are section dicts (as in `SectionTree.sections` or `to_dict(text=True)`) with `text`:
    the section's own text. `level` and `flags` give the hierarchy when `parent` is missing. A
    leading heading line is not read. `keep[i]` lists the (start, end, page) pieces of section `i`'s
    text to read, for a caller that knows which lines are running headers or contents entries;
    `skip` holds sections that are neither read nor linked to (contents entries taken for sections).
    Sections under a contents or list heading are left out as well. `own_names` are other names
    the document goes by (what its running head prints, "RFC 9716"): "Section 4 of RFC 9716" is
    then this document's, as "of the <title>" always is.

    Nothing is guessed: a reference whose number several sections carry is ``ambiguous`` with its
    candidates, one with no target is ``unresolved`` with a reason, and one to another document is
    ``external``. `review`, when given, is called with the finished list and the sections and
    returns the list to use: the place for a later pass over the ambiguous and unresolved ones.

    The result is the same for the same input."""
    secs = [dict(s) for s in sections]
    if any("parent" not in s for s in secs):
        from section_anything.api import link_sections

        link_sections(secs)
    bodies: list[_Body] = []
    for i, sec in enumerate(secs):
        text = str(sec.get("text") or "")
        pieces = keep[i] if keep is not None and keep[i] is not None else [(_heading_end(sec, text), len(text), sec.get("page_start"))]
        bodies.append(_body(text, pieces))
    targets = Targets(secs, [b.text for b in bodies], skip, own_names)
    vocabulary = Vocabulary(targets)
    out: list[Reference] = []
    quoting: tuple[int, int] | None = None
    for i, body in enumerate(bodies):
        quoted, quoting = _quoted(str(secs[i].get("text") or ""), quoting)
        if i in targets.skipped or not body.text:
            continue
        resolver = _Resolver(targets, i, body, quoted)
        for mention in detect(body.text, vocabulary):
            for m, item, found in resolver.resolve(mention):
                out.append(_reference(i, body, m, item, found))
    out.sort(key=lambda r: (r["source"], r["start"], r["end"]))
    return review(out, secs) if review is not None else out


def _reference(source: int, body: _Body, m: Mention, item: Item | None, found: _Found) -> Reference:
    start, end = (item.start, item.end) if item is not None else (m.start, m.end)
    relative = item is None or item.head == 0
    is_range = item is not None and item.to is not None
    number = ""
    if item is not None:
        number = _written(item.path, item.head) + (f" to {_written(item.to, item.head)}" if item.to is not None else "")
    ends = found.candidates if is_range and found.status == "resolved" and len(found.candidates) == 2 else None
    words = " ".join(body.text[start:end].split())
    a, b = body.span(start, end)
    ea, eb = body.span(m.start, m.end)
    return {
        "source": source, "start": a, "end": b,
        "text": words,
        "expression_start": ea, "expression_end": eb,
        "page": body.page(start),
        "kind": "range" if is_range else "single" if m.title is not None else "relative" if relative else "single",
        "label": m.kind.name, "number": f'"{m.title}"' if m.title is not None else number,
        "status": found.status, "reason": found.reason,
        "targets": list(found.targets),
        "candidates": list(found.candidates) if found.status == "ambiguous" else [],
        "range_start": ends[0] if ends else found.targets[0] if is_range and found.targets else None,
        "range_end": ends[1] if ends else found.targets[-1] if is_range and found.targets else None,
        "partial": found.partial, "remainder": found.remainder,
    }


def tree_references(tree: Any, review: Review | None = None) -> list[Reference]:
    """`find_references` for a `SectionTree`: with its extraction, running headers and footers,
    contents lines and each section's heading lines are left unread, references that run over a
    line or page break are read whole, and each reference carries its page."""
    sections = [{**s, "text": tree.text[s.get("start", 0):s.get("end", 0)]} for s in tree.sections]
    ext = tree.extraction
    if ext is None or len(tree.resolved) != len(tree.sections):
        return find_references(sections, review=review)
    from section_anything.docling_input import has_pages
    from section_anything.export import heading_lines
    from section_anything.structure import furniture_of, listing_of, toc_of

    paged = has_pages(ext)  # a Docling document without pages: each reference's page is None
    unread = furniture_of(ext) | toc_of(ext).lines | listing_of(ext)
    listed = toc_of(ext).lines | listing_of(ext)
    lines = ext.lines
    starts = [s["first_line"] for s in tree.resolved]
    keep: list[list[tuple[int, int, int | None]]] = []
    skip: set[int] = set()
    for k, (sec, res) in enumerate(zip(tree.sections, tree.resolved, strict=True)):
        stop = starts[k + 1] if k + 1 < len(starts) else len(lines)
        seg = []
        for ln in lines[res["first_line"]:stop]:
            # A wrapped reference's number alone on its line ("... as described in Section" / "5.5.") looks
            # like a page number to the furniture rules: it is read when the line before ends in the word.
            wrapped = (ln.i in unread and ln.i not in listed and seg and seg[-1].page == ln.page
                       and WRAPPED_NUMBER.match(ln.text.strip()) and seg[-1].text.split()[-1:] != []
                       and seg[-1].text.split()[-1].lower() in FORMS)
            if ln.i not in unread or wrapped:
                seg.append(ln)
        if res["first_line"] in listed:
            skip.add(k)
        if "front_matter" not in sec["flags"] and seg:
            seg = seg[max(heading_lines(seg, heading_text(sec)), 0):]
        seg = _rows(seg)
        keep.append([(ln.start - sec["start"], ln.end - sec["start"], ln.page if paged else None) for ln in seg])
    heads: Counter[str] = Counter()
    for i in furniture_of(ext):
        heads[" ".join(lines[i].text.split())] += 1
    often = max(3, len(ext.pages) // 3)  # printed on a third of the pages or more: the running head
    own = [text for text, n in heads.items() if n >= often]
    return find_references(sections, keep=keep, skip=skip, own_names=own, review=review)


WRAPPED_NUMBER = re.compile(r"^(?:\d{1,3}|[A-Z])(?:\.\d{1,3})*(?:\([0-9a-z]{1,3}\))*[.,;:)]*$")


def _rows(lines: list[Any]) -> list[Any]:
    """`lines` with the pieces of one printed line put back in order. A PDF can draw a line in
    several pieces (a link's words apart from the sentence around them), and the extractor can then
    return them out of order: "... See" / "of [RFC2330]" / "for the definition" / "Section 11.3".
    Pieces on the same baseline that touch end to start are one row, read left to right at the
    place of the piece that came first. Columns stay apart: there is a gutter between them."""
    rows: dict[tuple[int, int], list[int]] = {}
    for k, ln in enumerate(lines):
        rows.setdefault((ln.page, round(ln.y0)), []).append(k)
    chain_of: dict[int, list[int]] = {}
    for members in rows.values():
        if len(members) < 2:
            continue
        members.sort(key=lambda k: lines[k].x0)
        chain = [members[0]]
        for k in members[1:]:
            prev, ln = lines[chain[-1]], lines[k]
            touching = -0.3 * ln.size <= ln.x0 - prev.x1 <= 1.0 * ln.size and abs(ln.size - prev.size) <= 0.5
            if touching and abs(ln.y0 - prev.y0) <= 0.2 * ln.size:
                chain.append(k)
            else:
                chain = [k]
                continue
            for j in chain:
                chain_of[j] = chain
    out: list[Any] = []
    done: set[int] = set()
    for k in range(len(lines)):
        if k in done:
            continue
        for j in chain_of.get(k, [k]):
            if j not in done:
                done.add(j)
                out.append(lines[j])
    return out


def referenced_sections(references: Sequence[Reference], sources: Sequence[int], limit: int) -> list[tuple[int, list[int]]]:
    """Up to `limit` sections that the `sources` sections refer to, in the order the references
    appear: (target, the sources that refer to it). Resolved links only; a range gives its two
    ends; the sources themselves are left out. For the optional expansion in `chunk_sections` and
    the MCP server's ``read_sections``."""
    wanted = set(sources)
    found: dict[int, list[int]] = {}
    for ref in references:
        if ref["source"] not in wanted or ref["status"] != "resolved":
            continue
        ends = [ref["range_start"], ref["range_end"]] if ref["kind"] == "range" else ref["targets"]
        for target in ends:
            if target is None or target in wanted or (target not in found and len(found) >= limit):
                continue
            by = found.setdefault(target, [])
            if ref["source"] not in by:
                by.append(ref["source"])
    return list(found.items())


def reference_records(tree: Any) -> list[dict[str, Any]]:
    """`tree.references()` with each target written out, for reading without the tree: every
    record also has `source_number`, `source_title`, `document_start` and `document_end` (the
    reference's character range in `tree.text`), and `target_sections` and `candidate_sections`,
    lists of ``{"index", "number", "label", "title", "page_start", "number_read"}`` (`label` is the structural
    word of the target's heading, "schedule" for "SCHEDULE 1", or None for a bare number). What
    ``section-anything FILE.pdf --references`` prints."""
    sections = tree.sections
    labels = Targets(sections).by_index

    def described(i: int) -> dict[str, Any]:
        sec = sections[i]
        label = labels[i].kind if i in labels and labels[i].kind != INSIDE else None
        read = ".".join(labels[i].comps).upper() if i in labels and labels[i].kind != INSIDE else ""
        return {"index": i, "number": sec["number"], "label": label, "title": sec["title"], "page_start": sec["page_start"],
                "number_read": read}  # the number as the resolver read it ("H.1" from a title "H.1. Finding Z")

    out = []
    for ref in tree.references():
        src = sections[ref["source"]]
        at = int(src.get("start") or 0)
        out.append({**ref, "source_number": src["number"], "source_title": src["title"],
                    "document_start": at + ref["start"], "document_end": at + ref["end"],
                    "target_sections": [described(i) for i in ref["targets"]],
                    "candidate_sections": [described(i) for i in ref["candidates"]]})
    return out
