"""Document structure every strategy shares: tables of contents and furniture.

A table of contents repeats the headings it lists, so without this module the
rules strategy counts TOC lines as headings and a model-quoted marker can land
on the TOC copy instead of the body. Two kinds of TOC are found:

- Page-number lists: runs of short lines ending in a page number, usually
  with dot leaders ("2.3 Mitosis ........ 41").
- Titled lists: a "Contents" / "Chapter outline" / "In this chapter" line
  followed by a run of entry lines in one style ("10.1 Cell Division",
  "10.2 The Cell Cycle"). The run stops at the first line that breaks the
  entries' pattern, a large vertical gap, or a page break.
- Contents pages under a contents title whose entries change style (labels
  on lines of their own, titles split from their leaders and page numbers,
  letter-spaced labels): every line after the title is an entry until the
  body begins (`_open_runs`).

Entries keep their number, title, printed page and indent, so the free
strategy can use a TOC as an outline. `outline_backbone` anchors either the
PDF's bookmarks or the TOC entries to the body lines they name, through an
index built once per document (no rescan of the body per entry).

Derived values (TOC, furniture, the name index) are cached on the Extraction
object itself, so they are freed with it and are safe across threads.
"""

from __future__ import annotations

import bisect
import heapq
import math
import re
import statistics
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from section_anything.extract import Extraction, Line, OutlineItem
from section_anything.markers import canon

if TYPE_CHECKING:
    from section_anything.docling_input import DoclingHints

TOC_TITLE = re.compile(
    r"^(table of contents|contents|contents at a glance|brief contents|chapter outline|outline|in this chapter"
    r"|chapter contents|summary of contents|short contents"
    # the contents titles of legislation and of other languages
    r"|table of provisions|arrangement of sections|arrangement of provisions|arrangement of regulations"
    r"|inhaltsverzeichnis|inhaltsübersicht|table des matières|sommaire|table analytique"
    r"|índice|indice|contenido|contenidos|sommario|inhoud|inhoudsopgave)\s*:?$",
    re.I,
)
# "Title .... 12", "Title . . . 12", "Title … 12", "Title   12"
PAGE_REF = re.compile(r"^(?P<body>.*?\S)\s*(?P<lead>(?:\.\s?){2,}|…+|·{2,}|_{2,})?\s*(?P<page>\d{1,4}|[ivxlc]{1,7})$", re.I)
# The end a `PAGE_REF` match needs: a digit or a Roman numeral's letter last, or just before a final line break. Most
# lines end otherwise, and `_page_number_runs` does not try `PAGE_REF` on them (searched from two characters before
# the end only).
PAGE_REF_END = re.compile(r"[\divxlc]\n?\Z", re.I)
# The number that opens a contents entry or a bookmark: a label with its number, dotted or not ("Appendix B.3"), the
# section sign with its number or range ("§ 4.12", "§§ 4.12–4.14"), a multi-level number, closed by a colon or not
# ("2.1.4:"), a Roman numeral or a letter.
NUMBER = re.compile(
    r"^(?P<num>(?:chapter|part|section|appendix|annex|unit|lesson|module)\s+[\dA-Z]+(?:\.\d+)*[.:]?"
    r"|§+\s*\d+[A-Za-z]{0,3}(?:\.\d+[A-Za-z]{0,3})*(?:\s*[–-]\s*\d+[A-Za-z]{0,3}(?:\.\d+[A-Za-z]{0,3})*)?\.?"
    r"|\d+(?:\.\d+)+:|\d+(?:\.\d+)*\.?|[IVXLC]+\.|[A-Z]\.)\s+(?=\S)",
    re.I,
)
# A section number alone on its extracted line: "1", "4.2", "1.", "A", "A.1", "IV.".
NUMBER_ALONE = re.compile(r"^(?:\d+(?:\.\d+)*\.?|[A-Z](?:\.\d+)*\.?|[IVXLC]+\.?)$")
# A number run into the next word ("Kapitel 2Rechte"), as bookmark titles joined from two lines are.
GLUED = re.compile(r"(\d)([^\W\d_]{2,})")


def split_number(ext: Extraction, ln: Line) -> bool:
    """`ln` is only a heading's number and its title follows on the same baseline in the same style
    ("1" | "Introduction"). The extractor splits a line where a space is wider than twice the
    characters beside it, which happens after a section number when the title starts with a
    narrow letter such as "I"."""
    if not NUMBER_ALONE.match(ln.text.strip()) or ln.i + 1 >= len(ext.lines):
        return False
    t = ext.lines[ln.i + 1]
    title = t.text.strip()
    return (
        t.page == ln.page and t.size == ln.size and t.bold == ln.bold
        and abs(t.y0 - ln.y0) <= 0.3 * ln.size and 0 <= t.x0 - ln.x1 <= 3 * ln.size
        and title[:1].isalpha() and not NUMBER.match(title) and not NUMBER_ALONE.match(title)
    )


@dataclass
class TocEntry:
    line: int
    number: str
    title: str
    page_label: str | None
    x0: float
    level: int = 1


@dataclass
class Toc:
    lines: set[int] = field(default_factory=set)
    entries: list[TocEntry] = field(default_factory=list)
    spans: list[tuple[int, int]] = field(default_factory=list)  # char ranges in Extraction.text

    def contains(self, pos: int) -> bool:
        # Spans are sorted and disjoint: find the last one starting at or before pos.
        k = bisect.bisect_right(self.spans, (pos, float("inf"))) - 1
        return k >= 0 and self.spans[k][0] <= pos < self.spans[k][1]


def _depth(num: str) -> int:
    n = num.rstrip(".:").strip()
    if re.fullmatch(r"\d+(?:\.\d+)*", n):
        return n.count(".") + 1
    return 1


def _entry(ln: Line, page_ref: bool) -> TocEntry:
    text = ln.text
    page = None
    if page_ref:
        m = PAGE_REF.match(text)
        if m:
            text, page = m.group("body").rstrip(" .…·_"), m.group("page")
    m = NUMBER.match(text)
    num = m.group("num").strip() if m else ""
    title = text[m.end():].strip() if m else text.strip()
    return TocEntry(line=ln.i, number=num, title=title, page_label=page, x0=ln.x0)


def _gap_limit(lines: list[Line]) -> float:
    """Twice the typical spacing between consecutive lines on one page."""
    gaps = [
        a.y0 - b.y1 if a.y0 > b.y1 else abs(a.y0 - b.y0)
        for a, b in zip(lines, lines[1:], strict=False)
        if a.page == b.page and a.y0 > b.y0
    ]
    return 2.5 * (statistics.median(gaps) if gaps else 6.0) + 4.0


def _unpaged_heads(ext: Extraction) -> set[int]:
    """The lines Docling labels as headings in a Docling document without pages, where nothing else ends a contents
    list (all lines sit on one page and all body text has one size, so neither a new page nor a change of type ends
    it). Empty for every other input."""
    hints = getattr(ext, "_derived", {}).get("docling")
    return hints.headers if hints is not None and hints.no_pages else set()


def _unpaged(ext: Extraction) -> bool:
    """The lines are a Docling document's without pages (`docling_input.has_pages` False)."""
    hints = getattr(ext, "_derived", {}).get("docling")
    return hints is not None and hints.no_pages


def _page_number_runs(ext: Extraction) -> list[list[int]]:
    """Runs of lines that end in a page number; a run counts when at least
    three lines have dot leaders, or six lines end in increasing numbers. Without pages a line Docling labels as a
    heading is never an entry."""
    runs: list[list[int]] = []
    cur: list[int] = []
    heads = _unpaged_heads(ext)
    for ln in ext.lines:
        m = PAGE_REF.match(ln.text) if PAGE_REF_END.search(ln.text, len(ln.text) - 2) and ln.i not in heads else None
        entry_like = m and len(ln.text.split()) <= 18 and re.search(r"[A-Za-z]", m.group("body"))
        if entry_like:
            cur.append(ln.i)
            continue
        if cur:
            runs.append(cur)
        cur = []
    if cur:
        runs.append(cur)
    out = []
    for run in runs:
        ms = [PAGE_REF.match(ext.lines[i].text) for i in run]
        leaders = sum(bool(m.group("lead")) for m in ms)
        nums = [int(m.group("page")) for m in ms if m.group("page").isdigit()]
        rising = sum(b >= a for a, b in zip(nums, nums[1:], strict=False))
        if leaders >= 3 or (len(run) >= 6 and rising >= 0.8 * (len(nums) - 1)):
            out.append(run)
    return out


def _titled_runs(ext: Extraction, gap: float) -> list[list[int]]:
    """A TOC title line plus the run of entries after it. A run that fills its page to the bottom
    goes on at the top of the next page (past the running header), as long as the entries keep
    their style: contents pages often span several pages with the title on the first only. Without pages the run
    ends at the first line Docling labels as a heading."""
    out = []
    lines = ext.lines
    furniture = furniture_of(ext)
    heads = _unpaged_heads(ext)
    for ln in lines:
        if not TOC_TITLE.match(ln.text.strip()):
            continue
        run = [ln.i]
        first: Line | None = None
        prev = ln
        for nxt in lines[ln.i + 1 : ln.i + 2000]:
            if nxt.i in heads:
                break  # without pages, a line Docling labels as a heading ends the contents
            if nxt.page != prev.page:
                if first is None or nxt.page != prev.page + 1 or prev.i in furniture:
                    break
                if nxt.i in furniture:
                    continue
                if abs(nxt.size - first.size) >= 0.6 or nxt.bold != first.bold:
                    break
            elif nxt.i in furniture and first is not None:
                continue
            elif (prev.y0 - nxt.y1) > gap:
                break
            words = len(nxt.text.split())
            numbered = bool(NUMBER.match(nxt.text))
            if first is None:
                if words > 16 or nxt.text.rstrip().endswith((".", ":", ";", ",")):
                    break
                first = nxt
            else:
                # Entries share the first entry's pattern: numbered entries
                # stay numbered (a wrapped title is indented past the number),
                # styled entries keep the same size and weight.
                same_style = abs(nxt.size - first.size) < 0.6 and nxt.bold == first.bold
                wrapped = not numbered and nxt.x0 > first.x0 + 4 and same_style
                if NUMBER.match(first.text) and not (numbered or wrapped):
                    break
                if not NUMBER.match(first.text) and not same_style:
                    break
                if words > 16:
                    break
            run.append(nxt.i)
            prev = nxt
        if len(run) >= 3:
            out.append(run)
    return out


def _despaced(text: str) -> str:
    """A letter-spaced line read as its words ("I n h a l t s ü b e r s i c h t", "K a p i t e l 4")."""
    t = text.strip()
    # Four or more one-character words take at least 7 characters, the second a space: most lines are not split.
    if len(t) >= 7 and t[1].isspace():
        tokens = t.split()
        if len(tokens) >= 4 and all(len(x) == 1 for x in tokens):
            t = re.sub(r"(?<=[^\W\d_]) (?=[^\W\d_])", "", t)
    return t


# The titles that open a contents list for `_open_runs`: not the weaker "Outline" or "In this chapter", which also
# title sections of running text.
OPEN_TITLE = re.compile(
    r"^(table of contents|contents|short contents|contents at a glance|brief contents|summary of contents"
    r"|table of provisions|arrangement of sections|arrangement of provisions|arrangement of regulations"
    r"|inhaltsverzeichnis|inhaltsübersicht|table des matières|sommaire|table analytique"
    r"|índice|indice|contenido|contenidos|sommario|inhoud|inhoudsopgave)\s*:?$",
    re.I,
)
# The titles of the lists that often follow a contents list on its pages; they are not entries.
LIST_TITLE = re.compile(r"^(list of [a-z ]{3,30}|tables|figures|abbreviations|acronyms|appendices)\s*:?$", re.I)
LEADERS = re.compile(r"(?:[.·…:_]\s?){3,}")
TRAILING_PAGE = re.compile(r"\s+\d{1,4}\s*$")  # a contents entry's page number at the end of its line
LEADER_ONLY = re.compile(r"^[\s.·…:_\-–]*\d*[\s.·…:_\-–]*$")
OPEN_RUN_MIN_ENTRIES = 4
OPEN_RUN_MIN_LATER = 3  # entries whose text the body prints again after the list
OPEN_RUN_ENTRY_SHARE = 0.8  # of a following page's lines, for the list to go on there


# A structural label or section number that opens an entry ("§ 8", "Artikel 5", "PART 2", "4.1"): the body prints the
# same title with or without it.
ENTRY_LABEL = re.compile(
    r"^\s*(?:(?:part|chapter|section|schedule|annex|annexe|appendix|article|division|subdivision|title|teil|kapitel"
    r"|abschnitt|unterabschnitt|titel|artikel|anlage|anhang|chapitre|titre|partie|art\.)\s*(?:\d+[a-z]{0,2}|[ivxlc]+)\b"
    r"|§+\s*\d+[a-z]?|[a-z](?:\.\d+)+|\d+(?:\.\d+)*)[.:)]?\s*[—–-]?\s*",
    re.I,
)


def _entry_key(text: str) -> str:
    """An entry's words without its label or number, leaders and page number, in canonical form."""
    t = LEADERS.split(_despaced(text))[0]
    t = TRAILING_PAGE.sub("", t)
    m = ENTRY_LABEL.match(t)
    rest = t[m.end():] if m else t
    return canon(rest if rest.strip() else t).replace(" ", "")


def _paged(text: str) -> bool:
    """A contents entry's line that ends with its page number, after leaders or a space ("Scope ..... 4", "Scope 4")."""
    return bool(LEADERS.search(text) or re.search(r"\s\d{1,4}$", text.strip()))


def _prose_lines(lines: list[Line]) -> int:
    """Lines of running text: more than 12 words, without leaders."""
    return sum(1 for y in lines if len(_despaced(y.text).split()) > 12 and not LEADERS.search(y.text))


def _sentence_like(text: str, nxt: Line | None = None) -> tuple[bool, bool]:
    """(the line reads as running text, the line is a paragraph's line on its own): without leaders, more than 12 words
    ending like a sentence, or more than 16 words; or six words or more that break a word at their end ("discus-") or
    run on into a line that starts in lower case (a narrow column's prose)."""
    t = _despaced(text)
    words = len(t.split())
    if LEADERS.search(t):
        return False, False
    runs_on = words >= 6 and (t.endswith("-") or (nxt is not None and nxt.text.strip()[:1].islower()))
    return words > 16 or runs_on or (words > 12 and t.endswith((".", ";", ",", ":"))), words > 16


def _open_runs(ext: Extraction, taken: set[int]) -> set[int]:
    """Contents pages that the run rules miss because their entries change style: a label on a line of its own above
    its title ("PART 1" / "ENERGY EFFICIENCY"), titles split from their dot leaders and page numbers, letter-spaced
    labels ("K a p i t e l 4"), page numbers in a column of their own. After a contents title (`OPEN_TITLE`) every
    line is an entry until the body begins: a line that repeats an earlier entry in a bigger or bolder type, or without
    the page number the entry ends with (the body's first heading), a paragraph (and the repeated entries right before it, the body's first heading set like
    the entries) (a line of more than 16 words, or two lines in a row of running text), or a page on which fewer than
    four in five lines read as entries or more than two lines are running text. The list counts when it has
    `OPEN_RUN_MIN_ENTRIES` entries and the body prints
    at least `OPEN_RUN_MIN_LATER` of them again after it. The title line itself is left to the other rules (a
    README's "Table of contents" is a heading of its own). A heading's number split off its title (`split_number`:
    "1" | "Introduction") is a contents line only when its title line is one: the number of the body's first heading,
    printed right under the list, stays with that heading. Without pages the list ends at the first line Docling labels
    as a heading."""
    lines = ext.lines
    furniture = furniture_of(ext)
    heads = _unpaged_heads(ext)
    out: set[int] = set()
    last_page: dict[str, int] = {}  # an entry key -> the last page that prints it (furniture aside)
    for ln in lines:
        if ln.i in out or ln.i in furniture or not OPEN_TITLE.match(_despaced(ln.text)):
            continue
        if not last_page:
            for y in lines:
                if y.i not in furniture and len(key := _entry_key(y.text)) >= 4:
                    last_page[key] = y.page
        run: list[int] = []
        keys: dict[str, tuple[int, float, bool, bool]] = {}  # entry -> (page, size, bold, paged) of its first line in the list
        repeats: set[int] = set()  # lines that repeat an earlier entry
        page, prev_text, k, tail = ln.page, False, ln.i + 1, False
        while k < len(lines):
            x = lines[k]
            if x.page != page:
                # The list goes on over the next page only while that page reads as entries: most of its lines, and
                # no more than two lines of running text. Or it ends at the top of that page, above the body: then
                # only the lines that the body prints again on a later page (the entries' headings) go on with it.
                rest = [y for y in lines[k:k + 300] if y.page == x.page and y.i not in furniture]
                entries = sum(1 for y in rest if not _sentence_like(y.text)[0])
                if (x.page != page + 1 or not rest or entries < OPEN_RUN_ENTRY_SHARE * len(rest)
                        or _prose_lines(rest) > 2):
                    if x.page != page + 1 or not rest or last_page.get(_entry_key(rest[0].text), 0) <= rest[0].page:
                        break
                    tail = True
                page = x.page
            if x.i in furniture:
                k += 1
                continue
            if x.i in heads:
                break  # without pages, a line Docling labels as a heading ends the contents
            if tail and last_page.get(_entry_key(x.text), 0) <= x.page:
                break
            if LIST_TITLE.match(_despaced(x.text)) or OPEN_TITLE.match(_despaced(x.text)):
                k += 1  # "List of figures" after the contents: a title of its own, not an entry
                continue
            key = _entry_key(x.text)
            repeat = len(key) >= 4 and key in keys
            if repeat:
                _page0, size0, bold0, paged0 = keys[key]
                if x.size > size0 + 0.5 or (x.bold and not bold0):
                    break  # the body's first heading repeats an entry in a bigger or bolder type
                if paged0 and not _paged(x.text):
                    break  # the body's first heading repeats, without its page number, an entry that has one
                # (a schedule's own "PART 1", a second "Simplified outline of this Part", or "Division 1—Preliminary"
                # under "Part 1—Preliminary" is an entry)
            nxt = lines[k + 1] if k + 1 < len(lines) and lines[k + 1].page == x.page else None
            running, paragraph = _sentence_like(x.text, nxt)
            if paragraph or (running and prev_text):
                if running and prev_text and run:
                    run.pop()
                while run and run[-1] in repeats:
                    run.pop()  # the body's first heading, set like the entries, that the paragraph follows
                break
            if repeat:
                repeats.add(x.i)
            prev_text = running
            if len(key) >= 4:
                keys.setdefault(key, (x.page, x.size, x.bold, _paged(x.text)))
            run.append(x.i)
            k += 1
        listed = set(run)
        run = [i for i in run if i + 1 in listed or not split_number(ext, lines[i])]
        if len(run) < OPEN_RUN_MIN_ENTRIES or set(run) <= taken:
            continue
        later = {_entry_key(y.text) for y in lines[k:] if y.i not in furniture}
        if sum(1 for key in keys if key in later) >= OPEN_RUN_MIN_LATER:
            out.update(run)
    return out


# The labels a running head names its part or section by ("Part 3A", "Section 16A", "Artikel 4").
HEAD_LABELS = (r"(?:part|chapter|schedule|section|division|subdivision|annex|annexe|appendix|title|book|article|artikel"
               r"|art|rule|regulation|clause|paragraph|teil|kapitel|abschnitt|anlage|anhang|chapitre|titre|partie)")
ZONE_TOP, ZONE_BOTTOM = 0.14, 0.08  # the page's top and bottom margin zones, as shares of its height
ZONE_MIN_PAGES = 3
BARE_HEAD = re.compile(rf"^(?:{HEAD_LABELS}|§+)\.?\s*#$")
# `_zone_key`'s patterns, compiled once (it runs for every line in the page margins).
_ZONE_LABEL_ROMAN = re.compile(rf"\b({HEAD_LABELS})\s+[ivxlc]+\b")
_ZONE_NUMBER = re.compile(r"\d+[a-z]{0,3}\b")
_ZONE_MARKS = re.compile(r"[#|•·.\-–—\s]+")
_ZONE_LEADING_NUMBER = re.compile(r"^#[\s|•·.\-–—]+")
_ZONE_TRAILING_NUMBER = re.compile(r"[\s|•·.\-–—]+#$")


def _zone_key(text: str) -> str:
    """A running head's words with its section numbers masked ("Section 16A", "Part III") and a page number at either
    end left out ("12 | Annual report"): `part # preliminary`, `section #`."""
    t = text.strip().lower()
    t = _ZONE_LABEL_ROMAN.sub(r"\1 #", t)
    t = _ZONE_NUMBER.sub("#", t)
    if len(_ZONE_MARKS.sub(" ", t).split()) >= 2:
        t = _ZONE_LEADING_NUMBER.sub("", t)
        t = _ZONE_TRAILING_NUMBER.sub("", t) if len(_ZONE_MARKS.sub(" ", t).split()) >= 2 else t
    return t.strip()


def _zone_heads(ext: Extraction, body: float, heights: dict[int, tuple[float, float]]) -> set[int]:
    """Running heads that name the current part or section, whose wording changes through the document ("Part 1
    Preliminary", "Section 16A", "CHAPTER 4. OPTIMIZATION OF ..."): the same words, section numbers masked, in the top
    or bottom margin zone of three or more pages, in a line no more than 1 pt over the body size and not bold at body
    size or larger (a heading's style). A bare label ("Section 16A") must come back on three in ten pages: an article
    that happens to open a few pages ("Artikel 4") is a heading. Nor is a bare label a running head when it heads its
    own title (a line in bold, larger type or capitals right under it) and no other page's zone repeats its text: a
    heading set at the top of a page, below the running head. A line in the zone that repeats a heading of the
    document in a plainer style is a running head on as few as two pages; in italics, only when the heading is set
    1 pt larger (a heading set in italics at the top of a page is the heading itself)."""
    zone: dict[str, set[int]] = {}
    found: list[tuple[int, str]] = []
    for ln in ext.lines:
        oy, h = heights[ln.page]
        if h <= 0 or ln.size > body + 1.0 or (ln.bold and ln.size >= body - 0.3) or sum(c.isalpha() for c in ln.text) < 3:
            continue
        if (oy + h - ln.y1) / h < ZONE_TOP or (ln.y0 - oy) / h < ZONE_BOTTOM:
            k = _zone_key(ln.text)
            zone.setdefault(k, set()).add(ln.page)
            found.append((ln.i, k))
    bare_min = max(ZONE_MIN_PAGES, 0.3 * len(ext.pages))
    ok = {k for k, pages in zone.items() if len(pages) >= (bare_min if BARE_HEAD.match(k) else ZONE_MIN_PAGES)}
    # A running head that repeats a heading of the document in its own words ("Part 4 Miscellaneous" over the pages of
    # "Part 4—Miscellaneous"), however few pages it heads: a heading-styled line (bold or 1 pt larger) outside the zones
    # with the same words.
    zoned = {i for i, _ in found}
    headings: dict[str, float] = {}  # a heading's words -> its largest size
    for ln in ext.lines:
        if ln.i not in zoned and (ln.bold or ln.size >= body + 1.0) and len(canon(ln.text)) >= 6:
            headings[canon(ln.text)] = max(ln.size, headings.get(canon(ln.text), 0.0))

    def copy(i: int) -> bool:
        ln = ext.lines[i]
        size = headings.get(canon(ln.text))
        return (size is not None and (not ln.italic or size >= ln.size + 1.0)
                and len(zone[_zone_key(ln.text)]) >= 2)  # a running head comes back; a list's first entry does not

    # A bare label in the zone that heads its own title is a heading at the top of a page ("Section 3" over the bold
    # "Scope and purpose"), not a running head: its text is on no other page's zone, and the line right under it (within
    # two and a half of its sizes) is a title set in bold, larger or capitals, not a number or another label.
    seen: dict[str, set[int]] = {}
    for i, _k in found:
        seen.setdefault(" ".join(ext.lines[i].text.split()).lower(), set()).add(ext.lines[i].page)

    def titled(i: int) -> bool:
        ln = ext.lines[i]
        nxt = ext.lines[i + 1] if i + 1 < len(ext.lines) else None
        if nxt is None or nxt.page != ln.page or len(seen[" ".join(ln.text.split()).lower()]) > 1:
            return False
        t = nxt.text.strip()
        return (0 <= ln.y0 - nxt.y1 <= 2.5 * ln.size and min(nxt.x1, ln.x1) > max(nxt.x0, ln.x0)
                and (nxt.bold or nxt.size >= body + 0.8 or (t.isupper() and not t.endswith((".", ","))))
                and sum(c.isalpha() for c in t) >= 3 and not NUMBER.match(t) and not BARE_HEAD.match(_zone_key(t)))

    return {i for i, k in found if (k in ok and not (BARE_HEAD.match(k) and titled(i))) or (not BARE_HEAD.match(k) and copy(i))}


_DIGITS = re.compile(r"\d+")
_PAGE_NUMBER_ONLY = re.compile(r"[#\s\-–—|.]*(page\s*#)?[#\s]*")  # a line of masked digits: a page number

EDGE_BAND = 0.06  # the top and bottom bands of a page, as shares of its height, where a plain line is furniture
# A page number in Roman numerals ("xvii", "- IV -"), which the digit masks in `_furniture` below do not catch.
ROMAN_FOLIO = re.compile(r"(?i)[\s\-–—|.]*(?=[ivx])x{0,3}(?:ix|iv|v?i{0,3})[\s\-–—|.]*")


def _in_edge_band(ln: Line, oy: float, h: float, whole: bool) -> bool:
    """The line's box reaches into the top or bottom `EDGE_BAND` of its page, or with `whole`, lies wholly inside it."""
    if whole:
        return (ln.y0 - oy) > h * (1 - EDGE_BAND) or (ln.y1 - oy) < h * EDGE_BAND
    return (ln.y1 - oy) > h * (1 - EDGE_BAND) or (ln.y0 - oy) < h * EDGE_BAND


def _furniture(ext: Extraction, whole_boxes: bool = False) -> set[int]:
    """The page furniture of `ext` (`_furniture_parts`, first part)."""
    return _furniture_parts(ext, whole_boxes)[0]


def _furniture_parts(ext: Extraction, whole_boxes: bool = False) -> tuple[set[int], set[int], set[int]]:
    """Running headers/footers and page numbers: text that repeats (digits
    masked) at about the same height on many pages, or the same text at the
    same height on three pages in a row (a header that changes with each part,
    a table's repeated header row), or a running head in the margin zone that
    names the current part or section (`_zone_heads`).

    A line of body size or smaller whose box reaches into the top or bottom band
    of a page (`EDGE_BAND`) is furniture too. With `whole_boxes`, and only when
    the lines are a Docling document's (`extraction_from_docling`), such a line is
    furniture only when its whole box lies inside the band, or when it reaches
    into the band and holds nothing but a page number in Roman numerals; a line
    Docling labels a heading keeps the plain test. `furniture_of` never sets
    `whole_boxes`; `text_furniture_of` does, for the text the exports give.

    A Docling document without pages (`docling_input.has_pages`) has no page, height or margin to go
    by: every rule here is off, and its furniture is what Docling labels a page header or footer or
    puts outside the body layer.

    Returns the furniture; as a part of it, the lines that only the band test puts there: no other
    rule here, no running head of `_zone_heads`, no Docling label and no artifact mark; and the lines that
    the band test or one of those three takes, whatever other rule does too
    (`text_furniture_of` reads the last two again)."""
    hints = ext._derived.get("docling")  # Docling's page headers and footers (docling_input)
    if hints is not None and hints.no_pages:
        return set(hints.furniture), set(), set(hints.furniture)
    whole_boxes = whole_boxes and hints is not None and hints.lines_from_docling
    headings = hints.headers if hints is not None else set()
    seen: dict[tuple[str, int], set[int]] = {}
    exact: dict[tuple[str, int], set[int]] = {}
    keys: list[tuple[str, str, int]] = []  # per line: digits masked, stripped, height band (worked out once)
    heights = {p.n: (p.origin_y, p.height) for p in ext.pages}
    for ln in ext.lines:
        # From the page's own foot, wherever its box starts; to 0.01, as heights are stored, so no tie falls either way.
        band = round(round(ln.y0 - heights[ln.page][0], 2) / 12)
        lower = ln.text.lower()
        key = (_DIGITS.sub("#", lower), ln.text.strip().lower(), band)
        keys.append(key)
        seen.setdefault((key[0], band), set()).add(ln.page)
        exact.setdefault((key[1], band), set()).add(ln.page)
    threshold = max(3, int(len(ext.pages) * 0.3))
    repeated = {k for k, pages in seen.items() if len(pages) >= threshold}
    in_a_row = {k for k, pages in exact.items() if len(pages) >= 3 and any(p + 1 in pages and p + 2 in pages for p in pages)}
    body = ext.body_size()
    out = set()
    band_only = set()  # lines that only the band test puts here
    banded = set()  # all lines that the band test takes
    for ln, (masked, stripped, band) in zip(ext.lines, keys, strict=True):
        oy, h = heights[ln.page]
        # Running headers whose wording changes per section ("10.1 • Cell
        # Division") don't repeat, but they sit in the margin in small type.
        in_margin = _in_edge_band(ln, oy, h, whole=False)
        if whole_boxes and ln.i not in headings:
            in_margin = _in_edge_band(ln, oy, h, whole=True) or (in_margin and bool(ROMAN_FOLIO.fullmatch(ln.text)))
        if in_margin and ln.size <= body:
            banded.add(ln.i)
        if (masked, band) in repeated or (stripped, band) in in_a_row or _PAGE_NUMBER_ONLY.fullmatch(masked):
            out.add(ln.i)
        elif ln.i in banded:
            out.add(ln.i)
            band_only.add(ln.i)
    zone = _zone_heads(ext, body, heights)
    out |= zone
    # A heading's number split off its title looks like a page number; it is furniture only
    # when its title line is.
    out = {i for i in out if i + 1 in out or not split_number(ext, ext.lines[i])}
    out = out | hints.furniture if hints is not None else out
    marked = _marked_furniture(ext, out)
    known = zone | marked | (hints.furniture if hints is not None else set())
    return out | marked, (band_only & out) - known, known | banded


def _parts_of(ext: Extraction) -> tuple[set[int], set[int], set[int]]:
    """`_furniture_parts` with the plain tests, worked out once per extraction."""
    return _cached("furniture_parts", ext, _furniture_parts)


# A tagged PDF's own marks (F236): the artifact types read as furniture, and the share of a page's or the document's
# characters above which artifact marks are not trusted there. Only pagination artifacts (running heads, folios,
# watermarks): in the test sets, /Layout artifacts and artifacts of no stated type held body text, footnotes, pull
# quotes, chart labels and divider-page headings. Some producers mark nearly all their text as artifacts (86% and 97%
# of two documents' characters); real running heads and folios held at most 23% of a document's.
MARKED_TYPES = frozenset({"Pagination"})
MARKED_MAX_PAGE_SHARE = 0.5
MARKED_MAX_DOC_SHARE = 0.5


def _marked_furniture(ext: Extraction, furniture: set[int]) -> set[int]:
    """Lines a tagged PDF marks as artifacts of a type in `MARKED_TYPES` (running heads, page numbers, watermarks;
    `Extraction.artifacts`). Not on a page whose artifact lines hold more than `MARKED_MAX_PAGE_SHARE` of its
    characters, nor anywhere when they hold more than `MARKED_MAX_DOC_SHARE` of the document's, and never a line that
    a bookmark or a contents entry names as its heading when only the `furniture` already found counts."""
    marks = getattr(ext, "artifacts", None)
    if not marks:
        return set()
    lines = ext.lines
    size = [len(ln.text) - ln.text.count(" ") for ln in lines]  # characters, spaces left out
    on_page: dict[int, int] = {}
    marked: dict[int, int] = {}
    for ln, n in zip(lines, size, strict=True):
        on_page[ln.page] = on_page.get(ln.page, 0) + n
    for i in marks:
        marked[lines[i].page] = marked.get(lines[i].page, 0) + size[i]
    if sum(marked.values()) > MARKED_MAX_DOC_SHARE * sum(on_page.values()):
        return set()
    out = {i for i, kind in marks.items()
           if kind in MARKED_TYPES and marked[lines[i].page] <= MARKED_MAX_PAGE_SHARE * on_page[lines[i].page]}
    if out <= furniture:
        return out
    # The outline anchored as if there were no marks: its bookmarks, contents entries and contents lists.
    from dataclasses import replace

    shadow = replace(ext)
    shadow._derived.update(furniture=furniture, names=name_index(ext), names_unnumbered=unnumbered_index(ext))
    named = {a.line for a in anchor_bookmarks(shadow) + anchor_toc(shadow)} | {h for _e, h in listing_pairs_of(shadow)}
    return out - (named - furniture)


@dataclass
class Anchored:
    """An outline entry (bookmark or TOC entry) tied to the body line it names. `aside`: the line names the entry
    only with the section numbers set aside (`_numbers_aside`)."""

    line: int
    level: int
    number: str
    title: str
    aside: bool = False


def _joined(ext: Extraction, i: int, k: int) -> str:
    return canon(" ".join(ln.text for ln in ext.lines[i : i + k + 1]))


def _names(ext: Extraction, i: int, want: str) -> bool:
    """Line i (alone or joined with the next one or two, for titles that wrap
    or print "CHAPTER 17" above the title) is the heading `want`. A line with no
    letters or digits (a figure's border, a rule) names nothing: joined with the
    lines under it, it would otherwise name the heading printed below the figure.

    Reference implementation; the anchoring functions use `NameIndex`, which
    gives the same answers without rescanning lines."""
    if not canon(ext.lines[i].text):
        return False
    for k in range(3):
        if i + k >= len(ext.lines) or (k and ext.lines[i + k].page != ext.lines[i].page):
            break
        j = _joined(ext, i, k)
        if j == want or (j.startswith(want) and len(want) >= 0.6 * len(j)):
            return True
        if not want.startswith(j):
            break
    return False


class NameIndex:
    """Every line's joined canonical text (the line plus up to two following
    lines on its page), sorted, so the lines naming a heading are found by
    binary search.

    `_names(i, want)` holds exactly when line i has canonical text of its own, its
    longest join starts with `want` and, for the shortest join at least as long as
    `want`, `want` covers at least 60% of it. (Canonical text of joined lines is the
    lines' canonical texts joined by single spaces, so the joins are prefixes of each
    other.)"""

    WORK_LIMIT = 5_000_000  # candidate checks per document; bounds adversarial PDFs

    def __init__(self, ext: Extraction, own: list[str] | None = None) -> None:
        """`own`, when given, is each line's canonical text as the first line of a join, in place of its whole
        text ("" for a line that can start no join); the lines joined after it keep their whole text."""
        lines = ext.lines
        canons = [canon(ln.text) for ln in lines]
        n = len(lines)
        full: list[str] = []
        self.lens: list[tuple[int, ...]] = []
        for i in range(n):
            j = canons[i] if own is None else own[i]
            lens = [len(j)]
            for k in (1, 2):
                if i + k >= n or lines[i + k].page != lines[i].page:
                    break
                c = canons[i + k]
                if c:
                    j = f"{j} {c}" if j else c
                lens.append(len(j))
            full.append(j)
            self.lens.append(tuple(lens))
        self.order = sorted(range(n), key=full.__getitem__)
        self.keys = [full[i] for i in self.order]
        self.pages = [ln.page for ln in lines]
        self._memo: dict[str, list[int]] = {}
        self._work = 0

    def lines_naming(self, want: str) -> list[int]:
        """Indices of the lines that name `want`, ascending."""
        hit = self._memo.get(want)
        if hit is not None:
            return hit
        out: list[int] = []
        if want and self._work < self.WORK_LIMIT:
            lo = bisect.bisect_left(self.keys, want)
            last = ord(want[-1])
            hi = (bisect.bisect_left(self.keys, want[:-1] + chr(last + 1), lo) if last < 0x10FFFF
                  else len(self.keys))
            self._work += hi - lo
            size = len(want)
            for idx in range(lo, hi):
                i = self.order[idx]
                if not self.lens[i][0]:  # no text of its own: a join that starts on the next line
                    continue
                k = next((n for n in self.lens[i] if n >= size), None)
                if k is not None and size >= 0.6 * k:
                    out.append(i)
            out.sort()
        self._memo[want] = out
        return out

    def page_range(self, page: int) -> tuple[int, int]:
        """Line indices [a, b) on `page` (lines are in page order)."""
        return bisect.bisect_left(self.pages, page), bisect.bisect_left(self.pages, page + 1)


def name_index(ext: Extraction) -> NameIndex:
    return _cached("names", ext, NameIndex)


# A Roman numeral up to 39, capitals only ("CIVIL" and "MIX" are words, not numbers).
_ROMAN_NUMBER = r"(?=[IVX])X{0,3}(?:IX|IV|V?I{0,3})"
_NUMBER_LABEL = r"(?:(?i:chapter|part|section|appendix|annex)\s+)?"
# The section number that opens a bookmark, in the forms outline writers use: a label with its number ("Appendix B"),
# the parent's number joined to the entry's own ("III-A", "IV-B2", "III-C.1"), a dotted number, a Roman numeral or
# a letter ("A", "A.1"), closed by a stop or not.
OUTLINE_NUMBER = re.compile(
    rf"^\s*(?P<num>{_NUMBER_LABEL}(?:{_ROMAN_NUMBER}(?:-[A-Z](?:\.?\d+)?)?|\d+(?:\.\d+)*|[A-Z](?:[.-]?\d+(?:\.\d+)*)?))"
    r"[.:)]?\s+(?=\S)"
)
# The section number that opens a printed heading line: "IV.", "B.", "2.3", "1)", "A.1", "Appendix B".
PRINTED_NUMBER = re.compile(
    rf"^\s*(?P<num>{_NUMBER_LABEL}(?:{_ROMAN_NUMBER}|\d+(?:\.\d+)*|[A-Z](?:\.\d+)*)[.:)]?)\s+(?=\S)"
)
UNNUMBERED_MIN = 3  # letters and digits a title must keep once its number is set aside
# A bookmark's position is the top of its heading or a little above it: how far above and below the top of the line,
# in the line's font sizes, a line still counts as standing at the bookmark.
AT_BOOKMARK_ABOVE, AT_BOOKMARK_BELOW = 4.0, 0.5


def number_parts(num: str) -> list[str]:
    """The parts of a section number, labels left out: "III-B1" -> iii, b, 1; "Appendix A.2" -> a, 2."""
    return re.findall(r"[^\W\d_]+|\d+", re.sub(r"^\s*(?i:chapter|part|section|appendix|annex)\s+", "", num).casefold())


def same_number(a: str, b: str) -> bool:
    """Two section numbers that can name one heading: one ends with the other ("III-A" in the outline, "A." on the
    page; "IV-B2" and "2)"). Outlines often prefix the parent's number, pages print only the heading's own."""
    x, y = number_parts(a), number_parts(b)
    short, long = sorted((x, y), key=len)
    return bool(short) and long[len(long) - len(short):] == short


def _unnumbered_index(ext: Extraction) -> NameIndex:
    """The name index over lines that open with a section number, the number set aside."""
    own = []
    for ln in ext.lines:
        m = PRINTED_NUMBER.match(ln.text)
        own.append(canon(ln.text[m.end():]) if m else "")
    return NameIndex(ext, own)


def unnumbered_index(ext: Extraction) -> NameIndex:
    return _cached("names_unnumbered", ext, _unnumbered_index)


def _numbers_aside(ext: Extraction, title: str) -> dict[int, tuple[str, str]]:
    """The lines a bookmark names once the section numbers are set aside, each with the number and title to show
    there.

    Outline writers and typesetters number a heading differently: a bookmark "Results" for the printed "IV.
    RESULTS", "III-B Computational load" for "B. Computational load", "2 Methods" for an unnumbered "Methods". The
    bookmark is compared with the line's number left out, with its own left out, and with both left out; two
    numbers left out must be able to name the same heading (`same_number`). A line without a number has to be the
    bookmark's title and no more: many lines of running text start with the words of a short title. The number
    shown is the printed one when the line has one."""
    m = OUTLINE_NUMBER.match(title)
    bare = title[m.end():].strip() if m else ""
    if len(canon(bare)) < UNNUMBERED_MIN:
        m = None
    unnumbered = unnumbered_index(ext)
    found: dict[int, tuple[str, str]] = {}
    if len(canon(title)) >= UNNUMBERED_MIN:
        for i in unnumbered.lines_naming(canon(title)):
            found[i] = (PRINTED_NUMBER.match(ext.lines[i].text).group("num").strip(), title.strip().lstrip(".:) "))
    if m:
        number = m.group("num").strip()
        for i in unnumbered.lines_naming(canon(bare)):
            printed = PRINTED_NUMBER.match(ext.lines[i].text).group("num").strip()
            if same_number(number, printed):
                found.setdefault(i, (printed, bare))
        plain, size = name_index(ext), len(canon(bare))
        for i in plain.lines_naming(canon(bare)):
            if size in plain.lens[i]:
                found.setdefault(i, (number, bare))
    return found


def anchor_bookmarks(ext: Extraction) -> list[Anchored]:
    """Bookmarks matched to a line on their target page (or the next one),
    preferring the line nearest the bookmark's y position.

    A line can also name a bookmark with the section numbers set aside (`_numbers_aside`). Without
    its number a title is short ("Results", "Content") and can land on the wrong line, so for such
    a line the place has to agree as well (`_placed_aside`)."""
    return _anchor_bookmarks(ext)[0]


def unplaced_bookmarks(ext: Extraction) -> list[OutlineItem]:
    """The bookmarks `anchor_bookmarks` found no line for: no line names them, or more than one line could and the
    bookmark's position does not say which."""
    return _cached("bookmarks_unplaced", ext, lambda e: _anchor_bookmarks(e)[1])


def names_line(ext: Extraction, it: OutlineItem, ln: Line) -> bool:
    """The line `ln` names the bookmark `it`, as it stands or with the section numbers set aside, on the bookmark's
    page or the next one."""
    return ln.page in (it.page, it.page + 1) and bool(canon(it.title)) and (
        ln.i in name_index(ext).lines_naming(canon(it.title)) or ln.i in _numbers_aside(ext, it.title))


def _anchor_bookmarks(ext: Extraction) -> tuple[list[Anchored], list[OutlineItem]]:
    if _unpaged(ext):
        return _anchor_own_lines(ext)
    toc = toc_of(ext).lines | furniture_of(ext)
    index = name_index(ext)
    out: list[Anchored] = []
    missed: list[OutlineItem] = []
    used: set[int] = set()
    for it in ext.outline:
        title = it.title
        want = canon(title)
        if not want:
            continue
        found = index.lines_naming(want)
        if not found and GLUED.search(title):
            # "Teil 1Gemeinsame Bestimmungen": the label and title lines were joined without a space.
            title = GLUED.sub(r"\1 \2", title)
            found = index.lines_naming(canon(title))
        aside = _numbers_aside(ext, title)
        # A line under a line that names the bookmark as it stands is that heading's title line ("CHAPTER 3" over
        # "Sampling methods", bookmarked "Chapter 3 - Sampling methods"), not another place for it. (`found` is sorted:
        # membership by bisection, so many bookmarks of one title do not each copy its thousands of lines.)
        loose = sorted(i for i in aside if not _sorted_has(found, i) and not _sorted_has(found, i - 1)
                       and not _sorted_has(found, i - 2))
        best = None
        for p in (it.page, it.page + 1):
            a, b = index.page_range(p)
            named = [ext.lines[i] for i in found[bisect.bisect_left(found, a):bisect.bisect_left(found, b)]]
            hits = [ln for ln in named if ln.i not in toc and ln.i not in used]
            more = [ext.lines[i] for i in loose[bisect.bisect_left(loose, a):bisect.bisect_left(loose, b)]
                    if i not in toc and i not in used]
            more = _placed_aside(it, p, more, hits, [ln for ln in named if ln.i in toc or ln.i in used])
            if more and hits:
                # Both kinds stand at the bookmark. A bookmark points at the top of its heading or just above it,
                # so a line that starts at or under the bookmark's position goes before one it points into.
                best = min(hits + more, key=lambda ln: (it.y < ln.y1, abs(ln.y1 - it.y)))
                break
            if hits or more:
                best = min(hits + more, key=lambda ln: abs(ln.y1 - it.y) if it.y is not None else ln.i)
                break
        if best is None:
            missed.append(it)
            continue
        used.add(best.i)
        if best.i in aside and best.i not in found:
            out.append(Anchored(best.i, it.level, *aside[best.i], aside=True))
            continue
        m = NUMBER.match(title)
        num = m.group("num").strip() if m else ""
        out.append(Anchored(best.i, it.level, num, title[m.end():].strip() if m else title))
    return out, missed


def unpaged_contents_heads(ext: Extraction) -> set[int]:
    """The lines of a Docling document without pages that Docling labels as headings and that are a contents list's
    own heading, decided by what is under the heading (`docling_input._contents_heads`). Empty for every other
    input."""
    hints = getattr(ext, "_derived", {}).get("docling")
    return hints.contents_heads if hints is not None and hints.no_pages else set()


def _anchor_own_lines(ext: Extraction) -> tuple[list[Anchored], list[OutlineItem]]:
    """`_anchor_bookmarks` for a Docling document without pages, whose outline comes from Docling's levels: each
    outline item is placed on its own heading line (the line at its height) and nowhere else. An item whose own line
    is a contents or furniture line or a contents list's own heading (`unpaged_contents_heads`), or has no line, is not
    placed."""
    skip = toc_of(ext).lines | furniture_of(ext) | unpaged_contents_heads(ext)
    at = {ln.y1: ln.i for ln in reversed(ext.lines)}  # a heading is a block of its own: no other line shares its height
    out: list[Anchored] = []
    missed: list[OutlineItem] = []
    used: set[int] = set()
    for it in ext.outline:
        title = it.title
        if not canon(title):
            continue
        i = at.get(it.y)
        if i is None or i in skip or i in used:
            missed.append(it)
            continue
        used.add(i)
        m = NUMBER.match(title)
        out.append(Anchored(i, it.level, m.group("num").strip() if m else "", title[m.end():].strip() if m else title))
    return out, missed


def _sorted_has(xs: list[int], v: int) -> bool:
    """`v in xs` for an ascending list."""
    p = bisect.bisect_left(xs, v)
    return p < len(xs) and xs[p] == v


def _placed_aside(it, page: int, more: list[Line], hits: list[Line], taken: list[Line]) -> list[Line]:
    """Of the lines on `page` that name the bookmark `it` only with the numbers set aside (`more`), those whose
    place agrees with the bookmark.

    On the bookmark's own page, with a position: the lines that stand at it, their top no more than
    `AT_BOOKMARK_ABOVE` font sizes under it and `AT_BOOKMARK_BELOW` above it. A bookmark that points higher (at the
    top of the page its chapter opens, as many do), one without a position, or one whose heading is on the next
    page says only which page: then the line counts when no line names the bookmark as it stands (`hits`) and it is
    the only one of its kind on the page. Never a line when the bookmark points more closely at a line that names
    it as it stands and is not a heading (`taken`: a contents entry, a running head, another bookmark's line): the
    bookmark is that line's."""
    at = it.y is not None and page == it.page
    if at:
        def off(ln: Line) -> tuple[bool, float]:
            return (it.y < ln.y1, abs(ln.y1 - it.y))

        more = [ln for ln in more if all(off(ln) < off(t) for t in taken)]
        near = [ln for ln in more if -AT_BOOKMARK_BELOW * ln.size <= it.y - ln.y1 <= AT_BOOKMARK_ABOVE * ln.size]
        if near:
            return near
        if any(ln.y1 > it.y for ln in more):
            return []  # the bookmark points under the line
    return more if len(more) == 1 and not hits else []


def anchor_toc(ext: Extraction) -> list[Anchored]:
    """TOC entries matched, in order, to the first body line after the TOC
    that prints the same number and title."""
    toc = toc_of(ext)
    if not toc.entries:
        return []
    out: list[Anchored] = []
    skip = toc.lines | furniture_of(ext)
    index = name_index(ext)
    cursor = max(toc.lines) + 1
    for e in toc.entries:
        want = canon(f"{e.number} {e.title}")
        if len(want) < 3:
            continue
        found = index.lines_naming(want)
        k = bisect.bisect_left(found, cursor)
        hit = next((i for i in found[k:] if i not in skip), None)
        if hit is None:
            continue
        out.append(Anchored(hit, e.level, e.number, e.title))
        cursor = hit + 1
    return out


def outline_backbone(ext: Extraction) -> tuple[list[Anchored], str]:
    """The document's own outline, when it has a usable one: bookmarks first,
    then a table of contents. Usable means at least three entries and most of
    them found in the body."""
    for source, items, total in (
        ("bookmarks", anchor_bookmarks(ext) if ext.outline else [], len(ext.outline)),
        ("toc", anchor_toc(ext), len(toc_of(ext).entries)),
    ):
        if source == "toc" and _unpaged(ext):
            continue  # without pages a printed contents list is text: its entries make no sections
        if total and len(items) >= 3 and len(items) >= 0.6 * total:
            return items, source
    return [], ""


def _cached(kind: str, ext: Extraction, make):
    """Compute once per extraction, cached on the object itself (objects without
    a cache, such as test doubles, just compute)."""
    derived = getattr(ext, "derived", None)
    return derived(kind, make) if derived is not None else make(ext)


def toc_of(ext: Extraction) -> Toc:
    return _cached("toc", ext, detect_toc)


def listing_of(ext: Extraction) -> set[int]:
    """Lines of contents lists that `toc_of` misses (see `detect_listings`)."""
    return _cached("listings", ext, _listings)[0]


def listing_pairs_of(ext: Extraction) -> list[tuple[int, int]]:
    """(entry line, the later heading line it names) for the entries of `listing_of`'s lists."""
    return _cached("listings", ext, _listings)[1]


# A contents list without page numbers or a known title ("CONTENTS OF ACT", "Arrangement of
# sections", a chapter's list of its sections, a contents page whose dot leaders were split off) is
# recognised by its entries: they come back later, in the same order, as heading-like lines spread
# over the document. Repeated material (the same table header row, the same clause list) also comes
# back in order, but as one block of adjacent lines, so most of the later lines must be apart.
LISTING_MIN_ENTRIES = 8
LISTING_MAX_GAP = 4  # unmatched lines with letters allowed between two entries
LISTING_MIN_SHARE = 0.5  # of the lines with letters from the first entry to the last
LISTING_MIN_AHEAD = 30  # lines between an entry and its later copy
LISTING_MIN_SPREAD = 0.15  # of the document's lines, from the first later copy to the last
LISTING_MIN_APART = 0.5  # share of consecutive later copies more than 3 lines apart
_TWO_LETTERS = re.compile(r"[^\W\d_]{2}")


def detect_listings(ext: Extraction) -> set[int]:
    return _listings(ext)[0]


def _listings(ext: Extraction) -> tuple[set[int], list[tuple[int, int]]]:
    furniture = furniture_of(ext)
    body = ext.body_size()
    keys: dict[int, str] = {}
    for ln in ext.lines:
        if ln.i in furniture:
            continue
        t = ln.text.strip()
        m = NUMBER.match(t)
        t = t[m.end():] if m else t
        if _TWO_LETTERS.search(t):
            keys[ln.i] = canon(t)
    heading_like = {
        ln.i for ln in ext.lines if ln.bold or ln.size >= body + 0.8 or NUMBER.match(ln.text.strip())
    }
    # Each key's heading-like lines in line order, so the first copy past a line is found by bisection (a label
    # repeated on thousands of lines made a scan per line quadratic).
    copies: dict[str, list[int]] = {}
    for i, k in keys.items():
        if i in heading_like:
            copies.setdefault(k, []).append(i)
    order = sorted(keys)

    def first_after(k: str, after: int) -> int | None:
        """The first line holding `k`'s heading-like copy after line `after`."""
        found = copies.get(k)
        if not found:
            return None
        p = bisect.bisect_right(found, after)
        return found[p] if p < len(found) else None

    lines: set[int] = set()
    pairs: list[tuple[int, int]] = []
    entries: list[int] = []
    later: list[int] = []
    gap = 0

    def close() -> None:
        if len(entries) < LISTING_MIN_ENTRIES:
            return
        span = bisect.bisect_right(order, entries[-1]) - bisect.bisect_left(order, entries[0])
        apart = 1 + sum(b - a > 3 for a, b in zip(later, later[1:], strict=False))
        if not (len(entries) >= LISTING_MIN_SHARE * span and later[-1] - later[0] >= LISTING_MIN_SPREAD * len(ext.lines)
                and apart >= LISTING_MIN_APART * len(entries)):
            return
        # The first entries of a short list sit closer than LISTING_MIN_AHEAD to their copies: take the
        # lines before the list whose copies come after it and before the copies already matched.
        first, end, missed = entries[0], later[0], 0
        for p in range(bisect.bisect_left(order, entries[0]) - 1, -1, -1):
            i = order[p]
            x = first_after(keys[i], entries[-1])
            if x is None or x >= end:
                missed += 1
                if missed > LISTING_MAX_GAP:
                    break
                continue
            first, end, missed = i, x, 0
            pairs.append((i, x))
        lines.update(range(first, entries[-1] + 1))
        pairs.extend(zip(entries, later, strict=True))

    for i in order:
        k = keys[i]
        j = first_after(k, i + LISTING_MIN_AHEAD) if len(k) >= 4 else None
        if j is not None and (not entries or (j > later[-1] and i < later[0])):
            entries.append(i)
            later.append(j)
            gap = 0
        elif entries:
            gap += 1
            if gap > LISTING_MAX_GAP:
                close()
                entries, later, gap = [], [], 0
    close()
    return lines, sorted(pairs)


def furniture_of(ext: Extraction) -> set[int]:
    """The lines left out when sections are found: running heads and footers, page numbers, and lines of body size
    whose box reaches into the page's top or bottom band (`_furniture`). Headings, contents, levels, possible misses
    and heading boxes all read the document without these lines, for every kind of input."""
    return _cached("furniture", ext, lambda e: _parts_of(e)[0])


# Body lines in the edge bands (`_edge_body_lines`). Both numbers are in body sizes or pages, not tuned to a document.
# A line sits "at the body's step" when the distance between the bottoms of its box and of the next line inwards is the
# document's usual line pitch give or take a quarter of the body size: two line slots are at least a body size apart,
# so a quarter keeps to one slot while allowing for box tops and bottoms that differ by a point or two between fonts,
# and a running head or footer is set off from the body by more than that. A position at the edge is the body
# column's own when such lines reach it on at least three pages, the count the in-a-row rule of `_furniture` uses:
# one or two pages can be a coincidence, a column edge is on every full page.
EDGE_STEP_TOLERANCE = 0.25
EDGE_MIN_PAGES = 3


def _body_step(ext: Extraction, body: float) -> float | None:
    """The document's line pitch: the median distance between the box bottoms of two lines in a row on one page, both
    of body size, overlapping across and less than three body sizes apart (lines of one paragraph, not a jump to
    another column or past a figure). None when no such pair exists."""
    lines = ext.lines
    steps = [a.y0 - b.y0 for a, b in zip(lines, lines[1:], strict=False)
             if a.page == b.page and a.size == b.size == body and min(a.x1, b.x1) > max(a.x0, b.x0)
             and 0 < a.y0 - b.y0 < 3 * body]
    return statistics.median(steps) if steps else None


def _edge_body_lines(ext: Extraction) -> set[int]:
    """Lines of the body column that reach into the page's top or bottom band, which the band test of `_furniture`
    alone drops: the first line of a page whose text starts high, or the last line of a page whose text ends low.

    Each edge of the document is read on its own. A line that only the band test drops (no repeat, no page number,
    no running head of `_zone_heads`, no Docling label, no artifact mark) is "at the step" when it and the next line
    inwards on its page (under it at the top, over it at the bottom, overlapping it across) are both of body size,
    that line is not furniture by another rule, and the distance between their box bottoms is the document's line
    pitch (`_body_step`) within `EDGE_STEP_TOLERANCE` body sizes. The edge holds body text when lines at the step
    reach the same height (from the page's edge, within the same tolerance) on `EDGE_MIN_PAGES` pages or more. Only
    then do lines come back at that edge: every line at the step, and every other line that only the band test drops
    at a height that lines at the step reach on that many pages (the first line of a page before a gap, a code line
    or a list). A line whose text, digits masked, also reaches into the same band on another page never comes back:
    that is a running head or footer, whatever its spacing. With no lines at the step on three pages at an edge,
    nothing comes back there."""
    band_only = _parts_of(ext)[1]
    if not band_only:
        return set()
    body = ext.body_size()
    step = _body_step(ext, body)
    if step is None:
        return set()
    tol = EDGE_STEP_TOLERANCE * body
    lines = ext.lines
    furniture = furniture_of(ext)
    others = furniture - band_only  # furniture by another rule
    heights = {p.n: (p.origin_y, p.height) for p in ext.pages}
    on_page: dict[int, list[Line]] = {}
    for ln in lines:
        on_page.setdefault(ln.page, []).append(ln)

    def at_top(ln: Line) -> bool:
        oy, h = heights[ln.page]
        return (ln.y1 - oy) > h * (1 - EDGE_BAND)

    def key(ln: Line) -> str:
        return " ".join(_DIGITS.sub("#", ln.text.lower()).split())

    at_edge: dict[tuple[bool, str], set[int]] = {}  # (top edge, text with digits masked) -> pages
    for ln in lines:
        if _in_edge_band(ln, *heights[ln.page], whole=False):
            at_edge.setdefault((at_top(ln), key(ln)), set()).add(ln.page)
    rows: dict[bool, list[tuple[int, float, bool]]] = {True: [], False: []}  # per edge: line, height from the edge, at the step
    for i in sorted(band_only):
        ln = lines[i]
        top = at_top(ln)
        if len(at_edge[(top, key(ln))]) > 1:
            continue
        oy, h = heights[ln.page]
        across = [x for x in on_page[ln.page] if x.i != i and min(x.x1, ln.x1) > max(x.x0, ln.x0)]
        if top:  # the nearest line whose box middle lies under this line's box
            inner = max((x for x in across if (x.y0 + x.y1) / 2 < ln.y0), key=lambda x: x.y1, default=None)
        else:
            inner = min((x for x in across if (x.y0 + x.y1) / 2 > ln.y1), key=lambda x: x.y0, default=None)
        at_step = (inner is not None and inner.i not in others and ln.size == inner.size == body
                   and abs(abs(ln.y0 - inner.y0) - step) <= tol)
        rows[top].append((i, oy + h - ln.y1 if top else ln.y0 - oy, at_step))
    out: set[int] = set()
    for edge in rows.values():
        reached = sorted((pos, lines[i].page) for i, pos, at in edge if at)
        heights_at = [pos for pos, _p in reached]

        def pages_near(pos: float, reached: list = reached, heights_at: list = heights_at) -> int:
            lo, hi = bisect.bisect_left(heights_at, pos - tol), bisect.bisect_right(heights_at, pos + tol)
            return len({p for _q, p in reached[lo:hi]})

        if not any(pages_near(pos) >= EDGE_MIN_PAGES for pos, _p in reached):
            continue
        out |= {i for i, pos, at in edge if at or pages_near(pos) >= EDGE_MIN_PAGES}
    return out


# Lines of figures (`_figure_lines`). A page number stands near the page's edge: in the development documents the
# deepest ones, in two series of books, stood 16% to 17% of the page's height in. A line of figures further in than
# `PAGE_NUMBER_DEPTH` belongs to the page's text. Nearer to the edge it does when others stand beside it: a page number
# stands alone or beside a running head's words, a table's row holds several figures. "Beside" allows for cells set in
# another size or a little higher than their row.
PAGE_NUMBER_DEPTH = 0.18
BESIDE_SHARE, BESIDE_MIN = 0.35, 2.0  # of the line's own height; points
BESIDE_FIGURES = 2
# A page set sideways without /Rotate is read one character a line, so its figures are loose digits.
TURNED_LINES, TURNED_SHARE = 50, 0.8
# Line numbers in the margin of a draft: how many in a column when they go up by one, and when they go up by five, and
# on how many pages the column comes back.
LINE_NUMBERS = {1: 10, 5: 5}
LINE_NUMBER_PAGES, LINE_NUMBER_SHARE = 3, 0.3
LINE_NUMBER_DIGITS = 5
COLUMN_WIDTH, PLACE_WIDTH = 6.0, 12.0  # points: one column on a page; one place from page to page
COUNTED_PAGES = 3  # pages in a row on which a number goes up by one, and is the page's own
_DASHES = re.compile(r"\s*[-–—]{1,3}\s*")
_COUNTER = re.compile(r"(?:[-–—]\s*(\d{1,5})\s*[-–—]|(\d{1,5})(?:\s*/\s*\d+)?)")  # "12", "- 12 -", "12 / 340"

Place = tuple[bool, str, int]  # a column of line numbers: in the left margin, the flush edge, the window it stands in


def _is_figures(text: str) -> bool:
    """A line of figures: a digit and no letter, or one to three dashes and nothing else (an empty cell)."""
    if any(map(str.isalpha, text)):
        return False
    return any(map(str.isdigit, text)) or _DASHES.fullmatch(text) is not None


def _is_turned(on_page: list[Line]) -> bool:
    """The page's text is set sideways: nearly all of its many lines are one character long."""
    return len(on_page) >= TURNED_LINES and sum(len(ln.text.strip()) == 1 for ln in on_page) > TURNED_SHARE * len(on_page)


def _windows(x: float, width: float) -> tuple[int, int]:
    """The two windows of `width` points that hold `x`; they start every half width, so two places up to half a width
    apart are always in one window."""
    k = math.floor(x / (width / 2))
    return k, k - 1


def _counting_runs(column: list[tuple[int, Line]]) -> list[list[Line]]:
    """The runs of a column of numbers, from the top, that go up by one step of `LINE_NUMBERS` and are long enough."""
    runs, a = [], 0
    while a + 1 < len(column):
        step, b = column[a + 1][0] - column[a][0], a + 1
        if step in LINE_NUMBERS:
            while b + 1 < len(column) and column[b + 1][0] - column[b][0] == step:
                b += 1
            if b - a + 1 >= LINE_NUMBERS[step]:
                runs.append([ln for _n, ln in column[a:b + 1]])
        a = b
    return runs


def _margin_side(run: list[Line], by_middle: list[Line], middles: list[float]) -> bool | None:
    """Whether a run of numbers stands in the left margin (True) or the right one (False): the page's other lines in the
    run's height all lie on the other side of it. None when some lie on each side, or there are none.
    `by_middle`: the page's lines in the order of `middles`, their middle heights."""
    ids = {ln.i for ln in run}
    after, before = min(ln.x1 for ln in run) - 1, max(ln.x0 for ln in run) + 1
    left = right = True
    found = False
    for k in range(bisect.bisect_left(middles, run[-1].y0), bisect.bisect_right(middles, run[0].y1)):
        ln = by_middle[k]
        if ln.i in ids:
            continue
        found = True
        left, right = left and ln.x0 >= after, right and ln.x1 <= before
        if not (left or right):
            return None
    return left if found else None


def _outermost(numbers: list[tuple[int, Line]], on_page: list[Line], left: bool) -> set[int]:
    """The lines of `numbers` with nothing further out in their own row: no line whose box holds the number's middle
    height lies wholly to the left of it (in the left margin), or to the right of it (in the right one)."""
    by_foot = sorted(on_page, key=lambda ln: ln.y0)
    out = set()
    reaching: list[tuple[float, float, int]] = []  # a heap: how far in the line's inner edge is, its top, its index
    k = 0
    for middle, ln in sorted((((ln.y0 + ln.y1) / 2, ln) for _n, ln in numbers), key=lambda x: x[0]):  # from the foot up
        while k < len(by_foot) and by_foot[k].y0 <= middle:
            o = by_foot[k]
            heapq.heappush(reaching, (o.x1 if left else -o.x0, o.y1, o.i))
            k += 1
        own = []  # the number itself, set aside
        while reaching and (reaching[0][1] < middle or reaching[0][2] == ln.i):
            line = heapq.heappop(reaching)
            if line[1] >= middle:
                own.append(line)
        if not (reaching and reaching[0][0] <= (ln.x0 if left else -ln.x1)):
            out.add(ln.i)
        for line in own:
            heapq.heappush(reaching, line)
    return out


def _going_up(column: list[tuple[int, Line]]) -> list[int]:
    """The longest series of a column's numbers, from the top, in which each is larger than the one before, as line
    indexes. Of two series of one length, the one whose last number stands higher, and so on back to the first."""
    ends: list[list[tuple[int, int]]] = []  # per length: (minus the number, its place in the column); the numbers go down
    lasts: list[int] = []  # per length: the smallest number that ends such a series
    for at, (number, _ln) in enumerate(column):
        k = bisect.bisect_left(lasts, number)
        if k == len(lasts):
            ends.append([])
            lasts.append(number)
        lasts[k] = number
        ends[k].append((-number, at))
    out: list[int] = []
    below: float = math.inf
    for same in reversed(ends):
        number, at = same[0] if below == math.inf else same[bisect.bisect_right(same, (-below, math.inf))]
        out.append(column[at][1].i)
        below = -number
    return out


def _margin_line_numbers(ext: Extraction, on_page: dict[int, list[Line]]) -> set[int]:
    """The line numbers in a document's margin.

    A full run is a column of whole numbers, flush left or right, that go up line by line (`LINE_NUMBERS`), with no
    other text on their side of the page in those rows. A document has line numbers when full runs stand at one place
    on `LINE_NUMBER_PAGES` pages or more and on `LINE_NUMBER_SHARE` of its pages. Then every place with a full run on
    any page counts (numbers can change their margin). Line numbers are then every full run, and on every page the
    longest series at such a place that goes up down the page, however short and with gaps, of the numbers with nothing
    further out in their rows. A column of a table that counts in the same way is read as line numbers too."""
    places: dict[Place, set[int]] = {}  # with a full run -> its pages
    numbers: dict[int, list[tuple[int, Line]]] = {}
    finite: dict[int, list[Line]] = {}
    out: set[int] = set()
    for n, lines in on_page.items():
        on = [ln for ln in lines if math.isfinite(ln.x0 + ln.x1 + ln.y0 + ln.y1)]
        whole = [(int(t), ln) for ln in on if len(t := ln.text.strip()) <= LINE_NUMBER_DIGITS and t.isdecimal()]
        if not whole:
            continue
        whole.sort(key=lambda x: -x[1].y0)
        numbers[n], finite[n] = whole, on
        if len(whole) < min(LINE_NUMBERS.values()):
            continue
        by_middle = sorted(on, key=lambda ln: ln.y0 + ln.y1)
        middles = [(ln.y0 + ln.y1) / 2 for ln in by_middle]
        for edge in ("x0", "x1"):
            columns: dict[int, list[tuple[int, Line]]] = {}
            for number, ln in whole:
                for w in _windows(getattr(ln, edge), COLUMN_WIDTH):
                    columns.setdefault(w, []).append((number, ln))
            for run in (r for column in columns.values() for r in _counting_runs(column)):
                left = _margin_side(run, by_middle, middles)
                if left is not None:
                    out.update(ln.i for ln in run)
                    for w in _windows(getattr(run[0], edge), PLACE_WIDTH):
                        places.setdefault((left, edge, w), set()).add(n)
    least = max(LINE_NUMBER_PAGES, LINE_NUMBER_SHARE * len(ext.pages))
    if not any(len(ns) >= least for ns in places.values()):
        return set()
    for n, whole in numbers.items():
        outer = {left: _outermost(whole, finite[n], left) for left in {left for left, _edge, _w in places}}
        at: dict[Place, list[tuple[int, Line]]] = {}
        for number, ln in whole:
            for left, ids in outer.items():
                if ln.i in ids:
                    for edge in ("x0", "x1"):
                        for w in _windows(getattr(ln, edge), PLACE_WIDTH):
                            at.setdefault((left, edge, w), []).append((number, ln))
        for place, column in at.items():
            if place in places:
                out.update(_going_up(column))
    return out


def _counting_with_pages(ext: Extraction) -> set[int]:
    """The numbers that count with the pages: alone on their line, between dashes or before "/ n" (`_COUNTER`), one more
    on each next page, on `COUNTED_PAGES` pages in a row or more at one place. One place: the foot of the box at one
    height over the page's foot, and its left edge, its middle or its right edge at one distance from the left, each
    within a window of `PLACE_WIDTH` points."""
    feet = {p.n: p.origin_y for p in ext.pages}
    found: dict[int, list[Line]] = {}  # number minus page -> lines
    for ln in ext.lines:
        t = ln.text.strip()
        if t and not t[0].isalpha() and (m := _COUNTER.fullmatch(t)) and math.isfinite(ln.x0 + ln.x1 + ln.y0):
            found.setdefault(int(m[1] or m[2]) - ln.page, []).append(ln)
    out: set[int] = set()
    for lines in found.values():
        if len(lines) < COUNTED_PAGES:
            continue
        near = _in_series({ln.page for ln in lines})  # most numbers have no next one anywhere: cheap to leave out first
        at: dict[tuple[int, int, int], list[Line]] = {}
        for ln in lines:
            if ln.page in near:
                for w in _windows(ln.y0 - feet[ln.page], PLACE_WIDTH):
                    for edge, x in enumerate((ln.x0, (ln.x0 + ln.x1) / 2, ln.x1)):
                        for v in _windows(x, PLACE_WIDTH):
                            at.setdefault((w, edge, v), []).append(ln)
        for same in at.values():
            if len(same) >= COUNTED_PAGES:
                pages = _in_series({ln.page for ln in same})
                out.update(ln.i for ln in same if ln.page in pages)
    return out


def _in_series(pages: set[int]) -> set[int]:
    """The pages that stand in a series of `COUNTED_PAGES` pages in a row or more."""
    out: set[int] = set()
    for p in pages:
        if p - 1 not in pages:
            q = p
            while q + 1 in pages:
                q += 1
            if q - p + 1 >= COUNTED_PAGES:
                out.update(range(p, q + 1))
    return out


def _figure_lines(ext: Extraction) -> set[int]:
    """The lines of figures that look like page numbers or repeat from page to page and yet belong to the page's text:
    most are cells of tables.

    A line of figures (`_is_figures`) comes back when it stands further than `PAGE_NUMBER_DEPTH` of the page's height
    from its top and its foot, or when `BESIDE_FIGURES` other lines of figures stand beside it: their middles within
    `BESIDE_SHARE` of its height of its own, and within `BESIDE_MIN` points at the least.

    What the band test takes, and what is furniture by more than its place, its shape or a repeat, never comes back
    (the third part of `_furniture_parts`), nor does a line of a page set sideways (`_is_turned`), a line number in the
    margin (`_margin_line_numbers`) or a number that counts with the pages (`_counting_with_pages`)."""
    furniture, _band_only, settled = _parts_of(ext)
    left_out = {i for i in furniture - settled if _is_figures(ext.lines[i].text)}
    if not left_out:
        return set()
    heights = {p.n: (p.origin_y, p.height) for p in ext.pages}
    on_page: dict[int, list[Line]] = {}
    for ln in ext.lines:
        on_page.setdefault(ln.page, []).append(ln)
    back: set[int] = set()
    for n, on in on_page.items():
        out = [ln for ln in on if ln.i in left_out]
        if not out or _is_turned(on):
            continue
        middles = sorted(m for ln in on if _is_figures(ln.text) and math.isfinite(m := (ln.y0 + ln.y1) / 2))
        oy, h = heights[n]
        for ln in out:
            middle, reach = (ln.y0 + ln.y1) / 2, max(BESIDE_MIN, BESIDE_SHARE * (ln.y1 - ln.y0))
            if not math.isfinite(middle):
                continue
            beside = bisect.bisect_right(middles, middle + reach) - bisect.bisect_left(middles, middle - reach) - 1
            if min(oy + h - ln.y1, ln.y0 - oy) > PAGE_NUMBER_DEPTH * h or beside >= BESIDE_FIGURES:
                back.add(ln.i)
    if back:
        back -= _margin_line_numbers(ext, on_page)
    if back:
        back -= _counting_with_pages(ext)
    return back


def returned_figures(ext: Extraction) -> set[int]:
    """The lines that the text has only because of `_figure_lines`: the sections are found without them, and none of
    them is one of a heading's printed lines (`export.section_parts`). None for a Docling document's own lines."""
    hints = ext._derived.get("docling")
    if hints is not None and hints.lines_from_docling:
        return set()
    return _cached("returned_figures", ext, _figure_lines)


def text_furniture_of(ext: Extraction) -> set[int]:
    """The lines the text exports leave out (the bodies behind chunks, `to_markdown(body=True)` and the interop and
    MCP exports). For a PDF's own lines, with or without Docling hints, the set of `furniture_of` without the lines of
    the body column that reach into the page's top or bottom band (`_edge_body_lines`): they come back in the text of
    the section they fall in and change no heading, level or page range, since the sections are still found without
    them. So do the lines of figures inside the page and the rows of figures near its edge (`_figure_lines`), most of
    them cells of tables, which the page-number test and the repeat tests take for page numbers and running heads.
    Running heads, footers and page numbers stay out.

    When the lines are a Docling document's, each line is a whole box: a paragraph, a list item, or a table row that
    carries the whole table's box, so the band test of `furniture_of` drops a paragraph or table that merely reaches
    into the band. Here such a line is left out only when its whole box lies inside the band, or when it is only a
    page number in Roman numerals; lines Docling labels as headings stay out as before. The sections are still found
    without those lines, as `furniture_of` says, so they come back in the text of the section they fall in and change
    no heading; one that lies before the first section is in no section's text.

    One kind of line does not come back: text that Docling places inside a picture (`DoclingHints.in_picture`).
    When only the band test drops such a line it stays out, whole box in the band or not, because near the page's
    edge it is most often a scrap read out of a logo or a decoration that repeats on many pages. Text inside a
    picture elsewhere on the page is in the text as before. A picture's caption is not text inside the picture,
    also when Docling stores it under the picture: it comes back like any paragraph.

    A table that the exports print as a Markdown table (`DoclingHints.rows`) is left out as a whole or not at all
    (`_table_furniture`): a row of numbers alone ("2024 2025") or a header row repeated on the next pages is a row of
    its table, not a page number or a running head."""
    hints = ext._derived.get("docling")
    if hints is None or not hints.lines_from_docling:
        return _cached("text_furniture", ext, lambda e: furniture_of(e) - _edge_body_lines(e) - returned_figures(e))
    return _cached("docling_text", ext, lambda e: _docling_text(e, hints))[0]


def table_rows_kept(ext: Extraction) -> set[int]:
    """The rows of tables that the text keeps although the line rules leave them out (`_docling_text`): rows of numbers
    alone, and header rows that repeat from page to page."""
    hints = ext._derived.get("docling")
    if hints is None or not hints.rows or hints.no_pages:
        return set()
    return _cached("docling_text", ext, lambda e: _docling_text(e, hints))[1]


def _docling_text(ext: Extraction, hints: DoclingHints) -> tuple[set[int], set[int]]:
    """For a Docling document's own lines: (`text_furniture_of`, `table_rows_kept`). The line rules leave out what
    `furniture_of` holds minus the lines the whole-box test brings back, except those inside a picture; the rows of a
    table printed as a Markdown table are left out only with their whole table."""
    furniture, band_only, _known = _furniture_parts(ext, whole_boxes=True)
    out = furniture_of(ext) & (furniture | hints.in_picture)
    if not hints.rows or hints.no_pages:
        return out, set()
    rows = {i for i in out if i in hints.rows}
    kept = rows - _table_furniture(ext, hints, out, band_only)
    return out - kept, kept


# How far into its page a running head or foot set as a table can stand when it holds the page's own number (`_table_furniture`):
# the middle of its box, as a share of the page's longer side. The rows of a head are as tall on a landscape page as on an upright
# one, and take more of its height than `ZONE_TOP`.
HEAD_DEPTH = 1 / 6


def _table_furniture(ext: Extraction, hints: DoclingHints, out: set[int], band_only: set[int]) -> set[int]:
    """The rows of the tables printed as Markdown tables that the text leaves out: all the rows of a table that is page
    furniture, and none of any other. `out`: the lines that the line rules leave out of the text; `band_only`: those of them
    that only their place near the page's edge leaves out. A table is page furniture when the line rules leave out every row
    of it and one of these holds:

    - Its box lies wholly inside the page's top or bottom band, or reaches into it inside a picture.
    - It is a running head or foot by its words: the middle of its box lies in the page's margin (the outer `ZONE_TOP`), and the
      words of each row, whatever their numbers, stand in that margin on `ZONE_MIN_PAGES` pages or more. A row of bare
      figures says nothing either way.
    - It is one by its numbers too: the first or the last text on its page, in the margin, and each row stands there on
      `ZONE_MIN_PAGES` pages or more with the same numbers or with one that goes up with the pages, or holds the words of
      a heading (the name of the current chapter, which can have fewer pages). Bare figures that stay the same are no head.
    - It is such a head further in (`HEAD_DEPTH`), and it holds the page's own number, the only one that may go up there: a small
      table with the same labels and other numbers on every page is data.

    Every row of a table has the whole table's box. So the header row of a large table that starts high on page after page
    stands in no margin, and does not make a running head of that table's last rows on the page where it ends."""
    tables: dict[int, list[Line]] = {}
    for i, (table, _cells) in hints.rows.items():
        tables.setdefault(table, []).append(ext.lines[i])
    dropped = [rows for rows in tables.values() if all(ln.i in out for ln in rows)]
    if not dropped:
        return set()
    heights = {p.n: (p.origin_y, p.height) for p in ext.pages}
    depths = {p.n: HEAD_DEPTH * max(p.width, p.height) / p.height if p.height > 0 else 0.0 for p in ext.pages}
    headings = {canon(ext.lines[i].text) for i in hints.headers}

    def margin(ln: Line, deep: bool = False) -> str:
        oy, h = heights[ln.page]
        up = ((ln.y0 + ln.y1) / 2 - oy) / h if h > 0 else 0.5  # the middle of the box, from the page's foot
        share = depths[ln.page] if deep else ZONE_TOP
        return "head" if up > 1 - share else "foot" if up < share else ""

    def words(ln: Line) -> list[tuple]:
        """What a line in the margin shares with its likes on other pages: its words, with the numbers masked by which a
        running head names its section (`_zone_key`), or every run of digits, also one that touches a letter ("Page 3of12")."""
        side = margin(ln)
        return [(side, _zone_key(ln.text)), (side, _DIGITS.sub("#", ln.text.lower()))] if side else []

    def numbered(ln: Line, deep: bool) -> list[tuple]:
        """The same with its numbers, in the margin or as far in as `HEAD_DEPTH`: (deep, side, words, None, its numbers), and for
        each number, taken as one that goes up with the pages, (deep, side, words, how far it is ahead of the page's own, the
        other numbers). One that stands there twice goes up in one place ("Copy 4, page 4" on page 4) or in both."""
        side = margin(ln, deep)
        if not side:
            return []
        key, numbers = (deep, side, _DIGITS.sub("#", ln.text.lower())), _DIGITS.findall(ln.text)
        out = [(*key, None, *numbers)]
        for k, number in enumerate(numbers if len(numbers) <= 20 else ()):  # a running head has few
            if len(number) < 10:
                ahead = int(number) - ln.page
                out += [(*key, ahead, *numbers[:k], *numbers[k + 1:]), (*key, ahead, *(n for n in numbers if n != number))]
        return out

    def keys(ln: Line) -> list[tuple]:
        return words(ln) + numbered(ln, False) + numbered(ln, True)

    pages: dict[tuple, set[int]] = {key: set() for rows in dropped for ln in rows for key in keys(ln)}
    standing: dict[int, tuple[float, float]] = {}  # per page, how low and how high its lines of text stand
    for ln in ext.lines:
        for key in keys(ln):
            if key in pages:
                pages[key].add(ln.page)
        if ln.i not in out or ln.i in band_only:
            middle = (ln.y0 + ln.y1) / 2
            low, high = standing.get(ln.page, (middle, middle))
            standing[ln.page] = min(low, middle), max(high, middle)

    def back(keys: list[tuple]) -> list[tuple]:
        return [key for key in keys if len(pages[key]) >= ZONE_MIN_PAGES]

    def left_out(rows: list[Line]) -> bool:
        first = rows[0]
        if _in_edge_band(first, *heights[first.page], whole=first.i not in hints.in_picture):
            return True
        figures = [bool(_PAGE_NUMBER_ONLY.fullmatch(_DIGITS.sub("#", ln.text.lower())) or ROMAN_FOLIO.fullmatch(ln.text)) for ln in rows]
        worded = [not f or "page" in ln.text.lower() for f, ln in zip(figures, rows, strict=True)]
        known = [bool(back(words(ln))) for ln in rows]
        if all(k or f for k, f in zip(known, figures, strict=True)) and any(k and w for k, w in zip(known, worded, strict=True)):
            return True
        low, high = standing.get(first.page, (math.inf, -math.inf))
        if (high >= first.y1) if margin(first, deep=True) == "head" else (low <= first.y0):
            return False
        chapter = [canon(ln.text) in headings for ln in rows]
        ahead = [{key[3] for key in back(numbered(ln, False))} for ln in rows]
        if all(a or c for a, c in zip(ahead, chapter, strict=True)) and any(a and (w or a != {None}) for a, w in zip(ahead, worded, strict=True)):
            return True
        ahead = [{key[3] for key in back(numbered(ln, True))} & {None, 0} for ln in rows]
        return all(a or c for a, c in zip(ahead, chapter, strict=True)) and any(0 in a for a in ahead)

    return {ln.i for rows in dropped if left_out(rows) for ln in rows}


def detect_toc(ext: Extraction) -> Toc:
    toc = Toc()
    if not ext.lines:
        return toc
    gap = _gap_limit(ext.lines)
    page_runs = _page_number_runs(ext)
    titled = _titled_runs(ext, gap)
    for run, page_ref in [(r, True) for r in page_runs] + [(r, False) for r in titled]:
        fresh = [i for i in run if i not in toc.lines]
        if not fresh:
            continue
        toc.lines.update(fresh)
        for i in fresh:
            ln = ext.lines[i]
            if TOC_TITLE.match(ln.text.strip()):
                continue
            toc.entries.append(_entry(ln, page_ref))
    toc.entries.sort(key=lambda e: e.line)
    # Contents pages whose entries change style: their lines are contents lines, without entries (the outline
    # comes from the lists above).
    toc.lines |= _open_runs(ext, toc.lines)

    # Levels: numbering depth where entries are numbered, otherwise indent rank.
    indents = sorted({round(e.x0 / 6) for e in toc.entries})
    rank = {v: k + 1 for k, v in enumerate(indents)}
    for e in toc.entries:
        e.level = _depth(e.number) if re.match(r"\d", e.number) else rank[round(e.x0 / 6)]

    toc.spans = _spans(ext, toc.lines)
    return toc


def _spans(ext: Extraction, lines: set[int]) -> list[tuple[int, int]]:
    """Char spans of contiguous TOC lines, so marker hits inside them can be rejected."""
    spans: list[tuple[int, int]] = []
    for i in sorted(lines):
        ln = ext.lines[i]
        if spans and spans[-1][1] >= ln.start - 1:
            spans[-1] = (spans[-1][0], ln.end + 1)
        else:
            spans.append((ln.start, ln.end + 1))
    return spans


def toc_with(ext: Extraction, extra: set[int]) -> Toc:
    """`toc_of(ext)` with more contents lines (no entries for them)."""
    toc = toc_of(ext)
    if extra <= toc.lines:
        return toc
    lines = toc.lines | extra
    return Toc(lines=lines, entries=toc.entries, spans=_spans(ext, lines))
