"""Bookmarks matched to heading lines with the section numbers set aside: outline writers and typesetters number a
heading differently ("Results" for the printed "IV. RESULTS", "III-B Load" for "B. Load")."""

from __future__ import annotations

import asyncio

from section_anything.extract import Extraction, Line, OutlineItem, Page
from section_anything.llm import Usage
from section_anything.strategies.base import Context
from section_anything.strategies.rules import RulesStrategy, _word_label_number
from section_anything.structure import anchor_bookmarks, number_parts, same_number

BODY = "Ordinary body text runs here for a while and says nothing."


def _ext(rows: list[tuple[int, str, float, bool, float, float]], outline: list[OutlineItem]) -> Extraction:
    """An extraction from (page, text, size, bold, x0, y0) rows, in reading order."""
    lines, pos = [], 0
    for i, (page, text, size, bold, x0, y0) in enumerate(rows):
        lines.append(Line(i=i, page=page, text=text, x0=x0, y0=y0, x1=x0 + 5.5 * len(text), y1=y0 + size,
                          size=size, bold=bold, start=pos, end=pos + len(text)))
        pos += len(text) + 1
    pages = [Page(n=n, width=612, height=792, origin_x=0, origin_y=0, rotation=0, has_text=True)
             for n in range(1, max(r[0] for r in rows) + 1)]
    return Extraction(pages, lines, "\n".join(ln.text for ln in lines), outline=outline)


def _paper() -> list[tuple[int, str, float, bool, float, float]]:
    return [(1, "I. INTRODUCTION", 8, False, 72, 700), (1, BODY, 10, False, 72, 680), (1, BODY, 10, False, 72, 668),
            (1, "II. METHODS", 8, False, 72, 640), (1, BODY, 10, False, 72, 620),
            (1, "A. Sampling", 10, False, 72, 600), (1, BODY, 10, False, 72, 580),
            (1, "B. Computational load", 10, False, 72, 560), (1, BODY, 10, False, 72, 540),
            (1, "1) Memory use: it grows with the number of samples taken.", 10, False, 72, 520),
            (1, "III. RESULTS", 8, False, 72, 480), (1, "The results follow from the methods.", 10, False, 72, 460)]


def _at(ext: Extraction, text: str) -> float:
    return next(ln.y1 for ln in ext.lines if ln.text == text) + 2


def test_number_parts_and_numbers_that_can_name_one_heading():
    assert number_parts("III-B1") == ["iii", "b", "1"] and number_parts("Appendix A.2") == ["a", "2"]
    assert same_number("III-A", "A.") and same_number("IV-B2", "2)") and same_number("Appendix B", "B.")
    assert not same_number("3.1", "4.1") and not same_number("III-A", "B.")


def test_bookmark_without_a_number_names_the_numbered_line():
    ext = _ext(_paper(), [])
    ext.outline = [OutlineItem(1, "Introduction", 1, _at(ext, "I. INTRODUCTION")), OutlineItem(1, "Methods", 1, _at(ext, "II. METHODS")),
                   OutlineItem(1, "Results", 1, _at(ext, "III. RESULTS"))]
    got = [(ext.lines[a.line].text, a.number, a.title, a.aside) for a in anchor_bookmarks(ext)]
    assert got == [("I. INTRODUCTION", "I.", "Introduction", True), ("II. METHODS", "II.", "Methods", True),
                   ("III. RESULTS", "III.", "Results", True)]


def test_bookmark_with_its_parents_number_names_the_line_with_its_own():
    ext = _ext(_paper(), [])
    ext.outline = [OutlineItem(2, "II-A Sampling", 1, _at(ext, "A. Sampling")),
                   OutlineItem(2, "II-B Computational load", 1, _at(ext, "B. Computational load"))]
    got = [(ext.lines[a.line].text, a.number, a.title) for a in anchor_bookmarks(ext)]
    assert got == [("A. Sampling", "A.", "Sampling"), ("B. Computational load", "B.", "Computational load")]


def test_numbers_that_differ_do_not_name_one_heading():
    ext = _ext(_paper(), [])
    ext.outline = [OutlineItem(2, "II-C Sampling", 1, _at(ext, "A. Sampling"))]
    assert anchor_bookmarks(ext) == []


def test_bookmark_with_a_number_names_the_title_printed_alone_but_not_running_text():
    rows = [(1, "Methods", 14, True, 72, 700), (1, BODY, 10, False, 72, 680),
            (1, "Results are shown in the next table.", 10, False, 72, 660), (1, BODY, 10, False, 72, 640)]
    ext = _ext(rows, [])
    ext.outline = [OutlineItem(1, "2 Methods", 1, 716), OutlineItem(1, "3 Results", 1, 672)]
    (a,) = anchor_bookmarks(ext)
    assert (a.line, a.number, a.title) == (0, "2", "Methods")


def test_line_away_from_the_bookmark_is_not_taken_unless_it_is_the_only_one():
    rows = [(1, "Summary", 14, True, 72, 700), (1, "1. Results", 10, False, 90, 680), (1, "2. Outlook", 10, False, 90, 668),
            (1, BODY, 10, False, 72, 640), (1, "3. Results", 12, True, 72, 400), (1, BODY, 10, False, 72, 380)]
    ext = _ext(rows, [OutlineItem(1, "Results", 1, 414)])
    (a,) = anchor_bookmarks(ext)
    assert a.line == 4  # the line at the bookmark, not the list item higher up
    ext = _ext(rows, [OutlineItem(1, "Results", 1, 200)])
    assert anchor_bookmarks(ext) == []  # the bookmark points under both lines
    ext = _ext(rows, [OutlineItem(1, "Outlook", 1, 790)])
    (a,) = anchor_bookmarks(ext)
    assert a.line == 2  # a bookmark at the top of the page: the only line it can name


def test_line_that_names_the_bookmark_as_it_stands_keeps_it():
    rows = [(1, "Results", 14, True, 72, 700), (1, BODY, 10, False, 72, 680), (1, "4. Results", 14, True, 72, 600),
            (1, BODY, 10, False, 72, 580)]
    ext = _ext(rows, [OutlineItem(1, "Results", 1, 716)])
    (a,) = anchor_bookmarks(ext)
    assert (a.line, a.aside) == (0, False)


def _free(ext: Extraction) -> list[tuple[int, str, str, int]]:
    ctx = Context(model="", usage=Usage(), cost_cap_usd=0.0)
    out = asyncio.run(RulesStrategy().run(ext, ctx))
    return [(s.start_line, s.number, s.title, s.level) for s in out]


def _report() -> Extraction:
    rows = [(1, "Chapter 1", 14, False, 72, 720), (1, "Sampling", 24, True, 72, 690), (1, BODY, 10, False, 72, 660),
            (1, BODY, 10, False, 72, 648), (1, "1.1 Plan", 14, True, 72, 620), (1, BODY, 10, False, 72, 600),
            (1, BODY, 10, False, 72, 588), (1, "1.2 Sites", 14, True, 72, 560), (1, "1.2.1 Northern sites", 12, True, 72, 540),
            (1, BODY, 10, False, 72, 520), (1, BODY, 10, False, 72, 508), (1, "1.2.2 Southern sites", 12, True, 72, 480),
            (1, BODY, 10, False, 72, 460), (1, BODY, 10, False, 72, 448),
            (2, "Chapter 2", 14, False, 72, 720), (2, "Analysis", 24, True, 72, 690), (2, BODY, 10, False, 72, 660),
            (2, BODY, 10, False, 72, 648), (2, "2.1 Models", 14, True, 72, 620), (2, BODY, 10, False, 72, 600),
            (2, BODY, 10, False, 72, 588)]
    ext = _ext(rows, [])
    y = {ln.text: ln.y1 + 2 for ln in ext.lines}
    ext.outline = [OutlineItem(1, "Field report", 1, 790), OutlineItem(2, "Sampling", 1, y["Sampling"]),
                   OutlineItem(3, "Plan", 1, y["1.1 Plan"]), OutlineItem(4, "Northern sites", 1, y["1.2.1 Northern sites"]),
                   OutlineItem(4, "Southern sites", 1, y["1.2.2 Southern sites"]), OutlineItem(2, "Analysis", 2, y["Analysis"]),
                   OutlineItem(3, "Models", 2, y["2.1 Models"])]
    return ext


def test_heading_starts_at_the_bare_label_above_the_line_the_outline_names():
    got = {title: (line, number) for line, number, title, _level in _free(_report())}
    assert got["Sampling"] == (0, "Chapter 1") and got["Analysis"] == (14, "Chapter 2")


def test_numbered_heading_above_its_first_subsection_is_kept_at_the_outlines_depth():
    got = {number: (title, level) for _line, number, title, level in _free(_report())}
    # "1.2 Sites" has no outline entry and stands on the line above the entry "1.2.1". The outline puts "1.1" at
    # level 3 (under the document and its chapter), so "1.2" goes there too; without that it would sit at level 2.
    assert got["1.2"] == ("Sites", 3)
    assert got["1.1"] == ("Plan", 3) and got["1.2.1"] == ("Northern sites", 4)


def _manual(labels: tuple[str, str], numbers: tuple[str, str] = ("", "")) -> Extraction:
    """A manual whose chapters open with a label line above the title line, both in the heading type; the outline
    names the title line."""
    rows = []
    for page, label, title, sub in ((1, labels[0], "PREREQUISITES", "1.1 Supported systems"),
                                    (2, labels[1], "INSTALLATION", "2.1 Prepare environment")):
        rows += [(page, label, 14, True, 480, 720), (page, title, 14, True, 420, 690), (page, BODY, 10, False, 72, 660),
                 (page, BODY, 10, False, 72, 648), (page, sub, 12, True, 72, 620), (page, BODY, 10, False, 72, 600),
                 (page, BODY, 10, False, 72, 588)]
    ext = _ext(rows, [])
    y = {ln.text: ln.y1 + 2 for ln in ext.lines}
    ext.outline = [OutlineItem(1, f"{numbers[0]} Prerequisites".strip(), 1, y["PREREQUISITES"]),
                   OutlineItem(2, "Supported systems", 1, y["1.1 Supported systems"]),
                   OutlineItem(1, f"{numbers[1]} Installation".strip(), 2, y["INSTALLATION"]),
                   OutlineItem(2, "Prepare environment", 2, y["2.1 Prepare environment"])]
    return ext


def test_number_words_of_bare_labels():
    assert _word_label_number("ONE") == 1 and _word_label_number("Chapter Two") == 2
    assert _word_label_number("TWENTYONE") == 21 and _word_label_number("Forty-one") == 41
    assert _word_label_number("PART NINETEEN:") == 19 and _word_label_number("thirty") == 30
    assert _word_label_number("ONE PREREQUISITES") is None and _word_label_number("Someone") is None
    assert _word_label_number("Chapter") is None and _word_label_number("Tension") is None


def test_heading_starts_at_a_label_written_as_a_number_word():
    for labels in (("ONE", "TWO"), ("CHAPTER ONE", "CHAPTER TWO")):
        got = {title: (line, number) for line, number, title, _level in _free(_manual(labels))}
        assert got["Prerequisites"] == (0, labels[0]) and got["Installation"] == (7, labels[1])
        starts = [line for line, *_ in _free(_manual(labels))]
        assert starts == sorted(set(starts)) and 1 not in starts and 8 not in starts  # one section per chapter


def test_number_word_label_must_agree_with_the_entrys_own_number():
    got = {title: line for line, _number, title, _level in _free(_manual(("ONE", "TWO"), ("1", "2")))}
    assert got["Prerequisites"] == 0 and got["Installation"] == 7
    # "TWO" over an entry numbered 1 and "ONE" over an entry numbered 2 are not those entries' labels.
    got = {title: line for line, _number, title, _level in _free(_manual(("TWO", "ONE"), ("1", "2")))}
    assert got["Prerequisites"] == 1 and got["Installation"] == 8


def _paper_with_contents() -> Extraction:
    """A paper whose second page prints a contents list and, right under it, the first heading with its number
    split off the title ("1" | "Introduction" on one baseline); the bookmarks carry no numbers."""
    heads = ["1 Introduction", "2 Methodology", "3 Simulations", "4 Results", "5 Summary and Conclusions"]
    rows = [(1, "Sound horizons in merger catalogues", 24, True, 85, 680), (1, BODY, 10, False, 85, 640),
            (2, "Contents", 12, True, 85, 730)]
    rows += [(2, h, 10, True, 85, 705 - 14 * k) for k, h in enumerate(heads)]
    rows += [(2, "1", 12, True, 85, 600), (2, "Introduction", 12, True, 100, 600)]
    rows += [(2, f"{BODY} {k}", 10, False, 85, 580 - 12 * k) for k in range(6)]
    for page, h in enumerate(heads[1:], start=3):
        rows += [(page, h, 12, True, 85, 720)] + [(page, f"{BODY} {page}.{k}", 10, False, 85, 700 - 12 * k) for k in range(6)]
    ext = _ext(rows, [])
    y = {ln.text: ln.y1 + 2 for ln in ext.lines if ln.size == 12}
    ext.outline = [OutlineItem(1, "Introduction", 2, y["Introduction"])]
    ext.outline += [OutlineItem(1, h.split(" ", 1)[1], page, y[h]) for page, h in enumerate(heads[1:], start=3)]
    return ext


def test_number_of_the_first_heading_under_a_contents_list_is_no_contents_line():
    from section_anything.structure import toc_of

    ext = _paper_with_contents()
    number = next(ln.i for ln in ext.lines if ln.text == "1")
    entries = {ln.i for ln in ext.lines if ln.page == 2 and ln.size == 10 and ln.bold}
    assert entries <= toc_of(ext).lines and number not in toc_of(ext).lines


def test_bookmark_named_in_a_contents_list_is_placed_on_the_heading_after_it():
    from section_anything import pipeline

    ext = _paper_with_contents()
    number = next(ln.i for ln in ext.lines if ln.text == "1")
    sections = asyncio.run(pipeline.run(ext, "rules", "", 0.0))[1]
    got = {s["title"]: (s["first_line"], s["number"]) for s in sections}
    assert got["Introduction"] == (number, "1")
    assert [s["title"] for s in sections].count("Introduction") == 1
    assert {"Methodology", "Simulations", "Results", "Summary and Conclusions"} <= set(got)


def test_outline_heading_does_not_start_on_a_contents_line():
    """Whatever makes the line above a contents line, the heading the outline names stays in the body: it starts
    at its title line and is not dropped with the contents."""
    from section_anything.structure import toc_with

    ext = _paper_with_contents()
    number = next(ln.i for ln in ext.lines if ln.text == "1")

    class Listed(RulesStrategy):
        def contents(self, ext):
            return toc_with(ext, {number})

    ctx = Context(model="", usage=Usage(), cost_cap_usd=0.0)
    got = {s.title: (s.start_line, s.number) for s in asyncio.run(Listed().run(ext, ctx))}
    assert got["Introduction"] == (number + 1, "")


def _two_columns(abstract_x: float = 72, abstract_y: float = 700) -> Extraction:
    """A two-column first page: "Abstract" heads the left column and "1 Introduction" the right one at the same
    height; the extraction reads the two headings one after the other, then the text. The outline starts at the
    introduction."""
    rows = [(1, "A study of sampling plans", 18, True, 72, 750), (1, "Abstract", 12, True, abstract_x, abstract_y),
            (1, "1 Introduction", 12, True, 320, 700), (1, BODY, 10, False, 72, 680), (1, BODY, 10, False, 72, 668),
            (1, BODY, 10, False, 320, 680), (1, BODY, 10, False, 320, 668), (1, "2 Methods", 12, True, 320, 640),
            (1, BODY, 10, False, 320, 620), (1, BODY, 10, False, 320, 608), (2, "3 Results", 12, True, 72, 700),
            (2, BODY, 10, False, 72, 680), (2, BODY, 10, False, 72, 668)]
    ext = _ext(rows, [])
    y = {ln.text: ln.y1 + 2 for ln in ext.lines}
    ext.outline = [OutlineItem(1, "1 Introduction", 1, y["1 Introduction"]), OutlineItem(1, "2 Methods", 1, y["2 Methods"]),
                   OutlineItem(1, "3 Results", 2, y["3 Results"])]
    return ext


def test_heading_level_with_an_outline_entry_in_the_next_column_is_kept():
    got = {title: line for line, _number, title, _level in _free(_two_columns())}
    assert got["Abstract"] == 1 and got["Introduction"] == 2


def test_heading_straight_over_an_outline_entry_in_its_own_type_is_still_not_kept():
    # The same line in the entry's column, over it: a stray line or a first line, as before.
    got = {title for _line, _number, title, _level in _free(_two_columns(abstract_x=320, abstract_y=716))}
    assert "Abstract" not in got and "Introduction" in got


def _parts(part_size: float = 20, part: str = "Section 4: Squared-loss algorithms") -> Extraction:
    """A part title set larger than the headings, on the line above the first section of the part; the outline names
    that section without its letter and has no usable entry for the part."""
    rows = [(1, "A Proofs for the first part", 14, True, 72, 720), (1, BODY, 10, False, 72, 700),
            (1, BODY, 10, False, 72, 688), (1, "B Further proofs", 14, True, 72, 660), (1, BODY, 10, False, 72, 640),
            (1, BODY, 10, False, 72, 628),
            (2, "Part III", 14, True, 72, 740), (2, part, part_size, True, 72, 712),
            (2, "I Overview of the algorithms", 14, True, 72, 680), (2, BODY, 10, False, 72, 660),
            (2, BODY, 10, False, 72, 648), (2, "J Analysis of the objective", 14, True, 72, 620),
            (2, BODY, 10, False, 72, 600), (2, BODY, 10, False, 72, 588)]
    ext = _ext(rows, [])
    y = {ln.text: ln.y1 + 2 for ln in ext.lines}
    ext.outline = [OutlineItem(1, "Proofs for the first part", 1, y["A Proofs for the first part"]),
                   OutlineItem(1, "Further proofs", 1, y["B Further proofs"]),
                   OutlineItem(1, "Overview of the algorithms", 2, y["I Overview of the algorithms"]),
                   OutlineItem(1, "Analysis of the objective", 2, y["J Analysis of the objective"])]
    return ext


def test_larger_part_title_above_an_outline_entry_is_kept():
    got = {title: (line, number) for line, number, title, _level in _free(_parts())}
    assert got["Squared-loss algorithms"] == (7, "Section 4:")
    assert got["Overview of the algorithms"][0] == 8


def test_heading_above_is_judged_by_its_title_place_and_size():
    from section_anything.strategies.base import RawSection
    from section_anything.strategies.rules import _beside, _heading_above, _own_title

    def line(text: str, size: float, x0: float, y0: float, page: int = 1) -> Line:
        return Line(i=0, page=page, text=text, x0=x0, y0=y0, x1=x0 + 5.5 * len(text), y1=y0 + size, size=size,
                    bold=True, start=0, end=len(text))

    def sec(title: str, number: str = "") -> RawSection:
        return RawSection(title=title, level=1, number=number, start_marker=f"{number} {title}".strip(), start_line=0)

    entry, below = line("I Overview", 14, 72, 680), sec("Overview", "I")
    big, label, word = line("Section 4: Losses", 20, 72, 712), line("Part III", 20, 72, 712), line("FOUR", 20, 72, 712)
    assert _own_title(sec("Losses", "Section 4:"), big)
    assert not _own_title(sec("Part III"), label) and not _own_title(sec("FOUR"), word) and not _own_title(sec("", "4"), line("4", 20, 72, 712))
    part = sec("Losses", "Section 4:")
    assert _heading_above(part, below, True, entry, big)
    assert not _heading_above(part, below, False, entry, big)  # only over an entry placed with the numbers set aside
    assert not _heading_above(sec("Part III", "Part III"), below, True, entry, label)  # a bare label belongs to the heading under it
    assert not _heading_above(part, below, True, entry, line("Section 4: Losses", 14.5, 72, 712))
    assert not _heading_above(part, below, True, entry, line("Section 4: Losses", 20, 72, 712, page=2))
    left, right = line("Abstract", 12, 72, 700), line("1", 12, 320, 700)
    assert _beside(left, right) and not _beside(left, line("1", 12, 320, 660)) and not _beside(left, line("1", 12, 72, 700))
    assert not _beside(left, line("1", 12, 320, 700, page=2))
    assert _heading_above(sec("Abstract"), sec("Introduction", "1"), False, right, left)
    assert not _heading_above(sec("Abstract"), sec("Introduction", "1"), False, line("1", 12, 72, 684), left)
    assert not _heading_above(sec("Abstract 1 Introduction"), sec("Introduction", "1"), False, right, left)  # takes the line in


def _theme_manual(item: str = "1. Global properties.") -> Extraction:
    """A manual page where "7.3.1 Global properties" stands directly above "7.3.2 Format" in the same type with no
    text between; every bookmark of the page points at the top of the page, and the words of the first also stand
    in a numbered list item, so that bookmark finds no line of its own."""
    rows = [(1, "7.3 Theme file manual", 14, True, 72, 720), (1, BODY, 10, False, 72, 700),
            (1, "The theme file has two kinds of statements:", 10, False, 72, 688), (1, item, 10, False, 80, 676),
            (1, "2. Component construction.", 10, False, 80, 664),
            (1, "7.3.1 Global properties", 12, True, 72, 640), (1, "7.3.2 Format", 12, True, 72, 620),
            (1, BODY, 10, False, 72, 600), (1, BODY, 10, False, 72, 588),
            (2, "7.3.3 Global property list", 12, True, 72, 720), (2, BODY, 10, False, 72, 700), (2, BODY, 10, False, 72, 688)]
    return _ext(rows, [OutlineItem(1, "Theme file manual", 1, 790), OutlineItem(2, "Global properties", 1, 790),
                       OutlineItem(2, "Format", 1, 790), OutlineItem(2, "Global property list", 2, 790)])


def test_numbered_heading_the_bookmarks_list_is_not_the_first_line_of_the_heading_under_it():
    from section_anything.structure import unplaced_bookmarks

    ext = _theme_manual()
    assert [it.title for it in unplaced_bookmarks(ext)] == ["Global properties"]
    got = {number: (line, title, level) for line, number, title, level in _free(ext)}
    assert got["7.3.1"] == (5, "Global properties", 2) and got["7.3.2"] == (6, "Format", 2)


def test_heading_over_an_outline_entry_that_no_bookmark_lists_is_still_dropped():
    ext = _theme_manual()
    ext.outline = [it for it in ext.outline if it.title != "Global properties"]
    assert "7.3.1" not in {number for _line, number, _title, _level in _free(ext)}


def _chapter_pages(top_line: tuple[str, float, float]) -> Extraction:
    """Three pages of a chapter; page 3 opens with `top_line` (text, size, y0) directly above "2.3 Methods", which
    the outline names. Running text starts at y 730 on page 2, the top of the text block."""
    text, size, y0 = top_line
    rows = [(1, "2 Background", 18, True, 72, 712), (1, BODY, 10, False, 72, 690), (1, BODY, 10, False, 72, 678),
            (1, "2.1 Scope", 14, True, 72, 650), (1, BODY, 10, False, 72, 630), (1, BODY, 10, False, 72, 618),
            (2, "The running text of this page starts at the top of the text block.", 10, False, 72, 730),
            (2, BODY, 10, False, 72, 718), (2, "2.2 Terms", 14, True, 72, 690),
            (2, BODY, 10, False, 72, 670), (2, BODY, 10, False, 72, 658),
            (3, text, size, True, 72, y0), (3, "2.3 Methods", 14, True, 72, 700), (3, BODY, 10, False, 72, 680),
            (3, BODY, 10, False, 72, 668)]
    ext = _ext(rows, [])
    y = {ln.text: ln.y1 + 2 for ln in ext.lines}
    ext.outline = [OutlineItem(1, "2 Background", 1, y["2 Background"]), OutlineItem(2, "2.1 Scope", 1, y["2.1 Scope"]),
                   OutlineItem(2, "2.2 Terms", 2, y["2.2 Terms"]), OutlineItem(2, "2.3 Methods", 3, y["2.3 Methods"])]
    return ext


def test_running_head_above_a_section_of_its_chapter_is_not_kept_as_its_parent_heading():
    from section_anything.strategies.rules import _page_head

    ext = _chapter_pages(("Chapter 2 Background", 10, 760))
    assert _page_head(ext, ext.lines[11])
    assert [line for line, _number, _title, _level in _free(ext)] == [0, 3, 8, 12]


def test_numbered_heading_at_the_top_of_the_text_block_above_its_first_subsection_is_still_kept():
    from section_anything.strategies.rules import _page_head

    ext = _chapter_pages(("2 Results", 18, 722))  # no outline entry of its own; it opens the text block of page 3
    assert not _page_head(ext, ext.lines[11])
    assert [line for line, _number, _title, _level in _free(ext)] == [0, 3, 8, 11, 12]


def test_numbered_heading_without_an_entry_takes_the_level_of_its_place_in_the_outlines_numbering():
    # Both levels are set in one type; the outline has no usable entry for "III.", between its "II." and "IV.".
    rows = [(1, "I. GENERAL RESULTS", 9, True, 72, 720), (1, BODY, 10, False, 72, 700),
            (1, "A. Equations of the model", 9, True, 72, 680), (1, BODY, 10, False, 72, 660),
            (1, "B. Boundary conditions", 9, True, 72, 640), (1, BODY, 10, False, 72, 620),
            (1, "II. ANALYTICAL INSIGHT", 9, True, 72, 600), (1, BODY, 10, False, 72, 580),
            (1, "A. Dimensionless variables", 9, True, 72, 560), (1, BODY, 10, False, 72, 540),
            (1, "B. Washout condition", 9, True, 72, 520), (1, BODY, 10, False, 72, 500),
            (2, "III. COMPARISON WITH REF. [25]", 9, True, 72, 720), (2, BODY, 10, False, 72, 700),
            (2, "IV. NUMERICAL METHODS", 9, True, 72, 680), (2, BODY, 10, False, 72, 660),
            (2, "A. Stochastic simulations", 9, True, 72, 640), (2, BODY, 10, False, 72, 620)]
    ext = _ext(rows, [])
    y = {ln.text: ln.y1 + 2 for ln in ext.lines}
    ext.outline = [OutlineItem(1, "General results", 1, y["I. GENERAL RESULTS"]),
                   OutlineItem(2, "Equations of the model", 1, y["A. Equations of the model"]),
                   OutlineItem(2, "Boundary conditions", 1, y["B. Boundary conditions"]),
                   OutlineItem(1, "Analytical insight", 1, y["II. ANALYTICAL INSIGHT"]),
                   OutlineItem(2, "Dimensionless variables", 1, y["A. Dimensionless variables"]),
                   OutlineItem(2, "Washout condition", 1, y["B. Washout condition"]),
                   OutlineItem(1, "Comparison with Ref. smith2022flows", 2, y["III. COMPARISON WITH REF. [25]"]),
                   OutlineItem(1, "Numerical methods", 2, y["IV. NUMERICAL METHODS"]),
                   OutlineItem(2, "Stochastic simulations", 2, y["A. Stochastic simulations"])]
    got = {number: level for _line, number, _title, level in _free(ext) if number.endswith(".") and number[0] in "IV"}
    assert got == {"I.": 1, "II.": 1, "III.": 1, "IV.": 1}


def _appendix(label: str = "Appendix", first: str = "A Boundary conditions") -> Extraction:
    """A paper whose appendix opens with the word "Appendix" alone on a line, in the heading type, above the first
    appendix heading; the outline names that heading without its letter."""
    rows = [(1, "1 Introduction", 14, True, 72, 720), (1, BODY, 10, False, 72, 700), (1, BODY, 10, False, 72, 688),
            (1, "2 Methods", 14, True, 72, 660), (1, BODY, 10, False, 72, 640), (1, BODY, 10, False, 72, 628),
            (2, label, 14, True, 72, 720), (2, first, 14, True, 72, 690), (2, BODY, 10, False, 72, 670),
            (2, BODY, 10, False, 72, 658), (2, "B Proofs", 14, True, 72, 630), (2, BODY, 10, False, 72, 610),
            (2, BODY, 10, False, 72, 598)]
    ext = _ext(rows, [])
    y = {ln.text: ln.y1 + 2 for ln in ext.lines}
    ext.outline = [OutlineItem(1, "Introduction", 1, y["1 Introduction"]), OutlineItem(1, "Methods", 1, y["2 Methods"]),
                   OutlineItem(1, first[2:], 2, y[first]), OutlineItem(1, "Proofs", 2, y["B Proofs"])]
    return ext


def test_heading_starts_at_the_kind_of_its_label_alone_on_the_line_above():
    got = {title: (line, number) for line, number, title, _level in _free(_appendix())}
    assert got["Boundary conditions"] == (6, "Appendix A") and got["Proofs"] == (10, "B")


def test_line_above_that_is_no_label_kind_is_not_taken_into_the_heading():
    got = {title: (line, number) for line, number, title, _level in _free(_appendix(label="Supplement"))}
    assert got["Boundary conditions"] == (7, "A")
