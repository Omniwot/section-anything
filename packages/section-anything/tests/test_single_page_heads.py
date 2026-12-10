"""Free drops a section that is a running head printed on a single page: one line above the text block at the top of
a page, whose words are those of a section that starts on an earlier page and which is set plainer than that
section's heading (`rules.copied_heads`, applied by `pipeline.drop_running_heads`). The rules for repeated lines
cannot see such a head: it does not repeat."""

from __future__ import annotations

import asyncio

from section_anything import pipeline
from section_anything.extract import Extraction, Line, Page

# (page, text, size, bold, x0, y0): y0 is the bottom of the line.
Row = tuple[int, str, float, bool, float, float]
BODY = 11.0
HEAD_Y = 770.0  # above the text block of an 842 pt page, below the margin that is always furniture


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


def _prose(page: int, y0: float, n: int) -> list[Row]:
    """`n` lines of running text from `y0` down, no two alike."""
    return [(page, f"The valve is set against the figures of its maker and noted as {next(WORDS)} {next(WORDS)}",
             BODY, False, 72, y0 - 13 * k) for k in range(n)]


def _run(ext: Extraction) -> tuple[list[dict], dict]:
    _raw, sections, metrics = asyncio.run(pipeline.run(ext, "rules", "", 0.0))
    return sections, metrics


def _titles(ext: Extraction) -> list[str]:
    return [f"{s['number']} {s['title']}".strip() for s in _run(ext)[0]]


def _handbook(head: Row | None = (3, "Chapter 2: Routine checks", BODY, False, 72, HEAD_Y)) -> Extraction:
    """Two chapters over five pages. The second chapter's third page carries the chapter's title as a running head,
    in body type; no other page has one."""
    rows: list[Row] = [(1, "1 Outline", 16.0, True, 72, 720), *_prose(1, 690, 8),
                       (1, "1.1 Parts of the unit", 13.0, True, 72, 560), *_prose(1, 535, 20),
                       (2, "2 Routine checks", 16.0, True, 72, 720), *_prose(2, 690, 8),
                       (2, "2.1 Weekly round", 13.0, True, 72, 560), *_prose(2, 535, 20)]
    if head is not None:
        rows.append(head)
    rows += [*_prose(3, 730, 12), (3, "2.2 Yearly round", 13.0, True, 72, 550), *_prose(3, 525, 20),
             *_prose(4, 730, 40),
             (5, "3 Faults", 16.0, True, 72, 720), *_prose(5, 690, 30)]
    return _ext(rows)


PLAIN = ["1 Outline", "1.1 Parts of the unit", "2 Routine checks", "2.1 Weekly round", "2.2 Yearly round", "3 Faults"]


def test_the_head_is_a_section_without_the_rule():
    # The line is a labelled heading for the type rules: this is what the rule removes.
    ext = _handbook()
    _raw, sections, _extra = asyncio.run(_resolved(ext))
    assert "Chapter 2: Routine checks" in [f"{s['number']} {s['title']}".strip() for s in sections]


async def _resolved(ext: Extraction):
    strategy = pipeline.BY_ID["rules"]
    ctx = pipeline.Context(model="", usage=pipeline.Usage(), cost_cap_usd=0.0)
    raw = await strategy.run(ext, ctx)
    sections, extra = pipeline.resolve(raw, ext, pipeline.Locator(ext.text), strategy.contents(ext))
    return raw, sections, extra


def test_head_on_one_page_that_copies_its_chapter_is_not_a_section():
    assert _titles(_handbook()) == PLAIN


def test_every_other_section_is_as_without_the_head():
    with_head, _ = _run(_handbook())
    without, _ = _run(_handbook(head=None))
    assert [(s["level"], s["number"], s["title"], s["page_start"]) for s in with_head] == \
           [(s["level"], s["number"], s["title"], s["page_start"]) for s in without]


def test_the_text_under_the_head_stays_in_the_section_before_it():
    ext = _handbook()
    by_title = {f"{s['number']} {s['title']}".strip(): s for s in _run(ext)[0]}
    weekly = by_title["2.1 Weekly round"]
    first = next(ln for ln in ext.lines if ln.page == 3 and ln.text.startswith("The valve"))
    assert weekly["page_end"] == 3 and first.text in ext.text[weekly["start"]:weekly["end"]]


def test_the_dropped_line_is_not_listed_as_a_possible_miss():
    _sections, metrics = _run(_handbook())
    assert all("Routine checks" not in e["text"] for e in metrics["possible_misses"])


def test_dropping_the_head_changes_no_other_possible_miss():
    # The evidence of every other line is read as it was with the head among the sections.
    from section_anything.possible_misses import features

    ext = _handbook()
    _raw, before, _extra = asyncio.run(_resolved(ext))
    head = next(s for s in before if ext.lines[s["first_line"]].text == "Chapter 2: Routine checks")
    kept = [s for s in before if s is not head]
    assert features(kept, ext, [head]) == features(before, ext)
    assert all(c["line"] != head["first_line"] for c in features(kept, ext, [head]))
    assert any(c["line"] == head["first_line"] for c in features(kept, ext))


def test_the_same_words_without_a_label_are_dropped_too():
    assert _titles(_handbook((3, "2 Routine checks", BODY, False, 72, HEAD_Y))) == PLAIN


def test_a_line_with_other_words_stays():
    titles = _titles(_handbook((3, "Chapter 2: Monthly checks", BODY, False, 72, HEAD_Y)))
    assert "Chapter 2: Monthly checks" in titles


def test_another_number_with_the_same_title_stays():
    titles = _titles(_handbook((3, "Chapter 4: Routine checks", BODY, False, 72, HEAD_Y)))
    assert "Chapter 4: Routine checks" in titles


def test_a_bold_copy_larger_than_body_text_stays():
    titles = _titles(_handbook((3, "Chapter 2: Routine checks", 13.0, True, 72, HEAD_Y)))
    assert "Chapter 2: Routine checks" in titles


def test_a_copy_inside_the_text_block_stays():
    # The same words in body type further down a page: a heading of its own, wherever the page breaks.
    rows: list[Row] = [(1, "1 Outline", 16.0, True, 72, 720), *_prose(1, 690, 30),
                       (2, "2 Routine checks", 16.0, True, 72, 720), *_prose(2, 690, 30),
                       *_prose(3, 730, 10), (3, "Chapter 2: Routine checks", BODY, False, 72, 560), *_prose(3, 535, 20),
                       *_prose(4, 730, 40)]
    assert "Chapter 2: Routine checks" in _titles(_ext(rows))


def test_a_copy_at_the_top_of_the_text_block_stays():
    # First line of its page, but where running text starts on the other pages: not above the block.
    rows: list[Row] = [*_prose(1, 730, 4), (1, "1 Outline", 16.0, True, 72, 660), *_prose(1, 630, 30),
                       *_prose(2, 730, 4), (2, "2 Routine checks", 16.0, True, 72, 660), *_prose(2, 630, 30),
                       (3, "Chapter 2: Routine checks", BODY, False, 72, 730), *_prose(3, 700, 40),
                       *_prose(4, 730, 40)]
    assert "Chapter 2: Routine checks" in _titles(_ext(rows))


def test_a_long_head_on_another_page_does_not_hide_the_block():
    # One running head of eight words on a single page stands above every line of running text: the text block is
    # measured from where the text of several pages starts, so the short head on page 3 is still above it.
    ext = _handbook()
    long_head = (4, "Chapter 2: Routine checks of the unit and all of its parts", BODY, False, 72, HEAD_Y)
    rows = [(ln.page, ln.text, ln.size, ln.bold, ln.x0, ln.y0) for ln in ext.lines]
    at = next(i for i, r in enumerate(rows) if r[0] == 4)
    titles = _titles(_ext(rows[:at] + [long_head] + rows[at:]))
    assert "Chapter 2: Routine checks" not in titles and [t for t in titles if t in PLAIN] == PLAIN


def test_too_few_pages_of_running_text_to_place_the_block():
    # Two pages with running text: where the block begins is not known, and the line stays.
    rows: list[Row] = [(1, "2 Routine checks", 16.0, True, 72, 720), *_prose(1, 690, 30),
                       (2, "Chapter 2: Routine checks", BODY, False, 72, HEAD_Y), *_prose(2, 730, 40)]
    assert "Chapter 2: Routine checks" in _titles(_ext(rows))


def test_free_sections_drops_the_head_too():
    sections = asyncio.run(pipeline.free_sections(_handbook()))
    assert [f"{s['number']} {s['title']}".strip() for s in sections] == PLAIN
