"""Numbered headings in a type other than the body's (research finding F293): a short line that opens with a single
label ("II.", "A.", "3.") counts as a heading in small, italic or under-size bold type when it stands alone over body
text and continues a numbering run spread through the text. Papers set their sections in small capitals ("II. RELATED
WORK" at 8 pt under a 10 pt body) and their subsections in italics at the body size ("A. Datasets"); the strict rule
counted neither. Footnotes, references, numbered lists and a run kept to a few pages of a long document stay out."""

from __future__ import annotations

import asyncio
from itertools import count

from section_anything.extract import Extraction, Line, Page
from section_anything.llm import Usage
from section_anything.strategies.base import Context
from section_anything.strategies.rules import RulesStrategy, _typed_runs, candidates

BODY = "Ordinary body text about the {} runs on for a while in the regular face at the body size of the page."
WORDS = ("river", "garden", "engine", "letter", "harbour", "market", "window", "forest", "bridge", "castle", "valley",
         "signal", "pocket", "ladder", "meadow", "lantern", "candle", "orchard", "compass", "harvest")
_LINE = count(0)  # body lines differ in words, so that none repeats on every page like a running head
PITCH = 12.0  # baseline to baseline in body text
# (text, size, bold, italic, gap above in pt, baseline to baseline): one page per list
Row = tuple[str, float, bool, bool, float]


def _ext(pages: list[list[Row]]) -> Extraction:
    lines, cursor = [], 0
    for n, rows in enumerate(pages, start=1):
        y = 720.0
        for t, size, bold, italic, gap in rows:
            y -= gap
            lines.append(Line(i=len(lines), page=n, text=t, x0=72, y0=y, x1=72 + 0.45 * size * len(t), y1=y + size,
                              size=size, bold=bold, start=cursor, end=cursor + len(t), italic=italic))
            cursor += len(t) + 1
    out = [Page(n=n, width=612, height=792, origin_x=0, origin_y=0, rotation=0, has_text=True) for n in range(1, len(pages) + 1)]
    return Extraction(out, lines, "\n".join(ln.text for ln in lines))


def _body(n: int) -> list[Row]:
    return [(BODY.format(_words(next(_LINE))), 10, False, False, PITCH) for _ in range(n)]


def _words(k: int) -> str:
    return f"{WORDS[k % len(WORDS)]} and the {WORDS[(k // len(WORDS) + 3 * k) % len(WORDS)]}"


def _small_caps(text: str) -> list[Row]:  # a section heading: 8 pt, half a line of space above
    return [(text, 8, False, False, 2 * PITCH)]


def _italic(text: str) -> list[Row]:  # a subsection heading: italics at body size, a little space above
    return [(text, 10, False, True, 16)]


def _paper() -> Extraction:
    return _ext([
        [("A Study of Things", 16, True, False, 0), *_body(3), *_small_caps("I. INTRODUCTION"), *_body(6),
         *_italic("A. Background"), *_body(6)],
        [*_body(4), *_italic("B. Contributions"), *_body(5), *_small_caps("II. METHOD"), *_body(5)],
        [*_italic("A. Model"), *_body(7), *_italic("B. Training"), *_body(6), *_small_caps("III. RESULTS"), *_body(4)],
        [*_body(5), *_small_caps("IV. CONCLUSION"), *_body(6)],
    ])


HEADINGS = {"I. INTRODUCTION", "II. METHOD", "III. RESULTS", "IV. CONCLUSION", "A. Background", "B. Contributions",
            "A. Model", "B. Training"}


def _texts(ext: Extraction) -> set[str]:
    return {ln.text for ln, _ in candidates(ext)}


def _free(ext: Extraction) -> dict[str, int]:
    ctx = Context(model="none", usage=Usage(), cost_cap_usd=0.0)
    return {f"{s.number} {s.title}".strip(): s.level for s in asyncio.run(RulesStrategy().run(ext, ctx))}


def test_small_capital_and_italic_runs_are_headings():
    assert HEADINGS <= _texts(_paper())


def test_sections_sit_above_their_lettered_subsections():
    levels = _free(_paper())
    assert levels["II. METHOD"] == levels["III. RESULTS"] < levels["A. Model"] == levels["B. Training"], levels


def test_a_lone_numbered_line_in_small_type_is_no_run():
    ext = _ext([[*_body(3), *_small_caps("I. INTRODUCTION"), *_body(8)], [*_body(10)], [*_body(10)]])
    assert "I. INTRODUCTION" not in _texts(ext)


def test_footnotes_spread_through_the_text_stay_out():
    # Small type, numbered 1, 2, 3 across the pages, but each sits at the foot of its page: no body text under it.
    ext = _ext([[*_body(20), ("1 Code is available from the authors", 8, False, False, 2 * PITCH)],
                [*_body(20), ("2 Data from the public archive", 8, False, False, 2 * PITCH)],
                [*_body(20), ("3 Results averaged over five runs", 8, False, False, 2 * PITCH)]])
    assert not _typed_runs(ext)


def test_references_in_small_type_stay_out():
    # The line under a reference is more small type (its next line or the next reference), not body text.
    refs = []
    for k in range(1, 7):
        refs += [(f"{k}. Smith J and Jones K {2000 + k} A Study of Things", 8, False, False, 10),
                 ("Journal of Results 12 345-367", 8, False, True, 9)]
    ext = _ext([[*_body(20)], [*_body(4), ("REFERENCES", 8, False, False, 2 * PITCH), *refs]])
    assert not _typed_runs(ext)


def test_an_italic_numbered_list_at_the_line_pitch_stays_out():
    # List items in italics, each running on into body type at the line pitch: no space sets them apart.
    items = []
    for k, t in enumerate(("Map each type to its scheme", "Audit the negative class", "Construct matched negatives"), start=1):
        items += [(f"{k}. {t}", 10, False, True, PITCH), *_body(3)]
    ext = _ext([[*_body(10), *items], [*_body(10)]])
    assert not _typed_runs(ext)


def test_a_run_kept_to_a_few_pages_of_a_long_document_stays_out():
    pages = [[*_body(25)] for _ in range(30)]
    pages[20] = [*_small_caps("1. SCOPE"), *_body(6), *_small_caps("2. DEFINITIONS"), *_body(6)]
    pages[21] = [*_small_caps("3. LIMITS"), *_body(6), *_small_caps("4. REPORTS"), *_body(6)]
    assert not _typed_runs(_ext(pages))
    # The same run spread through a short document is its numbering.
    short = [[*_small_caps("1. SCOPE"), *_body(8)], [*_small_caps("2. DEFINITIONS"), *_body(8)],
             [*_small_caps("3. LIMITS"), *_body(8)], [*_small_caps("4. REPORTS"), *_body(8)]]
    assert {"1. SCOPE", "2. DEFINITIONS", "3. LIMITS", "4. REPORTS"} <= _texts(_ext(short))


def test_running_heads_that_copy_a_larger_heading_stay_out():
    # "2. METHODS" in small capitals over the pages after the 12 pt bold "2 Methods": a running head, not a heading.
    heads = ("Introduction", "Methods", "Results", "Discussion")
    pages = []
    for k, name in enumerate(heads, start=1):
        top = [(f"{k - 1}. {heads[k - 2].upper()}", 9, False, False, 0)] if k > 1 else []
        pages.append([*top, *_body(4), (f"{k} {name}", 12, True, False, 2 * PITCH), *_body(8)])
    pages.append([(f"4. {heads[3].upper()}", 9, False, False, 0), *_body(10)])
    ext = _ext(pages)
    assert not _typed_runs(ext)
    assert {"1 Introduction", "2 Methods", "3 Results", "4 Discussion"} <= _texts(ext)
