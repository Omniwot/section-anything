"""Heading detection from typography and numbering alone — no LLM, no cost.

The baseline every LLM strategy has to beat, and the candidate generator for
the "rules + LLM review" strategy.
"""

from __future__ import annotations

import re
from bisect import bisect_left
from collections import Counter, defaultdict

from section_anything.docling_input import DoclingHints, hints_of
from section_anything.extract import Extraction, Line
from section_anything.markers import canon
from section_anything.outline_check import LETTER_SPACED, _ordinals, is_standard_heading, section_number
from section_anything.strategies.base import Context, RawSection, Strategy
from section_anything.structure import (NUMBER_ALONE, TOC_TITLE, Anchored, furniture_of, listing_of,
                                        number_parts, outline_backbone, same_number, split_number, toc_of,
                                        names_line, unplaced_bookmarks, unpaged_contents_heads)
from section_anything.titles import run_in_end

NUMBERING = re.compile(
    r"^(?P<num>(?:chapter|part|section|appendix|article|annex|unit|lesson)\s+[\dA-Z]+[.:]?"
    r"|\d+(?:\.\d+)*\.?"
    r"|[IVXLC]+\."
    r"|[A-Z]\.)\s+(?=\S)",
    re.I,
)
# In a document set in one type (`_plain_type`), where numbers are a heading's only mark, Free also reads a lettered
# section number ("A.1", "C.2.4"), a label with a dotted number ("Appendix B.3") and a multi-level number closed by a
# colon ("2.1.4:"). Other documents set such headings in their own type; Quick check's candidates keep `NUMBERING`.
NUMBERING_STRICT = re.compile(
    r"^(?P<num>(?:chapter|part|section|appendix|article|annex|unit|lesson)\s+[\dA-Z]+(?:\.\d+)*[.:]?"
    r"|\d+(?:\.\d+)+:"
    r"|\d+(?:\.\d+)*\.?"
    r"|[A-Z](?:\.(?:0|[1-9]\d?))+\.?"
    r"|[IVXLC]+\."
    r"|[A-Z]\.)\s+(?=\S)",
    re.I,
)
# A heading's number after the section sign, the way "Section 4.12" is a label and its number: "§ 4.12", or a range
# "§§ 4.12–4.14" (a heading that covers several sections).
SECTION_SIGN = re.compile(
    r"(?P<num>§+\s*\d+[A-Za-z]{0,3}(?:\.\d+[A-Za-z]{0,3})*(?:\s*[–-]\s*\d+[A-Za-z]{0,3}(?:\.\d+[A-Za-z]{0,3})*)?\.?)"
    r"(?:\s+|$)")
# A lettered section number: an appendix's ("B.3", "C.2.4."); its parts are small, unlike a standard's name ("Q.931").
LETTERED = re.compile(r"[A-Z](?:\.(?:0|[1-9]\d?))+\.?")
CAPTION = re.compile(r"^(fig(ure)?|table|chart|exhibit|source|note)s?\b[\s.:]*\d", re.I)
# Run-in labels of maths environments ("Definition II.1.", "Lemma 3", "Proof."), set in bold
# like headings but never sections.
THEOREM = re.compile(
    r"^(definition|lemma|theorem|proposition|corollary|property|remark|example|conjecture|claim|assumption|proof)\b"
    r"\s*([IVXLC]+(\.\d+)*|\d+(\.\d+)*)?\s*[.:]",
    re.I,
)
# The abstract's heading, alone on its line ("Abstract", "ABSTRACT.") or run into the abstract's
# first line ("Abstract—We study…", "Abstract. Let…"). Journals often set it smaller than body text.
ABSTRACT_ALONE = re.compile(r"^\W{0,2}abstract\W{0,2}$", re.I)
ABSTRACT_RUNIN = re.compile(r"^\W{0,2}abstract\s*[.:—–-]\s*\S", re.I)

def _abstract_heading(ln: Line) -> bool:
    """The abstract's heading on the first two pages, whatever its size or weight."""
    text = ln.text.strip()
    if LETTER_SPACED.match(text):  # "A B S T R A C T"
        text = re.sub(r"\s+", "", text)
    return ln.page <= 2 and bool(ABSTRACT_ALONE.match(text) or ABSTRACT_RUNIN.match(text))


def _abstract_levels(sections: list[RawSection], abstract: set[int]) -> None:
    """The abstract is a sibling of the section that follows it: it takes that section's level
    (sections in reading order; the first one if nothing follows)."""
    for k, s in enumerate(sections):
        if s.start_line in abstract:
            nxt = next((t for t in sections[k + 1:] if t.start_line not in abstract), None)
            s.level = nxt.level if nxt else 1


def _labels(ext: Extraction, body: float) -> set[str]:
    """Short all-caps styled lines repeated three or more times ("LINK TO
    LEARNING", "NOTE", "EXAMPLE"): callout-box labels, not headings."""
    counts: dict[str, int] = defaultdict(int)
    for ln in ext.lines:
        t = ln.text.strip()
        if t.isupper() and len(t.split()) <= 4 and (ln.bold or ln.size > body):
            counts[t.lower()] += 1
    return {t for t, n in counts.items() if n >= 3}


WRAP_LEADING = 1.65  # baseline to baseline, in font sizes: a wrapped title's next line sits closer than this
WRAPPED_MAX = 3  # lines of a wrapped title


def _runs_on(ext: Extraction, ln: Line) -> bool:
    """The line continues into a lowercase line right below it: a bold term
    opening a paragraph or glossary entry, not a standalone heading. A title that
    wraps in its own style is not one (`_wrapped_title`)."""
    if ln.i + 1 >= len(ext.lines):
        return False
    nxt = ext.lines[ln.i + 1]
    return (nxt.page == ln.page and nxt.text[:1].islower() and (ln.y0 - nxt.y1) < ln.size
            and not _wrapped_title(ext, ln))


def _wrapped_title(ext: Extraction, ln: Line) -> bool:
    """`ln` is a line of a title that wraps: it and the lines set right under one another around it
    in its size and weight make two or three lines, and the line after them is set otherwise ("Remuneration
    policy for executive" / "directors", then the body text). A bold paragraph runs on for longer."""
    lines = ext.lines

    def under(a: Line, b: Line) -> bool:  # b is a's next line in the same style
        return (b.page == a.page and b.size == a.size and b.bold == a.bold
                and 0.5 * a.size < a.y0 - b.y0 <= WRAP_LEADING * max(a.size, 1.0))

    top = bottom = ln
    while top.i > 0 and under(lines[top.i - 1], top) and ln.i - top.i < WRAPPED_MAX:
        top = lines[top.i - 1]
    while bottom.i + 1 < len(lines) and under(bottom, lines[bottom.i + 1]) and bottom.i - top.i < WRAPPED_MAX:
        bottom = lines[bottom.i + 1]
    n = bottom.i - top.i + 1
    after = lines[bottom.i + 1] if bottom.i + 1 < len(lines) else None
    return 2 <= n <= WRAPPED_MAX and (after is None or not under(bottom, after))


# A multi-level section number ("2.3", "13.3.11"): no part starts with 0 except a lone 0 after the first.
SECTION_NUMBER = re.compile(r"[1-9]\d{0,2}(?:\.(?:0|[1-9]\d{0,2}))+")


def _few_letters(text: str, m: re.Match | None) -> bool:
    """Fewer letters than other characters: bold maths ("A, B", "ad∗"), figures, codes. A multi-level
    section number does not count against a capitalised title: "13.3.11 Hint" and "10.3 AVCs – JPS
    2015" are headings whose number is longer than their title, and so is a number after the section sign
    ("§§ 4.21–4.22 [Reserved]"). A plain number does ("31 March 2024 £ million", "4 GeV2"), and so does a
    decimal ("0.040 Gyr", a figure's label) or a lower-case title ("2.5 µm, giving ...")."""
    if m is not None and SECTION_NUMBER.fullmatch(m.group("num").rstrip(".")):
        title = text[m.end():].strip()
        if title[:1].isupper():
            text = title
    elif m is None and (sign := SECTION_SIGN.match(text.strip())):
        text = text.strip()[sign.end():]
    return sum(c.isalpha() for c in text) < 0.5 * len(text.replace(" ", ""))


def _split_heading(ext: Extraction, ln: Line, loose: bool, skip: set[int], hints: DoclingHints | None) -> bool:
    """A number split off its title (`split_number`) whose title line is set in body type ("A." |
    "The Glucoamylase"), judged as the joined line would be: the pair reads as a numbered heading
    (strict mode: a multi-level number, "2.3"), the title starts with a capital, and it stands alone.
    The title and at most one line wrapped under it (same left edge, next baseline) do not end like a
    sentence and are followed by a gap wider than the next paragraph's line spacing, or by a page
    break. A numbered paragraph ("1.1 This is a companion paper, which ...") runs on at its line
    spacing and is left out."""
    lines = ext.lines
    t = lines[ln.i + 1]
    title = t.text.strip()
    joined = f"{ln.text.strip()} {title}"
    m = NUMBERING.match(joined)
    if (m is None or t.i in skip or CAPTION.match(title) or not title[:1].isupper()
            or (hints is not None and t.i in hints.body)
            or (not loose and not re.match(r"\d+\.\d+", m.group("num")))):
        return False
    block, j = [t], t.i + 1
    while j < len(lines):
        nx = lines[j]
        if not (nx.page == t.page and abs(nx.x0 - t.x0) <= 2 and nx.size == t.size and nx.bold == t.bold
                and 0 < block[-1].y0 - nx.y0 <= 1.6 * t.size):
            break
        block.append(nx)
        j += 1
        if len(block) > 2:
            return False
    end = block[-1].text.rstrip()
    if end.endswith((".", ",", ";", ":") if loose else (".", ",", ";", ":", "?")):
        return False
    if len(joined.split()) + sum(len(x.text.split()) for x in block[1:]) > 14:
        return False
    if j >= len(lines) or lines[j].page != t.page:
        return True
    nxt = lines[j]
    after = lines[j + 1] if j + 1 < len(lines) else None
    pitch = (nxt.y0 - after.y0 if after is not None and after.page == nxt.page and 0 < nxt.y0 - after.y0 <= 2.5 * nxt.size
             else 1.2 * t.size)
    return block[-1].y0 - nxt.y0 > 1.25 * max(pitch, t.size)


def _vertical(ext: Extraction, ln: Line) -> bool:
    """A one- or two-character line next to another such line: rotated text read letter by letter
    (the arXiv side stamp), not an index letter, which has entries between."""
    near = [ext.lines[j] for j in (ln.i - 1, ln.i + 1) if 0 <= j < len(ext.lines)]
    return any(x.page == ln.page and len(x.text.strip()) <= 2 for x in near)


# How a sentence, a quotation or a list item ends; a heading's last character is none of these.
SENTENCE_END = re.compile(r"[.,;:!?…”’\"'»]$")
# A schedule paragraph's number printed alone at the left margin ("9", "8A.", "12ZA").
PARAGRAPH_NUMBER = re.compile(r"[1-9]\d{0,2}[A-Z]{0,3}\.?")
# Space under a paragraph's own title, in font sizes: less than the most of a blank line that sets a
# cross-heading apart, more than a paragraph's line spacing leaves.
PARAGRAPH_TITLE_GAP = 0.5


def _neighbours(ext: Extraction, ln: Line) -> tuple[list[Line], Line | None, Line | None]:
    """The lines near `ln` on its page that are not furniture, and the nearest of them above and below it in
    its own column (overlapping it horizontally)."""
    lines = ext.lines
    furniture = furniture_of(ext)
    near = [o for o in lines[max(0, ln.i - 8): ln.i + 9] if o is not ln and o.page == ln.page and o.i not in furniture]
    mid = (ln.y0 + ln.y1) / 2
    col = [o for o in near if min(o.x1, ln.x1) > max(o.x0, ln.x0)]
    above = min((o for o in col if (o.y0 + o.y1) / 2 > mid), key=lambda o: o.y0 - ln.y1, default=None)
    below = min((o for o in col if (o.y0 + o.y1) / 2 < mid), key=lambda o: ln.y0 - o.y1, default=None)
    return near, above, below


# A paragraph number with an amendment mark run into it, set small and bold ("[F8115": note F81,
# paragraph 15).
AMENDED_NUMBER = re.compile(r"\[?F(\d{2,6})")


def _paragraph_number(ext: Extraction, ln: Line, below: Line | None) -> str | None:
    """The number of the paragraph that `ln` stands over, when it is printed alone at the left margin, left
    of `ln`, on the row of `below` (the line under `ln`, the paragraph's first line, in regular type): a UK
    Act's schedule paragraph under its own title ("Power to inspect sample widgets" over "2" |
    "(1) This paragraph applies ..."). None when there is no such paragraph. A section heading in bold, or a
    number run into its text ("6.12 Studies show ..."), is none. Nor is an entry of a contents list ("1" |
    "Implementation of the 1996, 2005 and 2007 widget standards"): a paragraph's first line runs to the
    right margin or ends like a clause ("... is amended as follows.", "... the Widget Standards Act 1968—").

    A number with an amendment mark run into it ("[F8115") marks such a paragraph too. Its number is the
    tail of the digits that follows the last plain paragraph number before it ("13", so "15" after the
    repealed 14), or "" when no tail fits."""
    if below is None or below.bold or below.italic or abs(below.size - ln.size) > 0.5:
        return None
    right = max(o.x1 for o in ext.lines[max(0, ln.i - 60): ln.i + 61] if o.page == ln.page)
    if not (below.x1 >= right - 2 * ln.size or below.text.rstrip()[-1:] in ".,;:—–-"):
        return None
    for o in ext.lines[max(0, min(ln.i, below.i) - 12): max(ln.i, below.i) + 13]:
        if (o is below or o.page != ln.page or o.italic or abs(o.y0 - below.y0) > 0.3 * ln.size
                or not (o.x1 < ln.x0 and 0 <= below.x0 - o.x1 <= 6 * ln.size)):
            continue
        t = o.text.strip()
        if PARAGRAPH_NUMBER.fullmatch(t) and not o.bold and abs(o.size - ln.size) <= 0.5:
            return t.rstrip(".")
        m = AMENDED_NUMBER.fullmatch(t)
        if m and o.size <= ln.size + 0.5:
            digits = m.group(1)
            prev = next((int(re.match(r"\d+", x.text.strip()).group()) for x in reversed(ext.lines[max(0, o.i - 400): o.i])
                         if abs(x.x0 - o.x0) <= 6 and not x.bold and PARAGRAPH_NUMBER.fullmatch(x.text.strip())
                         and not _in_margin(ext, x)), None)
            tail = next((str(prev + d) for d in (1, 2, 3) if prev is not None
                         and digits.endswith(str(prev + d)) and len(digits) > len(str(prev + d))), "")
            return tail
    return None


def _in_margin(ext: Extraction, ln: Line) -> bool:
    """`ln` sits in the top or bottom 6% of its page, where page numbers are."""
    pg = ext.pages[ln.page - 1] if 0 < ln.page <= len(ext.pages) else None
    return pg is not None and ((ln.y1 - pg.origin_y) > 0.94 * pg.height or (ln.y0 - pg.origin_y) < 0.06 * pg.height)


def _margins(ext: Extraction) -> dict[int, tuple[float, float]]:
    """Each page's text column: the leftmost start and rightmost end of its lines that are not furniture."""

    def make(ext: Extraction) -> dict[int, tuple[float, float]]:
        furniture = furniture_of(ext)
        out: dict[int, tuple[float, float]] = {}
        for o in ext.lines:
            if o.i not in furniture:
                a, b = out.get(o.page, (o.x0, o.x1))
                out[o.page] = (min(a, o.x0), max(b, o.x1))
        return out

    return ext.derived("text_margins", make)


def _centred(ext: Extraction, ln: Line) -> bool:
    """`ln` is set in the middle of its page's text column, away from both edges."""
    left, right = _margins(ext).get(ln.page, (ln.x0, ln.x1))
    width = right - left
    return (width > 0 and abs((ln.x0 + ln.x1) - (left + right)) / 2 <= 0.05 * width
            and ln.x0 - left >= 2 * ln.size and right - ln.x1 >= 2 * ln.size)


def _italic_block(ext: Extraction, ln: Line) -> list[Line]:
    """`ln` and the lines of an italic title wrapped with it: up to three lines in italics at its size and
    weight, each centred, set one under another at a wrapped line's spacing ("Sample Widgets and
    Gadgets (Testing, Labelling and" / "Storage of Spare Parts) Act (Example Region) 2015 (c. 2 (E.R.))").
    Just `ln` when it is not centred or has no such line next to it."""
    lines = ext.lines

    def wraps(a: Line, b: Line) -> bool:  # b is a's next line in the same title
        return (b.page == a.page and a.italic and b.italic and not a.bold and not b.bold and abs(b.size - a.size) <= 0.1
                and 0 < a.y0 - b.y0 <= WRAP_LEADING * a.size and _centred(ext, a) and _centred(ext, b))

    if not _centred(ext, ln):
        return [ln]
    block = [ln]
    while len(block) < WRAPPED_MAX and block[0].i > 0 and wraps(lines[block[0].i - 1], block[0]):
        block.insert(0, lines[block[0].i - 1])
    while len(block) < WRAPPED_MAX and block[-1].i + 1 < len(lines) and wraps(block[-1], lines[block[-1].i + 1]):
        block.append(lines[block[-1].i + 1])
    return block


def _italic_heading(ext: Extraction, ln: Line, body: float, skip: set[int]) -> bool:
    """A heading set in italics at body size, its only signal (a UK Act's cross-headings, "Types of
    widget" above its sections): a line in italics, not bold, starting with a capital and not ending like
    a sentence, with its row to itself, set off by most of a blank line above and below from lines that
    are not italic, and not followed by a lowercase continuation. Emphasis inside a paragraph,
    quotations, captions, theorem statements and italic paragraphs have italic or close neighbours, share
    their row, or end like sentences. Lines in `skip` (contents lists without page numbers) are left out;
    furniture (running headers, often italic) is not a neighbour.

    A schedule paragraph's own title sits closer to its paragraph (`PARAGRAPH_TITLE_GAP`) when the
    paragraph's number stands alone at the margin on the row under it (`_paragraph_number`). An amendment
    mark run into the line ("[F64Sample Widgets ...") is read past. A centred title wrapped over two or
    three italic lines (`_italic_block`) is judged as one: its first line starts with a capital, its last
    does not end like a sentence, and the space is measured above the first and below the last."""
    if not ln.italic or ln.bold or abs(ln.size - body) > 0.5 or ln.i in skip:
        return False
    block = _italic_block(ext, ln)
    top, bottom = block[0], block[-1]
    if any(o.i in skip for o in block):
        return False
    first, last = AMENDMENT_MARK.sub("", top.text.strip()), bottom.text.strip()
    if not first[:1].isupper() or SENTENCE_END.search(last):
        return False
    lines = ext.lines
    _, above, _ = _neighbours(ext, top)
    _, _, below = _neighbours(ext, bottom)
    number = _paragraph_number(ext, bottom, below)
    nxt = lines[bottom.i + 1] if bottom.i + 1 < len(lines) and lines[bottom.i + 1].page == ln.page else None
    # The line read next continues the title, unless it is printed below the first line of the paragraph
    # the title stands over (a list under that line, read before it).
    if nxt is not None and nxt.text[:1].islower() and not (number is not None and nxt.y1 < below.y0):
        return False
    # A piece of a longer printed line (split at a formula): another line on its row close beside it.
    for x in block:
        near = _neighbours(ext, x)[0]
        if any(min(o.y1, x.y1) - max(o.y0, x.y0) > 0.5 * min(o.y1 - o.y0, x.y1 - x.y0)
               and max(o.x0 - x.x1, x.x0 - o.x1) < 0.5 * x.size for o in near):
            return False
    gap = 0.9 * ln.size
    if above is not None and (above.italic or above.y0 - top.y1 < gap):
        return False
    if below is None:
        return True
    space = bottom.y0 - below.y1
    return not below.italic and (space >= gap or (space >= PARAGRAPH_TITLE_GAP * ln.size and number is not None))


def _schedules_start(ext: Extraction) -> int | None:
    """The line of the document's first schedule label ("SCHEDULE 1"), outside running headers and
    contents lists; None without one."""

    def make(ext: Extraction) -> int:
        skip = furniture_of(ext) | toc_of(ext).lines
        return next((ln.i for ln in ext.lines if ln.i not in skip and LABEL_ONLY.match(_label_text(ln.text))
                     and _label_text(ln.text).lower().startswith("schedule")), -1)

    start = ext.derived("schedules_start", make)
    return None if start < 0 else start


def _group_heading(ext: Extraction, ln: Line, body: float, skip: set[int]) -> bool:
    """In a schedule, the italic heading of a group in a list of bodies or persons ("Local government" over
    "A county council in England or Wales." ...): an italic line at body size and regular weight, of at most
    twelve words, starting with a capital and not ending like a sentence, with its row to itself, set close
    above the group's first entry (a line in regular type starting with a capital) and either outdented from
    it or centred over it, with no italic line right above it. Groups like these sit only a few points
    apart, too close for `_italic_heading`."""
    start = _schedules_start(ext)
    t = AMENDMENT_MARK.sub("", ln.text.strip())
    if (start is None or ln.i <= start or not ln.italic or ln.bold or abs(ln.size - body) > 0.5 or ln.i in skip
            or not t[:1].isupper() or SENTENCE_END.search(t) or len(t.split()) > 12):
        return False
    near, above, below = _neighbours(ext, ln)
    if below is None or below.italic or below.bold or abs(below.size - ln.size) > 0.5:
        return False
    first = below.text.strip()
    if not (first[:1].isupper() or first[:1] == "[") or not 0 <= ln.y0 - below.y1 < 0.9 * ln.size:
        return False
    if above is not None and above.italic and above.y0 - ln.y1 < 0.9 * ln.size:
        return False
    if any(min(o.y1, ln.y1) - max(o.y0, ln.y0) > 0.5 * min(o.y1 - o.y0, ln.y1 - ln.y0) for o in near):
        return False  # shares its row
    return below.x0 >= ln.x0 + 1.5 * ln.size or (_centred(ext, ln) and not _centred(ext, below) and below.x0 < ln.x0)


# A UK Act's citation under its short title ("2015 CHAPTER 99", "2015 asp 98"), and the opening of its long
# title ("An Act to make provision about ...").
ACT_CITATION = re.compile(r"(?:1[89]|20)\d\d\s+(?:CHAPTER|asp|anaw|asc)\s+\d+", re.I)
LONG_TITLE = re.compile(r"An Act (?:to|for|respecting|relating to|establishing|providing for|concerning)\b")


def _act_title(ext: Extraction) -> set[int]:
    """A UK Act's title block below its short title: the citation line and the long title after it, from
    "An Act to ..." to the line that ends it with a full stop (the date of Royal Assent, "[2nd February
    2015]", is set among its lines). The short title is the document's title; these lines are not
    headings. A long title set without a citation line (two or more lines in one type from "An Act to ...",
    in an Australian compilation) is one too, to its full stop or the end of its type."""

    def make(ext: Extraction) -> set[int]:
        lines, out = ext.lines, set()
        body = ext.body_size()
        for ln in lines:
            if ln.page > 10:
                break
            start = None
            if ACT_CITATION.fullmatch(ln.text.strip()):
                out.add(ln.i)
                start = next((x for x in lines[ln.i + 1: ln.i + 4] if LONG_TITLE.match(x.text.strip())), None)
            elif (LONG_TITLE.match(ln.text.strip()) and ln.i not in out and ln.size >= body and ln.i + 1 < len(lines)
                  and lines[ln.i + 1].page == ln.page and abs(lines[ln.i + 1].size - ln.size) <= 0.1):
                start = ln  # a long title set without a citation line above it (an Australian compilation)
            if start is None:
                continue
            prev = None
            for x in lines[start.i: start.i + 10]:
                if x.page != start.page or abs(x.size - start.size) > 0.1 or x.bold != start.bold:
                    break
                if prev is not None and (STRUCTURE_LABEL.match(x.text.strip()) or prev.y0 - x.y0 > 1.6 * x.size):
                    break  # the first Part's heading, set in the long title's type right under it
                out.add(x.i)
                prev = x
                if x.text.rstrip().endswith("."):
                    break
        return out

    return ext.derived("act_title", make)


def _quoted(text: str) -> bool:
    """The line opens a quotation it does not close, after a number or not ("“Widgets etc", "32A “Owners of
    widgets ..."): an amendment quoting another text's heading, not a heading of this one."""
    t = re.sub(r"^\s*\d+[A-Z]{0,3}\.?\s+", "", text.strip())
    return t[:1] in "“\"" and bool(t) and (t.count("“") > t.count("”") if t[0] == "“" else t.count('"') % 2 == 1)


# A defined term's line, not a heading: "Australian entity means:", "carries on business in Australia: see section 5".
DEFINITION_LEAD = re.compile(r"\bmeans\s*[:—–-]?\s*$|\bmeans:\s|^[^:]{2,60}:\s+see\b|\b(?:includes|is defined as)\s*:\s*$"
                             r"|^[a-z][a-z ,\-]{2,50}:\s+\w+.*\bif\s*:\s*$", re.I)
# The category a reference manual prints at the right of a definition's header line ("[Function]", "[Variable]").
DEFINITION_CATEGORY = re.compile(r"^\[[A-Z][A-Za-z ./-]{1,40}\]$")
LIST_MARK = re.compile(r"^\s*(\(?[a-z0-9]{1,3}[.)]|[•▪●◦■□►‣–—-])\s")


def _reference_entries(ext: Extraction) -> set[int]:
    """The header lines of a reference manual's definitions: a line with a bracketed category set at the right of its
    row ("integer index (string s, integer c)" ... "[Function]"), and the lines its argument list wraps onto (indented
    under it, in its size). They name a function, variable or command; the manual's headings are elsewhere."""

    def make(ext: Extraction) -> set[int]:
        lines, out = ext.lines, set()
        for c in lines:
            if not DEFINITION_CATEGORY.match(c.text.strip()):
                continue
            pg = ext.pages[c.page - 1] if 0 < c.page <= len(ext.pages) else None
            if pg is None or c.x0 < pg.origin_x + 0.55 * pg.width:
                continue
            row = [o for o in lines[max(0, c.i - 6): c.i + 7]
                   if o is not c and o.page == c.page and abs(o.y0 - c.y0) <= 3 and o.x1 <= c.x0]
            for d in row:
                out.add(d.i)
                j = d.i + 1
                while j < len(lines) and j - d.i <= 4:
                    n = lines[j]
                    if n.page == d.page and (n.i == c.i or DEFINITION_CATEGORY.match(n.text.strip())):
                        j += 1
                        continue
                    if (n.page == d.page and abs(n.size - d.size) <= 0.2 and n.x0 > d.x0 + 4
                            and 0 < d.y0 - n.y0 <= 3 * d.size):
                        out.add(n.i)  # the argument list wrapped onto the next line
                        j += 1
                        continue
                    break
        return out

    return ext.derived("reference_entries", make)


def _term_entries(ext: Extraction, body: float) -> set[int]:
    """Terms of a definition list (a glossary, a list of PEPs, a schema's members): a short line in body size, not
    numbered or labelled, that starts where the document's paragraphs start, over a definition whose first two lines
    start 10 pt or more further right, at one indent, in body type ("iterable" over "An object capable of returning its
    members ..."). A heading's paragraph starts at the margin, or indents its first line only."""

    def make(ext: Extraction) -> set[int]:
        counts: dict[float, int] = defaultdict(int)
        for ln in ext.lines:
            if len(ln.text.split()) > 10 and abs(ln.size - body) <= 0.5:
                counts[round(ln.x0 / 2) * 2] += 1
        if not counts:
            return set()
        start = max(counts, key=counts.get)  # where the document's paragraphs start
        lines, out = ext.lines, set()
        for ln in lines[:-2]:
            t = ln.text.strip()
            if (not t or abs(ln.x0 - start) > 2.5 or len(t.split()) > 8 or abs(ln.size - body) > 0.5 or LIST_MARK.match(t)
                    or NUMBERING.match(t) or LABEL_ONLY.match(_label_text(t))):
                continue
            a, b = lines[ln.i + 1], lines[ln.i + 2]
            if (a.page == b.page == ln.page and a.x0 >= ln.x0 + 10 and abs(b.x0 - a.x0) <= 2 and not a.bold
                    and abs(a.size - body) <= 0.6 and len(a.text.split()) >= 5 and not LIST_MARK.match(a.text)
                    and 0 < ln.y0 - a.y0 <= 2.2 * max(ln.size, 1.0)):
                out.add(ln.i)
        return out

    return ext.derived("term_entries", make)


# Names a cover page's own headings may carry.
COVER_HEADING = re.compile(r"^\W*(abstract|summary|executive summary|foreword|preface|introduction|contents|table of contents"
                           r"|acknowledg\w*|key findings|overview|about this \w+)\W*$", re.I)
COVER_MAX_LINES = 25
COVER_MAX_PROSE = 2


def _cover_lines(ext: Extraction) -> set[int]:
    """The lines of a cover page that are not headings: page 1, when it is sparse (at most 25 lines, at most two of more
    than 12 words) in a document of four pages or more whose pages are not (slides are), apart from its title block
    (the lines in its largest type), numbered or labelled lines, contents titles and the names a front page's headings
    carry ("Abstract", "Summary"). The rest are a cover's authors, dates, issue numbers and imprint ("Compilation date:",
    "7 November 2024", "A thesis submitted in partial fulfilment of ...")."""

    def make(ext: Extraction) -> set[int]:
        if len(ext.pages) < 4:
            return set()
        furniture = furniture_of(ext)
        per_page: dict[int, list[Line]] = defaultdict(list)
        for ln in ext.lines:
            if ln.i not in furniture and ln.text.strip():
                per_page[ln.page].append(ln)
        counts = sorted(len(v) for v in per_page.values())
        first = per_page.get(1, [])
        if (not first or not counts or counts[len(counts) // 2] <= COVER_MAX_LINES or len(first) > COVER_MAX_LINES
                or sum(1 for ln in first if len(ln.text.split()) > 12) > COVER_MAX_PROSE):
            return set()
        top = max(ln.size for ln in first)
        return {ln.i for ln in first if ln.size < top - 0.5 and not (
            NUMBERING.match(ln.text.strip()) or LABEL_ONLY.match(_label_text(ln.text)) or STRUCTURE_LABEL.match(ln.text.strip())
            or TOC_TITLE.match(ln.text.strip()) or COVER_HEADING.match(ln.text))}

    return ext.derived("cover_lines", make)


def _paragraph_line(ext: Extraction, ln: Line, excluded: set[int]) -> bool:
    """`ln` goes on from a paragraph in its own type: the line right above it, in its size, weight and slant, is too
    long for a heading (more than 16 words or 120 characters) or was left out as a defined term's line. A paragraph set
    slightly larger than the document's body type ends in short lines that are not headings."""
    if ln.i == 0:
        return False
    a = ext.lines[ln.i - 1]
    return (a.page == ln.page and abs(a.size - ln.size) <= 0.15 and a.bold == ln.bold and a.italic == ln.italic
            and 0 < a.y0 - ln.y0 <= 1.6 * max(ln.size, 1.0)
            and (len(a.text.split()) > 16 or len(a.text) > 120 or a.i in excluded))


def _numbered_paragraph(ext: Extraction, ln: Line, words: int) -> bool:
    """A numbered paragraph in body type ("7.64 For effective competition, consumers need to be able and willing to
    access" / "and assess key information ..."): ten words or more, run on into a line that starts in lower case."""
    if words < 10 or ln.i + 1 >= len(ext.lines):
        return False
    n = ext.lines[ln.i + 1]
    return (n.page == ln.page and abs(n.size - ln.size) <= 0.3 and n.text.strip()[:1].islower()
            and 0 < ln.y0 - n.y0 <= 2 * max(ln.size, 1.0))


# A document set in one type: at most this share of its lines with letters (furniture aside) is bold, italic or set
# 0.8 pt or more off the body size. A text file printed to PDF, a typescript.
PLAIN_MAX_STYLED = 0.01
PLAIN_MIN_LINES = 20
# Space above and below a line that stands as a paragraph of its own, in line pitches (a blank line is 2).
SET_APART = 1.25
# A single section number at a heading's start ("3.", "12").
TOP_NUMBER = re.compile(r"\d{1,3}\.?")
# A title's first word has a capital letter ("Introduction", "iCalendar", "<Commit> Element", "_Underscored").
PLAIN_TITLE = re.compile(r"[\W_]*[^\W\d_]*[A-Z]")


def _plain_type(ext: Extraction) -> bool:
    """The document is set in one type (`PLAIN_MAX_STYLED`): its headings carry no typographic signal, only their
    numbers and the space around them."""

    def make(ext: Extraction) -> bool:
        body = ext.body_size()
        furniture = furniture_of(ext)
        lines = [ln for ln in ext.lines if ln.i not in furniture and re.search(r"[^\W\d_]", ln.text)]
        if len(lines) < PLAIN_MIN_LINES:
            return False
        styled = sum(1 for ln in lines if ln.bold or ln.italic or abs(ln.size - body) >= 0.8)
        return styled <= PLAIN_MAX_STYLED * len(lines)

    return ext.derived("plain_type", make)


def _ink_x0(ln: Line) -> float:
    """Where the line's first word starts. A line drawn with its leading spaces (text set from a plain-text file) has its
    box start at the margin; its first word shows the indent."""
    return ln.words[2] if len(ln.words) >= 4 else ln.x0


def _line_pitch(ext: Extraction) -> float:
    """The most common distance from one baseline to the next between lines of body text on a page."""

    def make(ext: Extraction) -> float:
        body = ext.body_size()
        counts: dict[float, int] = defaultdict(int)
        for a, b in zip(ext.lines, ext.lines[1:], strict=False):
            if a.page == b.page and abs(a.size - body) <= 0.5 and abs(b.size - body) <= 0.5 and 0 < a.y0 - b.y0 <= 3 * body:
                counts[round(a.y0 - b.y0, 1)] += 1
        return max(counts, key=lambda k: (counts[k], -k)) if counts else 1.2 * body

    return ext.derived("line_pitch", make)


def _measure(ext: Extraction) -> float:
    """The text's measure: the width of its longer lines (the 90th percentile, from the first word's start)."""

    def make(ext: Extraction) -> float:
        furniture = furniture_of(ext)
        widths = sorted(ln.x1 - _ink_x0(ln) for ln in ext.lines if ln.i not in furniture)
        return widths[int(0.9 * (len(widths) - 1))] if widths else 0.0

    return ext.derived("measure", make)


def _next_body(ext: Extraction, i: int, step: int, skip: set[int]) -> Line | None:
    """The nearest line before (`step` -1) or after (+1) line `i` on its page, furniture (`skip`) aside."""
    page = ext.lines[i].page
    j = i + step
    while 0 <= j < len(ext.lines) and ext.lines[j].page == page:
        if j not in skip:
            return ext.lines[j]
        j += step
    return None


def _set_apart(ext: Extraction, first: Line, last: Line, skip: set[int]) -> bool:
    """The lines `first` to `last` stand as a paragraph of their own: more space than `SET_APART` line pitches above the
    first and below the last, or a page's edge."""
    pitch = _line_pitch(ext)
    above, below = _next_body(ext, first.i, -1, skip), _next_body(ext, last.i, 1, skip)
    return ((above is None or above.y0 - first.y0 >= SET_APART * pitch)
            and (below is None or last.y0 - below.y0 >= SET_APART * pitch))


def _plain_continuation(ext: Extraction, last: Line, skip: set[int], stop: set[int], room: int) -> list[Line]:
    """In a document set in one type (`_plain_type`), the lines a heading's title wraps onto, after its line `last`: at
    most `room` lines set right under it (at the line pitch), starting no further left than it, wordy, not numbered and
    not opening a heading (`stop`), not ending like a sentence, after which the block stands apart (`_set_apart`). The
    heading's line must run most of the text's measure (a short title does not wrap). [] when there are none."""
    pitch, measure = _line_pitch(ext), _measure(ext)
    if room <= 0 or measure <= 0 or last.x1 - _ink_x0(last) < 0.6 * measure:
        return []
    out: list[Line] = []
    cur = last
    while len(out) < room:
        nx = _next_body(ext, cur.i, 1, skip)
        if nx is None or nx.i in stop or not 0 < cur.y0 - nx.y0 <= 1.15 * pitch or _ink_x0(nx) < _ink_x0(last) - 0.5 * nx.size:
            break
        text = nx.text.strip()
        if (not _wordy(text) or NUMBERING.match(text) or CAPTION.match(text) or len(text.split()) > 12
                or SENTENCE_END.search(text) and not text.endswith(")")):
            break
        out.append(nx)
        cur = nx
        if _set_apart(ext, last, cur, skip):
            return out
    return []


def _plain_wrapped(ext: Extraction, ln: Line) -> bool:
    """In a document set in one type, `ln` opens a title that wraps onto lines of its own (`_plain_continuation`), the
    block standing apart: a heading, though its second line starts in lower case like a numbered paragraph's."""
    if not _plain_type(ext):
        return False
    skip = furniture_of(ext) | toc_of(ext).lines
    wrap = _plain_continuation(ext, ln, skip, set(), WRAPPED_MAX - 1)
    return bool(wrap) and _set_apart(ext, ln, wrap[-1], skip)


def _plain_apart(ext: Extraction, ln: Line) -> bool:
    """`ln`, with the lines its title wraps onto (`_plain_continuation`), stands apart (`_set_apart`)."""
    skip = furniture_of(ext) | toc_of(ext).lines
    wrap = _plain_continuation(ext, ln, skip, set(), WRAPPED_MAX - 1)
    return _set_apart(ext, ln, wrap[-1] if wrap else ln, skip)


def _continues_row(ext: Extraction, ln: Line, furniture: set[int]) -> bool:
    """`ln` goes on with the sentence of the text row right above it: a row of its paragraph (same page, size, weight and
    slant, one line pitch above, overlapping it across) that does not end like a sentence and is full, its last word
    ending so close to the column's right edge that `ln`'s first word would not have fitted after it. A wrapped line
    that happens to start with a number or a reference ("Section 4 of the guide ...", "2.1 for the ..."), not a
    heading: a heading has its row to itself, under a row that ends a sentence, a short row or space."""
    lines = ext.lines
    if len(ln.words) < 4:
        return False
    row = [o for o in lines[max(0, ln.i - 8): ln.i] if o.page == ln.page and o.i not in furniture
           and abs(o.size - ln.size) <= 0.3 and o.bold == ln.bold and o.italic == ln.italic
           and 0.5 * ln.size < o.y0 - ln.y0 <= 1.6 * max(ln.size, 1.0)]
    if not row:
        return False
    top = max(o.y0 for o in row)  # the nearest row: its pieces share a baseline
    row = sorted((o for o in row if abs(o.y0 - top) <= 0.3 * ln.size), key=lambda o: o.x0)
    if min(o.x0 for o in row) > ln.x1 or max(o.x1 for o in row) < _ink_x0(ln):
        return False
    if SENTENCE_END.search(row[-1].text.rstrip()) and not row[-1].text.rstrip().endswith(","):
        return False
    near = [o for o in lines[max(0, ln.i - 8): ln.i + 9] if o.page == ln.page and o.i not in furniture
            and abs(o.size - ln.size) <= 0.3 and min(o.x1, ln.x1) > max(o.x0, ln.x0)]
    right = max(o.x1 for o in near)
    first_word = ln.words[3] - ln.words[2]
    return row[-1].x1 + 0.25 * ln.size + first_word > right


def _plain_numbered(ext: Extraction) -> set[int]:
    """In a document set in one type (`_plain_type`), the lines of its top-level numbered headings ("3.  Timestamp
    Format"): a single number at the start of a line that begins at the page's left margin, its title starting with a
    capital, at most 14 words, not ending like a sentence, the line (with the lines its title wraps onto,
    `_plain_continuation`) standing apart (`_set_apart`), and its number part of the document's running numbers: the
    longest chain of such lines in reading order whose numbers go up by one or two, three lines at least. Numbered list
    items are indented, run on, end like sentences or restart their numbers."""

    def make(ext: Extraction) -> set[int]:
        if not _plain_type(ext):
            return set()
        skip = furniture_of(ext) | toc_of(ext).lines
        left: dict[int, float] = {}
        for ln in ext.lines:
            if ln.i not in skip:
                left[ln.page] = min(left.get(ln.page, ln.x0 + 1e9), _ink_x0(ln))
        found: dict[tuple[bool, bool], list[tuple[int, int]]] = defaultdict(list)  # by the number's form
        for ln in ext.lines:
            text = ln.text.strip()
            m = NUMBERING.match(text)
            if ln.i in skip or m is None or not TOP_NUMBER.fullmatch(m.group("num").strip()):
                continue
            title = text[m.end():]
            dash = title[:1] in "-–—"
            title = title.lstrip("-–— ")
            if (not PLAIN_TITLE.match(title) or len(text.split()) > 14 or SENTENCE_END.search(text) and not text.endswith(")")
                    or _ink_x0(ln) > left[ln.page] + 0.5 * ln.size):
                continue
            nxt = _next_body(ext, ln.i, 1, skip)
            if nxt is not None and (n := NUMBERING.match(nxt.text.strip())) and TOP_NUMBER.fullmatch(n.group("num").strip()):
                continue  # an item of a list of numbered lines, one under another
            wrap = _plain_continuation(ext, ln, skip, set(), WRAPPED_MAX - 1)
            if not _set_apart(ext, ln, wrap[-1] if wrap else ln, skip):
                continue
            num = m.group("num").strip()
            found[(num.endswith("."), dash)].append((ln.i, int(num.rstrip("."))))
        best_chain: list[int] = []
        for form in sorted(found):
            rows = found[form]
            best: list[int] = [1] * len(rows)
            back: list[int | None] = [None] * len(rows)
            for k, (_i, n) in enumerate(rows):
                for j in range(k):
                    if 1 <= n - rows[j][1] <= 2 and best[j] + 1 > best[k]:
                        best[k], back[k] = best[j] + 1, j
            k: int | None = max(range(len(rows)), key=lambda x: (best[x], -x))
            chain = []
            while k is not None:
                chain.append(rows[k][0])
                k = back[k]
            if len(chain) > len(best_chain) or (len(chain) == len(best_chain) and chain and chain[0] - chain[-1] > best_chain[0] - best_chain[-1]):
                best_chain = chain
        return set(best_chain) if len(best_chain) >= 3 else set()

    return ext.derived("plain_numbered", make)


# A single section label at a line's start, for `_typed_runs`: a roman number or a capital letter with its dot ("II.",
# "A."), or an arabic number of one or two digits with or without one ("3.", "3").
RUN_LABEL = re.compile(r"(?P<num>[IVXLC]{1,7}|[A-Z]|\d{1,2})(?P<dot>\.?)\s+(?=\S)")
RUN_SMALL = 0.7  # pt under the body size: small type (small capitals are read as a smaller size)
RUN_WORDS = 12
RUN_APART = 3  # lines from one heading of a run to the next, at least
RUN_STEP = 2  # a run's next number is one or two on (one heading of the run may be missed)
RUN_SPREAD = 0.1  # share of the document's pages a run's headings span, at least
RUN_SET_OFF = 1.4  # body sizes from the baseline of the line above, at least, unless the line opens a column or page
RUN_AFTER_BODY = 0.6  # pt: the line after the title is set at the body size, within this
RUN_WORDS_ONLY = re.compile(r"[^\W_]+")
RUN_LETTER = re.compile(r"[^\W\d_]")
# A running head's place (`_in_head_place`): lines of its type stand at its height at the top of this many other pages,
# and of this share of the document's pages, at least. A book's running heads fill most of its pages in one place; a
# paper opens three or four of its sections at the top of a page.
RUN_HEAD_PAGES = 5
RUN_HEAD_SHARE = 0.2


def _run_key(text: str) -> str:
    """A line's number and words, case and punctuation aside ("3. SAMPLE RESULTS" -> "3 sample results")."""
    return " ".join(RUN_WORDS_ONLY.findall(text.lower()))


def _roman_value(num: str) -> int | None:
    """The value of a roman number from I to XXXIX in its usual form ("IV", not "IIII"); None for any other text."""
    m = re.fullmatch(r"(X{0,3})(IX|IV|V?I{0,3})", num)
    if not num or m is None:
        return None
    ones = ("", "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX").index(m.group(2))
    return 10 * len(m.group(1)) + ones


def _same_type(a: Line, b: Line) -> bool:
    return abs(a.size - b.size) <= 0.3 and a.bold == b.bold and a.italic == b.italic


def _stands_alone(ext: Extraction, ln: Line, skip: set[int], body: float) -> Line | None:
    """The line after `ln`'s title when `ln` stands alone as a heading over body text (`_typed_runs`), else None: it
    has its row to itself; its title runs on over at most two more lines in its type and does not end like a sentence;
    the line after the title is on its page, set below it, in another type and at the body size (a footnote's or a
    reference's next line is small type like it, a table's rows are, and a footnote at a column's foot is followed by
    the top of the next column); and it is set off from the line above by more than a line of body text, unless it
    opens a column or a page (a list item sits at the line pitch)."""
    lines = ext.lines
    for o in lines[max(0, ln.i - 8): ln.i + 9]:
        if o is ln or o.page != ln.page or o.i in skip:
            continue
        if (min(o.y1, ln.y1) - max(o.y0, ln.y0) > 0.5 * min(o.y1 - o.y0, ln.y1 - ln.y0)
                and max(o.x0 - ln.x1, ln.x0 - o.x1) < ln.size):
            return None  # shares its row
    block, after = [ln], None
    for j in range(ln.i + 1, len(lines)):  # no slice: a long document can hold many such lines
        nx = lines[j]
        if nx.i in skip:
            continue
        if (nx.page == ln.page and _same_type(nx, ln) and 0 < block[-1].y0 - nx.y0 <= 1.6 * max(ln.size, 1.0)
                and not RUN_LABEL.match(nx.text.strip())):
            block.append(nx)
            if len(block) > WRAPPED_MAX:
                return None  # a paragraph in its type
            continue
        after = nx
        break
    last = block[-1]
    if (re.search(r"[.,;:]$", last.text.rstrip()) or after is None or after.page != ln.page or _same_type(after, ln)
            or after.y1 > last.y0 + 0.5 * last.size or abs(after.size - body) > RUN_AFTER_BODY):
        return None
    above = next((lines[k] for k in range(ln.i - 1, max(-1, ln.i - 6), -1) if k not in skip), None)
    if above is None or above.page != ln.page or above.y0 - ln.y0 <= 0 or above.y0 - ln.y0 >= RUN_SET_OFF * body:
        return after
    return None


def _ends_sentence(text: str) -> bool:
    """`text` ends a sentence: its last mark, footnote marks and closing quotes or brackets aside, is ".", "!" or "?"."""
    t = re.sub(r"[\d*†‡¹²³⁴⁵⁶⁷⁸⁹⁰]+$", "", text.rstrip()).rstrip(" \"'”’)]}»")
    return t.endswith((".", "!", "?"))


def _sentence_spans(ext: Extraction, ln: Line, after: Line, body: float) -> bool:
    """A sentence runs on across `ln` from the page before (`_typed_runs`): the line after its title starts in lower
    case, and the last line of running text before it (body size, regular weight, two words or more, not on its row:
    footnotes, captions and page numbers aside) is on an earlier page and ends mid-sentence. A running head at the top
    of a page stands there when the page breaks inside a sentence ("the importance of ..." under it); a heading never
    does. Inside a page a heading stands in a sentence's way only where the reading order of columns, figures or
    formulas puts it there, so the test asks for the page break."""
    m = RUN_LETTER.search(after.text)
    if m is None or m.start() > 3 or not m.group(0).islower():
        return False
    for k in range(ln.i - 1, max(-1, ln.i - 120), -1):
        o = ext.lines[k]
        if o.page < ln.page - 1:
            return False
        t = o.text.strip()
        if abs(o.size - body) > 0.6 or o.bold or not RUN_LETTER.search(t) or len(t.split()) < 2:
            continue
        if o.page == ln.page and min(o.y1, ln.y1) - max(o.y0, ln.y0) > 0:
            continue  # on its row
        return o.page < ln.page and not _ends_sentence(o.text)
    return False


def _page_heads(ext: Extraction) -> dict[int, list[Line]]:
    """Per page, the lines at its top: as high as its highest line with a letter or digit, within half their own size.
    Every line counts: the furniture marks are not read (they also mark repeated body text)."""

    def make(ext: Extraction) -> dict[int, list[Line]]:
        pages = {p.n: p for p in ext.pages}
        top: dict[int, float] = {}
        for o in ext.lines:
            if o.page in pages and re.search(r"[^\W_]", o.text):
                y = o.y0 - pages[o.page].origin_y
                top[o.page] = max(top.get(o.page, y), y)
        out: dict[int, list[Line]] = defaultdict(list)
        for o in ext.lines:
            if o.page in pages:
                y = o.y0 - pages[o.page].origin_y
                if y >= top.get(o.page, y) - 0.5 * o.size:
                    out[o.page].append(o)
        return dict(out)

    return ext.derived("page_heads", make)


def _in_head_place(ext: Extraction, ln: Line) -> bool:
    """`ln` stands where a running head stands (`_typed_runs`): at the top of its page (`_page_heads`), with lines of
    its type (size within 0.3 pt, weight, slant) at its height (within 1 pt) at the top of `RUN_HEAD_PAGES` other pages
    or more, and of a `RUN_HEAD_SHARE` of the document's pages at least."""
    heads = _page_heads(ext)
    if not any(o is ln for o in heads.get(ln.page, ())):
        return False
    origin = {p.n: p.origin_y for p in ext.pages}
    y = ln.y0 - origin[ln.page]
    others = {n for n, row in heads.items()
              if n != ln.page and any(_same_type(o, ln) and abs(o.y0 - origin[n] - y) <= 1.0 for o in row)}
    return len(others) >= RUN_HEAD_PAGES and len(others) >= RUN_HEAD_SHARE * len(ext.pages)


def _typed_runs(ext: Extraction) -> set[int]:
    """Numbered headings set in a type other than the body's, which the strict test for numbered lines leaves out
    (papers set their sections in small capitals and their subsections in italics): a short line (at most 12 words, not ending like a sentence) that opens with a single
    section label ("II.", "A.", "3." or "3") and a capitalised title, set small (0.7 pt or more under the body size:
    small capitals), in italics, or bold under the body size; that stands alone over body text (`_stands_alone`); and
    that continues a numbering run spread through the text. A run is a series of such lines with one label form (roman,
    letter, arabic with or without its dot) and one type, in reading order, each number one or two on from the one
    before and three lines or more after it. Runs of two or more count when their form and type hold three such lines
    at least, spread over a tenth of the document's pages or more. Letters start again under each section ("A.", "B."),
    so one form and type can hold several runs.

    Numbered list items and steps run on, sit at the line pitch, or keep their run to one place; footnotes and
    references are followed by more small type, or by the top of the next column; a run kept to a few pages of a long
    document (an annex's own numbering, a list) is not the document's numbering; and a line whose number and title
    another line prints 1 pt larger or more (`RUNNING_HEAD_SMALLER`) is a running head copying that heading.

    A book's running head prints a section's label and title on one line in small or italic type at the top of a
    page, and copies no larger line when the heading itself is split ("B." beside "Second Topic") or longer, so the
    test above misses it. Three more checks keep such lines out, none of them reading the furniture marks: a line across
    which a sentence runs on from the page before (`_sentence_spans`) is no heading; a line whose number and title are
    printed on two pages or more repeats like a running head and joins no run; and neither does a line that stands
    where a running head stands (`_in_head_place`)."""

    def make(ext: Extraction) -> set[int]:
        body = ext.body_size()
        skip = furniture_of(ext) | toc_of(ext).lines
        found: list[tuple[Line, str, int]] = []  # (line, label form, number)
        for ln in ext.lines:
            text = ln.text.strip()
            m = RUN_LABEL.match(text)
            if m is None or ln.i in skip or ln.size >= body + 0.8:
                continue
            if not (ln.size <= body - RUN_SMALL or ln.italic or (ln.bold and ln.size < body - 0.3)):
                continue
            title = text[m.end():]
            if (not (title[:1].isupper() or title[:1].isdigit()) or len(text.split()) > RUN_WORDS
                    or re.search(r"[.,;:]$", text)):
                continue
            num, dot = m.group("num"), m.group("dot")
            forms = []
            if num.isdigit():
                forms.append(("arabic" + dot, int(num)))
            elif dot:
                if (value := _roman_value(num)) is not None:
                    forms.append(("roman", value))
                if len(num) == 1:
                    forms.append(("letter", ord(num) - ord("A") + 1))
            after = _stands_alone(ext, ln, skip, body) if forms else None
            if after is None or _sentence_spans(ext, ln, after, body):
                continue
            found += [(ln, form, value) for form, value in forms]
        if not found:
            return set()
        # A line whose number and title (case and punctuation aside) another line prints 1 pt larger or more is a copy
        # of that heading: a running head ("3. SAMPLE RESULTS" in small capitals over the pages of "3 Sample
        # Results"). A line whose number and title are printed on two pages or more (any line, any type) repeats like
        # a running head.
        keys = {ln.i: _run_key(ln.text) for ln, _, _ in found}
        wanted = set(keys.values())
        largest: dict[str, float] = {}
        printed_on: dict[str, set[int]] = defaultdict(set)
        for o in ext.lines:
            if (k := _run_key(o.text)) in wanted:
                printed_on[k].add(o.page)
                if o.i not in skip:
                    largest[k] = max(largest.get(k, 0.0), o.size)
        head_place = {ln.i: _in_head_place(ext, ln) for ln, _, _ in found}
        groups: dict[tuple[str, float, bool, bool], list[tuple[int, int]]] = defaultdict(list)
        for ln, form, value in found:
            k = keys[ln.i]
            if largest.get(k, 0.0) < ln.size + RUNNING_HEAD_SMALLER and len(printed_on[k]) < 2 and not head_place[ln.i]:
                groups[(form, round(ln.size * 2) / 2, ln.bold, ln.italic)].append((ln.i, value))
        out: set[int] = set()
        for members in groups.values():
            members.sort()
            runs, cur = [], [members[0]]
            for i, value in members[1:]:
                if 1 <= value - cur[-1][1] <= RUN_STEP and i - cur[-1][0] >= RUN_APART:
                    cur.append((i, value))
                else:
                    runs.append(cur)
                    cur = [(i, value)]
            runs.append(cur)
            kept = [i for run in runs if len(run) >= 2 for i, _ in run]
            pages = [ext.lines[i].page for i in kept]
            if len(kept) >= 3 and max(pages) - min(pages) + 1 >= RUN_SPREAD * len(ext.pages):
                out |= set(kept)
        return out

    return ext.derived("typed_runs", make)


def _number_key(text: str) -> str:
    """The multi-level section number that opens `text` ("4.12", "4.12.", "§ 4.12 Calibration ..."), without the
    section sign and the closing dot, or "" when there is none."""
    m = re.match(r"(?:§+\s*)?(\d+(?:\.\d+)+[A-Za-z]{0,3})\.?(?:\s|$)", text.strip())
    return m.group(1) if m else ""


_ASCII_LETTER = re.compile(r"[A-Za-z]")


def candidates(ext: Extraction, loose: bool = False) -> list[tuple[Line, str]]:
    """Lines that look like headings, with their numbering prefix ("" if none).
    `loose` widens recall for an LLM to filter afterwards; TOC lines are
    excluded either way.

    Strict mode also drops what our test corpus showed to be noise: numbered
    lines in body type ("1. Describe…", "a. E6 activates p53") unless the
    number is multi-level or keyword-led ("2.3", "Chapter 4"), or the line is
    one of a run of numbered headings in small, italic or under-size bold type
    ("II. RELATED WORK" in small capitals, "A. Datasets" in italics;
    `_typed_runs`); repeated callout labels; and bold terms that run on into a
    paragraph.

    With Docling hints (`docling_input`), lines Docling labels as headings are candidates whatever
    their style, and strict mode drops lines it labels as body text, list items, captions or code,
    except the title line under a bare structural label.

    Both modes take a bare structural label ("CHAPITRE I", "PART 2", "SCHEDULE 1") together with the
    bold, larger or capitalised title line under it, however small or plain the label is set, and
    leave out the references printed beside a label (`side_notes`). Loose mode also keeps a bare
    division label with no such title line ("ANNEX II" above a numbered paragraph). Strict mode also
    drops the cells of table rows. In both, a line in italics at body size counts as styled when it is
    set apart like a heading (`_italic_heading`).

    A bare "§ 97" set bold or larger is a candidate although it has no letters. A section number
    split off a title set in body type counts when the pair stands as a numbered heading
    (`_split_heading`). Strict mode's letter-share test reads a capitalised title without its
    multi-level number (`_few_letters`).

    Strict mode also leaves out the entries of definition lists and reference manuals: a defined term's line
    ("Australian entity means:"), a definition's header line with its category at the right ("[Function]",
    `_reference_entries`), and a term over its indented definition (`_term_entries`); a cover page's lines below its
    title (`_cover_lines`); lines that go on from a paragraph in their own type (`_paragraph_line`); and numbered
    paragraphs in body type (`_numbered_paragraph`).

    A Docling document without pages (`DoclingHints.no_pages`): in strict mode the candidates are exactly the lines
    Docling labels as headings, a contents list's own heading aside (`_unpaged_candidates`); no rule adds, drops or
    joins one.

    Worked out once per extraction and mode (Free's rules and its possible misses both ask); each call gets its own
    list."""
    derived = getattr(ext, "derived", None)
    if derived is None:
        return _candidates(ext, loose)
    return list(derived("candidates_loose" if loose else "candidates", lambda e: _candidates(e, loose)))


def _unpaged_candidates(ext: Extraction, hints: DoclingHints) -> list[tuple[Line, str]]:
    """Strict candidates of a Docling document without pages: every line Docling labels as a heading, with its
    numbering prefix, before any filter of the rules; only a contents list's own heading
    (`structure.unpaged_contents_heads`) is left out."""
    contents = unpaged_contents_heads(ext)
    out: list[tuple[Line, str]] = []
    for ln in ext.lines:
        if ln.i in hints.headers and ln.i not in contents:
            m = NUMBERING.match(ln.text)
            out.append((ln, m.group("num").strip() if m else ""))
    return out


def _candidates(ext: Extraction, loose: bool) -> list[tuple[Line, str]]:
    if not loose and (hints := hints_of(ext)) is not None and hints.no_pages:
        return _unpaged_candidates(ext, hints)
    body = ext.body_size()
    furniture = furniture_of(ext)
    toc = toc_of(ext).lines
    labels = set() if loose else _labels(ext, body)
    # Numbered lines taken for their number although it is a single one: a plain-type document's top-level headings, and
    # runs of headings set in small, italic or under-size bold type (`_typed_runs`).
    plain = set() if loose else _plain_numbered(ext) | _typed_runs(ext)
    plain_doc = not loose and _plain_type(ext)
    hints = hints_of(ext)
    bump = 0.4 if loose else 0.8
    out: list[tuple[Line, str]] = []
    split: set[int] = set()
    side = side_notes(ext)
    labelled = _label_lines(ext, furniture | toc, body, bump, side)
    # A title read before its label (`_titles_read_first`): its later lines go with its first one.
    read_first = {j: block[0] for lab, block in _titles_read_first(ext).items() if lab in labelled for j in block[1:]}
    titles = set(labelled.values()) | set(read_first)
    cells = set() if loose else _table_cells(ext, furniture | toc | side)
    # Contents lists that `toc_of` misses (no page numbers, no known title: a part's list of its sections) are found by
    # their entries, printed again later as the headings (`listing_of`); strict mode leaves their lines out.
    listing = listing_of(ext) if not loose or any(ln.italic for ln in ext.lines) else set()
    skip = furniture | toc | side | cells
    split_titles: set[int] = set()
    act_title = set() if loose else _act_title(ext)
    entries = set() if loose else _reference_entries(ext) | _term_entries(ext, body) | _cover_lines(ext)
    defined: set[int] = set()  # defined terms' lines left out (their wrapped lines go with them)
    by_number: set[int] = set()  # strict mode: lines taken for their number alone, in body type
    quote: Line | None = None  # the last line of an open quotation (`_quoted`) left out
    for ln in ext.lines:
        text = ln.text
        if ln.i in furniture or ln.i in toc or ln.i in side or ln.i in cells or CAPTION.match(text):
            continue
        if not loose and (ln.i in act_title or ln.i in entries or ln.i in listing):
            continue
        if not loose and abs(ln.size - body) <= 0.6 and DEFINITION_LEAD.search(text.strip()):
            defined.add(ln.i)
            continue
        if not loose and (ln.bold or ln.size >= body + bump) and _paragraph_line(ext, ln, defined):
            continue
        if not loose and (_quoted(text) or (quote is not None and ln.i == quote.i + 1 and ln.page == quote.page
                                            and (ln.size, ln.bold, ln.italic) == (quote.size, quote.bold, quote.italic))):
            # The quotation's lines in its style go with it, up to the one that closes it.
            quote = None if "”" in text else ln
            continue
        quote = None
        if ln.i in labelled or (loose and DIVISION_ONLY.match(_label_text(text))):
            out.append((ln, ""))  # joined with its title line by _merge_wrapped
            continue
        if split_number(ext, ln):
            # Joined with its title line by _merge_wrapped (Free) and LlmReviewStrategy._rows.
            out.append((ln, text.strip()))
            split.add(ln.i)
            if _split_heading(ext, ln, loose, skip, None if loose else hints):
                split_titles.add(ln.i + 1)
            continue
        if ln.i in split_titles:
            out.append((ln, ""))  # the title of a split-off number, judged with its number
            continue
        if hints is not None and ln.i in hints.headers:
            if loose or not (THEOREM.match(text) or text.strip().lower() in labels):
                m = NUMBERING.match(text)
                out.append((ln, m.group("num").strip() if m else ""))
            continue
        # Docling's body label does not override the title line under a bare label ("Teil 4" /
        # "Datenbanken der ..."), which with its label is a heading whatever Docling calls it, nor an
        # italic line set apart like a heading (`_italic_heading`).
        if (hints is not None and not loose and ln.i in hints.body and ln.i not in titles
                and not _italic_heading(ext, ln, body, listing)):
            continue
        styled = ln.size >= body + bump or (ln.bold and ln.size >= body - 0.3) or ln.i in titles
        # A bare "§ 97" set like a heading has no letters: a section with no title, or a repealed one.
        bare_label = styled and bool(LABEL_ONLY.match(_label_text(text)))
        if not _ASCII_LETTER.search(text) and not bare_label:
            continue
        if _abstract_heading(ln):
            out.append((ln, ""))
            continue
        words = len(text.split())
        if len(text) > (160 if loose else 120) or words > (20 if loose else 16):
            continue
        # Bold maths ("A, B", "ad∗", "i] A [i] B") is styled like a heading but is not one. A lone
        # bold capital set larger than body text is kept: index letters ("A", "B") are headings.
        letters = sum(c.isalpha() for c in text)
        if len(text.strip()) <= 2 and _vertical(ext, ln):
            continue
        index_letter = bool(re.fullmatch(r"[A-Z]", text.strip())) and ln.bold and ln.size >= body + 1.0
        m = (NUMBERING_STRICT if plain_doc else NUMBERING).match(text)
        if not index_letter and not bare_label and (
            letters < (2 if loose else 3) or (not loose and _few_letters(text, m))
        ):
            continue
        # An italic line at body size set apart like a heading (`_italic_heading`) is styled too; it does
        # not make a bare label of a line without letters.
        styled = styled or _italic_heading(ext, ln, body, listing) or (not loose and _group_heading(ext, ln, body, listing))
        numbered = bool(m) and not text.rstrip().endswith((",", ";")) and words <= 14
        if not loose:
            if text.strip().lower() in labels or THEOREM.match(text):
                continue
            if numbered and not styled:
                num = m.group("num")
                # A label in body type opens a heading only when it is capitalised and its line does not run
                # on in lower case: "section 4 (soliciting murder)" in a list of offences and "Part 7 of the
                # Sentencing Code" wrapped from a sentence are references.
                label = bool(re.match(r"[A-Z][A-Za-z]{2,}", num)) and not text[m.end():].lstrip()[:1].islower()
                numbered = bool(re.match(r"\d+\.\d+|[A-Z]\.\d", num) or label or ln.i in plain)
                numbered = numbered and not text.rstrip().endswith((".", "?", ":")) and (
                    not _numbered_paragraph(ext, ln, words) or _plain_wrapped(ext, ln))
                # In a document set in one type a heading stands apart; a numbered line packed between others is a
                # list's or a table's row, or a sentence wrapped onto a number.
                numbered = numbered and (ln.i in plain or not _plain_type(ext) or _plain_apart(ext, ln))
            if m is not None and _continues_row(ext, ln, furniture):
                continue  # a sentence wrapped onto a line that starts with a number or a reference ("Section 4 of ...")
            if styled and not numbered and ln.size < body + bump and ln.i not in titles and _runs_on(ext, ln):
                continue
        if styled or numbered:
            out.append((ln, m.group("num").strip() if m else ""))
            if not loose and numbered and not styled:
                by_number.add(ln.i)
    if by_number:
        # A line taken for its number alone, whose number a heading in heading type prints later ("4.12" in a list of
        # sections, "§ 4.12" bold further on), is an entry of a contents list, not the section.
        later: dict[str, int] = {}
        for ln, num in out:
            if ln.i not in by_number and (key := _number_key(num or ln.text)):
                later[key] = ln.i
        out = [(ln, num) for ln, num in out if not (ln.i in by_number and later.get(_number_key(num), -1) > ln.i)]
    # A split-off number, or (strict mode) a bare label, counts only when its title line is a
    # candidate too.
    kept = {ln.i for ln, _ in out if ln.i not in split}

    def stays(ln: Line) -> bool:
        if ln.i in split:
            return ln.i + 1 in kept
        if ln.i in read_first:
            return read_first[ln.i] in kept
        return loose or ln.i not in labelled or labelled[ln.i] in kept

    return [(ln, num) for ln, num in out if stays(ln)]


LABEL_ONLY = re.compile(
    r"^(?:(?:chapter|part|section|appendix|unit|lesson|module|book|article|schedule|annex|title|rule|clause|regulation"
    r"|teil|kapitel|abschnitt|unterabschnitt|titel|untertitel|buch|artikel|anlage|anhang"
    r"|chapitre|titre|partie|livre|annexe|sous-section)\s+(?:\d+[A-Za-z]?|[IVXLC]+|[A-Z]|premier|première|unique)"
    r"|§+\s*\d+[a-z]?)[.:]?$",
    re.I,
)


# The bare labels of larger divisions. Not "Section", "Article" or "§": their bare numbers also fill
# contents lists and cross-reference columns.
DIVISION_ONLY = re.compile(
    r"^(?:part|chapter|schedule|annex|appendix|title|book|division|teil|kapitel|buch|titel|anlage|anhang"
    r"|chapitre|titre|partie|livre|annexe)\s+(?:\d+[A-Za-z]?|[IVXLC]+|[A-Z]|premier|première|unique)[.:]?$",
    re.I,
)


def _table_cells(ext: Extraction, skip: set[int]) -> set[int]:
    """Lines that share their row with two or more other lines on the page: cells of a table row
    ("Total", "£ million", "Males Females Total"), not headings. A heading has its row to itself,
    or shares it with one line of another column. Numbers alone and furniture don't count as
    neighbours (a heading's split-off number, a page number).

    On a two-column page, a numbered heading in one column often shares its row with an equation
    and its number, or a table, in the other ("4. EXPERIMENTS" beside "BatchNorm 4 | (l / 8) × 16
    × 32"): for a numbered line, lines of the other column count only in its own style. The
    abstract's heading is never a cell ("Abstract—We study ..." split by a font change)."""
    rows: dict[int, list[Line]] = defaultdict(list)
    for ln in ext.lines:
        if ln.i not in skip and not NUMBER_ALONE.match(ln.text.strip()):
            rows[ln.page].append(ln)
    out = set()
    for page, lines in rows.items():
        mid = _two_column_middle(ext, page, lines)
        lines.sort(key=lambda ln: ln.y0)
        for k, ln in enumerate(lines):
            row = [o for o in lines[max(0, k - 12): k + 13]
                   if o is not ln and abs(o.y0 - ln.y0) <= 2 and (o.x0 >= ln.x1 or o.x1 <= ln.x0)]
            if len(row) >= 2 and mid is not None and (ln.x1 <= mid or ln.x0 >= mid) and _numbered_title(ln.text):
                row = [o for o in row if (o.x1 <= mid) == (ln.x1 <= mid) and (o.x0 >= mid) == (ln.x0 >= mid)
                       or (o.bold == ln.bold and abs(o.size - ln.size) <= 0.5)]
            if len(row) >= 2 and not _abstract_heading(ln):
                out.add(ln.i)
    return out


def _numbered_title(text: str) -> bool:
    """A section number and a capitalised title ("4. EXPERIMENTS", "2.2. Proposed Problem")."""
    m = NUMBERING.match(text.strip())
    return bool(m) and text.strip()[m.end():][:1].isupper()


def _two_column_middle(ext: Extraction, page: int, lines: list[Line]) -> float | None:
    """The middle of the page if it is set in two columns (five or more text lines, each a quarter
    of the page wide, wholly on either side of the middle), else None."""
    pg = ext.pages[page - 1] if 0 < page <= len(ext.pages) and ext.pages[page - 1].n == page else None
    if pg is None or pg.rotation % 180:
        return None
    mid, wide = pg.origin_x + pg.width / 2, pg.width / 4
    left = sum(1 for ln in lines if ln.x1 <= mid and ln.x1 - ln.x0 >= wide)
    right = sum(1 for ln in lines if ln.x0 >= mid and ln.x1 - ln.x0 >= wide)
    return mid if left >= 5 and right >= 5 else None


# The mark of an amendment run into the start of a line in a revised UK Act ("[F12SCHEDULE 3B",
# "[F64Sample Widgets ..."): "[F", the note's number, and the inserted text, which starts with a capital.
AMENDMENT_MARK = re.compile(r"^\[F\d+(?=[A-Z][A-Za-z])")


def _label_text(text: str) -> str:
    """The line's text with letter spacing removed ("T e i l 1" -> "Teil 1") and without an amendment mark
    run into it ("[F12SCHEDULE 3B" -> "SCHEDULE 3B"), for label matching."""
    t = text.strip()
    if t.startswith("[F"):  # the mark is anchored at the start
        t = AMENDMENT_MARK.sub("", t)
    # Four or more one-character words take at least 7 characters, the second a space: most lines are not split.
    if len(t) >= 7 and t[1].isspace():
        tokens = t.split()
        if len(tokens) >= 4 and all(len(x) == 1 for x in tokens):
            t = re.sub(r"(?<=[^\W\d_]) (?=[^\W\d_])", "", t)
    return t


def _label_lines(ext: Extraction, skip: set[int], body: float, bump: float, side: set[int]) -> dict[int, int]:
    """Bare structural labels ("CHAPITRE I", "Article premier", "T e i l 1") set on their own line
    above a title in bold, a larger size or capitals, as {label line: title line}. The label is
    often in the body face, so typography alone keeps the title and loses the label; both lines
    become candidates, and _merge_wrapped joins them. A reference printed beside the label
    (`side_notes`) is passed over: the title is the line after it. A title printed under its label
    but read before it is the label's title too (`_titles_read_first`). A Docling document without pages pairs
    nothing: there a label and its title are two Docling items, and a body line is no heading's label."""
    out = {}
    lines = ext.lines
    hints = hints_of(ext)
    if hints is not None and hints.no_pages:
        return out
    first = _titles_read_first(ext)
    for ln in lines[:-1]:
        if ln.i in first and ln.i not in skip and first[ln.i][0] not in skip:
            out[ln.i] = first[ln.i][0]
            continue
        j = ln.i + 1
        while j < len(lines) - 1 and j in side:
            j += 1
        nxt = lines[j]
        if (ln.i in skip or ln.i in side or nxt.i in skip or nxt.i in side or nxt.page != ln.page
                or not LABEL_ONLY.match(_label_text(ln.text))
                or len(nxt.text.split()) > 20 or LABEL_ONLY.match(_label_text(nxt.text))):
            continue
        if nxt.bold or nxt.size >= body + bump or (nxt.text.isupper() and not nxt.text.rstrip().endswith((".", ","))):
            out[ln.i] = nxt.i
    return out


def _titles_read_first(ext: Extraction) -> dict[int, list[int]]:
    """Bare labels whose title is printed right under them but read just before them, as {label line: the
    title's lines}: the extractor's reading order can put "PUBLIC AUTHORITIES UNDER A DUTY ..." before
    "SCHEDULE 3". The title (one to three lines set under one another in one style, read just before the
    label) is set in bold or capitals, starts under the label within two and a half of its sizes and
    overlaps it across, and the line after the label (side notes aside) is not closer under it. None in a Docling
    document without pages: its lines are read in Docling's order, and two of its items are never one heading."""

    def make(ext: Extraction) -> dict[int, list[int]]:
        hints = hints_of(ext)
        if hints is not None and hints.no_pages:
            return {}
        lines, body = ext.lines, ext.body_size()
        side = side_notes(ext)
        skip = furniture_of(ext) | toc_of(ext).lines | side

        def across(a: Line, b: Line) -> bool:
            return min(a.x1, b.x1) > max(a.x0, b.x0)

        out = {}
        for ln in lines[1:]:
            prev = lines[ln.i - 1]
            if (ln.i in skip or prev.i in skip or prev.page != ln.page or not LABEL_ONLY.match(_label_text(ln.text))
                    or LABEL_ONLY.match(_label_text(prev.text)) or len(prev.text.split()) > 20):
                continue
            block = [prev]
            while len(block) < WRAPPED_MAX and block[0].i > 0:
                up = lines[block[0].i - 1]
                if not (up.page == prev.page and up.i not in skip and up.size == prev.size and up.bold == prev.bold
                        and 0 < up.y0 - block[0].y0 <= WRAP_LEADING * up.size and across(up, block[0])):
                    break
                block.insert(0, up)
            top = block[0]
            under = ln.y0 - top.y1
            if not (0 <= under <= 2.5 * ln.size and across(top, ln)):
                continue
            if not (top.bold or top.size >= body + 0.8 or (top.text.isupper() and not top.text.rstrip().endswith((".", ",")))):
                continue
            j = ln.i + 1
            while j < len(lines) - 1 and j in side:
                j += 1
            nxt = lines[j] if j < len(lines) else None
            if nxt is not None and nxt.page == ln.page and 0 <= ln.y0 - nxt.y1 <= under:
                continue
            out[ln.i] = [b.i for b in block]
        return out

    return ext.derived("titles_read_first", make)


def side_notes(ext: Extraction) -> set[int]:
    """References printed smaller beside a bare structural label, on its row and to its right: a UK
    Act sets the section that brings a schedule in next to the schedule's label ("SCHEDULE 1" ...
    "Section 5"). They belong to the label's heading block; they are neither headings nor the
    label's title, and the heading starts at the label.

    Worked out once per extraction (Free asks several times); each call gets its own copy."""
    derived = getattr(ext, "derived", None)
    return set(derived("side_notes", _side_notes)) if derived is not None else _side_notes(ext)


def _side_notes(ext: Extraction) -> set[int]:
    skip = furniture_of(ext) | toc_of(ext).lines
    by_page: dict[int, list[Line]] = defaultdict(list)
    for ln in ext.lines:
        if ln.i not in skip:
            by_page[ln.page].append(ln)
    out = set()
    for lab in ext.lines:
        if lab.i in skip or not LABEL_ONLY.match(_label_text(lab.text)):
            continue
        # On the label's row: its top, or (a label with an amendment mark, "[F12SCHEDULE 3B", is set taller)
        # its middle, within 3 points.
        mid = (lab.y0 + lab.y1) / 2
        out |= {
            o.i for o in by_page[lab.page]
            if (abs(o.y0 - lab.y0) <= 3 or abs((o.y0 + o.y1) / 2 - mid) <= 3) and o.x0 >= lab.x1 + 10
            and o.size <= lab.size - 1 and len(o.text.split()) <= 6 and re.search(r"\d", o.text)
        }
    return out


def _printed(ext: Extraction, first: Line, text: str, side: set[int]) -> str:
    """The text of a heading joined by _merge_wrapped as printed, in reading order: with the side note
    that sits between a label and its title ("SCHEDULE 1 Section 5 INFORMATION ..."), so that the
    start marker is found where the heading is."""
    parts, j, need = [], first.i, text.count("\n") + 1
    while need and j < len(ext.lines):
        parts.append(ext.lines[j].text)
        need -= j not in side
        j += 1
    return " ".join(parts)


def _opens_section(text: str) -> bool:
    """`text` opens with a number after the section sign and then a title, or nothing ("§ 4.13 Spare sensors.",
    "§ 12"), not with a reference to a section's paragraph in running text ("§ 4.13 (b) and (c); and")."""
    text = text.strip()
    m = SECTION_SIGN.match(text)
    rest = text[m.end():] if m else ""
    return m is not None and not (rest[:1] == "(" or rest[:1].islower())


def _merge_wrapped(cands: list[tuple[Line, str]], hints: DoclingHints | None = None,
                   side: set[int] = frozenset(), ext: Extraction | None = None) -> list[tuple[Line, str, str]]:
    """Join a heading that wraps onto a second line with the same style, and a
    bare "CHAPTER 10" label with the title line right after it (or after the reference
    printed beside the label, `side_notes`). Lines that Docling puts in two different
    heading items stay two headings, except a bare label and its title: Docling often
    gives each its own item ("Article 3" / "Objet"), which as two headings matches
    neither ("Article 3 Objet"). A bare label never takes another bare label as its title, nor continues
    an italic heading before it ("Other" / "SCHEDULE 5"). Given the extraction, a label read just after its title (`_titles_read_first`) joins it too,
    and that title is not taken as the wrapped line of the heading read before it. In a Docling document without
    pages (`DoclingHints.no_pages`), where every line is a whole Docling item, nothing is joined."""
    if hints is not None and hints.no_pages:
        return [(ln, num, ln.text) for ln, num in cands]
    # The title's last line -> (its label, its first line).
    read_first = {t[-1]: (lab, t[0]) for lab, t in _titles_read_first(ext).items()} if ext is not None else {}
    starts = {first for _lab, first in read_first.values()}  # a label's title read before it starts a heading of its own
    merged: list[tuple[Line, str, str]] = []
    last: Line | None = None  # the last line joined into merged[-1]
    for ln, num in cands:
        # A line that opens with its number after the section sign ("§ 4.13 Spare sensors.") starts a heading of its
        # own, as a numbered line does: it is not a wrapped line of the heading above it ("§§ 4.11–4.12 [Reserved]").
        own = bool(num) or _opens_section(ln.text)
        if merged and last is not None:
            prev, pnum, ptext = merged[-1]
            if read_first.get(last.i) == (ln.i, prev.i) and not num:
                merged[-1] = (prev, _label_text(ln.text), ln.text + "\n" + ptext)
                last = None  # label and title make the whole heading
                continue
            next_line = ln.i > last.i and all(j in side for j in range(last.i + 1, ln.i)) and ln.page == prev.page
            if next_line and not own and ln.i not in starts and ln.size == last.size and ln.bold == last.bold and (
                    hints is None or hints.same_item(last.i, ln.i)) and not (
                    last.italic != ln.italic and LABEL_ONLY.match(_label_text(ln.text))):
                merged[-1] = (prev, pnum, ptext + "\n" + ln.text)
                last = ln
                continue
            if (next_line and not own and "\n" not in ptext and LABEL_ONLY.match(_label_text(ptext))
                    and not LABEL_ONLY.match(_label_text(ln.text))):
                merged[-1] = (prev, _label_text(ptext), ptext + "\n" + ln.text)
                last = ln
                continue
        merged.append((ln, num, ln.text))
        last = ln
    return merged


# The structural label an outline entry opens with, and its number: "Teil 2", "CHAPTER 1", "§ 12",
# "Artikel 5", "Annexe IV".
STRUCTURE_LABEL = re.compile(
    r"^(?P<kind>§+|(?:book|buch|livre|part|teil|partie|title|titel|titre|untertitel|chapter|kapitel|chapitre"
    r"|division|subdivision|section|abschnitt|unterabschnitt|subsection|sous-section|article|artikel|art\."
    r"|schedule|anlage|anhang|annex|annexe|appendix)\b)\s*\.?\s*(?P<n>\d+|[IVXLC]+\b|[A-Z]\b)",
    re.I,
)
# A section number, with the capital letters of an inserted section ("16A", "20WA") after a plain number.
LEADING_NUMBER = re.compile(r"^(\d+[A-Z]{0,3}(?:\.\d+)*)\.?\s+\S")


# The usual nesting of structural labels, outermost first, used when an outline has no levels of its
# own. Annexes and schedules sit at the top, beside parts; plain numbers ("12 Duties") rank as articles.
LABEL_RANK = {
    **dict.fromkeys(("annex", "annexe", "anhang", "anlage", "schedule", "appendix"), 0),
    **dict.fromkeys(("book", "buch", "livre"), 1),
    **dict.fromkeys(("part", "teil", "partie"), 2),
    **dict.fromkeys(("title", "titre"), 3),
    **dict.fromkeys(("chapter", "kapitel", "chapitre"), 4),
    **dict.fromkeys(("division", "section", "abschnitt"), 5),
    **dict.fromkeys(("subdivision", "subsection", "sous-section", "unterabschnitt", "titel"), 6),
    "untertitel": 6.5,
    **dict.fromkeys(("article", "artikel", "art", "§", "#"), 7),
}


# Annexes, schedules and appendices take the level of the document's top kind (a UK Act's schedules sit
# beside its parts, an EU regulation's annexes beside its chapters).
TOP_KINDS = {"annex", "annexe", "anhang", "anlage", "schedule", "appendix"}


def _label_kind(text: str) -> tuple[str | None, str, int]:
    """(kind, number, extra depth) of a heading's text: ("teil", "2", 0) for "Teil 2 Allgemeines",
    ("#", "3.1", 1) for "3.1 Scope", (None, "", 0) for an unlabeled heading."""
    text = _label_text(text) if "\n" not in text else text
    m = STRUCTURE_LABEL.match(text)
    if m:
        kind = m.group("kind").lower().rstrip(".")
        return ("§" if kind.startswith("§") else kind), m.group("n").lower(), 0
    n = LEADING_NUMBER.match(text)
    if n:
        return "#", n.group(1), n.group(1).count(".")
    return None, "", 0


def _label_levels(texts: list[str], *, numbers_count: bool, min_share: float,
                  styles: list[Style] | None = None) -> list[int] | None:
    """Levels implied by the headings' structural labels, or None when the labels don't say enough:
    at least two kinds besides annexes, schedules and appendices (plain section numbers count as a
    kind only with `numbers_count`), and at least `min_share` of the headings labeled or numbered.
    A paper's numbered sections and "Appendix A" are therefore left to the other rules.

    Kinds are ranked by their usual nesting (part, chapter, section, article), corrected by the
    document itself: a kind whose numbering starts again at 1 after another kind's entry sits below
    that kind. A dotted number goes one level deeper per dot, annexes and schedules take the top
    kind's level, and an unlabeled heading sits just above the kind of the next labeled one (a UK
    Act's cross-heading above its sections, a regulation's title above its first chapter), or, when
    the next one is of the top kind, just below the kind of the previous labeled one. Given the headings' `styles`, an
    unlabeled heading that no labeled one follows (a compilation's endnotes, back matter) takes the level of the labeled
    kind set in its style, when there is one, instead of going under the last labeled heading."""
    parsed = [_label_kind(t) for t in texts]
    # A label that occurs once ("PART 385 OF THE CODE ...", a cross-reference that opens a line) says
    # nothing about the structure; its line counts as unlabeled. (Counted once, not once per heading.)
    count = Counter(k for k, _, _ in parsed)
    once = {k for k, _, _ in parsed if k not in TOP_KINDS and count[k] == 1}
    parsed = [(None, "", 0) if k in once else (k, n, d) for k, n, d in parsed]
    kinds = [k for k, _, _ in parsed]
    labeled = [k for k in kinds if k is not None]
    # An Act with schedules is set in labels even where its sections carry bare numbers ("1 Widgets ..."
    # under "PART 1"): its numbered sections are a kind of their own.
    numbers_count = numbers_count or "schedule" in labeled
    if (len({k for k in labeled if (numbers_count or k != "#") and k not in TOP_KINDS}) < 2
            or len(labeled) < min_share * len(kinds)):
        return None
    first = {k: kinds.index(k) for k in set(labeled)}
    order: list = sorted(set(labeled) - TOP_KINDS, key=lambda k: (LABEL_RANK.get(k, 7), labeled.count(k), first[k]))
    if not order:
        return None
    # Numbering that starts again after another kind's entry puts that kind above it. The most
    # common kind is the innermost one and is never put above another (its last entry before a
    # restart only means the label in between was missed). On a tie, the kind seen first wins, so the
    # result does not depend on PYTHONHASHSEED (it did on a US CFR part, F065).
    leaf = max(set(labeled) - TOP_KINDS, key=lambda k: (labeled.count(k), -first[k]))
    below: set[tuple[str, str]] = set()
    prev = None
    for i, (k, n, _) in enumerate(parsed):
        if k in TOP_KINDS:
            prev = None  # a schedule numbers its own Parts from 1: no sign of where they rank
        if k is None or k in TOP_KINDS:
            continue
        if prev is not None and prev not in (k, leaf) and n in ("1", "i", "a") and i != first[k]:
            below.add((prev, k))
        prev = k
    for _ in range(len(order)):
        moved = False
        for upper, lower in below:
            if (lower, upper) not in below and order.index(upper) > order.index(lower):
                order.remove(upper)
                order.insert(order.index(lower), upper)
                moved = True
        if not moved:
            break
    # An unlabeled heading ranks just above the kind of the next labeled one (a cross-heading above
    # its sections); when that is the top kind, just below the kind of the previous labeled one.
    outer = order[0]
    slot: list = []
    for i, k in enumerate(kinds):
        if k is not None:
            slot.append(None)
            continue
        b = next((x for x in kinds[i + 1:] if x is not None and x not in TOP_KINDS), None)
        p = next((x for x in reversed(kinds[:i]) if x is not None and x not in TOP_KINDS), None)
        if b is None and styles is not None:
            same = [kinds[j] for j in range(len(kinds)) if kinds[j] is not None and kinds[j] not in TOP_KINDS
                    and abs(styles[j][0] - styles[i][0]) <= 0.5 and styles[j][1] == styles[i][1]]
            if same:
                slot.append(("same", max(set(same), key=same.count)))
                continue
        slot.append(("before", b) if b is not None and (b != outer or p is None) else ("after", p) if p else None)
    for sl in sorted({x for x in slot if x is not None and x[0] != "same"}, key=lambda x: (order.index(x[1]), x[0] == "after")):
        order.insert(order.index(sl[1]) + (sl[0] == "after"), sl)
    rank = {k: r + 1 for r, k in enumerate(order)}
    top = rank[outer]
    out = []
    for (k, _, d), sl in zip(parsed, slot, strict=True):
        if k in TOP_KINDS:
            out.append(top)
        elif k is not None:
            out.append(rank[k] + d)
        else:
            out.append(1 if sl is None else rank[sl[1]] if sl[0] == "same" else rank[sl])
    # The headings inside an annex or schedule (from its label to the next one) nest under it, in the order
    # the ranks give them: a schedule's Part one level below the schedule, the paragraphs' titles under
    # the Part, or under the schedule itself when it has no Parts. The levels outside them close up first,
    # so the body and the schedules count their levels alike (Part, cross-heading, section: 1, 2, 3).
    tops = [i for i, k in enumerate(kinds) if k in TOP_KINDS]
    if tops:
        inside = {i for a, b in zip(tops, [*tops[1:], len(out)], strict=True) for i in range(a + 1, b)}
        outer_levels = {lv: r + 1 for r, lv in enumerate(sorted({out[i] for i in range(len(out)) if i not in inside}))}
        top = outer_levels[top]
        for i in range(len(out)):
            if i not in inside:
                out[i] = outer_levels[out[i]]
        for a, b in zip(tops, [*tops[1:], len(out)], strict=True):
            inner = {lv: r for r, lv in enumerate(sorted(set(out[a + 1:b])))}
            for i in range(a + 1, b):
                out[i] = top + 1 + inner[out[i]]
    return out


def _flat_outline_levels(backbone: list, lines: list[Line]) -> None:
    """Give a one-level outline the levels its entries' own labels imply (`_label_levels`).

    Many PDFs carry a flat outline (German federal laws list every "Teil", "Kapitel" and "§" at
    one level), which says nothing about the hierarchy. Changes levels in place, and only when
    most entries open with a structural label or a section number."""
    if len(backbone) < 6 or len({a.level for a in backbone}) != 1:
        return
    texts = []
    for a in backbone:
        text = f"{a.number} {a.title}".strip() if a.number else a.title
        texts.append(text if _label_kind(text)[0] else lines[a.line].text.strip())
    levels = _label_levels(texts, numbers_count=True, min_share=0.5)
    if levels:
        for a, level in zip(backbone, levels, strict=True):
            a.level = level


Style = tuple[float, bool]


def _style(ln: Line, body: float) -> Style:
    """A heading line's style for levels: (size, bold). A line in italics at body size and regular weight
    ranks below every other style: italics at body size mark a document's lowest headings (a report's
    minor headings, a paper's subsections). A UK Act's cross-headings take their level from its labels
    (`_label_levels`), or in an Act without Parts or Chapters from the sections under them (`_cross_headings`)."""
    return (0.0, False) if ln.italic and not ln.bold and abs(ln.size - body) <= 0.5 else (ln.size, ln.bold)


SECTION_NUMBER_ONLY = re.compile(r"\d+(?:\.\d+)*\.?")


def _cross_headings(ext: Extraction, cands: list[tuple[Line, str, str]], body: float, skip: set[int]) -> set[int]:
    """Indexes into `cands` of italic headings at body size set directly above a numbered heading in bold or
    larger type, with no text between them (lines in `skip`, running headers and side notes, aside): a UK
    Act's cross-headings ("Types of widget" over sections 3 to 8). They head the sections that follow them,
    however the styles rank. A numbered paragraph in body type ("6.12 There is wide-ranging evidence ...")
    is not a section, and two at least: one such line is no pattern."""
    out = set()
    for k, (ln, _num, _text) in enumerate(cands[:-1]):
        nxt, num = cands[k + 1][0], cands[k + 1][1]
        if (_style(ln, body) == (0.0, False) and SECTION_NUMBER_ONLY.fullmatch(num) and nxt.page - ln.page in (0, 1)
                and (nxt.bold or nxt.size > body + 0.5) and all(j in skip for j in range(ln.i + 1, nxt.i))):
            out.add(k)
    return out if len(out) >= 2 else set()


def _style_rank(s: Style) -> tuple[float, bool]:
    return (-s[0], not s[1])  # bigger first, bold before regular


def _levels_from_outline(styles: set[Style], known: dict[Style, int]) -> dict[Style, int]:
    """Give every heading style a level. Styles the outline uses take its
    level; others slot in by size: one below the nearest bigger known style,
    or one above the nearest smaller one."""
    order = sorted(styles | set(known), key=_style_rank)
    out: dict[Style, int] = {}
    for k, s in enumerate(order):
        if s in known:
            out[s] = known[s]
        elif k:
            out[s] = out[order[k - 1]] + 1
        else:
            smaller = next((known[t] for t in order if t in known), 2)
            out[s] = max(1, smaller - 1)
    return out


def _style_levels(heads: list[tuple[Line, str]], body: float) -> dict[Style, int]:
    """Give every heading style a level when there is no outline.

    Numbered headings take their numbering depth ("2.1" -> 2). A style that two or more of them
    share, on two or more pages, takes their most common depth, and the other styles slot in
    around it by size (`_levels_from_outline`). An unnumbered heading in a section's style
    (References, Acknowledgements, an appendix "A Proofs") then sits beside the numbered
    sections, not one level below them.

    Otherwise, and when no such style holds top-level numbers (1, 2, 3), the levels are the
    styles' ranks: bigger first, bold before regular. Numbered lines on one page (a list of
    affiliations under the title) are not a document's numbering, and with only "2.1"-style
    numbers seen the top level is missing, so depth says nothing about the other styles."""
    known, _mixed = _known_depths(heads, body)
    return _levels_from_outline({_style(ln, body) for ln, _ in heads}, known)


def _known_depths(heads: list[tuple[Line, str]], body: float,
                  depths: list[int | None] | None = None) -> tuple[dict[Style, int], set[Style]]:
    """The numbering depth each heading style stands for (`_style_levels`), and the styles that numbered headings
    of several depths share (fewer than three quarters at the style's depth): such a style says little about
    an unnumbered heading set in it ("2.1" and "2.1.1" in one style).

    `depths`, one per heading, replaces the depth read from each number (None for a heading that takes no part:
    unnumbered, or numbered outside the document's running numbers, `_numbering_spine`)."""
    seen_at: dict[Style, list[tuple[int, int]]] = defaultdict(list)
    for k, (ln, num) in enumerate(heads):
        if depths is not None:
            if depths[k] is not None:
                seen_at[_style(ln, body)].append((depths[k], ln.page))
        elif re.fullmatch(r"\d+(?:\.\d+)*\.?", num):
            seen_at[_style(ln, body)].append((num.rstrip(".").count(".") + 1, ln.page))
    known: dict[Style, int] = {}
    mixed: set[Style] = set()
    for s, seen in seen_at.items():
        ds = [d for d, _ in seen]
        if len(ds) >= 2 and len({p for _, p in seen}) >= 2:
            top = min(set(ds), key=lambda d: (-ds.count(d), d))
            known[s] = top
            if 4 * ds.count(top) < 3 * len(ds):
                mixed.add(s)
    if 1 not in known.values():
        known = {}
    return known, mixed


_ROMAN = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100}


# Lettered numbers ("B.3") take places after every plain number: letter A is LETTER_BASE.
LETTER_BASE = 10_000
APPENDIX_LETTER = re.compile(r"(?:appendix|annex)\s+([A-Z])\.?:?$", re.I)


def _number_path(num: str) -> tuple[int, ...] | None:
    """A heading's place in the running numbers from its numbering alone: (3, 2) for "3.2", (LETTER_BASE + 1, 3) for
    the lettered "B.3" (an appendix's numbers, after the body's), None for any other numbering. A colon closing the number
    ("2.1.4:") is read past."""
    num = num.rstrip(":")
    if SECTION_NUMBER_ONLY.fullmatch(num):
        return tuple(int(x) for x in num.rstrip(".").split("."))
    if LETTERED.fullmatch(num):
        head, *rest = num.rstrip(".").split(".")
        return (LETTER_BASE + ord(head.upper()) - ord("A"), *(int(x) for x in rest))
    return None


def _label_number(num: str) -> tuple[str, int] | None:
    """("chapter", 3) for a heading numbered "Chapter 3" or "CHAPTER III"; None for any other numbering and for
    annexes, schedules and appendices, which stand outside a document's running section numbers."""
    m = STRUCTURE_LABEL.match(num)
    if not m or m.group("kind").lower().rstrip(".") in TOP_KINDS or m.group("kind").startswith("§"):
        return None
    n = m.group("n").lower()
    if n.isdigit():
        return m.group("kind").lower().rstrip("."), int(n)
    if len(n) == 1 and n not in _ROMAN:
        return None
    vals = [_ROMAN[ch] for ch in n]
    return m.group("kind").lower().rstrip("."), sum(-v if v < nxt else v for v, nxt in zip(vals, [*vals[1:], 0], strict=True))


def _carries_on(prev: tuple[int, ...], nxt: tuple[int, ...], skip: int = 1) -> int:
    """How many levels of numbered sections stay open from the section numbered `prev` to the one numbered `nxt`,
    when `nxt` carries the same numbering on inside the same top-level section: 2 from 3.2.1 to 3.2.2 (3 and 3.2
    stay open), 1 from 3.1.2 to 3.2 and from 3 to 3.1. 0 when it does not (a new top-level number, a number
    that goes back, or one that skips more than `skip` numbers: one missed heading is allowed for)."""
    k = len(nxt) - 1
    if k < 1 or k > len(prev) or nxt[:k] != prev[:k]:
        return 0
    if k == len(prev):
        return k if nxt[k] <= 1 + skip else 0
    return k if 1 <= nxt[k] - prev[k] <= 1 + skip else 0


def _numbering_spine(nums: list[str], sizes: list[float] | None = None) -> list[tuple[int, ...] | None]:
    """Each heading's place in the document's running section numbers, or None when it has none.

    A multi-level number ("3.2", "3.2.1") is its own place. A single number ("3") is one too, unless the
    multi-level numbers before and after it run on inside one top-level section (`_carries_on`: "1." between 1.2
    and 1.3, a numbered list item or a line number of a listing): that section is still open, so the single
    number is not the document's next top-level section. Given the headings' type `sizes`, the open section's
    number plus one stands when it is set no smaller than the multi-level numbers around it: it may be the
    next section read out of order (two columns), where a list item is set smaller. A labeled heading ("Chapter 3") takes the place (3,)
    when the multi-level numbers under it start with its number ("3.1"), provided the document's headings of
    that kind do so twice or more and at least half of the times a multi-level number follows them: the label
    is then the numbering's top level. A lettered number ("B.3", an appendix's) has its place after the plain ones
    (`_number_path`), and "Appendix B" takes the place of its letter on the same terms as a labeled heading."""
    paths: list[tuple[int, ...] | None] = []
    for num in nums:
        paths.append(_number_path(num))
    deep = [i for i, p in enumerate(paths) if p is not None and len(p) >= 2]
    labels = {i: lab for i, num in enumerate(nums) if paths[i] is None and (lab := _label_number(num))}
    checked: dict[str, list[tuple[int, bool]]] = defaultdict(list)
    for i, (kind, n) in labels.items():
        for j in range(i + 1, len(nums)):
            if j in labels and labels[j][0] == kind:
                break
            if paths[j] is not None and len(paths[j]) >= 2:
                checked[kind].append((i, paths[j][0] == n))
                break
    for seen in checked.values():
        good = [i for i, ok in seen if ok]
        if len(good) >= 2 and 2 * len(good) >= len(seen):
            for i in good:
                paths[i] = (labels[i][1],)
    # Likewise "Appendix B" takes the place (LETTER_BASE + 1,) when the lettered numbers under it start with its letter.
    letters = {i: LETTER_BASE + ord(m.group(1).upper()) - ord("A") for i, num in enumerate(nums)
               if paths[i] is None and (m := APPENDIX_LETTER.match(num.strip()))}
    seen_letters: list[tuple[int, bool]] = []
    for i, code in letters.items():
        nxt = next((j for j in range(i + 1, len(nums)) if j in letters or (paths[j] is not None and len(paths[j]) >= 2)),
                   None)
        if nxt is not None and nxt not in letters:
            seen_letters.append((i, paths[nxt][0] == code))
    good = [i for i, ok in seen_letters if ok]
    if len(good) >= 2 and 2 * len(good) >= len(seen_letters):
        for i in good:
            paths[i] = (letters[i],)
    out = list(paths)
    for i, p in enumerate(paths):
        if p is None or len(p) != 1:
            continue
        at = bisect_left(deep, i)
        if not (0 < at < len(deep) and _carries_on(paths[deep[at - 1]], paths[deep[at]])):
            continue
        before, after = deep[at - 1], deep[at]
        if sizes is not None and p[0] == paths[after][0] + 1 and sizes[i] >= max(sizes[before], sizes[after]) - 0.5:
            continue  # "5 Conclusions" read between 4.1 and 4.3
        out[i] = None
    return out


def _keep_sections_open(levels: list[int], spine: list[tuple[int, ...] | None], fixed: set[int],
                        unsure: set[int] = frozenset()) -> None:
    """A heading cannot close a numbered section that the next numbered heading shows to be still open.

    Between two headings of the running numbers of which the second carries the first's numbering on
    (`_carries_on`: 3.2.1 and 3.2.2 leave 3 and 3.2 open), a heading whose level would close one of the open
    sections (an unnumbered heading in a style ranked with the chapters, a numbered list item) goes under the
    first of the two instead, one level below it, provided the open section has a numbered heading of its own
    (3.2 before 3.2.1 and 3.2.2). So does a heading there whose style says little about its
    level (`unsure`: a style that numbered headings of several depths share), unless a number is skipped between
    the two. The headings between the two keep
    their order of levels, so a smaller heading after it stays below it. Levels change in place; the headings
    in `fixed` are left alone."""
    idx = [i for i, p in enumerate(spine) if p is not None]
    seen: set[tuple[int, ...]] = set()
    for a, b in zip(idx, idx[1:], strict=False):
        seen.add(spine[a])
        # The two numbered headings' own levels must agree with their numbers (they do when the numbering
        # depth set them; labels may have set them otherwise). And the open section must have a heading of
        # its own: "26.1" and "26.2" with no "26" above them are a statute's inserted sections or a
        # regulation's "part.section" numbers, flat numbers that a group heading may well stand between.
        if (not _carries_on(spine[a], spine[b]) or levels[b] - levels[a] != len(spine[b]) - len(spine[a])
                or spine[b][:-1] not in seen):
            continue
        still_open = levels[b] - 1
        gap = [i for i in range(a + 1, b) if i not in fixed]
        # Where a number is skipped (4.5.2 then 4.5.4), a heading in between may be the skipped section with its
        # number unread: its style still counts.
        moves = [i for i in gap if levels[i] <= still_open or (i in unsure and _carries_on(spine[a], spine[b], skip=0))]
        if not moves:
            continue
        low = min(levels[i] for i in moves)
        order = sorted({levels[i] for i in gap if levels[i] >= low})
        for i in gap:
            if levels[i] >= low:
                levels[i] = max(levels[i], levels[a] + 1 + order.index(levels[i]))


def _running_levels(heads: list[tuple[Line, str, str]], body: float, fixed: set[int]) -> list[int]:
    """Levels from the document's running section numbers and its heading styles, for a document whose labels
    do not set them (`_label_levels`). `heads`: (first line, numbering, text) per heading; `fixed`: indexes of
    headings that take no part (the abstract).

    A heading on the running numbers (`_numbering_spine`) takes its numbering depth; every other heading takes
    its style's level (`_style_levels`, from the depths of the numbered headings set in each style). Last, no
    heading closes a numbered section that is still open (`_keep_sections_open`), except one set exactly like
    the numbered heading before it."""
    # A label read as part of the title ("CHAPTER 3 METHODS" with no numbering of its own) counts as the numbering.
    nums = [num or (text.partition("\n")[0] if _label_number(text) else "") for _, num, text in heads]
    spine = _numbering_spine(nums, [ln.size for ln, _, _ in heads])
    live = [k for k in range(len(heads)) if k not in fixed]
    pairs = [(heads[k][0], heads[k][1]) for k in live]
    known, mixed = _known_depths(pairs, body, [len(spine[k]) if spine[k] else None for k in live])
    style_level = _levels_from_outline({_style(ln, body) for ln, _ in pairs}, known)
    levels = [len(p) if p else style_level.get(_style(ln, body), 1) for (ln, _, _), p in zip(heads, spine, strict=True)]
    unsure = {k for k in live if spine[k] is None and not heads[k][1] and _style(heads[k][0], body) in mixed}
    # A heading set exactly like the numbered heading before it, in a style that stands for one depth, is that
    # heading's sibling as its type says ("Acknowledgements" and "Appendix" after "4 Discussion", before an
    # appendix numbered 4.1): it keeps its level.
    beside, last = set(), None
    for k in live:
        if spine[k] is not None:
            last = _style(heads[k][0], body)
        elif last is not None and last not in mixed and _style(heads[k][0], body) == last:
            beside.add(k)
    _keep_sections_open(levels, spine, fixed | beside, unsure)
    return levels


def _title_line(cands: list[tuple[Line, str, str]]) -> int | None:
    """Index of the document's own title among the candidates, as `pipeline.mark_doc_title` will flag it:
    the first, on page 1, unnumbered, and set at least 1 pt larger than every other candidate."""
    if len(cands) < 2 or cands[0][0].page != 1 or cands[0][1]:
        return None
    return 0 if cands[0][0].size >= max(ln.size for ln, _, _ in cands[1:]) + 1.0 else None


def _next_line(ext: Extraction, ln: Line, side: set[int]) -> Line | None:
    """The line after `ln` in reading order, past the side notes."""
    j = ln.i + 1
    while j < len(ext.lines) and j in side:
        j += 1
    return ext.lines[j] if j < len(ext.lines) else None


def _last_of(ext: Extraction, first: Line, text: str, side: set[int]) -> Line:
    """The last line of a heading joined by `_merge_wrapped` (first line `first`, its lines joined by "\\n")."""
    ln, need = first, text.count("\n")
    while need and (nx := _next_line(ext, ln, side)) is not None:
        ln, need = nx, need - 1
    return ln


def _word_forms(ext: Extraction) -> tuple[dict[str, int], dict[str, int]]:
    """How often each word (lower case) and each hyphenated compound printed within a line ("self-contained") occurs in the
    document's text."""

    def make(ext: Extraction) -> tuple[dict[str, int], dict[str, int]]:
        words: dict[str, int] = defaultdict(int)
        compounds: dict[str, int] = defaultdict(int)
        for ln in ext.lines:
            for w in re.findall(r"[^\W\d_]+", ln.text):
                words[w.lower()] += 1
            for c in re.findall(r"[^\W\d_]+-[^\W\d_]+", ln.text):
                compounds[c.lower()] += 1
        return words, compounds

    return ext.derived("word_forms", make)


def _join_lines(ext: Extraction, parts: list[str]) -> str:
    """The lines of a title joined with spaces, except across a word broken at the end of a line: "Administra-" / "tive"
    becomes "Administrative", and a soft hyphen always goes. A hyphen that belongs to a compound ("self-" / "contained")
    stays, joined without a space. Which one a hyphen is, the document says: the form it prints more often within its
    lines ("self-contained" or "selfcontained"); when it prints neither, a hyphen before a lower-case word is a break."""
    out = ""
    for part in parts:
        part = part.strip()
        if not out or not part:
            out = f"{out} {part}".strip()
            continue
        if out.endswith("\u00ad"):
            out = out[:-1] + part
            continue
        a = re.search(r"([^\W\d_]+)-$", out)
        b = re.match(r"[^\W\d_]+", part)
        if a is None or b is None:
            out = f"{out} {part}"
            continue
        words, compounds = _word_forms(ext)
        joined = words.get((a.group(1) + b.group(0)).lower(), 0)
        compound = compounds.get(f"{a.group(1)}-{b.group(0)}".lower(), 0)
        broken = joined > compound or (joined == compound == 0 and b.group(0)[:1].islower())
        out = (out[:-1] if broken else out) + part
    return out


def _goes_on(a: Line, b: Line) -> bool:
    """`b` is the next line of `a`'s text block: same page, about `a`'s size, set right under it."""
    return b.page == a.page and abs(b.size - a.size) <= 0.5 and 0.5 * a.size < a.y0 - b.y0 <= WRAP_LEADING * max(a.size, 1.0)


def _runs_to_margin(ext: Extraction, ln: Line, nx: Line, stop: set[int], side: set[int]) -> bool:
    """`ln` is a full line of its paragraph: it reaches the paragraph's right edge (the furthest right of the up to
    three lines under it, `nx` first) within two font sizes, as a line that runs on does. A heading alone on its
    line ("Background. Related work" over its paragraph) stops short of it."""
    right, cur, k = nx.x1, nx, 1
    while k < 3 and (b := _next_line(ext, cur, side)) is not None and b.i not in stop and _goes_on(cur, b):
        right, cur, k = max(right, b.x1), b, k + 1
    return ln.x1 >= right - 2.0 * max(ln.size, 1.0)


def _wordy(text: str) -> bool:
    """A line that can end a title: three letters or more, or a short word alone ("AI", "of", "US", "Go"), not
    maths or a table's unit ("k 1", "(ms)")."""
    return sum(c.isalpha() for c in text) >= 3 or bool(re.fullmatch(r"[^\W\d_]{2}[.?!]?", text))


def _finish_title(ext: Extraction, last: Line, title: str, stop: set[int], side: set[int], body: float,
                  height: int = 1) -> str:
    """A heading's title (its last line `last`) cut where a run-in heading's paragraph starts, or completed with
    the lines its title wraps onto.

    Run-in: on its last line the title runs on into the paragraph after its first sentence end (`titles.run_in_end`:
    "Xibor rates, OIS rates and spot multiplicative spreads. The underlying quantities of"), the line goes on into a
    line of body weight right under it, and it reaches the paragraph's right edge (`_runs_to_margin`): the title is
    cut before that sentence end. A title whose line ends
    at the sentence, or that stops at a line in another style, is not cut ("Experiment and theory. A comparison"
    alone on its line).

    Wrapped: a title (`height` lines so far) that has not ended (no closing ".", "?" or "!") takes the lines set right under it in its
    size, weight and slant (at most `WRAPPED_MAX` lines in all), even when Free does not read them as heading
    lines ("Both bounds of price of anarchy; the retailer is the leader" / "in pull serial supply chain"). It stops
    at a line in body type (body size, regular, upright), at a numbered line or a caption, at a line in `stop`
    (another heading), at a line much wider than the title's last line ("Abstract" over its first paragraph) or with
    fewer than three letters (maths, a table's unit), and it
    takes nothing when the lines in its style run on past that limit (a paragraph set in the heading's style) or
    when the title is a theorem's run-in label ("Lemma 2. Suppose that ...") or has fewer letters than other
    characters (`_few_letters`)."""
    nx = _next_line(ext, last, side)
    # Where the last line's text starts in the title (a one-line title is all its last line).
    line_start = 0 if height == 1 else title.rfind(last.text.strip()[:20]) if last.text.strip() else -1
    if nx is not None and nx.i not in stop and not nx.bold and _goes_on(last, nx) and line_start >= 0 \
            and _runs_to_margin(ext, last, nx, stop, side):
        cut = run_in_end(title, line_start)
        if cut is not None:
            return title[:cut].rstrip()
    if (title.rstrip().endswith((".", "?", "!")) or THEOREM.match(title) or _few_letters(title, None)
            or not title.rstrip().endswith(last.text.strip()[-12:])):
        # Ended; a theorem's run-in label (the statement after it is no title); maths or a table cell; or cut
        # short on its line.
        return title

    def body_type(ln: Line) -> bool:
        return abs(ln.size - body) <= 0.5 and not ln.bold and not ln.italic

    def same_style(a: Line, b: Line) -> bool:
        return abs(b.size - a.size) <= 0.1 and b.bold == a.bold and b.italic == a.italic and _goes_on(a, b)

    def wider(b: Line) -> bool:  # a title's next line is no wider than its line before ("Abstract" over a paragraph)
        return (b.x1 - b.x0) > 1.3 * (last.x1 - last.x0) + last.size

    if _plain_type(ext):
        # A document in one type: the title's wrapped lines are told from the paragraph by the space after them.
        more = _plain_continuation(ext, last, furniture_of(ext) | side, stop, WRAPPED_MAX - height)
        return _join_lines(ext, [title, *(ln.text for ln in more)]) if more else title
    if body_type(last):
        return title
    def own_line(ln: Line) -> bool:  # a line that is not part of a title before it
        text = ln.text.strip()
        return (ln.i in stop or not _wordy(text) or wider(ln) or bool(NUMBERING.match(text) or CAPTION.match(text)))

    taken, cur = [], last
    room = WRAPPED_MAX - height
    while (nx := _next_line(ext, cur, side)) is not None and same_style(cur, nx) and not own_line(nx):
        if len(taken) >= room:
            return title  # the style runs on: a paragraph set in the heading's style, not a wrapped title
        taken.append(nx)
        cur = nx
        if nx.text.strip().endswith((".", "?", "!")):
            break
    if not taken:
        return title
    return _join_lines(ext, [title, *(ln.text for ln in taken)])


def _heading_parts(ext: Extraction, ln: Line, num: str, text: str, side: set[int], body: float) -> tuple[str, str, str]:
    """A merged heading (`_merge_wrapped`: first line `ln`, numbering `num`, its lines joined by "\\n") as Free
    reports it: (number, title without the number, the heading as printed for the start marker)."""
    title = _join_lines(ext, text.split("\n"))
    marker = _printed(ext, ln, text, side)
    first, _, rest = text.partition("\n")
    if num and rest and _label_text(first) == num:
        title = _join_lines(ext, rest.split("\n"))  # "T e i l 1" / "Gemeinsame Bestimmungen"
    elif num and title.startswith(num):
        title = title[len(num):].strip()
    if ABSTRACT_RUNIN.match(title):
        title = re.match(r"\W*(\w+)", title).group(1)  # "Abstract", as printed
    if not num and (m := SECTION_SIGN.match(title)):
        num, title = m.group("num"), title[m.end():].strip()  # "§ 4.12 Calibration intervals."
    last = ext.lines[ln.i + text.count("\n")]
    if (not num and _style(ln, body) == (0.0, False) and _style(last, body) == (0.0, False)
            and not LABEL_ONLY.match(_label_text(title))):
        # A schedule paragraph's own title takes the paragraph's number, printed at the margin
        # under it; the levels above were set without it. A heading that is a label with its own
        # number ("Section 12") does not: the number under it is its first paragraph's.
        num = _paragraph_number(ext, last, _neighbours(ext, last)[2]) or ""
        title = AMENDMENT_MARK.sub("", title)  # "[F64Sample Widgets ..." as the reader sees it
    return num, title, marker


def _shown_title(ext: Extraction, ln: Line, text: str, title: str, stop: set[int], side: set[int], body: float) -> str:
    """The title of a merged heading (first line `ln`, its lines `text` joined by "\\n", its title as
    `_heading_parts` reads it) as the result shows it (`_finish_title`; `stop`: the lines that open headings). A bare
    label on a line of its own above the title ("APPENDIX B" over a title of three lines) is not one of the title's
    lines."""
    if not title:
        return title
    first, _, rest = text.partition("\n")
    height = text.count("\n") + (0 if rest and LABEL_ONLY.match(_label_text(first)) else 1)
    return _finish_title(ext, _last_of(ext, ln, text, side), title, stop, side, body, height)


def headings_at(ext: Extraction, starts: list[int]) -> dict[int, tuple[int, str, str, str, str]]:
    """Free's reading of the headings that open on the lines `starts` (a model's section starts): {line: (the
    heading's first line, number, title, the heading as printed, the title as the result shows it)}.

    A line's number is split off its title as Free splits it, and the heading takes the lines Free joins with it
    (`_merge_wrapped`): a title that wraps onto Free's next heading line in its style, a bare label ("CHAPTER 4",
    "PART 2") with the title line under it, a number split off its title. A bare number on its own line ("1" over
    "Introduction" in a thesis) takes the line under it as its title, and a title line whose bare number sits
    before it on its baseline ("4" | "Section 3: ...") starts at the number, as Free reads a bookmark that names
    the title line. A heading never takes a line another start opens on, nor a line Free does not count as
    heading-like (body text after a heading in body type). Free's titles are kept otherwise, except that a label
    or number left in one ("CHAPTER 1 INTRODUCTION", "A.2.1. Update Test Vector") becomes the number.

    The title shown in the result (`_finish_title`) is cut where a run-in heading's paragraph starts on its line, or
    completed with the lines a wrapped title goes on to in its style, though Free does not count them as heading
    lines; the title the pipeline's checks read stays Free's."""
    lines = ext.lines
    side = side_notes(ext)
    free = dict((ln.i, num) for ln, num in candidates(ext))
    hints, body = hints_of(ext), ext.body_size()
    opens = set(starts)
    stop = opens | set(free)  # lines that open a heading of their own: no title takes them

    def bare(ln: Line) -> bool:  # a section number alone ("1", "4.2"), not an index letter ("A")
        return bool(NUMBER_ALONE.match(ln.text.strip())) and any(c.isdigit() for c in ln.text)

    def after(j: int) -> int:
        while j < len(lines) and j in side:
            j += 1
        return j

    def read(i: int, own: set[int], title_line: bool = False) -> tuple[int, str, str, str, str]:
        ln = lines[i]
        m = NUMBERING.match(ln.text)
        num = free.get(i, ln.text.strip() if split_number(ext, ln) else m.group("num").strip() if m else "")
        group = [(ln, num)]
        joins_next = split_number(ext, ln) or bool(LABEL_ONLY.match(_label_text(ln.text)))
        j = after(i + 1)
        while j < len(lines) and len(group) <= WRAPPED_MAX:
            if (j in opens and j not in own) or not (j in free or j in own or (joins_next and len(group) == 1)):
                break
            group.append((lines[j], free.get(j, "")))
            j = after(j + 1)
        first, gnum, text = _merge_wrapped(group, hints, side, ext)[0]
        num, title, printed = _heading_parts(ext, first, gnum, text, side, body)
        if "\n" not in text and bare(first) and not title_line:
            nxt = after(i + 1)
            if nxt < len(lines) and lines[nxt].page == first.page and (nxt not in opens or nxt in own):
                _, n2, t2, p2, s2 = read(nxt, own, True)
                return i, text.strip(), f"{n2} {t2}".strip(), f"{text.strip()} {p2}", f"{n2} {s2}".strip()
        if not num:
            head_line, _, rest_lines = text.partition("\n")
            head, _, rest = title.partition(" ")
            if rest_lines and LABEL_ONLY.match(_label_text(head_line)):
                num, title = _label_text(head_line), rest_lines.replace("\n", " ")
            elif rest and NUMBER_ALONE.match(head) and re.search(r"[\d.]", head):
                num, title = head, rest.strip()
        return i, num, title, printed, _shown_title(ext, first, text, title, stop, side, body)

    out: dict[int, tuple[int, str, str, str, str]] = {}
    for i in sorted(opens):
        if not 0 <= i < len(lines):
            continue
        ln, prev = lines[i], lines[i - 1] if i else None
        if (prev is not None and i - 1 not in opens and prev.page == ln.page and not bare(ln)
                and (split_number(ext, prev) or bare(prev) and abs(prev.y0 - ln.y0) <= 0.3 * max(ln.size, 1.0))):
            out[i] = read(i - 1, {i})
        else:
            out[i] = read(i, {i})
    return out


def _printed_beyond(ext: Extraction, a: Anchored, stop: set[int], side: set[int], body: float) -> str | None:
    """The title printed at an outline entry's line, as Free shows a heading's title (`_finish_title`: a run-in cut, a
    wrapped title completed), when it starts with the entry's own title and goes on beyond it: a contents entry cut
    short or wrapped, or a heading that prints more than its entry ("Option Negotiation" listed, "Option Negotiation:
    Reference Manual, pp. 2-3" printed). None otherwise: the entry's title stands."""
    ln = ext.lines[a.line]
    text = ln.text.strip()
    m = NUMBERING.match(text)
    title = text[m.end():].strip() if m else text
    want = canon(a.title)
    if not want or not title:
        return None
    shown = _finish_title(ext, ln, title, stop, side, body)
    got = canon(shown)
    return shown if got.startswith(want) and len(got) > len(want) else None


def _read_first_label(ext: Extraction, ln: Line, text: str) -> Line | None:
    """The label line of a heading joined from a title read before its label (`_merge_wrapped`: the label's text
    first, the title's lines after it, first line `ln` the title's), or None for any other heading."""
    first = text.partition("\n")[0]
    j = ln.i + text.count("\n")
    if first == ln.text or j >= len(ext.lines) or ext.lines[j].text != first or not LABEL_ONLY.match(_label_text(first)):
        return None
    return ext.lines[j]


# A running head that repeats a heading (`running_heads`): set no more than this much over the body size (as
# `structure._zone_heads` asks of a running head), and at least this much smaller than the heading it repeats.
RUNNING_HEAD_OVER_BODY = 1.0
RUNNING_HEAD_SMALLER = 1.0
PROSE_MIN_WORDS = 8  # a line of running text, for where the text block begins


def _text_tops(ext: Extraction) -> dict[int, float]:
    """Where the text block begins, per page height (in whole points): the top of the highest line of running text
    (body size, regular weight, `PROSE_MIN_WORDS` words or more, furniture aside) on any page of that height, measured
    from the page's bottom edge."""

    def make(ext: Extraction) -> dict[int, float]:
        body, furniture = ext.body_size(), furniture_of(ext)
        pages = {p.n: p for p in ext.pages}
        out: dict[int, float] = {}
        for ln in ext.lines:
            pg = pages.get(ln.page)
            if (pg is None or ln.i in furniture or ln.bold or abs(ln.size - body) > 0.5
                    or len(ln.text.split()) < PROSE_MIN_WORDS):
                continue
            h = round(pg.height)
            out[h] = max(out.get(h, 0.0), ln.y1 - pg.origin_y)
        return out

    return ext.derived("text_tops", make)


def running_heads(sections: list[dict], ext: Extraction) -> set[int]:
    """Indexes of the resolved sections that are running heads repeating a heading of the document.

    Such a section's heading is one line that is the first text on its page (no line above it, furniture aside) and
    stands above the text block (its bottom edge above the top of the highest line of running text on any page of
    that size, `_text_tops`), set no more than `RUNNING_HEAD_OVER_BODY` over the body size, and its number and title
    (case and punctuation aside) are those of another section whose heading is set at least `RUNNING_HEAD_SMALLER`
    larger: "4.2 Results on held-out data" in small italics over the pages under the 14 pt heading, a bold 11 pt
    "2 Routine maintenance" over every page of the chapter. And its type (size, weight, slant) is a running
    head's alone: no section set in it starts further down a page. Numbered or bold, such a line passes the
    furniture rules when it heads only a page or two, alternate pages, or sits below the margin zone.

    A heading that comes back in its own size (a subheading used under every chapter), a heading in a type that
    also heads sections inside pages ("Installation" a second time, where a page happens to break), a heading at the
    top of the text block, the document's title and a line a Docling document labels as a heading are not running
    heads. A Docling document without pages has no running heads to find: none is."""
    lines, body, furniture = ext.lines, ext.body_size(), furniture_of(ext)
    if not lines:
        return set()
    hints = hints_of(ext)
    if hints is not None and hints.no_pages:
        return set()
    pages = {p.n: p for p in ext.pages}
    tops = _text_tops(ext)
    highest: dict[int, float] = {}  # page -> the bottom edge of its highest line
    for o in lines:
        if o.i not in furniture and re.search(r"[^\W_]", o.text):
            highest[o.page] = max(highest.get(o.page, o.y0), o.y0)

    def key(sec: dict) -> str:
        return canon(f"{sec.get('number') or ''} {sec.get('title') or ''}")

    def kind(ln: Line) -> tuple[float, bool, bool]:
        return round(ln.size, 1), ln.bold, ln.italic

    largest: dict[str, float] = {}  # a heading's number and title -> the largest size a section sets it in
    inside: set[tuple[float, bool, bool]] = set()  # the types of headings that start below the top of a page
    for sec in sections:
        if "front_matter" in sec["flags"]:
            continue
        ln = lines[sec["first_line"]]
        largest[key(sec)] = max(largest.get(key(sec), 0.0), ln.size)
        if ln.y1 < highest.get(ln.page, ln.y0):
            inside.add(kind(ln))
    out = set()
    for k, sec in enumerate(sections):
        ln = lines[sec["first_line"]]
        pg = pages.get(ln.page)
        if (pg is None or "front_matter" in sec["flags"] or "doc_title" in sec["flags"]
                or ln.size > body + RUNNING_HEAD_OVER_BODY or ln.y1 < highest.get(ln.page, ln.y0)
                or kind(ln) in inside or (hints is not None and ln.i in hints.headers)):
            continue
        top = tops.get(round(pg.height))
        name = key(sec)
        if (top is not None and ln.y0 - pg.origin_y >= top and len(name) >= 4 and canon(ln.text) == name
                and largest[name] >= ln.size + RUNNING_HEAD_SMALLER):
            out.add(k)
    return out


def _same_heading(a: dict, b: dict) -> bool:
    """Two sections carry one heading's words: the same title (case and punctuation aside) and the same number, the
    number's label aside ("Chapter 4: Field checks" and "4 Field checks"; `structure.number_parts`)."""
    if canon(a.get("title") or "") != canon(b.get("title") or ""):
        return False
    x, y = a.get("number") or "", b.get("number") or ""
    return canon(x) == canon(y) or (bool(number_parts(x)) and number_parts(x) == number_parts(y))


HEAD_COPY_MIN = 4  # letters and digits in the words of a heading that a running head can copy
# Where running text starts (`_block_tops`): the height that the text of at least this many pages reaches, and of
# more than this share of the pages that have running text.
BLOCK_TOP_PAGES = 3
BLOCK_TOP_SHARE = 0.05


def _block_tops(ext: Extraction) -> dict[int, float]:
    """Where the text block begins, per page height (in whole points), measured from the page's bottom edge: the top
    of the highest line of running text (as `_text_tops` reads it) is taken page by page, and the block begins at the
    height that `BLOCK_TOP_PAGES` pages reach (or more than `BLOCK_TOP_SHARE` of the pages with running text, when
    that is more pages). One long line above the text on a single page (a running head of eight words) does not move it, as it
    moves `_text_tops`. A page height with fewer such pages has no entry."""

    def make(ext: Extraction) -> dict[int, float]:
        body, furniture = ext.body_size(), furniture_of(ext)
        pages = {p.n: p for p in ext.pages}
        first: dict[int, float] = {}  # page -> the top of its highest line of running text
        for ln in ext.lines:
            pg = pages.get(ln.page)
            if (pg is None or ln.i in furniture or ln.bold or abs(ln.size - body) > 0.5
                    or len(ln.text.split()) < PROSE_MIN_WORDS):
                continue
            first[ln.page] = max(first.get(ln.page, 0.0), ln.y1 - pg.origin_y)
        by_height: dict[int, list[float]] = defaultdict(list)
        for n, y in first.items():
            by_height[round(pages[n].height)].append(y)
        out: dict[int, float] = {}
        for h, ys in by_height.items():
            k = max(BLOCK_TOP_PAGES, int(len(ys) * BLOCK_TOP_SHARE) + 1)
            if len(ys) >= k:
                out[h] = sorted(ys, reverse=True)[k - 1]
        return out

    return ext.derived("block_tops", make)


def copied_heads(sections: list[dict], ext: Extraction) -> set[int]:
    """Indexes of the resolved sections that are a running head printed on a single page (`head_sources`)."""
    return set(head_sources(sections, ext))


def head_sources(sections: list[dict], ext: Extraction) -> dict[int, int | None]:
    """The resolved sections that are a running head printed on a single page, which the rules for repeated lines
    cannot see and `running_heads` misses when its measure of the text block is off: index -> the index of the
    section whose heading it copies: the latest one before it with the same words that is not such a head itself,
    when the head is set plainer than it; None when there is none, or when the head is not plainer than that latest
    one and is a head only by an older one (a line in a contents list, say).

    Such a section's heading is one line that is the first text on its page (no line above it, furniture aside) and
    stands above the text block, where the block begins at the height running text reaches on several pages
    (`_block_tops`), not at the single highest line. Its words are those of a section that starts on an earlier page
    (`_same_heading`: the same title, and the same number whatever its label), and it is set plainer than that
    section's heading: not bold, not larger, and either smaller or without the heading's bold. "Chapter 4: Field
    checks" in body type over the third page of the chapter headed "4 Field checks" in large bold.

    A bold line, a line in the type of the heading it repeats (a title that comes back on a divider page), a line
    inside the text block, the document's title, the front matter and a line a Docling document labels as a heading
    are never such a line."""
    lines, furniture, hints = ext.lines, furniture_of(ext), hints_of(ext)
    if not lines:
        return {}
    pages = {p.n: p for p in ext.pages}
    tops = _block_tops(ext)
    highest: dict[int, float] = {}  # page -> the bottom edge of its highest line
    for o in lines:
        if o.i not in furniture and re.search(r"[^\W_]", o.text):
            highest[o.page] = max(highest.get(o.page, o.y0), o.y0)

    def plainer(ln: Line, head: Line) -> bool:
        a, b = round(ln.size, 1), round(head.size, 1)
        return not ln.bold and a <= b and (a < b or head.bold)

    earlier: dict[str, list[int]] = defaultdict(list)  # a title's words -> the sections before this one that carry it
    out: dict[int, int | None] = {}
    for k, sec in enumerate(sections):
        if "front_matter" in sec["flags"]:
            continue
        ln = lines[sec["first_line"]]
        pg = pages.get(ln.page)
        title = canon(sec.get("title") or "")
        top = tops.get(round(pg.height)) if pg is not None else None
        if (top is not None and "doc_title" not in sec["flags"] and ln.y1 >= highest.get(ln.page, ln.y0)
                and ln.y0 - pg.origin_y >= top and not (hints is not None and ln.i in hints.headers)
                and len(canon(f"{sec.get('number') or ''} {sec.get('title') or ''}")) >= HEAD_COPY_MIN):
            found, latest, source = False, False, None
            for j in reversed(earlier[title]):  # the latest first; a head that copies another head is passed over
                head = lines[sections[j]["first_line"]]
                if head.page >= ln.page or not _same_heading(sec, sections[j]):
                    continue
                near = plainer(ln, head)
                found = found or near
                if j not in out and not latest:  # only the latest section with these words can be the source
                    latest, source = True, (j if near else None)
                if found and latest:
                    break
            if found:
                out[k] = source
        earlier[title].append(k)
    return out


def reopened_levels(sections: list[dict], ext: Extraction, sources: dict[int, int | None],
                    drop: set[int]) -> dict[int, int]:
    """New levels for sections that a dropped single-page running head shows to be inside the section it copies:
    index -> level.

    A running head that copies a heading says that heading's section is still open on the head's page. Where the
    head held sections of its own (they followed it at deeper levels), dropping it hands them to the nearest earlier
    section at a higher level. When a section between the copied heading and the head sits at the copied heading's
    level or above, it would take them, though the head says the copied section has not ended there: such a section
    (a line of code set in bold, another running head) is put inside the copied section, one level under the
    sections the head held, so they go to the copied section and it stands in the one it is printed in. A section
    whose number is not part of the copied heading's numbering ("7.5" between "7.4" and a head "7.4"), one set
    larger than the copied heading, one set in the copied heading's own type (its size within half a point and its
    weight: a sibling heading, which numbers cannot show in a document without them), the document's title or the
    front matter means the head's word cannot be trusted there, and nothing is changed for that head. Every other
    section keeps its level."""
    lines = ext.lines
    parent: list[int | None] = []
    open_: list[tuple[int, int]] = []
    for k, sec in enumerate(sections):  # the enclosing sections, read from the levels as the result reads them
        if {"front_matter", "doc_title"} & set(sec["flags"]):
            parent.append(None)
            continue
        open_ = [p for p in open_ if p[0] < sec["level"]]
        parent.append(open_[-1][1] if open_ else None)
        open_.append((sec["level"], k))
    out: dict[int, int] = {}
    for d, src in sources.items():
        if src is None or src in drop or d not in drop:
            continue
        held = [k for k in range(d + 1, len(sections)) if parent[k] == d and k not in drop]
        top = sections[src]["level"]
        if not held or min(sections[k]["level"] for k in held) <= top:
            continue
        inner = min(sections[k]["level"] for k in held) + 1
        numbers = number_parts(sections[src].get("number") or "")
        copied = lines[sections[src]["first_line"]]
        closing = [k for k in range(src + 1, d) if k not in drop and sections[k]["level"] <= top]
        if any({"front_matter", "doc_title"} & set(sections[k]["flags"])
               or lines[sections[k]["first_line"]].size > copied.size + 0.5
               or _set_alike(lines[sections[k]["first_line"]], copied)
               or not _within(number_parts(sections[k].get("number") or ""), numbers) for k in closing):
            continue
        for k in closing:
            out[k] = max(out.get(k, 0), inner)
    return out


def _set_alike(a: Line, b: Line) -> bool:
    """Two lines set in one type, as far as a heading's rank goes: the same size, within half a point, and the same
    weight."""
    return abs(a.size - b.size) <= 0.5 and a.bold == b.bold


def _within(parts: list[str], of: list[str]) -> bool:
    """A section number that belongs to the numbering of `of`: none, `of` or a number above it ("7" or "7.4" for
    "7.4"), or a number under it ("7.4.2"). Under a heading without a number, only no number."""
    if not of:
        return not parts
    n = min(len(parts), len(of))
    return parts[:n] == of[:n]


OUTLINE_DEPTH_SHARE = 0.8  # of the outline's dotted-numbered entries that must agree on how deep a number sits


def _takes_in(r: RawSection, line: Line) -> bool:
    """The heading `r`, as typography read it, takes in `line`: its label, its number or a first line stands above."""
    text = canon(line.text)
    return bool(text) and any(f" {text} " in f" {canon(t)} " for t in (r.start_marker, r.title))


_UNITS = ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine")
_TEENS = ("ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen")
_TENS = ("twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")
# A bare label whose number is written as a word, alone on its line or after its kind: "ONE", "Chapter Two",
# "TWENTY-ONE", "TWENTYONE" (one to ninety-nine).
WORD_LABEL_ONLY = re.compile(
    rf"^(?:(?:chapter|part|section|appendix|unit|lesson|module|book)\s+)?"
    rf"(?:(?P<tens>{'|'.join(_TENS)})(?:[\s-]?(?P<unit>{'|'.join(_UNITS)}))?|(?P<teen>{'|'.join(_TEENS)})"
    rf"|(?P<one>{'|'.join(_UNITS)}))[.:]?$",
    re.I,
)


def _word_label_number(label: str) -> int | None:
    """The number of a bare label written as a word ("ONE" -> 1, "Chapter Twenty-one" -> 21), or None."""
    m = WORD_LABEL_ONLY.match(label)
    if not m:
        return None
    if m.group("teen"):
        return 10 + _TEENS.index(m.group("teen").lower())
    if m.group("one"):
        return 1 + _UNITS.index(m.group("one").lower())
    return 10 * (2 + _TENS.index(m.group("tens").lower())) + (1 + _UNITS.index(m.group("unit").lower()) if m.group("unit") else 0)


# The kind of a label alone on its line, its number printed at the head of the title line under it: "Appendix" over
# "A Data tables", "Chapter" over "2 Methods".
KIND_ONLY = re.compile(r"^(?:chapter|part|section|appendix|annex|unit|lesson|module|book)[.:]?$", re.I)


def _label_above(r: RawSection | None, a: Anchored, above: Line, line: Line) -> str | None:
    """The bare label ("Chapter 2", "APPENDIX B:") that opens the heading whose title line the outline entry `a`
    names: it stands on the line above, typography read label and title as one heading (`r`, found on that line),
    and the entry's own number, if it has one, can be the label's ("2" for "Chapter 2"). The label's number can be
    written as a word ("ONE", "CHAPTER TWO": `WORD_LABEL_ONLY`); the entry's own number, if it has one, must then end
    in that number ("2" or "II-2" for "TWO"). Or the line above holds only the label's kind and the entry's line
    opens with the number (`KIND_ONLY`: "Appendix" over "A Data tables"): the label is the two together."""
    label = _label_text(above.text).strip()
    if r is None or not _takes_in(r, line):
        return None
    if LABEL_ONLY.match(label):
        return label if not a.number or same_number(a.number, label) else None
    if KIND_ONLY.match(label) and a.number and line.text.strip().startswith(a.number):
        # The label's kind alone on the line above, its number at the head of the entry's own line.
        return f"{label.rstrip('.:')} {a.number}"
    word = _word_label_number(label)
    if word is None:
        return None
    return label if not a.number or number_parts(a.number)[-1:] == [str(word)] else None


# A heading on the line above an outline entry that was placed with the numbers set aside is set larger than the
# entry's line by at least this much (points): it is a heading of its own, whatever its number (`_heading_above`).
HEADING_ABOVE_LARGER = 1.0


def _own_title(r: RawSection, above: Line) -> bool:
    """The heading `r` on the line `above` has a title of its own: it is not a bare label ("Part III", "ONE") or a
    bare number, which belong to the heading under them."""
    label = _label_text(above.text).strip()
    return bool(_lettered_words(r.title)) and not LABEL_ONLY.match(label) and _word_label_number(label) is None


def _beside(above: Line, line: Line) -> bool:
    """`above` comes before `line` in reading order but stands beside it on the page, not over it: the two are level
    and share no horizontal span (the last heading of one column and the first of the next)."""
    level = min(above.y1, line.y1) - max(above.y0, line.y0) > 0.5 * min(above.y1 - above.y0, line.y1 - line.y0)
    return above.page == line.page and level and (above.x1 <= line.x0 or line.x1 <= above.x0)


def _page_head(ext: Extraction, ln: Line) -> bool:
    """`ln` stands where a running head stands, as `running_heads` reads it: it is the first text on its page
    (furniture aside) and stands above the text block (its bottom edge above the top of the highest line of running
    text on any page of that size, `_text_tops`). A chapter's own heading at the top of a page starts the text block
    and is no such line."""
    pg = next((p for p in ext.pages if p.n == ln.page), None)
    top = _text_tops(ext).get(round(pg.height)) if pg is not None else None
    if top is None or ln.y0 - pg.origin_y < top:
        return False
    furniture = furniture_of(ext)
    k = ln.i
    while k > 0 and ext.lines[k - 1].page == ln.page:
        k -= 1
    while k < len(ext.lines) and ext.lines[k].page == ln.page:
        o = ext.lines[k]
        if o.i not in furniture and o.y0 > ln.y1 and re.search(r"[^\W_]", o.text):
            return False
        k += 1
    return True


def _heading_above(r: RawSection, below: RawSection, aside: bool, line: Line, above: Line | None = None,
                   head: bool = False) -> bool:
    """A heading found by typography on the line above an outline entry is kept as a heading of its own.

    As a rule it is not: it is the entry's label, its number or its first line, or a stray line over a heading (the
    last words of a paragraph, a list item, a caption). It is kept in three cases, and never when its printed text
    takes in the entry's line:

    - it has a title of its own (`_own_title`) and stands beside the entry's line, not over it (`_beside`): the
      heading that closes one column, level with the entry that opens the next ("Abstract" in the left column,
      "1 Introduction" at the same height in the right one). A line in another column is no part of the entry;
    - both carry a section number and the entry's continues its own: "3 Methods" above the entry "3.1 Sampling",
      whose own outline entry could not be placed. Not when the line stands where a running head stands (`head`,
      `_page_head`): "Chapter 3 Methods" over the text block of a page that opens with "3.4 Sampling" repeats the
      chapter's heading, it does not open the chapter;
    - the entry was placed only with the section numbers set aside (`Anchored.aside`) and the two numbers, if both
      have one, are related as above. Before that rule the outline had no entry on the line, so nothing spoke
      against the heading above it ("Appendix" on the divider page before "A Data tables"). Two unrelated numbers
      do not speak against it either when it has a title of its own and is set at least `HEADING_ABOVE_LARGER`
      larger than the entry's line: a part title over the part's first section ("Section 4: Squared-Loss
      Algorithms" over "I Overview"). A number or a first line is not set larger than the heading it belongs to."""
    if not canon(line.text) or _takes_in(r, line):
        return False
    own = above is not None and _own_title(r, above)
    if own and _beside(above, line):
        return True
    if r.number and below.number:
        a, b = number_parts(r.number), number_parts(below.number)
        if 0 < len(a) < len(b) and b[:len(a)] == a:
            return not head
        return aside and own and above.page == line.page and above.size >= line.size + HEADING_ABOVE_LARGER
    return aside


def _listed_unplaced(ext: Extraction, r: RawSection, above: Line) -> bool:
    """The numbered heading `r` on the line `above` is one the bookmarks list: a bookmark that found no line of its
    own (`unplaced_bookmarks`: two lines on its page carry its words and its position does not say which) names
    this line, as it stands or with the section numbers set aside. Such a heading is a section of its own even
    directly above the next heading, in the same type and with no text between ("7.3.1 Global Properties" over
    "7.3.2 Format"): it is not the label, the number or the first line of the heading under it."""
    return bool(r.number) and _own_title(r, above) and any(names_line(ext, it, above) for it in unplaced_bookmarks(ext))


def _sequence_level(r: RawSection, entries: list[tuple[int, int, dict]]) -> int | None:
    """The level the outline's own numbering gives a numbered heading it has no entry for.

    The heading is numbered N; the nearest outline entry before it that is numbered N-1 in the same way ("II."
    before "III.", "B" before "C") has only deeper entries between it and the heading; and the next entry after the
    heading at that entry's level is numbered N+1. The three are one sequence, so the heading stands at their level,
    whatever its type says (the headings of two levels are often set in one type). `entries`: the outline's
    sections in line order, each as (line, level, `outline_check._ordinals` of its number)."""
    own = _ordinals(section_number(f"{r.number} {r.title}")) if r.number else {}
    if not own:
        return None
    k = bisect_left(entries, (r.start_line,))
    for kind, (head, n) in own.items():
        j = next((j for j in range(k - 1, -1, -1) if entries[j][2].get(kind) == (head, n - 1)), None)
        if j is None or any(level < entries[j][1] for _line, level, _ords in entries[j:k]):
            continue
        after = next((e for e in entries[k:] if e[1] <= entries[j][1]), None)
        if after is not None and after[1] == entries[j][1] and after[2].get(kind) == (head, n + 1):
            return entries[j][1]
    return None


# A line of the first page's title block (`title_block_lines`): below a heading set at least this much larger, and
# with fewer than this many words of text under it before the next heading.
TITLE_BLOCK_SMALLER = 0.5
TITLE_BLOCK_MAX_WORDS = 40


def _lettered_words(text: str) -> int:
    return sum(1 for w in text.split() if sum(c.isalpha() for c in w) >= 2)


def title_block_lines(sections: list[dict], ext: Extraction) -> set[int]:
    """Indexes of the resolved sections on page 1 that are lines of the title block, not headings: a byline, a list of
    names, a date or a subtitle set larger than the body text under the document's title.

    Such a section starts on page 1 below a heading set at least `TITLE_BLOCK_SMALLER` larger (the title), in regular
    weight, with no number or label, and its name is not one a first page's headings carry ("Abstract", "Summary",
    "Contents"). Its type (size, weight, slant) heads no section after page 1, and neither it nor any other section in
    that type has `TITLE_BLOCK_MAX_WORDS` words or more of text under it before the next heading: the type belongs to
    the title block alone, and nothing is written under it.

    Kept, so that the short headings of a first page stay: every bold heading, every numbered or labelled one, a
    heading whose type comes back on a later page, a heading with a paragraph under it and the other headings in its
    type, the document's title and a line a Docling document labels as a heading. Kept as well, whatever its type:
    a section that starts on a line the document's own outline names, when the outline is in use (its bookmarks or
    its contents page, `outline_backbone`). The document lists that line as a heading itself."""
    lines, furniture, hints = ext.lines, furniture_of(ext), hints_of(ext)
    if not lines:
        return set()

    def kind(ln: Line) -> tuple[float, bool, bool]:
        return round(ln.size, 1), ln.bold, ln.italic

    later: set[tuple[float, bool, bool]] = set()  # the types of the headings after page 1
    wordy: set[tuple[float, bool, bool]] = set()  # the types of the headings with text under them
    first: list[tuple[int, Line, int]] = []  # page 1: section index, heading line, words under the heading
    for k, sec in enumerate(sections):
        if "front_matter" in sec["flags"]:
            continue
        ln = lines[sec["first_line"]]
        if ln.page != 1:
            later.add(kind(ln))
            continue
        own = sum(_lettered_words(o.text) for o in lines[sec["first_line"]:sec["last_line"] + 1] if o.i not in furniture)
        under = own - _lettered_words(f"{sec.get('number') or ''} {sec.get('title') or ''}")
        if under >= TITLE_BLOCK_MAX_WORDS:
            wordy.add(kind(ln))
        first.append((k, ln, under))
    out = set()
    largest = 0.0  # the largest heading so far on page 1
    for k, ln, _under in first:
        sec, text = sections[k], ln.text.strip()
        above, largest = largest, max(largest, ln.size)
        if (ln.bold or above < ln.size + TITLE_BLOCK_SMALLER or kind(ln) in later or kind(ln) in wordy
                or "doc_title" in sec["flags"] or (sec.get("number") or "").strip()
                or (hints is not None and ln.i in hints.headers)):
            continue
        name = f"{sec.get('title') or ''}".strip()
        if (NUMBERING.match(text) or LABEL_ONLY.match(_label_text(text)) or STRUCTURE_LABEL.match(text)
                or TOC_TITLE.match(text) or COVER_HEADING.match(name) or COVER_HEADING.match(text)
                or is_standard_heading(name) or _abstract_heading(ln)):
            continue
        out.add(k)
    if out:
        listed = {a.line for a in outline_backbone(ext)[0]}
        out = {k for k in out if sections[k]["first_line"] not in listed}
    return out


class RulesStrategy(Strategy):
    # The id predates the outline sources; kept so saved runs stay readable.
    id = "rules"
    label = "Free"
    description = (
        "No model, no cost. Uses the PDF's bookmarks or its table of contents as the outline when it has one, "
        "and font size, bold and numbering for everything else."
    )
    uses_llm = False

    async def run(self, ext: Extraction, ctx: Context) -> list[RawSection]:
        rules = self._rules(ext)
        backbone, source = outline_backbone(ext)
        if not backbone:
            ctx.progress(1.0, f"{len(rules)} headings found (typography and numbering)")
            return rules

        lines = ext.lines
        body = ext.body_size()
        _flat_outline_levels(backbone, lines)
        by_line = {a.line: a for a in backbone}
        votes: dict[Style, list[int]] = defaultdict(list)
        for a in backbone:
            votes[_style(lines[a.line], body)].append(a.level)
        # A style's level is trusted when two or more outline entries use it,
        # or when it is bigger than every such style (a single chapter title).
        # One stray entry ("Introduction" set as a small run-in label) must
        # not drag every heading of that style up to its level.
        multi = [s for s, v in votes.items() if len(v) >= 2]
        top = min(multi, key=_style_rank) if multi else None
        known = {
            s: max(set(v), key=v.count)
            for s, v in votes.items()
            if len(v) >= 2 or top is None or _style_rank(s) < _style_rank(top)
        }
        abstract = {r.start_line for r in rules if _abstract_heading(lines[r.start_line])}
        rule_styles = {_style(lines[r.start_line], body) for r in rules if r.start_line not in abstract}
        level_of = _levels_from_outline(rule_styles, known)

        out = []
        side = side_notes(ext)
        stop = {r.start_line for r in rules} | set(by_line)
        found = {r.start_line: r for r in rules}
        # A Docling document without pages: every heading is its own Docling item, and the rules take exactly those;
        # no line above an outline entry is its label, and none is passed over as one.
        hints = hints_of(ext)
        unpaged = hints is not None and hints.no_pages
        contents = self.contents(ext).lines  # a section that starts on a contents line is dropped (`pipeline.resolve`)
        for a in backbone:
            line, number, marker = a.line, a.number, lines[a.line].text
            if not unpaged and not number and a.line and a.line - 1 not in contents and split_number(
                    ext, lines[a.line - 1]):
                # A bookmark without the number names the title line; the number sits before it.
                line, number = a.line - 1, lines[a.line - 1].text.strip()
                marker = f"{number} {marker}"
            elif not unpaged and a.line and a.line - 1 not in by_line and (
                    label := _label_above(found.get(a.line - 1), a, lines[a.line - 1], lines[a.line])):
                # The entry names the title line of a heading that opens with a bare label on the line above
                # ("Chapter 2" over "Methods", "TWO" over "INSTALLATION"): the heading starts at its label and
                # takes it as its number.
                line, number = a.line - 1, label
                marker = f"{lines[line].text.strip()} {marker}"
            out.append(RawSection(title=a.title, level=a.level, number=number, start_marker=marker[:160], start_line=line,
                                  shown_title=_printed_beyond(ext, a, stop, side, body)))
        covered = set(by_line) | {s.start_line for s in out}
        # A title read before its label: the label's type ranks the heading (`_read_first_label`).
        label_of = {block[0]: lab for lab, block in _titles_read_first(ext).items()}
        entry = {s.start_line: (s, a.aside) for s, a in zip(out, backbone, strict=True)}
        # How deep the outline puts a dotted number: its entry "2.1" at level 3 (under a part and a chapter) puts
        # an unlisted "2.1.4" at level 4.
        shifts = Counter(s.level - s.number.rstrip(".").count(".") - 1 for s in out if SECTION_NUMBER_ONLY.fullmatch(s.number))
        shift, share = shifts.most_common(1)[0] if shifts else (0, 0)
        if share < OUTLINE_DEPTH_SHARE * sum(shifts.values()):
            shift = 0
        placed = sorted(((e.start_line, e.level, _ordinals(section_number(f"{e.number} {e.title}")) if e.number else {})
                         for e in out), key=lambda e: e[:2])  # the outline's sections, for `_sequence_level`
        for r in rules:
            if r.start_line in covered:
                continue
            below = entry.get(r.start_line + 1)
            if not unpaged and r.start_line + 1 in covered and (below is None or not _heading_above(
                    r, *below, lines[r.start_line + 1], lines[r.start_line], _page_head(ext, lines[r.start_line]))):
                # the label, number or first line of the outline entry under it, or a stray line above it; not a
                # numbered heading the bookmarks list themselves (`_listed_unplaced`)
                if (below is None or source != "bookmarks" or _takes_in(r, lines[r.start_line + 1])
                        or not _listed_unplaced(ext, r, lines[r.start_line])):
                    continue
            lab = label_of.get(r.start_line)
            ln = lines[lab] if lab is not None and r.number == _label_text(lines[lab].text) else lines[r.start_line]
            dotted = re.fullmatch(r"\d+(?:\.\d+)*\.?", r.number)
            if r.start_line not in abstract:
                r.level = max(1, r.number.rstrip(".").count(".") + 1 + shift) if dotted else level_of[_style(ln, body)]
                if not dotted and (level := _sequence_level(r, placed)) is not None:
                    r.level = level
            out.append(r)
        out.sort(key=lambda s: s.start_line)
        _abstract_levels(out, abstract)
        ctx.progress(1.0, f"{len(out)} headings ({len(backbone)} from the {source}, {len(out) - len(backbone)} by typography)")
        return out

    def _rules(self, ext: Extraction) -> list[RawSection]:
        side = side_notes(ext)
        found = candidates(ext)
        cands = _merge_wrapped(found, hints_of(ext), side, ext)
        stop = {ln.i for ln, _ in found}  # heading lines: no title takes them (`_heading_parts`)
        # The abstract's heading does not take part in the style levels, so its style cannot shift
        # the other levels (see _abstract_levels).
        abstract = {ln.i for ln, _, _ in cands if _abstract_heading(ln)}
        body = ext.body_size()
        # Legislation sets its structure in labels ("KAPITEL I", "Artikel 5"), often in the body face
        # or smaller, so typography ranks it upside down; when the labels are clear they set the levels.
        texts = [f"{num} {text}" if num and not text.startswith(num) else text.replace("\n", " ") for _, num, text in cands]
        # The document's title stands outside the hierarchy (`pipeline.mark_doc_title`): set before a document's
        # first label, it would otherwise rank above the top kind and push every Part one level down.
        title = _title_line(cands)
        # A label read after its title (`_titles_read_first`) heads the joined heading: the label's type, not the
        # title's, ranks it among the headings.
        typed = [(_read_first_label(ext, ln, text) or ln, num, text) for ln, num, text in cands]
        by_label = _label_levels([t for k, t in enumerate(texts) if k != title], numbers_count=False, min_share=0.3,
                                 styles=[_style(ln, body) for k, (ln, _, _) in enumerate(typed) if k != title])
        if by_label is not None and title is not None:
            by_label.insert(title, min(by_label, default=1))
        # Without clear labels (a short UK Act with no Parts or Chapters), italic cross-headings would rank
        # below every other style, under the sections they head: they go just above those sections.
        cross = set() if by_label else _cross_headings(ext, typed, body, furniture_of(ext) | side)
        if by_label:
            levels = list(by_label)
            _keep_sections_open(levels, _numbering_spine([num for _, num, _ in cands]), set())
        else:
            levels = _running_levels(typed, body, {k for k, (ln, _, _) in enumerate(cands) if ln.i in abstract})
        out = []
        for k, (ln, num, text) in enumerate(cands):
            level = 1 if ln.i in abstract else levels[k]  # the abstract's is set by _abstract_levels below
            num, title, marker = _heading_parts(ext, ln, num, text, side, body)
            shown = _shown_title(ext, ln, text, title, stop, side, body)
            out.append(RawSection(title=title, level=level, number=num, start_marker=marker[:160], start_line=ln.i,
                                  shown_title=shown if shown != title else None))
        if cross:
            # The cross-headings take the level of the sections under them, and every heading at that level
            # or deeper goes one level down.
            top = min(out[k + 1].level for k in cross)
            for k, r in enumerate(out):
                if k in cross:
                    r.level = top
                elif r.level >= top and r.start_line not in abstract:
                    r.level += 1
        _abstract_levels(out, abstract)
        # Compress levels to 1..n so a document's top level is always 1.
        used = sorted({s.level for s in out})
        remap = {lv: i + 1 for i, lv in enumerate(used)}
        for s in out:
            s.level = remap[s.level]
        return out
