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


# The sections a dropped head held: they go to the section whose heading it copies.


def _held(line: Row | None, head: bool = True) -> Extraction:
    """A manual whose section 2.1 runs over pages 2 to 4. Page 3 carries `line` (set like a heading, between 2.1 and
    the head); page 4 opens with a running head that copies 2.1 in body type, and 2.1.1 starts under it."""
    rows: list[Row] = [(1, "1 Outline", 16.0, True, 72, 720), *_prose(1, 690, 8),
                       (1, "1.1 Parts of the unit", 13.0, True, 72, 560), *_prose(1, 535, 20),
                       (2, "2 Routine checks", 16.0, True, 72, 720), *_prose(2, 690, 8),
                       (2, "2.1 Weekly round", 13.0, True, 72, 560), *_prose(2, 535, 20), *_prose(3, 730, 8)]
    if line is not None:
        rows.append(line)
    rows += _prose(3, 575, 20)
    if head:
        rows.append((4, "2.1 Weekly round", BODY, False, 72, HEAD_Y))
    rows += [(4, "2.1.1 Spring tasks", BODY, True, 72, 730), *_prose(4, 705, 30),
             (5, "3 Faults", 16.0, True, 72, 720), *_prose(5, 690, 30)]
    return _ext(rows)


def _tree(ext: Extraction) -> list[tuple[str, int, str | None]]:
    from section_anything.api import link_sections

    sections = _run(ext)[0]
    link_sections(sections)
    name = [f"{s['number']} {s['title']}".strip() for s in sections]
    return [(n, s["level"], name[s["parent"]] if s["parent"] is not None else None)
            for n, s in zip(name, sections, strict=True)]


# A line of code in a type of its own, which Free ranks with 2.1 when the head is there.
CODE = (3, "Valve := Open", 13.5, False, 72, 600)
# A bold line of code set like 2.1's heading: by its type alone it is a sibling of 2.1.
BOLD_CODE = (3, "Valve := Open", 13.0, True, 72, 600)


def test_a_line_set_as_high_as_the_copied_heading_does_not_take_the_held_sections():
    tree = _tree(_held(CODE))
    assert [n for n, _lv, _p in tree].count("2.1 Weekly round") == 1  # the head is gone
    assert ("2.1.1 Spring tasks", 3, "2.1 Weekly round") in tree
    # The line stays a section, inside the section it is printed in.
    assert ("Valve := Open", 4, "2.1 Weekly round") in tree


def test_without_the_head_the_levels_are_as_free_sets_them():
    tree = _tree(_held(BOLD_CODE, head=False))
    assert ("Valve := Open", 2, "2 Routine checks") in tree
    assert ("2.1.1 Spring tasks", 3, "Valve := Open") in tree


def test_a_line_set_in_the_copied_heading_type_keeps_its_level():
    # Set like the copied heading, the line reads as its sibling: the head cannot be trusted past it, so nothing moves.
    tree = _tree(_held(BOLD_CODE))
    assert [n for n, _lv, _p in tree].count("2.1 Weekly round") == 1
    assert ("Valve := Open", 2, "2 Routine checks") in tree
    assert ("2.1.1 Spring tasks", 3, "Valve := Open") in tree


def test_without_a_line_in_between_the_held_sections_go_to_the_copied_section():
    assert ("2.1.1 Spring tasks", 3, "2.1 Weekly round") in _tree(_held(None))


def test_a_section_numbered_outside_the_copied_heading_keeps_its_level():
    # "2.2" between 2.1 and a head that copies 2.1: the head cannot be trusted there, so nothing moves.
    tree = _tree(_held((3, "2.2 Monthly round", 13.0, True, 72, 600)))
    assert ("2.2 Monthly round", 2, "2 Routine checks") in tree
    assert ("2.1.1 Spring tasks", 3, "2.2 Monthly round") in tree


def test_a_number_outside_the_copied_heading_alone_keeps_the_level():
    # "2.2" in a type of its own (not the copied heading's, not larger): only its number shows that the head cannot
    # be trusted past it, so nothing moves.
    tree = _tree(_held((3, "2.2 Monthly round", 13.5, False, 72, 600)))
    assert [n for n, _lv, _p in tree].count("2.1 Weekly round") == 1  # the head is gone
    assert ("2.2 Monthly round", 2, "2 Routine checks") in tree
    assert ("2.1.1 Spring tasks", 3, "2.2 Monthly round") in tree


def _between(flags: list[str]) -> tuple[list[dict], Extraction]:
    """Sections as Free leaves them: 2.1, a line set in a type of its own on page 3 (with `flags`), a dropped head
    on page 4 that copies 2.1, and 2.1.1 under the head."""
    ext = _ext([(2, "2 Routine checks", 16.0, True, 72, 720), (2, "2.1 Weekly round", 13.0, True, 72, 560),
                (3, "Notes on the unit", 13.5, False, 72, 600), (4, "2.1 Weekly round", BODY, False, 72, HEAD_Y),
                (4, "2.1.1 Spring tasks", BODY, True, 72, 730)])
    rows = [("2", "Routine checks", 1, []), ("2.1", "Weekly round", 2, []), ("", "Notes on the unit", 2, flags),
            ("2.1", "Weekly round", 2, []), ("2.1.1", "Spring tasks", 3, [])]
    return [{"flags": fl, "first_line": i, "number": num, "title": title, "level": lv}
            for i, (num, title, lv, fl) in enumerate(rows)], ext


def test_a_line_in_between_is_put_inside_the_copied_section():
    from section_anything.strategies.rules import reopened_levels

    sections, ext = _between([])
    assert reopened_levels(sections, ext, {3: 1}, {3}) == {2: 4}


def test_the_title_or_front_matter_in_between_keeps_the_levels():
    # The document's title or its front matter between the copied heading and the head: nothing is changed.
    from section_anything.strategies.rules import reopened_levels

    for flag in ("doc_title", "front_matter"):
        sections, ext = _between([flag])
        assert reopened_levels(sections, ext, {3: 1}, {3}) == {}


def test_a_section_set_larger_than_the_copied_heading_keeps_its_level():
    tree = _tree(_held((3, "Valve settings", 16.0, True, 72, 600)))
    assert ("Valve settings", 1, None) in tree
    assert ("2.1.1 Spring tasks", 3, "Valve settings") in tree


def test_numbers_within_a_heading_numbering():
    from section_anything.strategies.rules import _within

    assert _within([], ["2", "1"]) and _within(["2"], ["2", "1"]) and _within(["2", "1", "3"], ["2", "1"])
    assert not _within(["2", "2"], ["2", "1"]) and not _within(["3"], ["2", "1"])
    assert _within([], []) and not _within(["4"], [])


# Without section numbers the numbering says nothing about the lines between the copied heading and the head.


def _unnumbered(head: bool = True) -> Extraction:
    """A manual without section numbers: "Weekly round" and "Monthly round" are sibling headings set in one type
    under "Routine checks". Page 4 opens with a running head that copies "Weekly round" in plainer type, and "Spring
    tasks" starts under it."""
    rows: list[Row] = [(1, "Outline", 16.0, True, 72, 720), *_prose(1, 690, 8),
                       (1, "Parts of the unit", 13.0, True, 72, 560), *_prose(1, 535, 20),
                       (2, "Routine checks", 16.0, True, 72, 720), *_prose(2, 690, 8),
                       (2, "Weekly round", 13.0, True, 72, 560), *_prose(2, 535, 20),
                       *_prose(3, 730, 8), (3, "Monthly round", 13.0, True, 72, 600), *_prose(3, 575, 20)]
    if head:
        rows.append((4, "Weekly round", 12.0, False, 72, HEAD_Y))
    rows += [(4, "Spring tasks", BODY, True, 72, 730), *_prose(4, 705, 30),
             (5, "Faults", 16.0, True, 72, 720), *_prose(5, 690, 30)]
    return _ext(rows)


def test_a_sibling_set_like_the_copied_heading_is_not_put_inside_it():
    tree = _tree(_unnumbered())
    assert [n for n, _lv, _p in tree].count("Weekly round") == 1  # the head is gone
    assert ("Monthly round", 2, "Routine checks") in tree
    assert ("Weekly round", 2, "Routine checks") in tree


def test_a_sibling_is_left_in_place_without_the_head_too():
    tree = _tree(_unnumbered(head=False))
    assert ("Monthly round", 2, "Routine checks") in tree


# Which earlier section a head copies.


def _sections(ext: Extraction, heads: dict[int, tuple[str, str]]) -> list[dict]:
    return [{"flags": [], "first_line": i, "number": num, "title": title, "level": 2}
            for i, (num, title) in sorted(heads.items())]


def test_the_source_is_the_latest_section_with_the_same_words():
    # A contents line in large bold on page 1, the real heading in body type on page 2, and a head in body type on
    # page 4. The head is plainer than the contents line only, so it is still a head, but the section it repeats is
    # the real one, which it is not plainer than: no source, so no level is changed for it.
    from section_anything.strategies.rules import copied_heads, head_sources

    rows: list[Row] = [(1, "2.1 Weekly round", 13.0, True, 72, 720), *_prose(1, 690, 40),
                       *_prose(2, 730, 12), (2, "2.1 Weekly round", BODY, False, 72, 560), *_prose(2, 535, 30),
                       *_prose(3, 730, 40),
                       (4, "2.1 Weekly round", BODY, False, 72, HEAD_Y), *_prose(4, 730, 40)]
    ext = _ext(rows)
    at = [i for i, ln in enumerate(ext.lines) if ln.text == "2.1 Weekly round"]
    sections = _sections(ext, {i: ("2.1", "Weekly round") for i in at})
    assert head_sources(sections, ext) == {2: None}
    assert copied_heads(sections, ext) == {2}


def test_the_source_is_the_latest_section_when_the_head_is_plainer_than_it():
    from section_anything.strategies.rules import head_sources

    rows: list[Row] = [(1, "2.1 Weekly round", 13.0, True, 72, 720), *_prose(1, 690, 40),
                       *_prose(2, 730, 12), (2, "2.1 Weekly round", 13.0, True, 72, 560), *_prose(2, 535, 30),
                       *_prose(3, 730, 40),
                       (4, "2.1 Weekly round", BODY, False, 72, HEAD_Y), *_prose(4, 730, 40)]
    ext = _ext(rows)
    at = [i for i, ln in enumerate(ext.lines) if ln.text == "2.1 Weekly round"]
    assert head_sources(_sections(ext, {i: ("2.1", "Weekly round") for i in at}), ext) == {2: 1}


def test_no_lines_no_heads():
    from section_anything.strategies.rules import head_sources, reopened_levels

    ext = Extraction([], [], "")
    assert head_sources([], ext) == {}
    assert reopened_levels([], ext, head_sources([], ext), set()) == {}
