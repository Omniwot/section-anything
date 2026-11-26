"""Section titles as the result writes them (research finding F145): run-in headings cut before their paragraph,
wrapped titles completed, ligatures spelled out; numbers stay as printed. Each rule with the cases it must leave
alone. No model."""

from __future__ import annotations

import asyncio

import pytest

from section_anything import pipeline
from section_anything.extract import Extraction, Line, Page
from section_anything.strategies.rules import _finish_title, headings_at
from section_anything.titles import run_in_end, tidy_title

BODY = "the paragraph goes on in the regular face at body size, as paragraphs do, to the right margin"


RIGHT = 540.0  # the column's right edge


def _ext(rows: list[tuple]) -> Extraction:
    """rows: (text, size, bold, italic[, full]); one page, each row set under the one before at 1.2 times its size.
    A full row reaches the column's right edge, as the lines of a justified paragraph do."""
    lines, cursor, y = [], 0, 780.0
    for i, (text, size, bold, italic, *full) in enumerate(rows):
        if i:
            y -= 1.2 * max(size, rows[i - 1][1])
        x1 = RIGHT if full and full[0] else min(72 + 0.5 * size * len(text), RIGHT)
        lines.append(Line(i=i, page=1, text=text, x0=72, y0=y, x1=x1, y1=y + size, size=size, bold=bold,
                          start=cursor, end=cursor + len(text), italic=italic))
        cursor += len(text) + 1
    page = Page(n=1, width=612, height=800, origin_x=0, origin_y=0, rotation=0, has_text=True)
    return Extraction([page], lines, "\n".join(r[0] for r in rows))


def _body(n: int = 3) -> list[tuple]:
    return [(BODY, 10.0, False, False, True)] * n


def _read(rows: list[tuple], start: int = 0) -> tuple[str, str]:
    ext = _ext(rows)
    _, num, _, _, shown = headings_at(ext, [start])[start]
    return num, shown


# (a) Run-in headings


@pytest.mark.parametrize(("text", "title"), [
    ("Xibor rates, OIS rates and spot spreads. The underlying quantities of", "Xibor rates, OIS rates and spot spreads"),
    ("Acknowledgements. I would like to thank", "Acknowledgements"),
    ("Results shown in Fig. 2 for the U.S. market. We find", "Results shown in Fig. 2 for the U.S. market"),
    ("Comparison of methods, e.g. sampling vs. search. Then", "Comparison of methods, e.g. sampling vs. search"),
])
def test_run_in_end_finds_the_first_sentence_end(text: str, title: str) -> None:
    cut = run_in_end(text)
    assert cut is not None and text[:cut] == title


@pytest.mark.parametrize("text", [
    # The first sentence end is not cut, so nothing is: never a later sentence inside the paragraph.
    "Related work and state of the art. We survey prior methods. The first",
    "Extension to Model 2. We now extend the model. Then",
    "Proof of Theorem 3. Let X be finite. Then",
    "Lemma 2. Suppose that f is continuous",  # a number before the dot
    "Part II. Background and scope",  # a Roman numeral
    "Appendix A. Proofs of the lemmas",  # a letter
    "Notes on the U.S. Tax code",  # initials
    "Interpolation. and then lower case",  # no capital after the dot
    "A title with no sentence end at all",
    "Ends with a dot.",
])
def test_run_in_end_leaves_numbers_initials_and_abbreviations(text: str) -> None:
    assert run_in_end(text) is None


def test_run_in_heading_is_cut_before_its_paragraph() -> None:
    rows = [("2.1. Xibor rates, OIS rates and spot spreads. The underlying quantities of", 10.0, False, False, True),
            *_body()]
    assert _read(rows) == ("2.1.", "Xibor rates, OIS rates and spot spreads")
    # The title the pipeline's checks read stays the line as Free reads it; only the shown title is cut.
    ext = _ext(rows)
    assert headings_at(ext, [0])[0][2] == "Xibor rates, OIS rates and spot spreads. The underlying quantities of"


def test_bold_run_in_heading_is_cut() -> None:
    rows = [("1.2. Portfolios and constraints. A financial agent starts with some", 10.0, True, False, True), *_body()]
    assert _read(rows) == ("1.2.", "Portfolios and constraints")


@pytest.mark.parametrize("text", ["Background. Related work", "Experiment and theory. A comparison"])
@pytest.mark.parametrize("bold", [True, False])
def test_heading_alone_on_its_line_over_its_paragraph_is_not_cut(text: str, bold: bool) -> None:
    # The line stops well short of the paragraph's right edge: it does not run on into the paragraph under it.
    assert _read([(text, 10.0, bold, False), *_body()])[1] == text


def test_title_alone_on_its_line_is_not_cut() -> None:
    # The line stops at the title: the next line is in another style (a larger, bold heading), not its paragraph.
    rows = [("Experiment and theory. A comparison", 10.0, False, False), ("2 Methods", 14.0, True, False), *_body()]
    assert _read(rows)[1] == "Experiment and theory. A comparison"


def test_large_title_with_a_sentence_inside_is_not_cut() -> None:
    # A document title set large, its second line in the same style: not a run-in heading.
    rows = [("Collapse of Molecular Cloud Cores. Magnetic Braking of", 17.0, True, False),
            ("Prolate and Oblate Cores", 17.0, True, False), ("A. Author", 12.0, False, False), *_body()]
    assert "Magnetic Braking" in _read(rows)[1]


def test_run_in_cut_leaves_the_document_text_and_offsets() -> None:
    rows = [("Big Title Of The Paper", 20.0, True, False), *_body(),
            ("2.1. Xibor rates. The underlying quantities of", 10.0, False, False, True), *_body()]
    ext = _ext(rows)
    text = ext.text
    secs = asyncio.run(pipeline.run(ext, "rules", "", 0.0))[1]
    assert ext.text == text
    sec = next(s for s in secs if s["first_line"] == 4) if any(s["first_line"] == 4 for s in secs) else None
    if sec is not None:  # Free reads the line as a heading in this layout only if its rules take it
        assert text[sec["start"]:].startswith("2.1. Xibor rates. The underlying")


# (b) Wrapped titles


def test_wrapped_title_takes_its_second_line_in_the_same_style() -> None:
    rows = [("B. Computing a Utility Vector for the Players: Use of", 10.0, False, True),
            ("Nucleolus", 10.0, False, True), *_body()]
    assert _read(rows) == ("B.", "Computing a Utility Vector for the Players: Use of Nucleolus")


def test_wrapped_title_stops_at_body_type() -> None:
    rows = [("A heading set in body type that stops", 10.0, False, False), ("here on the next line", 10.0, False, False),
            *_body()]
    assert _read(rows)[1] == "A heading set in body type that stops"


def test_wrapped_title_stops_at_a_numbered_line_and_after_a_sentence_end() -> None:
    rows = [("2 Results of the experiment", 12.0, True, False), ("2.1 First results", 12.0, True, False), *_body()]
    assert _read(rows)[1] == "Results of the experiment"
    # A title that has ended takes no line (here even one Free would not join, so `stop` is empty).
    ext = _ext([("Discussion of the results.", 12.0, True, False), ("Further remarks", 12.0, True, False), *_body()])
    assert _finish_title(ext, ext.lines[0], "Discussion of the results.", set(), set(), 10.0) == "Discussion of the results."
    ext = _ext([("Discussion of the", 12.0, True, False), ("results", 12.0, True, False), *_body()])
    assert _finish_title(ext, ext.lines[0], "Discussion of the", set(), set(), 10.0) == "Discussion of the results"
    assert _finish_title(ext, ext.lines[0], "Discussion of the", {1}, set(), 10.0) == "Discussion of the"


def test_a_paragraph_in_the_heading_style_is_not_a_wrapped_title() -> None:
    rows = [("A bold paragraph that runs on", 10.0, True, False)] + [("and on in bold for", 10.0, True, False)] * 4
    assert _read(rows + _body())[1] == "A bold paragraph that runs on"


def test_wrapped_title_does_not_take_a_theorem_statement_or_a_wide_paragraph_line() -> None:
    rows = [("Lemma 2. Suppose that f satisfies no identity and let n", 10.0, False, True),
            ("be a set of variables.", 10.0, False, True), *_body()]
    assert _read(rows)[1] == "Lemma 2. Suppose that f satisfies no identity and let n"
    rows = [("Abstract", 9.0, False, False),
            ("We study the sectioning of long documents by their headings and report on it", 9.0, False, False),
            *_body()]
    assert _read(rows)[1] == "Abstract"


def test_wrapped_title_does_not_take_another_start() -> None:
    ext = _ext([("Two short headings set", 12.0, True, False), ("one right under the other", 12.0, True, False), *_body()])
    heads = headings_at(ext, [0, 1])
    assert heads[0][4] == "Two short headings set"
    assert heads[1][4] == "one right under the other"


# (c) Ligatures, in every mode's result


def test_tidy_title_spells_out_ligatures() -> None:
    assert tidy_title("Preliminaries on aﬃne processes, ﬁnite ﬂows, eﬀects, baﬄe, ﬅ ﬆ") == (
        "Preliminaries on affine processes, finite flows, effects, baffle, st st")
    assert tidy_title("No ligature here") == "No ligature here"


def test_resolved_sections_carry_tidy_titles_but_the_text_keeps_its_ligatures() -> None:
    rows = [("A Study of Sectioning", 20.0, True, False), *_body(),
            ("1. Eﬀects of ﬁnite size", 14.0, True, False), *_body(),
            ("2. Results", 14.0, True, False), *_body()]
    ext = _ext(rows)
    text = ext.text
    secs = asyncio.run(pipeline.run(ext, "rules", "", 0.0))[1]
    heads = [(s["number"], s["title"]) for s in secs]
    assert ("1.", "Effects of finite size") in heads and ("2.", "Results") in heads  # numbers as printed
    assert ext.text == text and "Eﬀects of ﬁnite" in ext.text
    sec = next(s for s in secs if s["number"] == "1.")
    assert text[sec["start"]:sec["start"] + 10] == "1. Eﬀects "


def test_standard_proposals_keep_the_read_title_and_carry_the_shown_one() -> None:
    from section_anything.strategies.llm_text import TextSection, _proposals

    ext = _ext([("Big Title Of The Paper", 20.0, True, False), *_body(),
                ("2.1. Xibor rates. The underlying quantities of", 10.0, False, False, True), *_body()])
    raw = _proposals(ext, [TextSection(start_line=4, level=2, title_from_text=True, title="")])[0]
    assert raw.title == "Xibor rates. The underlying quantities of"  # what the model's next window and checks read
    assert raw.shown_title == "Xibor rates" and raw.number == "2.1."
    own = _proposals(ext, [TextSection(start_line=4, level=2, title_from_text=False, title="A model title")])[0]
    assert own.title == "A model title" and own.shown_title is None


def test_show_titles_shows_the_shown_title_except_on_front_matter_and_model_titles() -> None:
    secs = [
        {"number": "2.1.", "title": "Xibor rates. The", "shown_title": "Xibor rates", "flags": [], "title_from_text": True},
        {"number": "", "title": "Front matter", "shown_title": "Cut", "flags": ["front_matter"], "title_from_text": False},
        {"number": "A.", "title": "Eﬀects", "flags": []},
    ]
    pipeline.show_titles(secs)
    assert [(s["number"], s["title"]) for s in secs] == [("2.1.", "Xibor rates"), ("", "Front matter"), ("A.", "Effects")]
    assert all("shown_title" not in s for s in secs)


# (b) Short endings and sizes that differ by rounding


@pytest.mark.parametrize("end", ["AI", "of", "US", "Go"])
def test_wrapped_title_takes_a_short_last_word(end: str) -> None:
    ext = _ext([("Computing Utility Vectors with", 12.0, True, False), (end, 12.0, True, False), *_body()])
    assert _finish_title(ext, ext.lines[0], "Computing Utility Vectors with", set(), set(), 10.0) == (
        f"Computing Utility Vectors with {end}")


@pytest.mark.parametrize("end", ["k 1", "(ms)", "e-1"])
def test_wrapped_title_does_not_take_maths_or_units(end: str) -> None:
    ext = _ext([("Computing Utility Vectors with", 12.0, True, False), (end, 12.0, True, False), *_body()])
    assert _finish_title(ext, ext.lines[0], "Computing Utility Vectors with", set(), set(), 10.0) == (
        "Computing Utility Vectors with")


def test_wrapped_title_joins_sizes_that_differ_by_rounding_only() -> None:
    ext = _ext([("Computing Utility Vectors with", 11.9552, True, False), ("Nucleolus", 11.955, True, False), *_body()])
    assert _finish_title(ext, ext.lines[0], "Computing Utility Vectors with", set(), set(), 10.0) == (
        "Computing Utility Vectors with Nucleolus")
    ext = _ext([("Computing Utility Vectors with", 12.0, True, False), ("Nucleolus", 11.5, True, False), *_body()])
    assert _finish_title(ext, ext.lines[0], "Computing Utility Vectors with", set(), set(), 10.0) == (
        "Computing Utility Vectors with")


# Every exit hands out shown titles; later steps find the heading line whatever its ligatures


def test_free_sections_hand_out_shown_titles_unless_asked_for_the_internal_form() -> None:
    rows = [("A Study of Sectioning", 20.0, True, False), *_body(),
            ("1. Eﬀects of ﬁnite size", 14.0, True, False), *_body(), ("2. Results", 14.0, True, False), *_body()]
    secs = asyncio.run(pipeline.free_sections(_ext(rows)))
    assert all("shown_title" not in s for s in secs) and any(s["title"] == "Effects of finite size" for s in secs)
    inner = asyncio.run(pipeline.free_sections(_ext(rows), internal=True))
    assert all("shown_title" in s for s in inner) and any(s["title"] == "Eﬀects of ﬁnite size" for s in inner)


def test_heading_line_is_found_when_only_the_title_spells_out_ligatures() -> None:
    from section_anything import chunking, export, references
    from section_anything.titles import fold

    sec = {"number": "1.", "title": "Effects of finite size", "flags": [], "text": "1. Eﬀects of ﬁnite size\nBody here"}
    assert fold("1. Eﬀects of ﬁnite size") == fold("1. Effects of finite size")
    assert chunking._body(sec) == "Body here"
    assert references._heading_end(sec, sec["text"]) == len("1. Eﬀects of ﬁnite size\n")
    ext = _ext([("1. Eﬀects of ﬁnite", 14.0, True, False), ("size", 14.0, True, False), *_body()])
    assert export.heading_lines(ext.lines, "1. Effects of finite size") == 2
