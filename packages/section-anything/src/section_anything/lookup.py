"""Number-first section lookup: which stored section an instruction refers to.

An instruction such as "Refer to section 2.2.4.1(b) paragraph 3", "In chapter 2: see item 4" or
"Check the 'Storage conditions' section" names one part of a long document. `lookup_section` finds
the stored section that contains it with rules only: the number is read with a generic pattern,
looked up in a table keyed by section number (exact printed form first, then the normalised form,
then the longest stored parent), and whatever is deeper than the stored section ("(b) paragraph 3")
is located in that section's text as a character span. Label words (section, part, paragraph,
item ...) are not matched by name: the document's own headings say which word names which depth. Only a word
those headings print is held to its kind: "Part II" is not "Chapter II" in a document with parts, and a
bracketed part stays in the heading that prints the cited word ("Section 18(2)" is Section 18, not an appendix's
"18.2."); "section" names any heading.
A reference with no number is found by its title. Several candidates are ranked by the stated
context, by the depth and label word of the heading, and a number that is unique in the document
wins. Back matter (appendices, annexes, schedules, forms ...) repeats the main text's numbers, so a number that
still names several sections goes to the part the citation names ("Appendix B, item 3"), or to the main text when
it names none. What is still ambiguous is returned as candidates, or handed to an optional
`choose` callable (the place for a model call). No model is called by default.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, TypedDict

from section_anything.references import TITLE_LABEL
from section_anything.references import _heading_end as _heading_lines_end
from section_anything.titles import fold

__all__ = ["Lookup", "SectionIndex", "lookup_section", "number_path", "section_numbers"]

STEPS = ("exact", "parent", "context", "title", "choice", "fallback", "ambiguous", "none")
# The steps that can answer with the section the citation names itself; "parent" and "fallback" answer with another
# one. Whether a result is the named section is `is_named_section` (it also needs an empty remainder).
NAMED_STEPS = ("exact", "context", "title", "choice")


class Lookup(TypedDict):
    """What `lookup_section` and `SectionTree.lookup` return."""

    sections: list[int]  # the section found (one index); several when `step` is "ambiguous"; empty when "none"
    step: str  # which step answered: one of `STEPS`
    number: str  # the cited number as the instruction writes it, or ""
    remainder: str  # the part of the citation deeper than the stored section ("(b)", "paragraph 3"), or ""
    remainder_start: int | None  # character span of the remainder in the section's own text, when it was found
    remainder_end: int | None
    candidates: list[int]  # ranked candidate sections, best first, up to `limit`
    note: str  # why nothing or several ("no number", "no such number", ...), how a lettered number not stored was
    # placed, and, when a nearby section answers, that it does ("section 4.1.2 is not in the tree; nearest is 4.1";
    # "paragraph 2 of section 2.1 is not a section in the tree; section 2.1 holds it" when 2.1 is stored and only
    # the paragraph is cited)
    section_number: str  # the found section's number as the lookup sees it (stored, or recovered from its heading), or ""
    section_title: str  # the found section's title without a recovered number, or ""
    is_named_section: bool  # True: `sections` holds the one section the cited number (or title) names itself; False: a
    # nearby section instead (the parent of the cited number, ...), several sections, or none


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
# A number: 3, 3.1, 3.1.2, A, A.2, IV, 2(a)(1), 2a, 587BB(f), 3-1, 1240L–2(e), (a)(1), and letter-prefixed forms such as
# S1.3.1, A1.2 and B12. A letter suffix of two or three letters must be upper case ("587BB"), so that "2nd" and "3rd"
# are not numbers.
NUM = (r"(?:(?:[0-9]+(?:[A-Z]{1,3}|[a-z])?|[A-Z][0-9]+(?:[A-Z]{1,3}|[a-z])?|[A-Z]|[IVXLC]+)(?:[.\-–][0-9A-Za-z]+)*"
       r"(?:\([0-9A-Za-z]{1,4}\))*|(?:\([0-9A-Za-z]{1,4}\))+)")
# After a label word a number may also end in two lower-case letters ("Clause 8ab(14)"), but not in an ordinal's
# ("2nd", "3rd", "4th"). A bare number keeps one lower-case letter at most.
_NUM_LABELLED = NUM.replace(r"(?:(?:[0-9]+(?:[A-Z]{1,3}|[a-z])?",
                            r"(?:(?:[0-9]+(?:[A-Z]{1,3}|(?!(?:st|nd|rd|th)(?![a-z]))[a-z]{1,2})?", 1)
assert _NUM_LABELLED != NUM
# A single lower-case letter counts as a number only after an inner word and a space ("item a", "point b"; not
# the "s" of "rules", not "the item a customer brings"), or after "appendix" ("appendix b"; "annex a copy" is no
# citation). A number may carry its own word ("§ Part IIIC", "see Appendix A"): that word is the label, the rest the
# number.
_INNER = "|".join(w for w in LABEL_WORDS if GENERIC_DEPTH.get(w, 0) >= 2)
MENTION = re.compile(rf"(?:(?<![\w])(?:(?P<label>(?i:{_LW})\.?)\s*(?:(?P<inner>(?i:{_LW}))\s+)?(?P<num>{_NUM_LABELLED})"
                     rf"|(?P<label3>(?i:{_INNER}))\s+(?P<num3>[a-z])(?![\w'’])"
                     rf"|(?P<label4>(?i:appendix))\s+(?P<num4>[a-z](?:\.[0-9]{{1,3}})*)(?![\w'’]))"
                     rf"|(?<![\w.(])(?P<num2>{NUM}))(?![\w])")
PARAGRAPH = re.compile(r"\b(?:paragraph|para\.?)\s+(\d{1,3})\b", re.I)
QUOTED = re.compile(r"(?:[\"“”]([^\"“”]{3,120})[\"“”]|(?<!\w)['‘]([^'‘’]{3,120})['’](?!\w))")  # not the apostrophe of "company's"
OF = re.compile(r"\s*,?\s*(?:of|in|under|within)\s+(?:the\s+)?", re.I)  # "Division 3 of Part 2": what follows is the scope
PARA_BREAK = re.compile(r"\n\s*\n|\n(?=\S)")
_ROMAN = re.compile(r"[ivxlc]+")
PLAIN_NUMBER = re.compile(r"^(?P<id>\d{1,3}|[A-Z])[.:]\s+\S")  # "3. Method", "A: Notation"
DOTTED_TITLE = re.compile(r"^(?P<id>(?:[A-Z]|\d{1,3})(?:\.\d{1,3})+)[.:]?\s+\S")  # "2.2.4 Calls", "2.2.4: Calls", "C.2. Forms"
# Numbers a heading may carry in its title when the number field is empty (lookup side only; the tree is not
# changed): a label word with a number of any printed form ("Section 7b", "Item S1.3.1", "Part 2.5", "Appendix A.2",
# "Clause 8ab"), or a dotted number with a letter prefix or a lower-case suffix ("S1.3.1 Scope", "2.1a Terms").
# Undotted "3a" or "2x" alone is not read: it needs a label word, or a series (`_lettered_titles`).
LABELLED_TITLE = re.compile(r"^(?P<word>[^\W\d_]{2,})\s+(?P<id>[A-Z]?\d{1,3}(?:[A-Z]{1,3}|(?!(?:st|nd|rd|th)(?![a-z]))[a-z]{1,2})?"
                            r"(?:\.\d{1,3}[a-z]?)*|[A-Z](?:\.\d{1,3})+|[IVXLC]+|[A-Z])(?![\w])")
LETTER_NUMBER = re.compile(r"^(?P<id>[A-Z]\d{1,3}(?:\.\d{1,3})+[a-z]?|\d{1,3}[a-z]?(?:\.\d{1,3})+[a-z]?)\.?\s+\S")
# A heading that opens with the section sign: "§ 68.8 Definitions.", "§1767.10 Scope", "§§ 4.2-4.3 Forms". The sign is a
# label word ("section"), the rest the number, which may be long ("1767.10") or lettered ("12a.3"); a space or the end
# follows it, so that a cross-reference the tree kept as a heading ("§ 1767.10.) A corporate ...") is not one.
SIGN_TITLE = re.compile(r"^(?P<word>§{1,2})\s*(?P<id>\d{1,5}(?:[A-Z]{1,3}|(?!(?:st|nd|rd|th)(?![a-z]))[a-z]{1,2})?"
                        r"(?:[.\-–]\d{1,5}[a-z]?)*)(?=[.:]?(?:\s|$))")
LEADING_LABEL = re.compile(r"^(?:[^\W\d_]{2,}\s+|§{1,2}\s*)")  # "Chapter 4" -> "4"; "§ 68.8" -> "68.8"
# Appendix letters printed without a dot ("A Jeopardy Dataset Construction") and lettered numbers ("11A. Duties", "11B
# Consequences of ..."): read only with support from the document (`_letter_runs`, `_lettered_titles`), so that "A
# Study of ...", "5G: Networks" or "3D printing" stay titles.
BARE_LETTER = re.compile(r"^(?P<id>[A-Z])\s+(?=[A-Z0-9])")
LETTERED_TITLE = re.compile(r"^(?P<id>\d{1,3}[A-Za-z])[.:]?\s+(?=\S)")
# A number printed at the start of a section's first body line, where some documents put the heading's number
# after its title ("35.—(1) ...", "9. —(1) ...", "4. Every ..."). Accepted only when the siblings show the same
# pattern as a run of increasing numbers, so that a body that starts with a numbered list ("1. The ...") is not one.
BODY_NUMBER = re.compile(r"^(?P<id>\d{1,3}(?:[A-Z]{1,2}|[a-z])?)(?:\.|[—–-])(?!\s?\d)")  # not "2 - 3 weeks", "3.1 ..."
# Back matter: the parts a long document puts after its main text. A heading opens such a part when it starts with one
# of these words and the part's number or letter ("SCHEDULE 2", "Appendix B:", "Annex IV", "FORM-I"), with an ordinal
# ("FIRST SCHEDULE", "Third Schedule"), or is the word alone in capitals ("SCHEDULE", "THE SCHEDULE", "SCHEDULES").
# "Annex I to ..." refers to another document's annex; it opens nothing here.
BACK_WORDS = {"schedule": "schedule", "schedules": "schedule", "annex": "annex", "annexe": "annex", "annexes": "annex",
              "annexure": "annex", "annexures": "annex", "appendix": "appendix", "appendices": "appendix",
              "appendixes": "appendix", "exhibit": "exhibit", "exhibits": "exhibit", "attachment": "attachment",
              "attachments": "attachment", "form": "form", "forms": "form", "enclosure": "enclosure",
              "enclosures": "enclosure"}
ORDINALS = {w: str(n) for n, w in enumerate(("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth",
                                             "ninth", "tenth", "eleventh", "twelfth", "thirteenth", "fourteenth",
                                             "fifteenth", "sixteenth", "seventeenth", "eighteenth", "nineteenth",
                                             "twentieth"), 1)}
_BW = "|".join(sorted(BACK_WORDS, key=len, reverse=True))
_ORD = "|".join(ORDINALS)
_PART_ID = r"(?:\d{1,3}[A-Za-z]{0,2}|[IVXLC]{1,6}|[A-Z])(?:[-–.](?:\d{1,3}|[A-Z]))?"
OPENS = re.compile(rf"^(?:\*?\d{{0,4}}\[\s*)?(?P<the>the\s+)?(?:(?P<ord>{_ORD})\s+)?(?P<word>{_BW})(?![\w])(?P<rest>.*)$",
                   re.I | re.S)
_OPENS_ID = re.compile(rf"^\s*[-–—:.]?\s*(?P<id>{_PART_ID})(?=$|[\s.:,;)\]—–-])(?!\s+(?i:to|of|in|under)\b)")
# A back-matter part a citation names: "Schedule 2", "exhibit 6", "Annexes I", "second schedule", "First Form", "the
# Schedule". With a number or letter after it any of the words names a part; without one ("the first form it took",
# "according to the schedule") only a capitalised part word does, and "the X" only for schedule, annex and appendix.
_BW_PARTS = "schedules|schedule|annexures|annexure|annexes|annexe|annex|appendices|appendixes|appendix"
_BW_NOUNS = "forms|form|exhibits|exhibit|attachments|attachment|enclosures|enclosure"
_CAPS = lambda words: "|".join(f"{w.capitalize()}|{w.upper()}" for w in words.split("|"))  # noqa: E731
NAMED_PART = re.compile(
    rf"(?<![\w])(?:(?P<ord>(?i:{_ORD}))\s+(?P<w1>(?i:{_BW_PARTS})|{_CAPS(_BW_NOUNS)})(?![\w])"
    rf"|(?P<w2>(?i:{_BW_PARTS}|{_BW_NOUNS}))\.?\s*[-–]?\s*(?P<id>{_PART_ID})(?![\w])"
    rf"|(?i:the)\s+(?P<w3>{_CAPS(_BW_PARTS)})(?![\w])(?!\s*[-–]?\s*{_PART_ID}(?![\w])))")
_ROMAN_VALUE = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100}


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
    """The label word a heading prints with its number: "Chapter 4" -> "chapter"; "§ 68.8" -> "section"; "4.2
    Storage" -> ""."""
    if number.strip().startswith("§"):
        return "section"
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
    "Storage"); "4.2 Storage" or "4.2: Storage" -> ("4.2", "Storage"); "3. Method" -> ("3", "Method"); "Appendix
    A.2. Forms" -> ("Appendix A.2", "Forms"); "§ 68.8 Definitions." -> ("§ 68.8", "Definitions."); else ("", title)."""
    t = title.strip()
    m = DOTTED_TITLE.match(t) or PLAIN_NUMBER.match(t) or LETTER_NUMBER.match(t)
    if m:
        return m.group("id"), t[m.end("id"):].lstrip(".:—–- ").strip()
    m = TITLE_LABEL.match(t) or LABELLED_TITLE.match(t) or SIGN_TITLE.match(t)
    if m and (m.group("word").lower() in GENERIC_DEPTH or m.group("word").startswith("§")):
        return t[:m.end("id")], t[m.end("id"):].lstrip(".:—–- ").strip()
    return "", t


def _body_line(sec: dict[str, Any]) -> str:
    """The first line of a section's text after the line(s) that print its heading."""
    text = str(sec.get("text") or "")
    return text[_heading_lines_end(sec, text):].split("\n", 1)[0].strip()


def _body_number(line: str) -> tuple[str, tuple[int, str]] | None:
    """A heading number at the start of a body line, with a sort key: "35.—(1) ..." -> ("35", (35, ""))."""
    m = BODY_NUMBER.match(line)
    if not m:
        return None
    num = m.group("id")
    digits = re.match(r"\d+", num).group()  # type: ignore[union-attr]
    return num, (int(digits), num[len(digits):].lower())


def _increasing_run(keys: Sequence[tuple[int, str]]) -> list[int]:
    """Positions of the longest strictly increasing subsequence of `keys` (the run; what falls outside it is
    a list number or noise)."""
    best: list[list[int]] = []
    for i, k in enumerate(keys):
        cand = max((b for b in best if keys[b[-1]] < k), key=len, default=[])
        best.append(cand + [i])
    return max(best, key=len, default=[])


def _part_id(ident: str) -> str:
    """A part's number or letter in one form: "02" -> "2", "IV" -> "4", "B" -> "b", "IV-A" -> "iv-a". A lone "C",
    "L" or "D" stays a letter."""
    s = ident.strip().rstrip(".").lower()
    if s.isdigit():
        return str(int(s))
    if _ROMAN.fullmatch(s) and (len(s) > 1 or s in "ivx"):
        values = [_ROMAN_VALUE[ch] for ch in s]
        return str(sum(-v if k + 1 < len(values) and values[k + 1] > v else v for k, v in enumerate(values)))
    return s


def _opens_part(heading: str) -> tuple[str, str | None] | None:
    """The back-matter part a heading opens, as (word, number or letter): "SCHEDULE 2 Fees" -> ("schedule", "2");
    "FIRST SCHEDULE" -> ("schedule", "1"); "Appendix B: Forms" -> ("appendix", "b"); "Annex IV" -> ("annex", "4");
    "SCHEDULE" or "SCHEDULES" -> ("schedule", None). None for a heading that opens no such part: "Schedule of fees",
    "Annex I to another report", "Forms", "3 Forms"."""
    m = OPENS.match(heading.strip())
    if not m:
        return None
    word, rest = m.group("word"), m.group("rest")
    kind = BACK_WORDS[word.lower()]
    if m.group("ord"):
        return kind, ORDINALS[m.group("ord").lower()]
    r = _OPENS_ID.match(rest)
    if r:
        return kind, _part_id(r.group("id"))
    if word.isupper():
        inner = _opens_part(rest) if rest.strip() else None  # "SCHEDULES SCHEDULE 1"
        if inner is not None and inner[0] == kind:
            return inner
        if not rest.strip() or (m.group("the") and kind in ("schedule", "annex", "appendix")):
            return kind, None
    return None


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
        label = (m.group("inner") or m.group("label") or m.group("label3") or m.group("label4") or "").rstrip(".").lower() or None
        if label == "s" and m.group("label") and m.group("inner") and m.end("label") == m.start("inner"):
            label = m.group("label").rstrip(".").lower()  # "points (47)", "Articles 61": a plural, not the label "s"
        num = m.group("num") or m.group("num2") or m.group("num3") or m.group("num4")
        if m.group("label") and not m.group("inner") and len(m.group("label")) == 1 and m.group("label").isalpha() \
                and m.end("label") == m.start("num") and m.group("num")[:1].isdigit() and "." in num:
            label, num = None, m.group("label") + num  # "S1.1(1)": a letter-prefixed number, not the label "s"; "s3" stays
        if label is None and re.fullmatch(r"[A-Z]\d+(?:[A-Z]{1,3}|[a-z])?", num):
            continue  # a bare "A4", "Q3" or "B12" in prose is not a citation; with a label word or a dot it is
        p = number_path(num)
        if p:
            out.append(Mention(label, num, p, m.start(), m.end()))
    return out


def _inner_part(a: Mention, b: Mention, text: str = "") -> bool:
    """Whether `b`, written after `a`, reads as a part of it rather than as a second citation: its label word names a
    deeper level ("section 2(1), item (26)"), it is a bare part in parentheses ("section 2(1), (26)"), or it is a
    part-level word or bare number inside a bracket opened after `a` ("clause 1.2.3(2) (table item 1)", given the
    instruction as `text`; not "(see section 14)"); "section 2.9, section 26" is two citations."""
    if text and (b.label is None or GENERIC_DEPTH.get(ALIASES.get(b.label, b.label), 0) >= 2):
        between = text[a.end:b.start]
        opened = between.rfind("(")
        if between.count("(") > between.count(")") and not re.search(r"\b(?:see|cf|compare|also)\b", between[opened:], re.I):
            return True
    if b.label is None:
        return b.num.startswith("(")
    if a.label is None:
        return False
    depth = lambda w: GENERIC_DEPTH.get(ALIASES.get(w, w), 0)  # noqa: E731
    return depth(b.label) > depth(a.label)


def _word(label: str | None) -> str:
    """A label word in one form: "Sec." -> "section", "para" -> "paragraph", "annexure" -> "annex"; "" for none."""
    if not label:
        return ""
    w = label.rstrip(".").lower()
    w = ALIASES.get(w, w)
    return BACK_WORDS.get(w, w)


def _agree(cited: str | None, printed: str, words: set[str] | frozenset[str] = frozenset()) -> bool:
    """Whether a citation's label word can name a heading that prints `printed`. When both carry a word and the
    document's headings print the cited word (`words`), the words must agree: "Annex VII" is not "Chapter VII" in a
    document with annexes. A word the headings never print is not matched by name ("clause 117" may be the heading
    "Part 117"), and "section" is the generic word for any part of a document ("Section F" for "Appendix F")."""
    c, p = _word(cited), _word(printed)
    return not c or not p or c == p or c == "section" or c not in words


def _unit_len(m: Mention) -> int:
    """How many components of a mention's path its label word names: the number before its first bracket
    ("Clause 18(2)" -> 1, "section 2.2.4(b)" -> 3); the whole path when there is no bracket."""
    if "(" in m.num:
        return len(number_path(m.num[:m.num.index("(")]))
    return len(m.path)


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
    missed: str = ""  # a cited number that was not found, when something else answered (a title, the outer part)


@dataclass
class _Parts:
    named: list[tuple[str, str | None]]  # the back-matter parts a citation names: (word, number or letter, or None)
    found: list[int]  # the sections that open the named numbered parts, where the document has them
    context: list[int] = field(default_factory=list)  # the same for the parts the `context` text names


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
        heads: dict[int, tuple[str, str]] = {}  # index -> (number, title), the number recovered from the title if need be
        for i, s in enumerate(secs):
            flags = s.get("flags") or []
            if "doc_title" in flags or "front_matter" in flags:
                continue
            number = str(s.get("number") or "").strip()
            title = str(s.get("title") or "").strip()
            if not number:
                number, title = _title_number(title)
            heads[i] = (number, title)
        self._body_numbers(secs, heads)
        self._letter_runs(secs, heads)
        self._lettered_titles(heads)
        for i, (number, title) in heads.items():
            s = secs[i]
            e = _Entry(i, number, title, _label_word(number, title), s.get("parent"), number_path(number),
                       text=str(s.get("text") or ""))
            par = self.entries.get(e.parent) if e.parent is not None else None
            e.full = e.own
            if par is not None and par.full and e.own and not (len(e.own) > len(par.full) and e.own[:len(par.full)] == par.full):
                e.full = par.full + e.own  # "2" under "Schedule 2" -> ("2", "2"); "2.4" under "Chapter 2" carries its path
            self.entries[i] = e
            self.children.setdefault(e.parent, []).append(i)
            if number:
                for key in {_exact_key(number), _exact_key(LEADING_LABEL.sub("", number))}:
                    self.by_exact.setdefault(key, []).append(i)
            if e.full:
                self.by_path.setdefault(e.full, []).append(i)
                if e.own != e.full:
                    self.by_path.setdefault(e.own, []).append(i)
                if e.label:
                    d = self.label_depth.setdefault(e.label, {})
                    d[len(e.full)] = d.get(len(e.full), 0) + 1
        self.titles = [(i, e.title, fold(e.title)) for i, e in self.entries.items() if e.title]
        self.words = {_word(e.label) for e in self.entries.values() if e.label}  # the label words the headings print
        self.title_words = {i: len(e.title.split()) for i, e in self.entries.items()}
        # back matter: the headings that open a part, each section's top-level ancestor, and which sections are in
        # back matter (they or an ancestor open a part; in a flat tree, after the first top-level heading that does)
        self.opens = {i: part for i, e in self.entries.items()
                      if (part := (_opens_part(e.number) if e.number[:1].isalpha() else None)
                          or _opens_part(f"{e.number} {e.title}"))}
        self.root = {i: self._top(i) for i in self.entries}
        roots = [i for i in self.entries if self.root[i] == i]
        self.open_roots_all = [r for r in roots if r in self.opens]
        last = {self.opens[r]: r for r in self.open_roots_all}  # a part opened twice (a contents line, then the part)
        self.open_roots = [r for r in self.open_roots_all if last[self.opens[r]] == r]  # opens at its last heading
        # in a flat tree back matter starts at the first top-level heading that opens a numbered schedule, annex or
        # appendix, or, with none, a numbered form, exhibit, attachment or enclosure ("Exhibit 1: Revenue" in the
        # body of a report that ends in "APPENDIX A" does not start it; nor does a bare "SCHEDULES" contents line)
        numbered = [r for r in self.open_roots if self.opens[r][1] is not None]
        strong = [r for r in numbered if self.opens[r][0] in ("schedule", "annex", "appendix")]
        self.back_start = (strong or numbered or [None])[0]
        self.back = {i: self._in_back(i) for i in self.entries}

    @staticmethod
    def _body_numbers(secs: Sequence[dict[str, Any]], heads: dict[int, tuple[str, str]]) -> None:
        """Recover the number of a heading that prints it after the title, at the start of the first body line
        ("Training" / "24.—(1) Each team must ..."): among the siblings that have no number, the ones whose body
        starts with a number are a run when the numbers increase along the document; the run needs two or more
        members and at least half of those siblings. Lists ("1. The ...") in a few bodies are not a run."""
        groups: dict[Any, list[int]] = {}
        for i, (number, _title) in heads.items():
            if not number:
                groups.setdefault(secs[i].get("parent"), []).append(i)
        for members in groups.values():
            found = []
            for i in members:
                bn = _body_number(_body_line(secs[i]))
                if bn:
                    found.append((i, bn[0], bn[1]))
            run = _increasing_run([f[2] for f in found])
            if len(run) >= 2 and 2 * len(run) >= len(members):
                for k in run:
                    i, num, _key = found[k]
                    heads[i] = (num, heads[i][1])

    @staticmethod
    def _letter_runs(secs: Sequence[dict[str, Any]], heads: dict[int, tuple[str, str]]) -> None:
        """Appendix letters printed without a dot ("A Jeopardy Dataset Construction", "B Human Evaluation Protocol"):
        among siblings with no number, titles that open with a single capital letter and a space are numbered when
        their letters run on from A (A, B, C ... in document order, three or more); of several runs the longest, the
        last on a tie. "A Study of ..." and "B Vitamins" are titles, not numbers."""
        groups: dict[Any, list[int]] = {}
        for i, (number, _title) in heads.items():
            if not number:
                groups.setdefault(secs[i].get("parent"), []).append(i)
        for members in groups.values():
            runs: list[list[int]] = []
            for i in members:
                m = BARE_LETTER.match(heads[i][1])
                if not m:
                    continue
                letter = m.group("id")
                if letter == "A":
                    runs.append([i])
                elif runs and letter == chr(ord("A") + len(runs[-1])):
                    runs[-1].append(i)
            best = max(reversed(runs), key=len, default=[])
            if len(best) >= 3:
                for i in best:
                    title = heads[i][1]
                    heads[i] = (title[0], title[1:].strip())

    @staticmethod
    def _lettered_titles(heads: dict[int, tuple[str, str]]) -> None:
        """A lettered number at the start of a title ("11A. Duties", "11B Consequences of ..."): read when the number
        before it in its series is printed too ("11" for "11A", "11A" for "11B"), so that "3D printing" or "5G:
        Networks" stay titles."""
        have = {_exact_key(LEADING_LABEL.sub("", number)) for number, _title in heads.values() if number}
        for i, (number, title) in heads.items():
            m = LETTERED_TITLE.match(title) if not number else None
            if not m:
                continue
            num = m.group("id")
            before = num[:-1] + (chr(ord(num[-1]) - 1) if num[-1].lower() > "a" else "")
            if _exact_key(before) in have:
                heads[i] = (num, title[m.end("id"):].lstrip(".:—–- ").strip())
                have.add(_exact_key(num))

    def number_of(self, i: int) -> str:
        """The number of section `i` as the lookup sees it: the stored number, or else the one recovered from
        its heading ("Section 7b Monitoring" -> "Section 7b"; a title-only heading whose body starts "35.—(1)"
        -> "35"); "" for the document title, front matter and headings with no number."""
        e = self.entries.get(i)
        return e.number if e is not None else ""

    def title_of(self, i: int) -> str:
        """The title of section `i` without a number recovered from it ("Section 7b Monitoring" -> "Monitoring")."""
        e = self.entries.get(i)
        return e.title if e is not None else ""

    # ---- tables

    def exact(self, num: str) -> list[int]:
        return self.by_exact.get(_exact_key(num), [])

    def path(self, p: tuple[str, ...]) -> list[int]:
        return self.by_path.get(p, [])

    def parent_fallback(self, p: tuple[str, ...], keep: Callable[[int], bool] | None = None,
                        named: tuple[int, int, str | None] | None = None) -> tuple[list[int], tuple[str, ...]]:
        """The sections at the longest stored prefix of `p`, and the rest of `p`; only sections `keep` accepts,
        when it is given. `named` = (shortest, longest, label word): the prefixes of those lengths are the number the
        citation's label word names ("Clause 11(2)" names 11), so a heading there must agree with the word
        (`_agree`); a shorter prefix is a container ("1.2" holding rule 1.2.3) and any heading will do."""
        for k in range(len(p), 0, -1):
            ids = self.path(p[:k])
            if keep is not None:
                ids = [i for i in ids if keep(i)]
            if named is not None and named[0] <= k <= named[1]:
                ids = [i for i in ids if self._agrees(i, named[2])]
            if ids:
                return ids, p[k:]
        return [], p

    def _agrees(self, i: int, label: str | None) -> bool:
        return _agree(label, self.entries[i].label, self.words)

    def _names(self, m: Mention) -> list[int]:
        """The sections a mention names on its own: its printed number, else its path, with a label word that agrees."""
        return ([i for i in self.exact(m.num) if self._agrees(i, m.label)]
                or [i for i in self.path(m.path) if self._agrees(i, m.label)])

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

    # ---- back matter

    def _top(self, i: int) -> int:
        e = self.entries[i]
        while e.parent is not None and e.parent in self.entries:
            e = self.entries[e.parent]
        return e.index

    def _in_back(self, i: int) -> bool:
        """Whether section `i` is in back matter: it or an ancestor opens a part ("SCHEDULE 2", "Appendix B"), or,
        in a flat tree where sections have no parents, it comes after the top-level heading where back matter starts
        (`back_start`)."""
        e: _Entry | None = self.entries[i]
        while e is not None:
            if e.index in self.opens:
                return True
            e = self.entries.get(e.parent) if e.parent is not None else None
        return self.back_start is not None and self.root[i] > self.back_start

    def _inside(self, i: int, part: int) -> bool:
        """Whether section `i` is inside the part that section `part` opens: under it, or, in a flat tree, after it
        and before the next top-level heading that opens a part."""
        if self.under(i, part):
            return True
        if part not in self.open_roots:
            return False
        r = self.root[i]
        nxt = next((q for q in self.open_roots_all if q > part), None)
        return part < r and (nxt is None or r < nxt)

    def _parts(self, text: str) -> _Parts:
        """The back-matter parts `text` names ("Schedule 2", "Second Schedule", "Form A", "the Schedule") and the
        sections that open the numbered ones."""
        named: list[tuple[str, str | None]] = []
        for m in NAMED_PART.finditer(text):
            if m.group("ord"):
                named.append((BACK_WORDS[m.group("w1").lower()], ORDINALS[m.group("ord").lower()]))
            elif m.group("w2"):
                named.append((BACK_WORDS[m.group("w2").lower()], _part_id(m.group("id"))))
            else:
                named.append((BACK_WORDS[m.group("w3").lower()], None))
        return _Parts(named, [i for i, part in self.opens.items() if part[1] is not None and part in named])

    # ---- resolution

    def _narrow(self, ids: list[int], m: Mention, ctx: int | None, parts: _Parts | None = None) -> tuple[list[int], str]:
        """Several sections carry the number: keep the ones inside the back-matter part the citation names (when
        `parts` is given), then the ones with the mention's printed form, then its label word, then the depth that
        word names here, then the stated context; when several are still left, the one in the main text if the
        citation names no back-matter part (one in back matter if it names a part without a number). Returns
        (ids, step)."""
        step = "exact"
        if len(ids) > 1 and parts is not None and parts.found:
            # "Second Schedule, item 3": the sections inside the named part; of two named parts, inside both if any
            sets = [{i for i in ids if self._inside(i, p)} for p in parts.found]
            inside = [i for i in ids if all(i in s for s in sets)] or [i for i in ids if any(i in s for s in sets)]
            if 0 < len(inside) < len(ids):
                ids = inside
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
                # the depth a word usually names is a hint only: it never moves a citation that names no back-matter
                # part out of the main text ("Clause 2" when an annex nests its own Clause 2 at that depth)
                into_back = (parts is not None and not parts.named and all(self.back[i] for i in same)
                             and any(not self.back[i] for i in ids))
                if 0 < len(same) < len(ids) and not into_back:
                    ids = same
        if len(ids) > 1 and ctx is not None:
            inside = [i for i in ids if self.under(i, ctx)]
            if 0 < len(inside) < len(ids):
                ids, step = inside, "context"
        if len(ids) > 1 and parts is not None and parts.context:
            inside = [i for i in ids if any(self._inside(i, p) for p in parts.context)]  # "Schedule 2" as the context
            if 0 < len(inside) < len(ids):
                ids, step = inside, "context"
        if len(ids) > 1 and parts is not None:
            # "section 3(1)" when a schedule also has a paragraph 3: the main text, but only when that leaves one,
            # and never a heading that prints another label word ("section 6(2)" is not "CHAPTER 6")
            word = ALIASES.get(m.label, m.label) if m.label else ""
            fits = [i for i in ids if not word or self.entries[i].label in ("", word)]
            if not parts.named:
                keep = [i for i in fits if not self.back[i]]
            elif not parts.found and all(n is None for _w, n in parts.named):
                keep = [i for i in fits if self.back[i]]  # "paragraph 3 of the Schedule"
            else:
                keep = []
            if len(keep) == 1:
                ids = keep
        return ids, step

    def _unique(self, m: Mention) -> int | None:
        """The one section a mention names on its own, or None."""
        c = self._names(m)
        if len(c) > 1:
            c, _how = self._narrow(c, m, None)
        return c[0] if len(c) == 1 else None

    def _context(self, ms: list[Mention], skip: set[int]) -> int | None:
        """The section an earlier mention names uniquely (a context such as "In chapter 2: ...")."""
        for k, m in enumerate(ms):
            if k not in skip:
                c = self._unique(m)
                if c is not None:
                    return c
        return None

    def _scope(self, ms: list[Mention], linked: int) -> tuple[int | None, tuple[str, ...], Mention | None]:
        """The scope an "of" chain names, read from the outer end inward: in "item (1) of section 8" the
        chain `ms` is [(1), 8] and the scope is section 8; in "(e) of (1) of 8" it is still 8, and "(1)", not a
        stored section under 8, is the inner path the citation continues with. `linked` is how many leading
        mentions are joined by "of". Returns (section or None, inner path, the mention carried by several
        sections when that is why there is no scope)."""
        base: int | None = None
        k = linked
        while k > 0 and base is None:
            k -= 1
            base = self._unique(ms[k])
            if base is None:
                several = self._names(ms[k])
                if several:
                    # the outer end is carried by several sections: a unique inner link under one of them decides,
                    # otherwise the caller reports that ambiguity rather than falling back to a bare inner number
                    c = self._unique(ms[k - 1]) if k > 0 else None
                    if c is not None and any(self.under(c, s) for s in several):
                        base, k = c, k - 1
                    else:
                        return None, (), ms[k]
        if base is None:
            return self._context(ms, set()), (), None
        inner: tuple[str, ...] = ()
        for m in reversed(ms[:k]):
            ids = self.path(self.entries[base].full + inner + m.path)
            if len(ids) == 1:
                base, inner = ids[0], ()
                continue
            c = self._unique(m)
            if c is not None and self.under(c, base):
                base, inner = c, ()
            else:
                inner = inner + m.path
        return base, inner, None

    def _find(self, instr: str, ctx_ms: list[Mention], parts: _Parts | None = None) -> _Found:
        if parts is None:
            parts = self._parts(instr)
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
        scope, inner = (None, ())
        if scoped:
            # "(e) of (1) of section 8": the mentions joined by "of" are read from the outer end inward
            linked = next((n for n in range(len(scoped)) if scoped[n] != scoped[0] + n), len(scoped))
            scope, inner, amb = self._scope(cands[scoped[0]:], linked)
            if scope is None and amb is not None:
                # a link of the chain is carried by several sections: report that, not the bare inner "(1)"
                at = next(k for k, m in enumerate(cands) if m is amb)
                between = [cands[k] for k in range(at - 1, scoped[0] - 1, -1)]  # outer to inner
                rem = tuple(c for m in between + chain for c in m.path)
                return self._finish(self._names(amb), "parent", rem, amb, all_ms,
                                    {all_ms.index(m) for m in [amb, *between, *chain]}, parts)
        if scope is not None:
            # "paragraph 2 of section 2.1": the number is read under its scope first; "section 8 paragraph 2 of
            # Schedule 2": the chain joined (8.2) before its members one at a time
            tries = [(self._joined(chain), chain[0], chain)] if len(chain) > 1 else []
            for rel, b, used in tries + [(b.path, b, [b]) for b in chain]:
                ids_s = self._in_scope(scope, inner, rel)
                if ids_s:
                    return self._finish(ids_s, "exact", (), b, all_ms, {all_ms.index(m) for m in used}, parts)
            ids_s, rem_s = self.parent_fallback(self.entries[scope].full + inner + chain[0].path)
            if ids_s == [scope] and rem_s:
                return self._finish(ids_s, "parent", rem_s, chain[0], all_ms, {all_ms.index(chain[0])}, parts)
        for b in chain[1:]:
            a_path = path
            both = a_path + b.path
            if b.path[:len(a_path)] == a_path and len(b.path) > len(a_path):
                path = b.path  # "In chapter 2: section 2.4" already carries the path
            elif self.path(both):
                path = both  # "section 3 paragraph 2" -> 3.2
            else:
                ids_j, rem_j = self.parent_fallback(both)
                if ids_j and len(both) - len(rem_j) > len(a_path):
                    path = both
                elif joined is None and not (self.parent_fallback(a_path)[0] if _inner_part(target, b, instr)
                                             else self.path(a_path)) \
                        and not self.exact(target.num) and self._names(b):
                    # "Since 2019, follow 3": the first number is no section; but "section 2(1), item (26)" stays in
                    # section 2, the (26) being a part of 2(1) (the first number is in a stored section), not section
                    # 26; so does "clause 1.2.3(2) (table item 1)", whose "item 1" is no "Chapter 1"
                    path, target = b.path, b
                else:
                    path = both  # a exists: the parent fallback lands on a with b as the remainder
            joined = b
            skip.add(all_ms.index(b))
        from_context = False
        if joined is None and ctx_ms:
            # a context given separately ("In chapter 2") and a relative number in the instruction
            c = self._context(ctx_ms, set())
            if c is not None and not self.path(target.path) and not self.exact(target.num):
                full = self.entries[c].full + target.path
                if self.path(full):
                    path, from_context = full, True
        ids: list[int] = []
        rem: tuple[str, ...] = ()
        step = "exact"
        missed = ""
        # a heading the citation names by its number must not print another label word when the document's headings
        # print the cited one ("Annex VII" is not "Chapter VII" in a document with annexes; `_agree`)
        if joined is None and len(cands) == 1:
            ids = [i for i in self.exact(target.num) if self._agrees(i, target.label)]  # the printed form first: "298C" is not "298(c)"
            if len(ids) == 1:
                return self._finish(ids, "exact", (), target, all_ms, skip, parts)
        if not ids:
            ids = self.path(path)
            if joined is None:
                ids = [i for i in ids if self._agrees(i, target.label)]
            if ids and joined is None and _signature(target.num).endswith("(") and len(path) > 1 and self.path(path[:-1]) \
                    and all(_signature(self.entries[i].number).endswith("s") for i in ids):
                # "298(c)" when the document has "298C" and "298": a part of 298, not the section 298C
                ids, rem, step = self.path(path[:-1]), path[-1:], "parent"
            alt = self._through_back(ids, path, path, parts, self._named_span(target, joined, path)) if ids and not rem else None
            if alt is not None:
                ids, rem = alt
                step = "parent" if rem else "exact"
        if not ids and joined is None:
            series = self._series(target, path)
            if series:
                return self._finish(series, "parent", (), target, all_ms, skip, parts,
                                    note="not stored: the section before it in its series")
        if not ids:
            ids, rem = self.parent_fallback(path, named=self._named_span(target, joined, path))
            step = "parent" if ids else "none"
            alt = (self._through_back(ids, path[:len(path) - len(rem)], path, parts, self._named_span(target, joined, path))
                   if ids else None)
            if alt is not None:
                ids, rem = alt
            if ids and joined is not None and rem:
                kids = self._kid(ids, joined, rem)
                if kids:
                    return self._finish(kids, "parent", (), target, all_ms, skip, parts)
                if len(rem) >= len(joined.path) and parts.found:
                    # "First Schedule, Part 1, item 10(10)" when the tree keeps item 10 beside Part 1 rather than
                    # under it: the last number is looked up inside the named part
                    outer = list(ids)
                    ids_b, rem_b = self.parent_fallback(joined.path, keep=lambda i: (
                        i not in outer and not any(self.under(o, i) for o in outer)
                        and any(self._inside(i, p) for p in parts.found)))
                    if len(ids_b) == 1:
                        return self._finish(ids_b, "parent" if rem_b else "exact", rem_b, joined, all_ms, skip, parts)
        if not ids and joined is None and len(cands) >= 2:
            for m in cands[1:]:
                ids2, rem2 = self.parent_fallback(m.path, named=(_unit_len(m), len(m.path), m.label))
                if ids2:
                    # "item 7 of section 3" with no item 7 found: section 3 answers, and is not the part named
                    missed = target.num
                    ids, rem, step, target, path = ids2, rem2, ("parent" if rem2 else "exact"), m, m.path
                    break
        if not ids:
            found = self._title(instr, quoted)
            if found.ids:
                found.missed = target.num  # the cited number is not stored; a title that reads like the text answered
                return found
            return _Found([], "none", note="no such number", extra=self._near(path), number=target.num)
        unit = self._labelled_unit(target, joined, path, ids, rem) if not from_context else None
        if unit is not None:
            ids, rem = unit
            step = "parent"
            kids = self._kid(ids, joined, rem)
            if kids:  # "Annex I, Clause 2": the unit's own Clause 2, as when nothing else carried the path
                return self._finish(kids, "parent", (), target, all_ms, skip, parts)
        found = self._finish(ids, step, rem, target, all_ms, skip, parts)
        found.missed = missed
        return found

    def _kid(self, ids: list[int], joined: Mention | None, rem: tuple[str, ...]) -> list[int]:
        """"In part 2: item 3" when the stored child is numbered 3.3, not 2.3: the one descendant of the single anchor
        whose own number ends in the stated number ("point 1(a)" ends in 1(a), not in "A"). Only when the anchor is
        the whole first number and the rest is the joined part, so that "Clause 38(1), point (a)" never lands on a
        "Clause 47a" the tree nests under Clause 38."""
        if joined is None or len(ids) != 1 or not joined.path or rem != joined.path:
            return []
        n = len(joined.path)
        kids = [k for k in self.descendants(ids[0]) if self.entries[k].own[-n:] == joined.path]
        return kids if len(kids) == 1 else []

    @staticmethod
    def _named_span(target: Mention, joined: Mention | None, path: tuple[str, ...]) -> tuple[int, int, str | None] | None:
        """Which prefixes of `path` the first mention's label word names, for `parent_fallback`: from the end of the
        number before its first bracket to the end of the mention's own number ("Clause 11(2)": 11; "Clause 11.2": 11
        and 11.2), placed where the mention's number sits in `path` (after a context's number, before a joined part)."""
        if not target.label or not target.path:
            return None
        n = len(target.path)
        start = len(path) - n if joined is None else 0
        if start < 0 or path[start:start + n] != target.path:
            return None
        return start + _unit_len(target), start + n, target.label

    def _labelled_unit(self, target: Mention, joined: Mention | None, path: tuple[str, ...], ids: list[int],
                       rem: tuple[str, ...]) -> tuple[list[int], tuple[str, ...]] | None:
        """"Clause 18(2)" or "Clause 2, point (2)" when the path lands on headings printed "18.2." or "2.2" that carry
        no such label word and are not inside the "Clause 18" or "Clause 2" the document prints: that labelled unit,
        with the rest of the path as its remainder. Only when the deeper part is a bracket in the number ("18(2)"), a
        bracketed number after it ("2, point (2)") or a word that names a deeper level ("Part 2, item 3"); "Clause 18.2"
        as written keeps a heading printed "18.2"."""
        word = _word(target.label)
        if not word or not ids or (target is joined):
            return None
        if "(" not in target.num and not (joined is not None and (joined.num.startswith("(") or _inner_part(target, joined))):
            return None
        unit = target.path[:_unit_len(target)]
        matched = path[:len(path) - len(rem)]
        if not unit or path[:len(unit)] != unit or len(matched) <= len(unit):
            return None
        if any(_word(self.entries[i].label) == word for i in ids):
            return None
        units = [u for u in self.path(unit) if _word(self.entries[u].label) == word]
        if not units or any(self._within(i, u) for i in ids for u in units):
            return None
        return units, path[len(unit):]

    def _within(self, i: int, u: int) -> bool:
        """Whether section `i` lies inside unit `u`: under it, or, where the tree keeps them side by side, after it and
        before the next heading that prints a label word or opens a back-matter part ("Part 2", "2.3", "Part 3")."""
        if self.under(i, u):
            return True
        if i < u:
            return False
        return not any(j in self.entries and (self.entries[j].label or j in self.opens) for j in range(u + 1, i))

    @staticmethod
    def _joined(chain: list[Mention]) -> tuple[str, ...]:
        """The path of a chain of numbers read together: "section 8 paragraph 2" -> 8.2; "In 2: section 2.4" -> 2.4."""
        path = chain[0].path
        for m in chain[1:]:
            path = m.path if len(m.path) > len(path) and m.path[:len(path)] == path else path + m.path
        return path

    def _in_scope(self, scope: int, inner: tuple[str, ...], rel: tuple[str, ...]) -> list[int]:
        """The sections at the relative path `rel` under `scope` (and the inner path read so far): a number that
        already carries the scope's own ("Part 2.4 of Chapter 2" is 2.4, not 2.2.4) as written; else with the
        scope's path in front ("paragraph 2 of Schedule 2" is 2.2); else a section under the scope that prints
        `rel` as its own number ("8.2" under "Schedule 2")."""
        sfull = self.entries[scope].full + inner
        if len(rel) > len(sfull) and rel[:len(sfull)] == sfull:
            ids = [i for i in self.path(rel) if self.under(i, scope)]
            if ids:
                return ids
        ids = [i for i in self.path(sfull + rel) if self.under(i, scope)]
        if ids:
            return ids
        return [i for i in self.path(rel) if i != scope and self.under(i, scope)]

    def _through_back(self, ids: list[int], matched: tuple[str, ...], p: tuple[str, ...], parts: _Parts,
                      named: tuple[int, int, str | None] | None = None) -> tuple[list[int], tuple[str, ...]] | None:
        """`ids` carry `matched` only through a back-matter part's number ("6(1)" read as paragraph 1 of Schedule 6)
        and the citation names no back-matter part: the main text's sections for the path `p`, if it has any (with
        the label word checked as in `parent_fallback`)."""
        if parts.named or not all(self.back[i] and self.entries[i].own != matched for i in ids):
            return None
        alt, rem = self.parent_fallback(p, keep=lambda i: not self.back[i], named=named)
        return (alt, rem) if alt else None

    def _series(self, m: Mention, p: tuple[str, ...]) -> list[int]:
        """A lettered number that is not stored ("19T", "10E") where two or more of its series are ("19A" to "19M"):
        the stored member before it, which holds its text when the tree lost its heading and is where a new one goes.
        Empty when the number has no stored series (then the parent fallback answers, as for "52B" with only 52)."""
        if len(p) < 2 or not p[-1].isalpha() or not _signature(m.num).endswith("s") or not self.path(p[:-1]):
            return []
        series = [i for i, e in self.entries.items() if len(e.own) == len(p) and e.own[:-1] == p[:-1]
                  and e.own[-1].isalpha() and _signature(e.number).endswith("s")]
        # a series printed in upper case runs on after Z ("587Z", "587AA", "587BB"); one printed in lower case inserts
        # in alphabetical order ("8a", "8aa", "8ab", "8b"), so "27da" follows 27d and "8b" follows 8ab
        tails = [re.search(r"([A-Za-z]+)[^A-Za-z]*$", self.entries[i].number) for i in series]
        inserted = any(t is not None and t.group(1).islower() for t in tails)
        key = (lambda s: (0, s)) if inserted else (lambda s: (len(s), s))  # noqa: E731
        before = [i for i in series if key(self.entries[i].own[-1]) < key(p[-1])]
        if len(series) < 2:  # one lettered sibling ("2a" beside 2) is no series: "2b" may be a part of 2
            return []
        if not before:
            return self.path(p[:-1])
        last = max(key(self.entries[i].own[-1]) for i in before)
        return [i for i in before if key(self.entries[i].own[-1]) == last]

    def _finish(self, ids: list[int], step: str, rem: tuple[str, ...], target: Mention, all_ms: list[Mention],
                skip: set[int], parts: _Parts | None = None, note: str = "") -> _Found:
        extra: list[int] = []
        if len(ids) > 1:
            ctx = self._context(all_ms, skip)
            ids, how = self._narrow(ids, target, ctx, parts)
            if how == "context":
                step = how
            if len(ids) > 1:
                extra = list(ids)
                return _Found(ids, "ambiguous", rem, note="several sections carry this number", extra=extra,
                              number=target.num)
        used = max([target.end] + [m.end for k, m in enumerate(all_ms) if k in skip and m.end > target.end])
        return _Found(ids, step, rem, note=note, extra=extra, used_end=used, number=target.num)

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
               choose: Callable[[str, list[dict[str, Any]]], int | None] | None = None, limit: int = 15,
               strict: bool = False) -> Lookup:
        """See `lookup_section`."""
        ctx_ms = mentions(context) if context else []
        parts = self._parts(instruction)
        if context:
            in_context = self._parts(context)  # a part the context names scopes the tie, as a context does
            parts.named += in_context.named
            parts.context = in_context.found
        found = self._find(instruction, ctx_ms, parts)
        if strict and found.ids and not self._named(instruction, found) \
                and not (found.step == "ambiguous" and not found.remainder and not found.missed):
            # a nearby section would answer: say that the named one is not stored, and list the nearby ones first
            found = _Found([], "none", note=self._absent(instruction, found, strict=True),
                           extra=found.ids + found.extra,
                           number=found.missed or found.number)
        if strict and found.step == "none":
            choose = None  # a pick from every section is a fallback
        if choose is not None and found.step in ("ambiguous", "none"):
            pool = found.ids if found.step == "ambiguous" else [i for i in self.entries]
            picked = choose(instruction, [self.candidate(i) for i in pool])
            if picked is not None and picked in self.entries and (found.step == "none" or picked in found.ids):
                found = _Found([picked], "choice" if found.step == "ambiguous" else "fallback", found.remainder,
                               extra=found.ids + found.extra, used_end=found.used_end, number=found.number,
                               missed=found.missed)
        named = self._named(instruction, found)
        note = found.note
        if len(found.ids) == 1 and not named and found.step != "fallback":
            # a nearby section answers: the note says so in the words a strict lookup uses, after what it already says
            said = self._absent(instruction, found)
            note = f"{note}; {said}" if note else said
        out: Lookup = {"sections": list(found.ids), "step": found.step, "number": found.number, "remainder": "",
                       "remainder_start": None, "remainder_end": None,
                       "candidates": self.rank(instruction, found, limit), "note": note,
                       "section_number": "", "section_title": "", "is_named_section": named}
        if len(found.ids) == 1:
            e = self.entries[found.ids[0]]
            out["section_number"], out["section_title"] = e.number, e.title
            out["remainder"], out["remainder_start"], out["remainder_end"] = self._remainder(
                instruction, e, found.remainder, found.used_end)
        return out

    def _named(self, instr: str, found: _Found) -> bool:
        """Whether `found` is the one section the citation names itself (`Lookup.is_named_section`): one section, a
        step that can name it, no cited number left unfound, and nothing of the citation left over as a remainder."""
        if len(found.ids) != 1 or found.step not in NAMED_STEPS or found.remainder or found.missed:
            return False
        return not self._remainder(instr, self.entries[found.ids[0]], found.remainder, found.used_end)[0]

    def _absent(self, instr: str, found: _Found, strict: bool = False) -> str:
        """The note when the named section is not stored and a nearby one answers (or, in a strict lookup, would):
        "section 4.1.2 is not in the tree; nearest is 4.1". When the nearby section carries the cited number itself
        and only a part below it is no section ("section 2.1, paragraph 2"), the note says that instead: "paragraph 2
        of section 2.1 is not a section in the tree; section 2.1 holds it". It never names one number as both
        missing and nearest."""
        cited = (found.missed or found.number).strip()
        entries = [self.entries[i] for i in found.ids]
        names = [e.number.rstrip(".:") or f'"{e.title}"' for e in entries]
        same = [k for k, e in enumerate(entries) if _same_number(cited, e.number) or _same_number(cited, names[k])]
        rest, at = "", None
        if entries and not found.missed:
            # what the citation names below the section: "(b)", "paragraph 3"
            rest, at, _ = self._remainder(instr, entries[same[0] if same else 0], found.remainder, found.used_end)
        if not same and cited:
            if len(entries) == 1 and found.step in NAMED_STEPS and not found.remainder and rest:
                # the section is stored and the citation goes on to a paragraph of it, which is no section
                cited = f"{cited} {rest}"
            near = names[:3]
            more = len(names) - len(near)
            if not any(_same_number(cited, n) for n in near):
                return (f"section {cited} is not in the tree; nearest {'is' if len(names) == 1 else 'are'} "
                        + ", ".join(near) + (f" and {more} more" if more > 0 else ""))
            same = [k for k, n in enumerate(names) if _same_number(cited, n)]
        # the cited number is stored: what is missing is a part below it
        name = names[same[0]] if same else (names[0] if names else cited)
        part = f"{rest} of section {name} is" if rest else f"a part below section {name} was cited that is"
        if len(entries) > 1:
            return f"{part} not a section in the tree; {len(entries)} sections are nearest"
        if rest and at is not None:
            return f"{part} not a section in the tree; section {name} holds it"
        return f"{part} not a section in the tree; section {name} is {'the nearest' if strict else 'returned'}"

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


def _same_number(a: str, b: str) -> bool:
    """Whether two written numbers name the same section number ("2.1" and "2.1."; "B" and "Appendix B")."""
    a, b = a.strip().rstrip(".:"), b.strip().rstrip(".:")
    if not a or not b:
        return a == b
    return a.casefold() == b.casefold() or (bool(number_path(a)) and number_path(a) == number_path(b))


def lookup_section(sections: Sequence[dict[str, Any]], instruction: str, context: str | None = None, *,
                   choose: Callable[[str, list[dict[str, Any]]], int | None] | None = None,
                   limit: int = 15, strict: bool = False) -> Lookup:
    """The stored section an instruction refers to (`Lookup`).

    `sections` are section dicts as in `SectionTree.sections` or `to_dict(text=True)`; `text` (the section's
    own text) is needed for the remainder span and for numbers recovered from the first body line (below), not
    for the rest. The instruction cites a part by number ("Refer to
    section 2.2.4.1(b) paragraph 3", "In chapter 2: see item 4", "sec. 3A", "§4(b)") or by title ("Check the
    'Storage conditions' section"). `context` is text that sets the scope but is not the citation (the heading
    the instruction sits under, "Within part 2"); its numbers narrow the choice and are never the answer.

    The answer is the deepest stored section that contains the cited part. `step` says what answered:
    ``exact`` (the number is stored), ``parent`` (a deeper number; the stored parent, with `remainder`),
    ``context`` (several sections carry the number; the stated context chose), ``title``, ``choice`` or
    ``fallback`` (the `choose` callable picked), ``ambiguous`` (several sections, listed in `sections` and
    `candidates`) or ``none``. `remainder_start` and `remainder_end` give where the remainder's first marker
    (or the cited paragraph) is in the section's own text, when it was found.

    `is_named_section` says whether the one section returned is the section the citation names itself: True when
    its full number is stored (or its title was written) and that section is the answer; False when a nearby
    section answers instead (the stored parent of "4.1.2" when only "4.1" is stored, the section before a lettered
    number in its series, a title match after the number was not found, the outer part of "item 7 of section 3"
    when no item 7 was found), and also when several sections or none are returned. A deeper part that is not a
    heading in the document ("(b)", "paragraph 3") and a section the tree is missing look the same to the lookup:
    both give the stored parent with a remainder and False. When one nearby section answers, `note` says so in
    words ("section 4.1.2 is not in the tree; nearest is 4.1"), after any text it already carries; a section
    that `choose` picked from every section gets no such sentence. When the cited number is stored and only a
    part below it is not a section ("section 2.1, paragraph 2"), the note does not call the section missing:
    "paragraph 2 of section 2.1 is not a section in the tree; section 2.1 holds it" (or "... section 2.1 is
    returned", in a strict lookup "... is the nearest", when the part was not found in its text).
    With ``strict=True`` nothing is returned in those
    cases: `sections` is empty, `step` is ``none``, `note` says so in words ("section 4.1.2 is not in the tree;
    nearest is 4.1") and `candidates` lists the nearby sections first; `choose` is then asked only to pick among
    several sections that carry the cited number, never to pick a section for a number that is not stored. The
    lookup cannot tell when the tree stores another heading under the cited number (a contents line kept as a
    section, say, or a heading the tree put under the wrong parent, so that "6.1" under "7" reads as 7.6.1):
    that comes back as the named section. The default is ``strict=False``.

    No model is called. `choose(instruction, candidates)` is optional: it is called with the few candidates
    when the rules leave several, and with every section when they find none, and returns the chosen
    section's index or None. Any callable will do (a model call, a prompt to the user); the library does not
    call its own model settings here, so that the lookup stays free and deterministic by default.
    `limit` caps `candidates`. For a tree, build the index once with `SectionIndex` or use
    `SectionTree.lookup`, which keeps it.

    When a section's `number` is empty but its heading carries one elsewhere, the lookup reads it from there
    (lookup side only; the tree is not changed): the start of the title ("Section 7b Monitoring" is 7b, "S1.3.1
    Scope" is S1.3.1, "2.2.4: Calls" is 2.2.4, "Appendix A.2. Forms" is Appendix A.2, "§ 4.2 Scope." is § 4.2,
    with "§" read as the label word "section") or the start of the first body line when the siblings show the same
    run of numbers ("24. Each team must ..."). Some forms are read only with the
    document's support: a lettered number whose predecessor is printed ("11A. Backups" after "11", "11B Restores"
    after "11A"), and appendix letters printed without a dot that run on from A, three or more ("A Dataset
    Construction", "B Evaluation Protocol", "C Prompts"). The result's `section_number` and `section_title` report
    the found section as the lookup sees it; `section_numbers` gives the same for every section.

    Label words are not matched by name, with one limit: a word the document's headings print names only
    headings that print it or none ("Part II" is not "Chapter II" in a document with parts, and is "none"
    when no Part II is stored); "section" names any heading. A bracketed part of such a unit stays in the
    heading that prints the word ("Section 18(2)" is Section 18 with the remainder (2), not a heading "18.2."
    printed elsewhere), as does a number in brackets after the unit ("subsection 1.2.3(2) (table item 1)").

    Back matter (appendices, annexes, schedules, exhibits, attachments, forms, enclosures) often repeats the main
    text's numbers. When several sections still carry the cited number, a citation that names such a part
    ("Appendix B, item 3") keeps the ones inside it and one that names none keeps the one in the main text; this
    answers only when exactly one is left. A section is in back matter when it or a heading above it opens a part
    ("APPENDIX C", "Attachment 2", "SECOND APPENDIX"), or, in a flat tree, when it comes after the first top-level
    heading that opens a numbered appendix, annex or schedule (else a numbered form, exhibit, attachment or
    enclosure). A part the `context` names scopes the tie the same way."""
    return SectionIndex(sections).lookup(instruction, context, choose=choose, limit=limit, strict=strict)


def section_numbers(sections: Sequence[dict[str, Any]]) -> list[str]:
    """Each section's number as the lookup sees it, in order: the stored `number`, or else the one recovered from
    the heading's title or first body line (`SectionIndex.number_of`); "" where there is none."""
    index = SectionIndex(sections)
    return [index.number_of(i) for i in range(len(sections))]
