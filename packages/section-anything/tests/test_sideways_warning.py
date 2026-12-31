"""Pages whose text comes out as single letters, one per line (printed sideways, or set from top to bottom), are named in
`SectionTree.warnings`. Nothing else changes. The PDFs and the Docling JSON are written by hand."""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path

import pytest

from section_anything import Settings, asection, section
from section_anything.api import _extraction_warnings
from section_anything.docling_input import DoclingHints
from section_anything.extract import Extraction, Line, Page

from conftest import BODY
from test_docling_no_pages import Builder
from test_docling_tables import Paged

IN_PROCESS = Settings(isolate_extraction=False)
UPRIGHT, UP, DOWN = (1, 0, 0, 1), (0, 1, -1, 0), (0, -1, 1, 0)
WORDS = "The jars on the lower shelf were counted at noon and again in the evening by two people"  # 70 letters
HEAD = [(72, 700, "1 Shelves", 14, UPRIGHT), *((72, 670 - 14 * k, BODY[k], 10, UPRIGHT) for k in range(4))]


def said(which: str) -> str:
    return (f"text on {which} comes out as single letters, one per line: it is printed sideways, or set from top to bottom; "
            "words printed that way cannot be found, and some of the letters can be missing from the section bodies and the chunks")


# Characters as wide as they are high, as fonts for text set from top to bottom have them: full-width capitals and digits,
# two characters of a table, a box that comes out as "o", and an "f" that comes out as the two letters "fi".
CMAP = (b"/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapName /Wide def 1 begincodespacerange <0000> <FFFF> "
        b"endcodespacerange 5 beginbfrange <0041> <005A> <FF21> <0030> <0039> <FF10> <6709> <6709> <6709> <7121> <7121> <7121> "
        b"<006F> <006F> <006F> endbfrange 1 beginbfchar <0066> <00660069> endbfchar endcmap end end")
WIDE = [b"<< /Type /Font /Subtype /Type0 /BaseFont /Wide /Encoding /%s /DescendantFonts [5 0 R] /ToUnicode 7 0 R >>",
        b"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /Wide /CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) "
        b"/Supplement 0 >> /DW 1000 /FontDescriptor 6 0 R >>",
        b"<< /Type /FontDescriptor /FontName /Wide /Flags 4 /FontBBox [0 -200 1000 800] /ItalicAngle 0 /Ascent 800 "
        b"/Descent -200 /CapHeight 700 /StemV 80 >>", b"<< /Length %d >>\nstream\n%s\nendstream" % (len(CMAP), CMAP)]


def write(path: Path, pages: list[list[tuple]], rotate: int = 0, wide: bytes = b"") -> Path:
    """Pages of (x, y, text, size, turn) lines; `rotate`: every page's /Rotate; `wide`: the pages after the first are set
    in the font `WIDE` with this encoding."""
    objects = [b"", b"", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"]
    objects += [WIDE[0] % wide, *WIDE[1:]] if wide else []
    kids: list[int] = []
    for lines in pages:
        coded = bool(wide and kids)
        ops = "\n".join("BT /F1 {} Tf {} {} {} {} {} {} Tm {} Tj ET".format(
            size, *turn, x, y, f"<{text.encode('utf-16-be').hex()}>" if coded else f"({text})")
            for x, y, text, size, turn in lines).encode()
        objects.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(ops), ops))
        objects.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Rotate %d /Resources << /Font << /F1 %d 0 R >> >>"
                       b" /Contents %d 0 R >>" % (rotate, 4 if coded else 3, len(objects)))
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
    path.write_bytes(out)
    return path


def sideways(turn: tuple[int, int, int, int], lines: int = 4) -> list[tuple]:
    """Lines of `WORDS` turned by 90 degrees, side by side on an upright page."""
    return [(150 + 40 * k, 150 if turn == UP else 640, WORDS, 10, turn) for k in range(lines)]


def column(letters: int, x: int = 300, size: int = 10) -> list[tuple]:
    """Upright letters one under the other."""
    return [(x, 700 - (size + 2) * k, "ABCDEFGHKLMNOPRSTUVWXYZ"[k % 23], size, UPRIGHT) for k in range(letters)]


@pytest.mark.parametrize("turn", [UP, DOWN])
def test_a_page_printed_sideways_is_named_and_logged(tmp_path, caplog, turn):
    with caplog.at_level(logging.WARNING, logger="section_anything.api"):
        tree = section(write(tmp_path / "side.pdf", [HEAD, sideways(turn)]))  # through the worker process, as by default
    assert tree.warnings == [said("1 of 2 pages (page 2)")]
    assert [r.getMessage() for r in caplog.records if r.name == "section_anything.api"] == tree.warnings
    assert tree.to_dict()["warnings"] == json.loads(tree.to_json())["warnings"] == tree.warnings
    assert "shelf" not in tree.text.split(BODY[3])[1]  # the words are not there


def test_a_column_of_single_letters_is_not_named(tmp_path):
    tree = section(write(tmp_path / "column.pdf", [HEAD, column(50) + column(50, x=400)]), settings=IN_PROCESS)
    assert sum(len(ln.text) == 1 for ln in tree.extraction.lines) == 100
    assert tree.warnings == []


COLUMNS = (100, 200, 300, 400)


@pytest.mark.parametrize(("encoding", "page"), [
    (b"Identity-H", [c for x in COLUMNS for c in column(50, x=x)]),  # each letter placed by itself
    (b"Identity-V", [(x, 700, "ABCDEFGHKL" * 5, 10, UPRIGHT) for x in COLUMNS]),  # a font that writes downwards
])
def test_upright_text_set_from_top_to_bottom_is_named(tmp_path, encoding, page):
    tree = section(write(tmp_path / "down.pdf", [HEAD, page], wide=encoding), settings=IN_PROCESS)
    assert [ln.text for ln in tree.extraction.lines if ln.page == 2][:3] == ["\uff21", "\uff22", "\uff23"]
    assert tree.warnings == [said("1 of 2 pages (page 2)")]


def test_narrow_letters_set_from_top_to_bottom_are_not_named(tmp_path):
    """docs/LIMITS.md: the gap between them is over 1.5 times their width."""
    tree = section(write(tmp_path / "narrow.pdf", [HEAD, [c for x in COLUMNS for c in column(50, x=x)]]), settings=IN_PROCESS)
    assert sum(len(ln.text) == 1 for ln in tree.extraction.lines) == 200 and tree.warnings == []


@pytest.mark.parametrize(("rotate", "turn"), [(90, UP), (270, DOWN)])
def test_a_page_stored_with_rotate_that_reads_upright_is_not_named(tmp_path, rotate, turn):
    tree = section(write(tmp_path / "rotate.pdf", [sideways(turn)], rotate=rotate), settings=IN_PROCESS)
    assert tree.text.split("\n") == [WORDS] * 4
    assert not any("single letters" in w for w in tree.warnings)


def test_a_docling_document_never_gets_the_line():
    for b in (Paged(), Builder()):
        if isinstance(b, Paged):
            b.on(1, 0.02, 0.04)
        b.heading("Shelves", 1)
        for k in range(200):
            if isinstance(b, Paged):
                b.on(1, 0.05 + 0.004 * k, 0.053 + 0.004 * k)
            b.para("ABCDEFGHKLMNOPRSTUVWXYZ"[k % 23])
        tree = section(b.d)
        assert sum(len(ln.text) == 1 for ln in tree.extraction.lines) == 200
        assert not any("single letters" in w for w in tree.warnings)


def lines(*runs: tuple[int, int], dx: float = 0.0, dy: float = 10.0, width: float = 10.0, pages: int = 40,
          chars: str = "a7bQ34x", words: bool = True, space: float = 0.0) -> Extraction:
    """An extraction of runs of single characters, (page, characters) each: a line `dx` further right and `dy` lower than
    the one before; a line of words ends each run. The characters `chars` take turns, and so do three heights and three
    widths, the least of them `width`: where a gap is too wide for that one only, the runs are three characters long.
    `space`: the width of a space printed after each, which only the line's box takes in; `words`: whether the lines hold
    the ends of the character itself."""
    made: list[Line] = []
    for page, letters in runs:
        for k in range(letters + 1):
            text, x, y = (chars[k % len(chars)], 100 + dx * k, 5000 - dy * k) if k < letters else ("two words", 100.0, 40.0)
            end = x + width * (1, 1.2, 1.1)[k % 3]
            made.append(Line(len(made), page, text, x, y, end + space, y + (8, 5, 9)[k % 3], 10.0, False, 0, 0,
                             [0, len(text), x, end] if words else []))
    return Extraction([Page(n, 612, 792, 0, 0, 0, True) for n in range(1, pages + 1)], made, "\n".join(ln.text for ln in made))


def test_150_characters_in_runs_of_four_or_more_are_needed():
    assert _extraction_warnings(lines((3, 149))) == []
    assert _extraction_warnings(lines((3, 150))) == [said("1 of 40 pages (page 3)")]
    assert _extraction_warnings(lines((3, 100), (3, 50))) == [said("1 of 40 pages (page 3)")]  # all runs of a page together
    assert _extraction_warnings(lines((3, 100), (4, 50))) == []
    assert _extraction_warnings(lines(*[(3, 4)] * 38)) == [said("1 of 40 pages (page 3)")]  # 152 characters
    assert _extraction_warnings(lines(*[(3, 3)] * 60)) == []
    assert _extraction_warnings(lines((3, 1200), (4, 20000))) == [said("2 of 40 pages (pages 3-4)")]  # there is no upper limit


def test_an_extraction_without_lines_gets_no_line():
    assert lines().lines == [] and _extraction_warnings(lines()) == []


def test_a_line_of_two_characters_ends_a_run_and_does_not_count():
    for letters, named in ((150, []), (151, [said("1 of 40 pages (page 3)")])):  # one of them becomes two characters
        ext = lines((3, letters))
        ext.lines[74].text = "ab"
        assert _extraction_warnings(ext) == named


@pytest.mark.parametrize("chars", [
    ".", "\u00b7", "\u2026", ":",  # dotted rules and leader dots
    "-", "\u2013", "_", "|", "\u2502", "\u2588",  # rules and frames
    "\u2022", "\u25a0", "*", "+", "=", "\u2212", "\u221a", "/", "(", "}",  # bullets and signs
    "\u239b\u239c\u239c\u239d", "\uf8eb\uf8ec\uf8ec\uf8ed", "\uf8f1\uf8f2\uf8f4\uf8f3",  # the pieces of tall brackets and braces
])
def test_signs_one_over_the_other_are_not_named(chars):
    assert _extraction_warnings(lines((3, 600), chars=chars)) == []
    assert _extraction_warnings(lines((3, 600), (3, 149), chars=chars)) == []


def test_signs_stand_in_a_run_but_do_not_count():
    one_in_two = lines((3, 299), chars="a.")  # 150 letters, each between two full stops: no four letters in a row
    assert _extraction_warnings(one_in_two) == [said("1 of 40 pages (page 3)")]
    assert _extraction_warnings(lines((3, 298), chars="a.")) == []
    ext = lines((3, 400), (3, 149), chars=".")
    for ln in ext.lines[401:550]:  # a dotted rule beside 149 letters
        ln.text = "a"
    assert _extraction_warnings(ext) == []
    ext.lines[10].text = "a"  # and one letter more, in the dots
    assert _extraction_warnings(ext) == [said("1 of 40 pages (page 3)")]


@pytest.mark.parametrize("chars", [
    "7", "a", "\u00e9\u00df\u0142",  # digits alone, letters alone, letters with marks
    "\u00b2", "\u00bd", "\u2460", "\u2163", "\u3007",  # numerals: superscript, fraction, circled, Roman, the CJK zero
    "\u0436\u0438\u0432", "\u03b1\u03b2\u03b3", "\u05d0\u05d1\u05d2", "\u0628\u062a\u062b", "\u0915\u0916\u0917", "\u0e01\u0e02\u0e04",
    "\u6728\u6c34\u706b", "\u3042\u30ab\u30ca", "\uac00\ub098\ub2e4", "\u0661\u0662\u0663",
])
def test_letters_and_digits_of_every_script_count(chars):
    assert _extraction_warnings(lines((3, 150), chars=chars)) == [said("1 of 40 pages (page 3)")]
    assert _extraction_warnings(lines((3, 149), chars=chars)) == []


def table(cells: str, step: float, after: str = "", size: float = 10) -> list[tuple]:
    """An upright table of 4 columns and 45 rows, one character in each cell, the rows `step` apart."""
    return [(x, 720 - step * k, cells[(k + n) % len(cells)] + after, size, UPRIGHT) for n, x in enumerate(COLUMNS) for k in range(45)]


@pytest.mark.parametrize(("page", "wide", "named"), [
    (table("01", 12), False, False), (table("01", 12, " "), False, False),  # with and without a space after the digit
    (table("YN", 12), False, False), (table("YN", 12, " "), False, False),
    (table("M", 12), False, True),  # wide capitals in close rows
    (table("\u6709\u7121", 12), True, True), (table("\u6709\u7121", 14), True, True), (table("\u6709\u7121", 15), True, False),
    (table("123", 14), True, True), (table("123", 15), True, False),  # full-width digits
    (table("o", 12), True, True),  # check boxes given as letters
])
def test_upright_tables_with_one_character_in_a_cell(tmp_path, page, wide, named):
    """docs/LIMITS.md: characters as wide as the rows are high are named by mistake; digits and most Latin letters are not."""
    pdf = write(tmp_path / "table.pdf", [HEAD, page], wide=b"Identity-H" if wide else b"")
    tree = section(pdf, settings=IN_PROCESS)
    assert sum(len(ln.text) == 1 for ln in tree.extraction.lines if ln.page == 2) == 180
    assert tree.warnings == ([said("1 of 2 pages (page 2)")] if named else [])


@pytest.mark.parametrize(("labels", "named"), [(51, True), (30, False)])
def test_turned_chart_labels_are_named_from_150_characters_on(tmp_path, labels, named):
    years = [(90 + 30 * (k % 17), 600 - 200 * (k // 17), str(2001 + k), 8, UP) for k in range(labels)]
    tree = section(write(tmp_path / "chart.pdf", [HEAD, years]), settings=IN_PROCESS)
    assert tree.warnings == ([said("1 of 2 pages (page 2)")] if named else [])


@pytest.mark.parametrize(("text", "named"), [("ABCD" * 13, True), ("ABCf" * 13, False)])
def test_turned_text_with_characters_that_come_out_as_two_is_counted_short(tmp_path, text, named):
    page = [(150 + 40 * k, 100, text, 10, UP) for k in range(4)]
    tree = section(write(tmp_path / "two.pdf", [HEAD, page], wide=b"Identity-H"), settings=IN_PROCESS)
    assert ("fi" in [ln.text for ln in tree.extraction.lines]) is not named
    assert tree.warnings == ([said("1 of 2 pages (page 2)")] if named else [])


def test_a_dotted_rule_down_the_page_is_not_named(tmp_path):
    """A row of full stops turned by 90 degrees, between two columns."""
    tree = section(write(tmp_path / "rule.pdf", [HEAD, [(306, 100, "." * 250, 8, UP)]]), settings=IN_PROCESS)
    assert [ln.text for ln in tree.extraction.lines if ln.page == 2] == ["."] * 250
    assert tree.warnings == []


def test_a_run_ends_with_the_document_or_with_a_longer_line():
    ext = lines((3, 150))
    last = ext.lines.pop()
    assert _extraction_warnings(ext) == [said("1 of 40 pages (page 3)")]
    last.y0 = ext.lines.pop().y0  # a line of words in the place of the last letter is not counted
    ext.lines.append(last)
    last.x0 = ext.lines[0].x0
    assert _extraction_warnings(ext) == []


def test_a_run_ends_with_its_page():
    ext = lines((3, 100), (4, 60))
    del ext.lines[100]  # the words between the two: the letters of page 4 follow those of page 3, at the same place across
    for ln, y in zip(ext.lines[100:160], range(60), strict=True):
        ln.y0 = ext.lines[99].y0 - 10 * (y + 1)
    assert _extraction_warnings(ext) == []


@pytest.mark.parametrize("words", [True, False])
@pytest.mark.parametrize(("dx", "dy", "width", "named"), [
    # less than 0.3 of the width to the side
    (2.9, 10, 10, True), (-2.9, 10, 10, True), (3, 10, 10, False), (-3, 10, 10, False), (3.1, 10, 10, False), (-3.1, 10, 10, False),
    # less than 1.5 of the width up or down
    (0, 14.9, 10, True), (0, -14.9, 10, True), (0, 15, 10, False), (0, -15, 10, False), (0, 15.1, 10, False), (0, -15.1, 10, False),
    (0, 0, 10, False),  # letters at one height are not one over the other
    (0.25, 1.4, 0.2, True), (0.35, 1.4, 0.2, False), (0, 1.6, 0.2, False),  # a width under 1 pt counts as 1 pt
])
def test_how_close_two_letters_must_stand(dx, dy, width, named, words):
    ext = lines((1, 200), dx=dx, dy=dy, width=width, words=words)
    assert _extraction_warnings(ext) == ([said("1 of 40 pages (page 1)")] if named else [])


def test_a_space_after_the_character_does_not_make_it_wider():
    cells = {"width": 5.6, "dy": 12.0}  # a digit of 10 pt, rows of 12 pt
    assert _extraction_warnings(lines((3, 200), **cells)) == _extraction_warnings(lines((3, 200), **cells, space=2.8)) == []
    near = {"width": 5.6, "dy": 8.3}
    assert _extraction_warnings(lines((3, 200), **near, space=2.8)) == [said("1 of 40 pages (page 3)")]
    assert _extraction_warnings(lines((3, 200), width=5.6, dx=2, dy=5, space=2.8)) == []  # nor to the side


def test_lines_without_the_ends_of_the_character_are_measured_by_their_box():
    """A saved file older than the first release: a table of digits with a space after them is named there."""
    assert _extraction_warnings(lines((3, 200), width=5.6, dy=12, words=False)) == []
    assert _extraction_warnings(lines((3, 200), width=5.6, dy=12, space=2.8, words=False)) == [said("1 of 40 pages (page 3)")]


@pytest.mark.parametrize("words", [True, False])  # False: lines without the ends of the character, measured by their box
def test_the_gap_is_measured_between_left_and_lower_edges_against_the_first_width(words):
    ext, y = lines((1, 200)), 9000.0
    for k, ln in enumerate(ext.lines[:200]):  # 10 wide and 4 high, with 14 to the next one; then 20 wide and 12 high, with 28
        wide = k % 2
        ln.y0, ln.x1, ln.y1 = y, ln.x0 + (20 if wide else 10), y + (12 if wide else 4)
        ln.words = [0, 1, ln.x0, ln.x1] if words else []
        y -= 28 if wide else 14
    assert _extraction_warnings(ext) == [said("1 of 40 pages (page 1)")]
    for ln in ext.lines[:200]:  # the same with the right edges in line, not the left ones
        ln.x0, ln.x1 = 200 - (ln.x1 - ln.x0), 200.0
        ln.words = [0, 1, ln.x0, ln.x1] if words else []
    assert _extraction_warnings(ext) == []


@pytest.mark.parametrize(("pages", "which"), [
    ([7], "1 of 40 pages (page 7)"),
    ([7, 8, 9, 10], "4 of 40 pages (pages 7-10)"),
    ([2, 7, 8, 9, 12, 13], "6 of 40 pages (pages 2, 7-9, 12-13)"),
    ([9, 2, 8], "3 of 40 pages (pages 2, 8-9)"),  # in order, whatever the order of the lines
    (list(range(1, 30, 2)), "15 of 40 pages (pages 1, 3, 5, 7, 9, 11, 13, 15, 17, 19, 21, 23 and 3 more)"),
])
def test_how_the_pages_are_listed(pages, which):
    assert _extraction_warnings(lines(*((n, 160) for n in pages))) == [said(which)]


def test_docling_labels_on_a_pdf_do_not_hide_the_line():
    ext = lines((3, 200))
    ext._derived["docling"] = DoclingHints()
    assert _extraction_warnings(ext) == [said("1 of 40 pages (page 3)")]
    ext._derived["docling"] = DoclingHints(lines_from_docling=True)
    assert _extraction_warnings(ext) == []


def test_the_line_stands_between_the_other_two():
    ext = lines((3, 200))
    ext.pages[0].has_text, ext.outline_cut = False, True
    first, second, third = _extraction_warnings(ext)
    assert first.startswith("no readable text on 1 of 40 pages") and third.startswith("the PDF has more than")
    assert second == said("1 of 40 pages (page 3)")


def test_a_tree_from_a_saved_file_says_the_same(tmp_path):
    pdf = write(tmp_path / "side.pdf", [HEAD, sideways(UP), sideways(DOWN)])
    tree = section(pdf, settings=IN_PROCESS)
    tree.extraction.save(tmp_path / "saved.json")
    saved = json.loads((tmp_path / "saved.json").read_text())
    assert set(saved) == {"version", "pages", "lines", "outline"} and saved["version"] == 10  # as 0.1.29 writes it
    assert set(saved["lines"][0]) == {"i", "page", "text", "x0", "y0", "x1", "y1", "size", "bold", "start", "end", "words", "italic"}

    async def from_file(_extract, *_args, **_kwargs):
        return Extraction.load(tmp_path / "saved.json")

    again = asyncio.run(asection(pdf, _extract=from_file))
    assert again.warnings == tree.warnings == [said("2 of 3 pages (pages 2-3)")]
    assert again.sections == tree.sections and again.text == tree.text


def test_nothing_but_the_warnings_changes(tmp_path, monkeypatch):
    pdf = write(tmp_path / "side.pdf", [HEAD, sideways(UP)])
    tree = section(pdf, settings=IN_PROCESS)
    tree.extraction.save(tmp_path / "with.json")
    monkeypatch.setattr("section_anything.api._stacked_pages", lambda ext: [])
    plain = section(pdf, settings=IN_PROCESS)
    plain.extraction.save(tmp_path / "without.json")
    assert plain.warnings == [] and tree.warnings != []

    def rest(t):
        d = t.to_dict(text=True, references=True)
        return {k: v for k, v in d.items() if k not in ("warnings", "seconds")}

    assert rest(tree) == rest(plain) and tree.to_markdown(body=True) == plain.to_markdown(body=True)
    assert tree.chunks() == plain.chunks()
    assert (tmp_path / "with.json").read_bytes() == (tmp_path / "without.json").read_bytes()
