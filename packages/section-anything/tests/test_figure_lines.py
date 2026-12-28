"""Lines of figures inside the page stay in the section text of a PDF.

The page-number test and the repeat tests of `structure._furniture` take a line that holds only figures for a page
number, wherever it stands; most such lines are cells of tables. `text_furniture_of` brings them back
(`structure._figure_lines`), while the sections are found without them as before. All pages are made up.
"""

from __future__ import annotations

import pytest

import section_anything
from section_anything.docling_input import DoclingHints
from section_anything.extract import Extraction, Line, Page
from section_anything.structure import _is_figures, furniture_of, text_furniture_of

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

@pytest.mark.parametrize("text", ["7", "1,200", "12.5%", "(3)", "2024 2025", "- 4 -", "–", "—", "---", " - ", "4²", "$ 9"])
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

@pytest.mark.parametrize("y", [150.0, 30.0, 850.0, 965.0])  # in the outer 18% and in the outer 6%, foot and top
def test_near_the_edge_two_lines_of_figures_beside_a_third_bring_it_back(y):
    ext = _doc([[(300.0, y, "11"), (400.0, y, "12")], [(300.0, y, "21"), (400.0, y, "22"), (500.0, y, "23")]])
    assert _back(ext) == ["21", "22", "23"]


def test_figures_that_only_the_outer_six_in_a_hundred_leaves_out_need_two_beside_them():
    """"3,5" has not the shape of a page number: only its place near the edge leaves it out, up to 6% of the height."""
    ext = _doc([[(300.0, 59.9, "3,5"), (400.0, 59.9, "4,5")], [(300.0, 59.9, "5,5"), (400.0, 59.9, "6,5"), (500.0, 59.9, "7,5")],
                [(300.0, 929.9, "8,5"), (400.0, 929.9, "9,5"), (300.0, 60.1, "97% ")]])
    assert [ln.text for ln in ext.lines if ln.i in furniture_of(ext)] == ["3,5", "4,5", "5,5", "6,5", "7,5"]
    assert _back(ext) == ["5,5", "6,5", "7,5"]


@pytest.mark.parametrize("y", [150.0, 30.0, 400.0, 965.0])
def test_any_other_line_needs_three_lines_of_figures_beside_it(y):
    ext = _doc([[(120.0, y, ".."), (300.0, y, "1,1"), (400.0, y, "1,2")],
                [(120.0, y, "|"), (300.0, y, "2,1"), (400.0, y, "2,2"), (500.0, y, "2,3")]])
    assert "|" in _back(ext) and ".." not in _back(ext)


def test_the_name_of_a_row_comes_back_with_its_row():
    rows = [(120.0, 700.0, "Beds"), (300.0, 700.0, "4"), (400.0, 700.0, "5"), (500.0, 700.0, "6"), (120.0, 720.0, "Rows")]
    ext = _doc([rows] * 3)
    assert {ln.text for ln in ext.lines if ln.i in furniture_of(ext)} == {"Beds", "Rows", "4", "5", "6"}
    assert _back(ext) == ["Beds", "4", "5", "6"] * 3  # "Rows" repeats and stands beside nothing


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
    assert _back(ext) == ["8"]


# -- Line numbers in the margin ----------------------------------------------------------------------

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


@pytest.mark.parametrize("gap, back", [(0.0, 0), (-0.9, 0), (-1.1, 30)])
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
    assert _back(ext) == ["4"] * 3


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
