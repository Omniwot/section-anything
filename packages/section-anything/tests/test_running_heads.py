"""Free drops a section that is a running head repeating a heading: one line above the text block at the top of a
page, in a small type that heads no section inside a page, with the number and title of a heading set larger
(`rules.running_heads`, applied by `pipeline.drop_running_heads`)."""

from __future__ import annotations

import asyncio

from section_anything import pipeline
from section_anything.extract import Extraction, Line, Page
from section_anything.strategies.rules import running_heads

# (page, text, size, bold, x0, y0): y0 is the bottom of the line.
Row = tuple[int, str, float, bool, float, float]
BODY = 11.0


def _ext(rows: list[Row]) -> Extraction:
    lines, pos = [], 0
    for i, (page, text, size, bold, x0, y0) in enumerate(rows):
        lines.append(Line(i=i, page=page, text=text, x0=x0, y0=y0, x1=min(520.0, x0 + 0.45 * size * len(text)),
                          y1=y0 + size, size=size, bold=bold, start=pos, end=pos + len(text)))
        pos += len(text) + 1
    pages = [Page(n=n, width=595, height=842, origin_x=0, origin_y=0, rotation=0, has_text=True)
             for n in range(1, max(r[0] for r in rows) + 1)]
    return Extraction(pages, lines, "\n".join(r[1] for r in rows))


def _words():
    """Distinct made-up words, so no line repeats (text repeated on many pages reads as page furniture)."""
    n = 0
    while True:
        k, w = n, ""
        for _ in range(3):
            k, r = divmod(k, 18)
            w += "bcdfghjklmnprstvwz"[r] + "aeiou"[(n + len(w)) % 5]
        yield w
        n += 1


WORDS = _words()
NAMES = {1: "inlet", 2: "bearing", 4: "outlet"}


def _prose(page: int, y0: float, n: int) -> list[Row]:
    """`n` lines of running text from `y0` down, no two alike."""
    return [(page, f"The pump is checked against the limits given by its maker and logged as {next(WORDS)} {next(WORDS)}",
             BODY, False, 72, y0 - 13 * k) for k in range(n)]


def _sections(ext: Extraction) -> list[dict]:
    return asyncio.run(pipeline.run(ext, "rules", "", 0.0))[1]


def _titles(ext: Extraction) -> list[str]:
    return [f"{s['number']} {s['title']}".strip() for s in _sections(ext)]


def _manual(head_size: float = 12.0, head_bold: bool = True, head_y: float = 800) -> Extraction:
    """Four pages, two chapters; every page opens with a header that repeats its chapter's title."""
    rows: list[Row] = []
    chapters = {1: "1 Overview", 2: "2 Routine maintenance", 3: "2 Routine maintenance", 4: "3 Troubleshooting"}
    for page, chapter in chapters.items():
        rows.append((page, chapter, head_size, head_bold, 72, head_y))
        if page != 3:
            rows.append((page, chapter, 16.0, True, 72, 750))
            rows += _prose(page, 725, 6)
            rows.append((page, f"{chapter[0]}.1 Checks of the {NAMES[page]}", 13.0, True, 72, 630))
            rows += _prose(page, 608, 20)
        else:
            rows += _prose(page, 760, 30)
    return _ext(rows)


def test_bold_header_that_repeats_the_chapter_title_is_not_a_section():
    ext = _manual()
    assert _titles(ext) == ["1 Overview", "1.1 Checks of the inlet", "2 Routine maintenance",
                            "2.1 Checks of the bearing", "3 Troubleshooting", "3.1 Checks of the outlet"]


def test_the_text_under_a_dropped_running_head_stays_in_its_section():
    ext = _manual()
    by_title = {f"{s['number']} {s['title']}".strip(): s for s in _sections(ext)}
    checks = by_title["2.1 Checks of the bearing"]
    # Page 3 is its text; the header there opens nothing. (The header line that opens page 4 lies in the section as
    # well: the page-span gap that any running header leaves, kept in test_trap_set.py.)
    assert checks["page_start"] == 2 and checks["page_end"] >= 3
    last = next(ln for ln in reversed(ext.lines) if ln.page == 3)
    assert last.text in ext.text[checks["start"]:checks["end"]]


def test_small_plain_numbered_header_is_not_a_section():
    # A numbered line in small regular type is a heading for its number; over the pages of its chapter it is the header.
    assert "2 Routine maintenance" in _titles(_manual(9.0, False))
    assert _titles(_manual(9.0, False)).count("2 Routine maintenance") == 1


def test_heading_repeated_in_its_own_size_stays():
    # The same title twice in one size (a divider page and the chapter's first page): both are headings.
    rows: list[Row] = [(1, "1 Overview", 16.0, True, 72, 750), *_prose(1, 725, 30),
                       (2, "2 Routine maintenance", 16.0, True, 72, 800),
                       (3, "2 Routine maintenance", 16.0, True, 72, 800), *_prose(3, 770, 30)]
    assert _titles(_ext(rows)).count("2 Routine maintenance") == 2


def test_heading_in_a_type_used_inside_pages_stays():
    # "Installation" a second time, in the smaller type of the subheadings, where a page happens to break.
    rows: list[Row] = [(1, "Installation", 14.0, True, 72, 800), *_prose(1, 775, 10),
                       (1, "Prerequisites", 12.0, True, 72, 630), *_prose(1, 610, 20),
                       (2, "Installation", 12.0, True, 72, 800), *_prose(2, 760, 10),
                       (2, "Training", 12.0, True, 72, 615), *_prose(2, 595, 20)]
    ext = _ext(rows)
    assert _titles(ext) == ["Installation", "Prerequisites", "Installation", "Training"]
    assert running_heads(asyncio.run(pipeline.run(ext, "rules", "", 0.0))[1], ext) == set()


def test_heading_at_the_top_of_the_text_block_stays():
    # A small bold heading that repeats a larger one, set where the text of other pages begins: not a header.
    ext = _manual(head_y=765)  # page 3's text starts at 760
    assert _titles(ext).count("2 Routine maintenance") == 3


def test_free_sections_drops_running_heads_too():
    # `free_sections` feeds the model modes' keep-strong step: a running head must not be put back there.
    ext = _manual()
    titles = [f"{s['number']} {s['title']}".strip() for s in asyncio.run(pipeline.free_sections(ext))]
    assert titles.count("2 Routine maintenance") == 1 and titles.count("1 Overview") == 1
