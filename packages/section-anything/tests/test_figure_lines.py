"""Lines of figures inside the page stay in the section text of a PDF.

The page-number test and the repeat tests of `structure._furniture` take a line that holds only figures for a page
number, wherever it stands; most such lines are cells of tables. `text_furniture_of` brings them back
(`structure._figure_lines`), while the sections are found without them as before. All pages are made up.
"""

from __future__ import annotations

import asyncio
import random

import pytest

import section_anything
from section_anything.docling_input import DoclingHints
from section_anything.extract import Extraction, Line, Page
from section_anything.export import heading_boxes, section_bodies, section_parts
from section_anything.structure import (
    _furniture_parts,
    _is_figures,
    _outermost,
    furniture_of,
    returned_figures,
    text_furniture_of,
)

W, H = 700.0, 1000.0  # so that a thousandth of the page's height is one point
WORDS = "alder birch cedar elm fir hazel larch maple oak pine rowan willow".split()


def _prose(p: int, k: int) -> str:
    return " ".join(WORDS[(p * 7 + k * 3 + j * (k % 5 + 1)) % 12] for j in range(9)) + f" {WORDS[p % 12]}{'x' * (p // 12)}."


def _doc(pages: list[list[tuple]], prose: int = 6, foot: float = 0.0) -> Extraction:
    """Pages of (x, y of the box's foot, text[, height of the box]) lines, each after `prose` lines of words that repeat
    nowhere, in the middle of the page and to the right of x = 100. `foot`: where the pages' boxes start."""
    lines: list[Line] = []
    sheets = []
    at = 0
    for p, rows in enumerate(pages, 1):
        sheets.append(Page(p, W, H, 0.0, foot, 0, True))
        for x, y, text, *tall in [(100.0, 560.0 - 14 * k, _prose(p, k)) for k in range(prose)] + rows:
            lines.append(Line(len(lines), p, text, x, y + foot, x + 5.0 * len(text), y + foot + (tall[0] if tall else 10.0),
                              10.0, False, at, at + len(text)))
            at += len(text) + 1
    return Extraction(sheets, lines, "\n".join(ln.text for ln in lines))


def _back(ext: Extraction) -> list[str]:
    """The lines that are furniture when sections are found and are in the text all the same."""
    return [ext.lines[i].text for i in sorted(furniture_of(ext) - text_furniture_of(ext))]


# -- What a line of figures is ----------------------------------------------------------------------

@pytest.mark.parametrize("text", ["7", "1,200", "12.5%", "(3)", "2024 2025", "- 4 -", "–", "—", "---", " - ", "4²", "²", "$ 9"])
def test_lines_of_figures(text):
    assert _is_figures(text)


@pytest.mark.parametrize("text", ["", " ", "..", "|", "----", "- -", "7a", "Page 7", "xii", "()", "•"])
def test_other_lines(text):
    assert not _is_figures(text)


# -- Further in than 18% of the height ---------------------------------------------------------------

@pytest.mark.parametrize("foot", [0.0, 300.0, -40.0])
def test_figures_come_back_further_than_eighteen_in_a_hundred_from_both_edges(foot):
    ext = _doc([[(300.0, 180.5, "11"), (300.0, 1000 - 180.5 - 10, "12")],
                [(300.0, 179.5, "21"), (300.0, 1000 - 179.5 - 10, "22")],
                [(300.0, 180.0, "31"), (300.0, 1000 - 180.0 - 10, "32")]], foot=foot)
    assert {ln.i for ln in ext.lines if ln.text.isdigit()} <= furniture_of(ext)
    assert _back(ext) == ["11", "12"]


def test_only_figures_come_back_by_their_place():
    ext = _doc([[(300.0, 400.0, ".."), (300.0, 420.0, "|"), (300.0, 440.0, "-"), (300.0, 700.0, "Notes")]] * 3)
    assert {ln.text for ln in ext.lines if ln.i in furniture_of(ext)} >= {"..", "|", "-", "Notes"}
    assert _back(ext) == ["-"] * 3


def test_repeated_figures_come_back_too():
    """Not only the page-number shape: a line of figures that repeats from page to page ("1,200"; "5%")."""
    ext = _doc([[(300.0, 700.0, "1,200"), (300.0, 60.0, "5%")]] * 4)
    assert {ln.text for ln in ext.lines if ln.i in furniture_of(ext)} >= {"1,200", "5%"}
    assert _back(ext) == ["1,200"] * 4


# -- Beside other figures ----------------------------------------------------------------------------

@pytest.mark.parametrize("y", [150.0, 61.0, 850.0, 929.0])  # in the outer 18%, foot and top
def test_near_the_edge_two_lines_of_figures_beside_a_third_bring_it_back(y):
    ext = _doc([[(300.0, y, "11"), (400.0, y, "12")], [(300.0, y, "21"), (400.0, y, "22"), (500.0, y, "23")]])
    assert _back(ext) == ["21", "22", "23"]


@pytest.mark.parametrize("y, back", [(59.9, False), (60.1, True), (929.9, True), (930.1, False)])
def test_a_row_of_figures_in_the_outer_six_in_a_hundred_stays_out(y, back):
    """Boxes are 10 points tall: a foot at 930.1 puts the box's top in the upper 6%."""
    ext = _doc([[(300.0, y, "21"), (400.0, y, "22"), (500.0, y, "23")]])
    assert _back(ext) == (["21", "22", "23"] if back else [])


def test_figures_larger_than_the_body_text_are_not_judged_by_the_outer_six_in_a_hundred():
    ext = _doc([[(300.0, 30.0, "21"), (400.0, 30.0, "22"), (500.0, 30.0, "23")]])
    for ln in ext.lines:
        ln.size = 14.0 if ln.y0 == 30.0 else 10.0
    assert _back(ext) == ["21", "22", "23"]


@pytest.mark.parametrize("y", [150.0, 30.0, 400.0, 965.0])
def test_only_figures_come_back_beside_figures(y):
    """Not a row's name, not "..", not a bar, however many figures stand beside them."""
    row = [(120.0, y, "Beds"), (180.0, y, ".."), (220.0, y, "|")] + [(260.0 + 60 * k, y, f"{k},5") for k in range(5)]
    ext = _doc([row] * 3)
    assert {ln.text for ln in ext.lines if ln.i in furniture_of(ext)} >= {"Beds", "..", "|", "0,5"}
    assert _back(ext) == ([] if y in (30.0, 965.0) else [f"{k},5" for k in range(5)] * 3)


def test_beside_counts_lines_of_figures_that_were_never_left_out():
    ext = _doc([[(300.0, 100.0, "7"), (400.0, 100.0, "3,5"), (500.0, 100.0, "4,5")]])
    assert [ln.text for ln in ext.lines if ln.i in furniture_of(ext)] == ["7"]
    assert _back(ext) == ["7"]


@pytest.mark.parametrize("tall, off, back", [(20.0, 6.9, True), (20.0, 7.0, True), (20.0, 7.1, False),
                                             (4.0, 1.9, True), (4.0, 2.0, True), (4.0, 2.1, False)])
def test_beside_is_within_a_share_of_the_height_and_two_points_at_the_least(tall, off, back):
    """The middles of the two others lie `off` points over and under the first line's; their own height does not count."""
    y = 100.0
    ext = _doc([[(300.0, y, "1", tall), (400.0, y + off + tall / 2 - 0.5, "3,5", 1.0),
                 (500.0, y - off + tall / 2 - 0.5, "4,5", 1.0)]])
    assert _back(ext) == (["1"] if back else [])


def test_page_numbers_stay_out():
    ext = _doc([[(300.0, 30.0, str(p)), (120.0, 170.0, f"- {p} -"), (300.0, 950.0, "Notes on trees"), (500.0, 950.0, str(p))]
                for p in range(1, 7)])
    assert len(furniture_of(ext)) == 24
    assert _back(ext) == []


# -- What never comes back ---------------------------------------------------------------------------

def test_a_running_head_known_by_its_words_stays_out_beside_figures():
    ext = _doc([[(120.0, 900.0, "Part 3 Soil"), (300.0, 900.0, "1.1"), (400.0, 900.0, "1.2"), (500.0, 900.0, "1.3")]] * 3)
    assert _back(ext) == ["1.1", "1.2", "1.3"] * 3


def test_the_parts_of_the_furniture():
    """The second part, which the rule for body lines at the edge reads, holds no line that is known in another way; the
    third part holds those and every line of the outer 6%."""
    ext = _doc([[(120.0, 945.0, f"Part {'I' * (p + 1)} Soil"), (300.0, 945.0, f"{WORDS[p]} days"), (300.0, 30.0, str(p))] for p in range(3)])
    furniture, band_only, settled = _furniture_parts(ext)
    text = lambda ids: {ext.lines[i].text for i in ids}  # noqa: E731
    assert text(band_only) == {"alder days", "birch days", "cedar days"}
    assert text(settled) == text(band_only) | {"Part I Soil", "Part II Soil", "Part III Soil", "0", "1", "2"} == text(furniture)


def test_body_lines_at_the_edge_are_none_of_the_returned_figures():
    """0.1.28 has them in its text already, so they can be a heading's lines."""
    ext = _doc([[(100.0, 700.0 - 14 * k, _prose(p, k) + f" {p}{k}") for k in range(48)] for p in range(4)], prose=0)
    assert len(_back(ext)) == 8  # the last two lines of each page
    assert returned_figures(ext) == set()


def test_a_line_marked_as_pagination_stays_out():
    pages = [[(300.0, 700.0, "41"), (300.0, 720.0, "42")]] * 2
    plain, marked = _doc(pages), _doc(pages)
    first = [ln.i for ln in marked.lines if ln.text == "41"]
    marked.artifacts = {first[0]: "Pagination", first[1]: "Layout"}
    assert _back(plain) == ["41", "42"] * 2
    assert _back(marked) == ["42", "41", "42"]
    assert first[0] in text_furniture_of(marked)


def test_a_line_that_docling_hints_call_furniture_stays_out():
    ext = _doc([[(300.0, 700.0, "41"), (300.0, 720.0, "42")]])
    ext._derived["docling"] = DoclingHints(furniture={ln.i for ln in ext.lines if ln.text == "41"})
    assert _back(ext) == ["42"]


def test_a_docling_documents_own_lines_do_not_change():
    ext = _doc([[(300.0, 700.0, "41"), (300.0, 720.0, "42")]])
    ext._derived["docling"] = DoclingHints(lines_from_docling=True)
    assert {ln.text for ln in ext.lines if ln.i in text_furniture_of(ext)} == {"41", "42"}
    assert returned_figures(ext) == set()


@pytest.mark.parametrize("lines, single, back", [(50, 50, False), (49, 49, True), (100, 81, False), (100, 80, True)])
def test_a_page_of_loose_characters_keeps_its_figures_out(lines, single, back):
    """Text set sideways is read one character a line: `single` of the page's `lines` lines are one character long."""
    rows = [(120.0 + 40 * (k % 12), 700.0 - 5 * (k // 12), "7" if k < single else "7 8") for k in range(lines)]
    ext = _doc([rows], prose=0)
    ext.body_size = lambda: 10.0
    assert len(furniture_of(ext)) == lines
    assert len(_back(ext)) == (lines if back else 0)


def test_a_page_of_loose_characters_keeps_rows_out_too_and_other_pages_do_not():
    rows = [(120.0 + 40 * (k % 12), 100.0 - 5 * (k // 12), " 7 ") for k in range(60)]
    ext = _doc([rows, [(300.0, 700.0, "8")]], prose=0)
    ext.body_size = lambda: 5.0  # so that the outer 6% does not decide
    assert _back(ext) == ["8"]


# -- Line numbers in the margin ----------------------------------------------------------------------

def _draft(columns: list[tuple[float, list[object]]], more: list[tuple] | None = None, pages: int | None = None) -> Extraction:
    """A page for each (x, texts) of `columns`: 24 lines of prose, and the texts in a column at `x`, one a line from the
    top (None: none on that line). `more`: lines that every page has. `pages`: with plain pages after them."""
    out = []
    for p in range(pages or len(columns)):
        rows = [(100.0, 700.0 - 14.0 * k, _prose(p + 40, k)) for k in range(24)]
        x, texts = columns[p] if p < len(columns) else (0.0, [])
        out.append(rows + [(x, 700.0 - 14.0 * k, str(t)) for k, t in enumerate(texts) if t is not None] + (more or []))
    return _doc(out, prose=0)


def _numbered(pages: int, on: int, count: int, *, step: int = 1, start: int = 1, x: float = 40.0, shift: float = 0.0,
              flush_right: bool = False, more: list[tuple] | None = None, top: float = 700.0) -> Extraction:
    """`pages` pages, the first `on` of them with `count` numbers in a column at `x` (moved by `shift` on each next page),
    the numbers as a block of their own after 24 lines of prose."""
    out = []
    for p in range(pages):
        rows = [(100.0, top - 14.0 * k, _prose(p + 40, k)) for k in range(24)]
        if p < on:
            for k in range(count):
                text = str(start + k * step)
                at = x + shift * p - (5.0 * len(text) if flush_right else 0.0)
                rows.append((at, top - 14.0 * k * (step if step > 1 else 1), text))
            rows += more or []
        out.append(rows)
    return _doc(out, prose=0)


def test_line_numbers_in_the_margin_stay_out():
    assert _back(_numbered(4, 4, 24)) == []
    assert _back(_numbered(4, 4, 24, x=660.0)) == []  # in the right margin


@pytest.mark.parametrize("count, step, back", [(10, 1, False), (9, 1, True), (5, 5, False), (4, 5, True), (12, 2, True), (12, 10, True)])
def test_how_many_line_numbers_make_a_column(count, step, back):
    ext = _numbered(3, 3, count, step=step, top=900.0 if step == 5 else 800.0)
    inside = [ln for ln in ext.lines if ln.text.isdigit() and 180 < ln.y0 < 810]
    assert inside and len(_back(ext)) == (len(inside) if back else 0)


@pytest.mark.parametrize("pages, on, back", [(3, 3, False), (3, 2, True), (100, 30, False), (100, 29, True)])
def test_on_how_many_pages_line_numbers_come_back(pages, on, back):
    ext = _numbered(pages, on, 10)
    assert len(_back(ext)) == (10 * on if back else 0)


def test_numbers_with_text_on_both_sides_are_no_line_numbers():
    ext = _numbered(3, 3, 10, more=[(10.0, 640.0, "oak")])
    assert _back(ext).count("5") == 3
    ext = _numbered(3, 3, 10, more=[(10.0, 480.0, "oak")])  # under the numbers' rows
    assert "5" not in _back(ext)


@pytest.mark.parametrize("gap, back", [(0.0, 0), (-0.9, 0), (-1.0, 0), (-1.1, 30)])
def test_the_text_beside_line_numbers_can_touch_them(gap, back):
    """The text starts at x = 100; the numbers end there, or up to one point further in."""
    ext = _numbered(3, 3, 10, start=10, x=90.0 - gap)
    assert len(_back(ext)) == back


def test_a_column_of_numbers_alone_on_its_page_is_no_margin():
    ext = _doc([[(40.0, 700.0 - 14 * k, str(k + 1)) for k in range(10)]] * 3, prose=0)
    assert len(_back(ext)) == 30


@pytest.mark.parametrize("x", [50.0 + 0.7 * k for k in range(9)])
def test_line_numbers_stand_in_one_column(x):
    """Flush left or right within 3 points; numbers 6 points apart are two columns."""
    def column(off: float) -> list[str]:
        pages = [[(100.0, 700.0 - 14 * k, _prose(p + 40, k)) for k in range(24)]
                 + [(x - 25.0 + off * (k % 2), 700.0 - 14 * k, str(k + 100)) for k in range(12)] for p in range(3)]
        return _back(_doc(pages, prose=0))

    assert column(2.9) == []
    assert len(column(6.1)) == 36
    assert _back(_numbered(3, 3, 14, x=x, flush_right=True, start=93)) == []  # seven of two digits, seven of three


@pytest.mark.parametrize("x", [*(30.0 + 1.3 * k for k in range(10)), 38.4])
def test_line_numbers_stand_at_one_place(x):
    """Within 6 points from page to page; 12 points apart are two places."""
    assert _back(_numbered(3, 3, 10, x=x, shift=2.9)) == []  # 5.8 points from the first page to the third
    assert len(_back(_numbered(3, 3, 10, x=x, shift=6.05))) == 30  # 12.1


def test_line_numbers_have_five_digits_at_most():
    assert _back(_numbered(3, 3, 10, start=99_981, x=20.0)) == []
    assert len(_back(_numbered(3, 3, 10, start=100_001, x=20.0))) == 30


def test_numbers_by_five_after_a_first_number():
    """A run ends where its step changes, and the next one starts at the same number: 4, 5, 10, 15, 20, 25."""
    numbers = [4, 5, 10, 15, 20, 25]
    pages = [[(100.0, 700.0 - 14 * k, _prose(p + 40, k)) for k in range(24)]
             + [(40.0, 700.0 - 14 * n, str(n)) for n in numbers] for p in range(3)]
    ext = _doc(pages, prose=0)
    assert _back(ext) == []


FULL = list(range(1, 25))


def test_once_a_document_has_line_numbers_short_and_broken_columns_are_line_numbers_too():
    short, gaps = [1, 2, 3], [5, None, 7, 9, None, 14, 90, 95]
    assert _back(_draft([(40.0, FULL)] * 3 + [(40.0, short), (40.0, gaps), (40.0, [8])])) == []
    assert _back(_draft([(40.0, FULL)] * 2 + [(40.0, short)])) == [str(n) for n in FULL * 2 + short]  # two full pages only
    assert _back(_draft([(40.0, FULL)] * 3 + [(80.0, short)])) == ["1", "2", "3"]  # at another place


def test_line_numbers_can_change_their_margin():
    """Once one place has passed, a full run at another place on one page is enough; a short one there needs that run."""
    right = [(660.0, FULL), (660.0, [3, 4])]
    assert _back(_draft([(40.0, FULL)] * 3 + right)) == []
    assert _back(_draft([(40.0, FULL)] * 3 + right[1:])) == ["3", "4"]
    assert len(_back(_draft([(40.0, FULL)] * 2 + right))) == 24 * 3 + 2


def test_line_numbers_go_up_down_the_page():
    """At a place that has passed, a number that does not fit the longest series that goes up is none of them."""
    three = [(40.0, FULL)] * 3
    assert _back(_draft([*three, (40.0, [5, 6, 3, 7, 8])])) == ["3"]
    assert _back(_draft([*three, (40.0, [5, 5, 6])])) == ["5"]
    assert _back(_draft([*three, (40.0, [7, 1, 8, 2, 9, 3, 4])])) == ["7", "8", "9"]
    ext = _draft([*three, (40.0, [7, 2])])  # two series of one: the higher number is taken
    assert _back(ext) == ["2"]
    assert _back(_draft([*three, (40.0, [4, 3, 9])])) == ["3"]  # 4, 9 and 3, 9: the higher first number is taken


@pytest.mark.parametrize("columns", [[*range(1, 13), *range(1, 13)], [*range(1, 15), *range(1, 11)], [*range(1, 11), *range(1, 15)],
                                     [*range(1, 9), *range(1, 17)], [*range(5, 30, 5), *range(1, 11)]])
def test_every_full_run_of_a_page_is_held_when_the_numbering_starts_again(columns):
    """Only one of two runs can be in the series that goes up; the other is a full run of its own."""
    assert _back(_draft([(40.0, columns)] * 3)) == []
    assert _back(_draft([(40.0, FULL)] * 3 + [(40.0, columns)])) == []


def test_a_short_run_after_the_numbering_starts_again_comes_back():
    """Nine numbers are no full run: they are held only as a part of the series that goes up."""
    assert _back(_draft([(40.0, FULL)] * 3 + [(40.0, [*range(1, 15), *range(1, 10)])])) == [str(n) for n in range(1, 10)]


def test_a_full_run_is_held_wherever_it_stands_in_a_document_with_line_numbers():
    """A list or a table that counts, at a place of its own; not without line numbers elsewhere."""
    ten = [(80.0, [*range(3, 13)])]
    assert _back(_draft([(40.0, FULL)] * 3 + ten)) == []
    assert _back(_draft([(40.0, FULL)] * 2 + ten)) == [str(n) for n in FULL * 2 + ten[0][1]]


@pytest.mark.parametrize("k", [0, 5, 9])
@pytest.mark.parametrize("x, stray", [(40.0, 10.0), (660.0, 685.0)])
def test_text_on_the_numbers_side_in_any_row_of_a_run(x, stray, k):
    """In the first, a middle or the last of ten rows. Under them it does not count."""
    pages = [(x, list(range(1, 11)))] * 3
    assert _back(_draft(pages, more=[(stray, 700.0 - 14 * k, "oak")])) == [str(n) for n in range(1, 11)] * 3
    assert _back(_draft(pages, more=[(stray, 700.0 - 14 * 11, "oak")])) == []


@pytest.mark.parametrize("gap, back", [(1.0, 0), (0.9, 0), (1.1, 30)])
def test_text_can_reach_one_point_into_numbers_in_the_right_margin(gap, back):
    """The numbers start `gap` points before the end of the longest line of text."""
    ext = _numbered(3, 3, 10, start=10, x=660.0)
    end = max(ln.x1 for ln in ext.lines if not ln.text.isdigit())
    for ln in ext.lines:
        if ln.text.isdigit():
            ln.x0, ln.x1 = end - gap, end - gap + 10.0
        elif 700.0 - 14 * 9 <= ln.y0 <= 700.0:
            ln.x1 = end
    assert len(_back(ext)) == back


def test_outermost_is_what_it_says():
    """Against the plain definition, on random boxes with whole coordinates, so that limits are met exactly."""
    rng = random.Random(5)
    held = 0
    for _ in range(300):
        on = []
        for i in range(rng.randint(1, 25)):
            x, y = rng.randint(0, 12), rng.randint(0, 30)
            on.append(Line(i, 1, str(i), x, y, x + rng.randint(0, 4), y + rng.choice([2, 2, 2, 4, 20]), 10.0, False, 0, 1))
        numbers = [(ln.i, ln) for ln in on if rng.random() < 0.6]
        for left in (True, False):
            want = set()
            for i, ln in numbers:
                middle = (ln.y0 + ln.y1) / 2
                row = [o for o in on if o.i != i and o.y0 <= middle <= o.y1]
                if not any(o.x1 <= ln.x0 if left else o.x0 >= ln.x1 for o in row):
                    want.add(i)
            assert _outermost(numbers, on, left) == want
            held += len(want)
    assert held


def test_a_number_with_text_further_out_in_its_row_is_no_line_number():
    three = [(40.0, FULL)] * 3
    outer = lambda x, y: _doc([[(ln.x0, ln.y0, ln.text) for ln in _draft([*three, (40.0, [1, 2, 3])]).lines if ln.page == p]  # noqa: E731
                               + ([(x, y, "oak"), (300.0, 200.0, "elm", 60.0)] if p == 4 else []) for p in range(1, 5)], prose=0)
    assert _back(outer(10.0, 686.0)) == ["2"]
    assert _back(outer(10.0, 682.0)) == ["2"]  # its box still holds the middle of the number's box
    assert _back(outer(10.0, 680.0)) == []  # its box ends under that middle
    assert _back(outer(30.0, 686.0)) == []  # it reaches into the number: not wholly further out
    right = [(660.0, FULL)] * 3 + [(660.0, [1, 2, 3])]
    ext = _draft(right)
    rows = [[(ln.x0, ln.y0, ln.text) for ln in ext.lines if ln.page == p] for p in range(1, 5)]
    assert _back(ext) == []
    assert _back(_doc([*rows[:3], [*rows[3], (680.0, 686.0, "oak")]], prose=0)) == ["2"]


def test_spaces_and_superscripts_in_the_margin():
    assert _back(_draft([(40.0, [f" {n} " for n in FULL])] * 3)) == []
    assert _back(_draft([(40.0, [f"{n:>7}" for n in FULL])] * 3)) == []
    assert _back(_draft([(40.0, ["²"] * 12)] * 3)) == ["²"] * 36


@pytest.mark.parametrize("name", ["x0", "x1", "y1"])
@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_a_place_that_is_no_number_raises_nothing(name, value):
    ext = _draft([(40.0, FULL)] * 4)
    bad = next(ln for ln in ext.lines if ln.text == "9" and ln.page == 4)
    setattr(bad, name, value)
    assert _back(ext) == ([] if name == "y1" else ["9"])  # it has no place in the margin; without a height it is nowhere
    assert len(returned_figures(ext)) == (name != "y1")


def test_a_line_without_a_height_does_not_stand_beside_another():
    ext = _doc([[(300.0, 150.0, "21"), (400.0, 150.0, "22"), (500.0, 150.0, "23")]])
    ext.lines[-1].y1 = float("nan")
    assert _back(ext) == []


# -- Numbers that count with the pages ---------------------------------------------------------------

@pytest.mark.parametrize("style", ["{}", "- {} -", "—{}—", "{} / 340", "{}/340", "  {} "])
@pytest.mark.parametrize("y", [250.0, 700.0])
def test_numbers_that_count_with_the_pages_stay_out_wherever_they_stand(style, y):
    assert _back(_doc([[(300.0, y, style.format(p))] for p in range(7, 13)])) == []


@pytest.mark.parametrize("style", ["({})", "- {}", "{}.", "{} 340", "$ {}", "{},5"])
def test_other_figures_that_count_with_the_pages_come_back(style):
    assert len(_back(_doc([[(300.0, 700.0, style.format(p))] for p in range(7, 13)]))) == 6


@pytest.mark.parametrize("numbers, back", [
    ([5, 6, 7], []), ([5, 6], ["5", "6"]), ([5, 6, 6], ["5", "6", "6"]), ([5, 7, 9], ["5", "7", "9"]), ([7, 6, 5], ["7", "6", "5"]),
    ([5, 6, None, 8, 9], ["5", "6", "8", "9"]),  # a page without its number: no three in a row
    ([5, 6, 7, None, 9], ["9"]), ([5, 6, 7, 20, 21], ["20", "21"]), ([99_997, 99_998, 99_999], []), ([100_001, 100_002, 100_003], None)])
def test_a_series_is_three_pages_in_a_row(numbers, back):
    got = _back(_doc([[(300.0, 700.0, str(n))] if n is not None else [] for n in numbers]))
    assert got == (back if back is not None else [str(n) for n in numbers])


@pytest.mark.parametrize("x", [300.0 + 0.9 * k for k in range(7)])
@pytest.mark.parametrize("y", [700.0, 702.5, 705.3])
def test_a_series_stands_at_one_place(x, y):
    """Within 6 points from page to page, by its left edge, its middle or its right edge, and by its height."""
    def series(dx: float, dy: float, of=lambda p: str(p)) -> int:
        return len(_back(_doc([[(x + dx * (p - 7), y + dy * (p - 7), of(p))] for p in range(7, 10)])))

    assert series(2.9, 0.0) == series(0.0, 2.9) == 0
    assert series(6.1, 0.0) == series(0.0, 6.1) == 3


def test_every_page_of_a_series_has_its_number_at_the_place():
    """The third page has its number elsewhere: pages 1, 2 and 4 share a place and are not three in a row."""
    assert _back(_doc([[(x, 700.0, str(p))] for p, x in enumerate((300.0, 300.0, 500.0, 300.0), 1)])) == ["1", "2", "3", "4"]


def test_a_series_can_be_flush_right_or_centred():
    wide = ["- 8 -", "9", "10 / 34000", "11"]  # 25, 5, 50 and 10 points
    for share in (1.0, 0.5, 0.0):
        assert _back(_doc([[(400.0 - 5.0 * len(t) * share, 700.0, t)] for t in wide])) == []


def test_the_height_of_a_page_number_goes_by_the_pages_own_foot():
    ext = _doc([[(300.0, 700.0, str(p))] for p in range(1, 5)])
    for ln in ext.lines:
        ln.y0, ln.y1 = ln.y0 + 50.0 * ln.page, ln.y1 + 50.0 * ln.page
    for page in ext.pages:
        page.origin_y = 50.0 * page.n
    assert _back(ext) == []


def test_a_number_near_the_edge_counts_in_a_series():
    """The page numbers of the outer 18% are members too: here the third page's number stands a little lower."""
    ext = _doc([[(300.0, 181.0, "4")], [(300.0, 181.0, "5")], [(300.0, 179.0, "6")]])
    assert _back(ext) == []


def test_line_numbers_stay_out_beside_figures_near_the_edge():
    """The rule for rows of figures does not bring them back either."""
    row = [(400.0, 100.0, "5,1"), (500.0, 100.0, "6,1")]
    ext = _numbered(3, 3, 24, top=422.0, more=row)
    assert [ln.text for ln in ext.lines if ln.y0 == 100.0 and ln.x0 == 40.0] == ["24"] * 3
    assert "24" not in _back(ext)
    alone = _numbered(3, 2, 24, top=422.0, more=row)
    assert _back(alone).count("24") == 2


# -- In a tree ---------------------------------------------------------------------------------------

def _write(path, pages):
    """A PDF of (x, y, text, size, bold) lines."""
    from conftest import _escape

    objects = [b"", b"", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>"]
    kids = []
    for rows in pages:
        stream = "\n".join(f"BT /F{2 if bold else 1} {size:g} Tf {x:g} {y:g} Td ({_escape(text)}) Tj ET"
                           for x, y, text, size, bold in rows).encode()
        objects.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream))
        objects.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R /F2 4 0 R >> >>"
                       b" /Contents %d 0 R >>" % len(objects))
        kids.append(len(objects))
    objects[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objects[1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (b" ".join(b"%d 0 R" % k for k in kids), len(kids))
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for n, obj in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (n, obj)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    path.write_bytes(bytes(out))
    return path


def _heading_doc() -> Extraction:
    """A heading over two lines with a figure between them in the reader's order, then a figure and prose."""
    ext = _doc([[(100.0, 800.0, "The beds of the"), (400.0, 795.0, "17"), (100.0, 784.0, "lower garden"), (400.0, 770.0, "18"),
                 (100.0, 750.0, _prose(3, 1)), (300.0, 600.0, "19")]], prose=0)
    return ext


def test_figures_that_come_back_do_not_move_a_headings_lines():
    ext = _heading_doc()
    sections = [{"first_line": 0, "title": "The beds of the lower garden", "number": "", "flags": [], "level": 1}]
    text = lambda parts: [([ln.text for ln in head], [ln.text for para in paras for ln in para.lines]) for head, paras in parts]  # noqa: E731
    before = text(section_parts(ext, sections, furniture_of(ext)))
    assert before == [(["The beds of the", "lower garden"], [_prose(3, 1)])]
    kept = text_furniture_of(ext)
    assert returned_figures(ext) == furniture_of(ext) - kept == {1, 3, 5}
    after = text(section_parts(ext, sections, kept, returned_figures(ext)))
    assert after == [(["The beds of the", "lower garden"], ["17", "18", _prose(3, 1), "19"])]


def test_the_exports_functions_know_the_returned_figures_without_being_told():
    """A caller from before the figures came back hands over the text's set and nothing else."""
    ext, title = _heading_doc(), "The beds of the lower garden"
    sections = [{"first_line": 0, "title": title, "number": "", "flags": [], "level": 1}]
    kept, figures = text_furniture_of(ext), returned_figures(ext)
    ids = lambda parts: [([ln.i for ln in head], [ln.i for para in paras for ln in para.lines]) for head, paras in parts]  # noqa: E731
    told = section_parts(ext, sections, kept, figures)
    assert ids(told) == [([0, 2], [1, 3, 4, 5])]
    assert ids(section_parts(ext, sections, kept)) == ids(told)
    assert section_bodies(ext, sections, kept) == section_bodies(ext, sections, kept, figures) == [[p.text for p in told[0][1]]]
    [box] = heading_boxes(ext, sections, kept)
    assert [box] == heading_boxes(ext, sections, furniture_of(ext)) == heading_boxes(ext, sections, kept, figures)
    assert (box["y0"], box["y1"], box["x1"]) == (784.0, 810.0, 175.0)
    assert ids(section_parts(ext, sections, kept | {4})) == [([0, 2], [1, 3, 5])]  # more lines left out, notes say
    assert ids(section_parts(ext, sections, kept, set())) == [([0], [1, 2, 3, 4, 5])]  # told that there are none
    assert ids(section_parts(ext, sections)) == [([0], [1, 2, 3, 4, 5])]  # no set at all: every line counts, as before
    assert heading_boxes(ext, sections)[0]["y0"] == heading_boxes(ext, sections, kept, set())[0]["y0"] == 800.0


def test_a_set_that_is_not_the_texts_says_nothing_about_figures():
    ext = _doc([[(100.0, 800.0, "The beds of the"), (400.0, 795.0, "17"), (100.0, 784.0, "lower garden"), (300.0, 60.0, "3")]], prose=0)
    sections = [{"first_line": 0, "title": "The beds of the lower garden", "number": "", "flags": [], "level": 1}]
    assert text_furniture_of(ext) == {3} and returned_figures(ext) == {1}
    head = lambda *sets: [ln.i for ln in section_parts(ext, sections, *sets)[0][0]]  # noqa: E731
    assert head({3}) == [0, 2]
    assert head({99}) == head(set()) == [0]  # line 3 is not in the set


def test_a_stand_in_without_a_cache_still_works():
    ext = _heading_doc()

    class Plain:
        lines, pages = ext.lines, ext.pages

    sections = [{"first_line": 0, "title": "The beds of the", "number": "", "flags": [], "level": 1}]
    assert heading_boxes(Plain, sections, {1, 3, 5})[0]["y0"] == 800.0


def test_a_run_in_heading_keeps_its_line_in_the_body():
    ext = _doc([[(100.0, 800.0, "Beds. " + _prose(3, 1)), (400.0, 795.0, "17"), (100.0, 784.0, _prose(3, 2))]], prose=0)
    sections = [{"first_line": 0, "title": "Beds", "number": "", "flags": [], "level": 1}]
    [(head, paras)] = section_parts(ext, sections, text_furniture_of(ext), returned_figures(ext))
    assert [ln.i for ln in head] == [0] and [ln.i for para in paras for ln in para.lines] == [0, 1, 2]


def test_a_tree_prints_a_wrapped_heading_as_before():
    """The same through a tree: heading lines, the heading's box, the exports' text."""
    ext = _doc([[(100.0, 800.0, "The beds of the"), (400.0, 795.0, "17"), (100.0, 784.0, "lower garden")]
                + [(100.0, 740.0 - 14 * k, _prose(1, k)) for k in range(20)]], prose=0)
    ext.lines[0].size, ext.lines[0].bold = 16.0, True

    async def read(*_args, **_options):
        return ext

    tree = asyncio.run(section_anything.asection("beds.pdf", "free", _extract=read))
    assert [s["title"] for s in tree.sections] == ["The beds of the"]
    tree.resolved[0]["title"] = "The beds of the lower garden"  # as when a rule or a bookmark gives the whole title
    [(head, paras)] = tree._section_parts()
    assert [ln.i for ln in head] == [0, 2]
    assert tree.section_bodies()[0][0].split()[0] == "17"
    [box] = tree._heading_boxes()
    assert (box["y0"], box["y1"]) == (784.0, 810.0)


def test_the_figures_of_a_table_are_in_the_section_text_and_the_sections_stay(tmp_path):
    pages = []
    for p in range(1, 5):
        rows = [(72, 700, f"{p} {WORDS[p].title()} beds", 14, True)]
        rows += [(72, 670 - 14 * k, _prose(p, k), 10, False) for k in range(4)]
        for k in range(5):
            rows += [(72, 560 - 20 * k, f"Row {WORDS[p + k]}", 10, False)]
            rows += [(200 + 90 * c, 560 - 20 * k, str(100 * p + 10 * k + c), 10, False) for c in range(3)]
        pages.append([*rows, (300, 30, str(p), 10, False)])
    tree = section_anything.section(_write(tmp_path / "beds.pdf", pages))
    ext = tree.extraction
    assert [s["title"] for s in tree.sections] == [f"{WORDS[p].title()} beds" for p in range(1, 5)]
    figures = [ln for ln in ext.lines if ln.text.isdigit() and ln.y0 > 100]
    numbers = [ln for ln in ext.lines if ln.text.isdigit() and ln.y0 < 100]
    assert len(figures) == 60 and len(numbers) == 4
    assert {ln.i for ln in figures + numbers} <= furniture_of(ext)  # the sections are found without them
    for p, paras in enumerate(tree.section_bodies(), 1):
        words = " ".join(paras).split()
        assert [w for w in words if w.isdigit()] == [ln.text for ln in figures if ln.page == p]
    assert all(ln.text in tree.to_markdown(body=True) for ln in figures)
    assert " ".join(c.text for c in tree.chunks(min_chars=0)).count("342") == 1
