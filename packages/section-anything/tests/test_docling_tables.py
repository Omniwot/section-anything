"""A Docling document's tables in the text exports: a table of two or more rows and columns is printed as a Markdown
table (one line per row, cells between bars, a rule line under the first row) in the section bodies, the body
Markdown, the chunks and the exports. The document text (`tree.text`), the sections and their spans are as before.
Here: what is printed, which tables stay words, and which are page furniture; the chunks are in test_table_chunks.
Docling JSON built by hand; no Docling run."""

from __future__ import annotations

import copy
import pickle
import sys
import time
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

import section_anything
from section_anything import docling_input
from section_anything.chunking import MARKDOWN_TABLE

from test_docling_no_pages import Builder, outline

W, H = 612.0, 792.0
HOURS = [["Day", "Opens", "Closes"], ["Monday", "9", "17"], ["Saturday", "10", "14"]]
HOURS_MD = "| Day | Opens | Closes |\n| --- | --- | --- |\n| Monday | 9 | 17 |\n| Saturday | 10 | 14 |"
LOAVES = "The bread is mixed in the morning and left to rise until the bowl is full. "


class Paged(Builder):
    """A DoclingDocument's JSON with pages, built in reading order. `on(page, top, bottom)` gives the box of the items
    added next, its top and bottom as shares of the page's height from its top."""

    def __init__(self, pages: int = 1, size: tuple[float, float] = (W, H)) -> None:
        super().__init__()
        self.d["pages"] = {str(n): {"size": {"width": size[0], "height": size[1]}, "page_no": n} for n in range(1, pages + 1)}
        self.height = size[1]
        self.box: tuple[int, float, float] = (1, 0.0, 1.0)

    def on(self, page: int, top: float, bottom: float) -> Paged:
        self.box = (page, top, bottom)
        return self

    def _add(self, kind: str, obj: dict, parent: str) -> str:
        page, top, bottom = self.box
        prov = [] if kind == "groups" else [{
            "page_no": page, "charspan": [0, len(obj.get("text", ""))],
            "bbox": {"l": 72.0, "t": self.height * (1 - top), "r": 540.0, "b": self.height * (1 - bottom), "coord_origin": "BOTTOMLEFT"}}]
        return super()._add(kind, {**obj, "prov": prov}, parent)


def table_of(b: Builder, ref: str) -> dict[str, Any]:
    return b.d["tables"][int(ref.rsplit("/", 1)[1])]


def cells_of(b: Builder, ref: str) -> list[dict[str, Any]]:
    return table_of(b, ref)["data"]["table_cells"]


def one_table(rows: list[list[str]], paged: bool) -> tuple[Builder, str]:
    """A document with one heading, one paragraph and one table, with pages or without, and the table's ref."""
    b = Paged() if paged else Builder()
    if isinstance(b, Paged):
        b.on(1, 0.10, 0.13)
    b.heading("Shelf", 1)
    if isinstance(b, Paged):
        b.on(1, 0.15, 0.25)
    b.para("The jars on the shelf were counted at noon and again in the evening.")
    if isinstance(b, Paged):
        b.on(1, 0.40, 0.55)
    return b, b.table(rows)


def last_paragraphs(b: Builder, skip: int = 1) -> list[str]:
    """The body of the only section without its first `skip` paragraphs."""
    tree = section_anything.section(b.d)
    assert len(tree.sections) == 1
    return tree.section_bodies()[0][skip:]


BOTH = pytest.mark.parametrize("paged", [False, True], ids=["without pages", "with pages"])


# -- A table is a Markdown table ------------------------------------------------------------------


def hours_doc() -> Builder:
    b = Builder()
    b.heading("Opening hours", 1)
    b.para("The hours change in winter.")
    b.table(HOURS)
    b.para("The gate closes a little earlier on rainy days.")
    b.heading("Prices", 1)
    b.para("Entry is free on the first day of each month.")
    return b


def test_a_table_is_a_markdown_table_in_every_text_export_and_the_document_text_is_unchanged():
    tree = section_anything.section(hours_doc().d)
    assert outline(tree) == [(1, "Opening hours", False), (1, "Prices", False)]
    assert tree.section_bodies()[0] == ["The hours change in winter.", HOURS_MD,
                                        "The gate closes a little earlier on rainy days."]
    assert f"\n\n{HOURS_MD}\n\n" in tree.to_markdown(body=True)
    assert HOURS_MD in tree.chunks()[0].text
    assert HOURS_MD in [e["text"] for e in tree.to_unstructured_elements()]
    assert "The hours change in winter.\nDay Opens Closes\nMonday 9 17\nSaturday 10 14\n" in tree.text
    assert MARKDOWN_TABLE.match(HOURS_MD)


def test_the_sections_and_their_spans_do_not_change():
    """The same document with its table as plain paragraphs gives the same sections (spans aside, which hold the
    same rows as text)."""
    tree = section_anything.section(hours_doc().d)
    flat = Builder()
    flat.heading("Opening hours", 1)
    flat.para("The hours change in winter.")
    for row in HOURS:
        flat.para(" ".join(row))
    flat.para("The gate closes a little earlier on rainy days.")
    flat.heading("Prices", 1)
    flat.para("Entry is free on the first day of each month.")
    other = section_anything.section(flat.d)
    keys = ("number", "title", "level", "start", "end")
    assert [{k: s[k] for k in keys} for s in tree.sections] == [{k: s[k] for k in keys} for s in other.sections]
    assert tree.text == other.text


@BOTH
def test_a_bar_inside_a_cell_is_escaped_and_an_empty_cell_stays_a_cell(paged):
    b, _ref = one_table([["Sign", "Meaning"], ["a|b", "either"], ["", "blank"]], paged)
    assert last_paragraphs(b) == ["| Sign | Meaning |\n| --- | --- |\n| a\\|b | either |\n|  | blank |"]


@BOTH
@pytest.mark.parametrize(("cell", "printed"), [
    (r"a\|b", r"a\\\|b"), (r"\|", r"\\\|"), (r"a\\|b", r"a\\\\\|b"), (r"|\|", r"\|\\\|"), (r"a|\ b\|", r"a\|\ b\\\|"),
    ("a||b", r"a\|\|b"), (r"c:\new\dir", r"c:\new\dir"), (r"a\\b", r"a\\b"), ("end\\", "end\\")])
def test_a_backslash_right_before_a_bar_is_printed_twice(cell, printed, paged):
    """A Markdown reader takes "\\|" for a bar and then "\\\\" for a backslash, so it reads the cell's own text. Every other
    backslash is printed as it is."""
    b, _ref = one_table([["Sign", "Use"], [cell, "either"]], paged)
    assert last_paragraphs(b) == [f"| Sign | Use |\n| --- | --- |\n| {printed} | either |"]


@BOTH
def test_a_backslash_before_a_bar_in_backticks_is_printed_twice_too(paged):
    """Inside a code span a Markdown reader shows both backslashes (a known limit); a bar alone there is shown right."""
    b, _ref = one_table([["Sign", "Use"], [r"`p\|q`", r"`x|y`"]], paged)
    assert last_paragraphs(b) == ["| Sign | Use |\n| --- | --- |\n| `p\\\\\\|q` | `x\\|y` |"]


@BOTH
def test_cells_that_start_in_one_place_are_joined_by_a_space_and_none_is_lost(paged):
    """Docling writes one cell for each place; JSON edited by hand may hold more."""
    b, ref = one_table([["Jars", "Lids"], ["12 red", "15 red"]], paged)
    for text, row, column in (("7 blue", 1, 0), ("", 1, 1), ("2 green", 1, 1), ("9 grey", 1, 1), ("full", 0, 0)):
        cells_of(b, ref).append({"text": text, "start_row_offset_idx": row, "start_col_offset_idx": column})
    assert last_paragraphs(b) == ["| Jars full | Lids |\n| --- | --- |\n| 12 red 7 blue | 15 red 2 green 9 grey |"]


@BOTH
def test_a_cell_over_several_columns_or_rows_is_printed_once_in_its_first_place(paged):
    b, ref = one_table([["Name", "Week", ""], ["Ann", "Mon", "Tue"], ["", "Wed", "Thu"]], paged)
    cells = cells_of(b, ref)
    cells[:] = [c for c in cells if c["text"]]
    cells[1]["end_col_offset_idx"] = 3  # "Week" over two columns
    cells[2]["end_row_offset_idx"] = 3  # "Ann" over two rows
    assert last_paragraphs(b) == ["| Name | Week |  |\n| --- | --- | --- |\n| Ann | Mon | Tue |\n|  | Wed | Thu |"]


@BOTH
def test_two_header_rows_print_the_rule_line_under_the_first_and_a_row_without_text_is_left_out(paged):
    b, _ref = one_table([["", "Morning"], ["Day", "Opens"], ["", ""], ["Monday", "9 sharp"]], paged)
    assert last_paragraphs(b) == ["|  | Morning |\n| --- | --- |\n| Day | Opens |\n| Monday | 9 sharp |"]


def test_two_tables_in_a_row_are_two_markdown_tables():
    b = Builder()
    b.heading("Two", 1)
    b.table([["A", "B"], ["1", "2"]])
    b.table([["C", "D"], ["3", "4"]])
    body = section_anything.section(b.d).section_bodies()[0]
    assert body == ["| A | B |\n| --- | --- |\n| 1 | 2 |", "| C | D |\n| --- | --- |\n| 3 | 4 |"]


# -- Tables that stay words -----------------------------------------------------------------------


@BOTH
def test_a_table_of_one_row_or_one_column_is_a_line_of_words(paged):
    b, _ref = one_table([["Keep the lid closed"], ["Feed twice a day"]], paged)
    assert last_paragraphs(b) == ["Keep the lid closed Feed twice a day"]
    b, _ref = one_table([["Only", "one", "row"]], paged)
    assert last_paragraphs(b) == ["Only one row"]


def test_numbers_alone_in_a_table_of_one_row_or_one_column_are_still_left_out_with_pages():
    """As before tables were printed: on a page, a row of numbers alone reads as a page number."""
    assert last_paragraphs(one_table([["Jars"], ["12"], ["15"], ["30"]], True)[0]) == ["Jars"]
    assert last_paragraphs(one_table([["12", "15", "30"]], True)[0]) == []
    assert last_paragraphs(one_table([["Jars"], ["12"], ["15"], ["30"]], False)[0]) == ["Jars 12 15 30"]
    assert last_paragraphs(one_table([["Jars", "Lids"], ["12", "15"]], True)[0]) == ["| Jars | Lids |\n| --- | --- |\n| 12 | 15 |"]


def _column_minus_one(b: Builder, ref: str) -> None:
    cells_of(b, ref)[5]["start_col_offset_idx"] = -1


def _paragraph_in_a_cell(b: Builder, ref: str) -> None:
    group = rich_cell(b, ref, 5)
    cells_of(b, ref)[5]["text"] = ""
    b.para("41 blue", group)


def _51_columns(b: Builder, ref: str) -> None:
    cells_of(b, ref).extend({"text": f"lid {c}", "start_row_offset_idx": 0, "start_col_offset_idx": c} for c in range(2, 51))


@BOTH
@pytest.mark.parametrize("change", [_column_minus_one, _paragraph_in_a_cell, _51_columns, None], ids=["a cell without a place", "a paragraph in a cell", "51 columns", "the character cap"])
def test_with_pages_every_table_that_stays_words_loses_its_rows_of_numbers_alone(paged, change):
    """As in a table of one column. The document text has them, and without pages the section text too."""
    b, ref = one_table([["Jars", "Lids"], ["12", "15"], ["30 blue", "41 blue"], ["7", "9"]], paged)
    if change is not None:
        change(b, ref)
    tree = section_anything.section(b.d, max_chars=125 if change is None else 5_000_000)
    words = " ".join(" ".join(p for p in tree.section_bodies()[0]).split())
    assert "|" not in words and "30 blue" in words and "12 15\n" in tree.text
    assert ("12 15" in words, "7 9" in words) == (not paged, not paged)
    told = [w for w in tree.warnings if "as words" in w]
    assert [w.endswith("; any row of numbers alone is left out, as a page number is") for w in told] == [paged] * (change in (None, _column_minus_one))


def rich_cell(b: Builder, ref: str, n: int) -> str:
    """The `n`th cell of the table refers to a group of its own under the table; the group's ref."""
    group = b.group(ref, "unspecified")
    cells_of(b, ref)[n]["ref"] = {"$ref": group}
    return group


@pytest.mark.parametrize(("paged", "expected"), [
    (False, ["Left", "The small room is painted first.", "Below Right"]),
    (True, ["Left Below Right The small room is painted first."])], ids=["without pages", "with pages"])
def test_a_table_with_a_cell_that_holds_paragraphs_of_its_own_stays_words(paged, expected):
    """A table used for layout: the words of its rows, and the cell's paragraphs, as before tables were printed."""
    b, ref = one_table([["Left", ""], ["Below", "Right"]], paged)
    b.para("The small room is painted first.", rich_cell(b, ref, 1))
    assert last_paragraphs(b) == expected


@BOTH
@pytest.mark.parametrize("holds", ["a picture", "nothing", "blank text"])
def test_a_cell_that_holds_only_a_picture_or_nothing_is_an_empty_cell(paged, holds):
    """A tick mark drawn as an image does not turn the table back into words."""
    b, ref = one_table([["Model", "Bell", "Lamp"], ["City", "", "yes"], ["Hill", "no", "yes"]], paged)
    group = rich_cell(b, ref, 4)
    if holds == "a picture":
        b._add("pictures", {"label": "picture", "captions": []}, group)
    elif holds == "blank text":
        b.para("  ", group)
    assert last_paragraphs(b) == ["| Model | Bell | Lamp |\n| --- | --- | --- |\n| City |  | yes |\n| Hill | no | yes |"]


@pytest.mark.parametrize(("paged", "expected"), [(False, ["Model Bell City", "brass", "Hill none"]), (True, ["Model Bell City brass Hill none brass"])],
                         ids=["without pages", "with pages"])
def test_a_cell_with_text_beside_a_picture_keeps_the_table_words(paged, expected):
    b, ref = one_table([["Model", "Bell"], ["City", "brass"], ["Hill", "none"]], paged)
    group = rich_cell(b, ref, 3)
    b._add("pictures", {"label": "picture", "captions": []}, group)
    b.para("brass", group)
    assert last_paragraphs(b) == expected


def test_a_picture_with_a_caption_in_a_cell_keeps_the_table_words():
    b, ref = one_table([["Model", "Bell"], ["City", ""]], False)
    group = rich_cell(b, ref, 3)
    caption = b.text("caption", "A brass bell.", group)
    b._add("pictures", {"label": "picture", "captions": [{"$ref": caption}]}, group)
    assert last_paragraphs(b) == ["Model Bell City", "A brass bell."]


def test_a_picture_whose_caption_docling_stores_elsewhere_keeps_the_table_words():
    """The caption is no child of the cell's group or of the picture: only the picture's own list names it."""
    b, ref = one_table([["Model", "Bell"], ["City", ""]], False)
    group = rich_cell(b, ref, 3)
    caption = b.text("caption", "A brass bell.")
    b._add("pictures", {"label": "picture", "captions": [{"$ref": caption}]}, group)
    assert last_paragraphs(b) == ["Model Bell City", "A brass bell."]


# -- Size ------------------------------------------------------------------------------------------


@BOTH
def test_a_table_wider_than_50_columns_is_printed_without_the_columns_that_have_no_text(paged):
    """A sheet whose title is merged over 120 columns, eight of them in use."""
    b, ref = one_table([["Seed stock by month"]], paged)
    cells = cells_of(b, ref)
    cells[0]["end_col_offset_idx"] = 120
    cells += [{"text": f"item {r}-{c}", "start_row_offset_idx": r, "start_col_offset_idx": 3 * c} for r in (1, 2) for c in range(8)]
    header, rule, first, _second = last_paragraphs(b)[0].split("\n")
    assert header == "| Seed stock by month |  |  |  |  |  |  |  |" and rule == "|" + " --- |" * 8
    assert first == "| " + " | ".join(f"item 1-{c}" for c in range(8)) + " |"


@BOTH
def test_a_table_with_text_in_more_than_50_columns_stays_words(paged):
    for width in (50, 51):
        rows = [[f"r{r}c{c}" for c in range(width)] for r in range(2)]
        text = last_paragraphs(one_table(rows, paged)[0])[0]
        assert (text == " ".join(" ".join(row) for row in rows)) == (width == 51)
        assert text.startswith("| r0c0 | r0c1 |") == (width == 50)


@BOTH
def test_a_table_wider_than_50_columns_with_text_in_one_of_them_stays_words(paged):
    b, ref = one_table([["Jars"], ["12 red"], ["15 red"]], paged)
    for c in cells_of(b, ref):
        c["end_col_offset_idx"] = 51
    assert last_paragraphs(b) == ["Jars 12 red 15 red"]


@BOTH
def test_a_table_of_exactly_50_columns_keeps_one_that_has_no_text(paged):
    b, ref = one_table([["Jars", "Lids"], ["12 red", "15 red"]], paged)
    cells_of(b, ref)[3]["start_col_offset_idx"] = 49
    for reach, columns in ((50, 50), (51, 3)):  # at 51, only the columns with text are left
        cells_of(b, ref)[3]["end_col_offset_idx"] = reach
        empty = columns - 3
        assert last_paragraphs(b) == ["| Jars | Lids |" + "  |" * empty + "  |\n|" + " --- |" * columns
                                      + "\n| 12 red |  |" + "  |" * empty + " 15 red |"]


@BOTH
def test_the_number_of_columns_the_json_claims_does_not_count(paged):
    for claimed in (100_000, 1, -3, None, "2"):
        b, ref = one_table([["Jars", "Lids"], ["12 red", "15 red"]], paged)
        table_of(b, ref)["data"]["num_cols"] = claimed
        assert last_paragraphs(b) == ["| Jars | Lids |\n| --- | --- |\n| 12 red | 15 red |"]
    b, ref = one_table([["Jars", "Lids"], ["12 red", "15 red"]], paged)
    cells_of(b, ref)[0]["end_col_offset_idx"] = 100_000  # a cell that claims to span them
    assert last_paragraphs(b) == ["| Jars | Lids |\n| --- | --- |\n| 12 red | 15 red |"]


def test_printed_tables_count_toward_max_chars():
    """The cap counts the text; when the bars of its tables would take it over the cap, the tables are words."""
    b, _ref = one_table([[f"r{r}" if r == c else "" for c in range(30)] for r in range(30)], False)
    tree = section_anything.section(b.d)
    printed = sum(len(p) for p in tree.section_bodies()[0])
    assert printed > 10 * len(tree.text) and len(tree.warnings) == 1  # that it has no pages
    for cap, table in ((printed + 100, True), (printed - 1, False), (len(tree.text), False)):
        capped = section_anything.section(b.d, max_chars=cap)
        assert capped.section_bodies()[0][1].startswith("| r0 |") == table
        assert sum(len(p) for p in capped.section_bodies()[0]) <= cap
        assert capped.warnings[1:] == ([] if table else [
            "1 table is given as words: with the bars of Markdown tables the text would be longer than the limit max_chars"])
        assert (capped.text, capped.sections) == (tree.text, tree.sections)


# -- JSON that Docling does not write --------------------------------------------------------------


def test_the_time_for_cells_in_one_place_grows_with_their_number_only():
    """Against as many cells, each in its own row: the time for both grows with their number."""

    def best(rows: list[list[tuple[dict[str, Any], str]]]) -> float:
        times = []
        for _run in range(3):
            start = time.perf_counter()
            assert docling_input._grid(rows) is not None
            times.append(time.perf_counter() - start)
        return min(times)

    def cell(row: int, column: int) -> tuple[dict[str, Any], str]:
        return {"start_row_offset_idx": row, "start_col_offset_idx": column}, "a jar of plum jam"

    n = 60_000
    apart = best([[cell(row, 0), cell(row, 1)] for row in range(n // 2)])
    assert best([[cell(0, 0) for _ in range(n)], [cell(1, 0), cell(1, 1)]]) < 5 * apart


@BOTH
@pytest.mark.parametrize("groups", [1, 400], ids=["one group", "groups that share one"])
@pytest.mark.parametrize("heading", [False, True], ids=["empty", "with a heading"])
def test_a_group_that_many_cells_share_is_read_once_for_a_table(monkeypatch, paged, groups, heading):
    """400 cells and a group of 400 items: reading the group for each cell would be 160,000 reads."""
    b, ref = one_table([["Jar", f"No {k}"] for k in range(200)], paged)
    shared = b.group(ref)
    if heading:
        b.heading("Shelf two", 2, parent=shared)
    for _ in range(400):
        b.group(shared)
    if groups == 1:
        of_cell = [shared] * 400
    else:
        of_cell = [b.group(ref) for _ in range(400)]
        for one in of_cell:
            b._node(one)["children"].append({"$ref": shared})
    for c, group in zip(cells_of(b, ref), of_cell, strict=True):
        c["ref"] = {"$ref": group}
    reads = 0
    resolve = docling_input._resolve

    def counting(d: dict, item: str) -> dict:
        nonlocal reads
        reads += 1
        return resolve(d, item)

    monkeypatch.setattr(docling_input, "_resolve", counting)
    body = section_anything.section(b.d).to_markdown(body=True)
    assert reads < 8_000
    assert ("| Jar | No 0 |\n| --- | --- |\n| Jar | No 1 |\n" in body) == (not heading)


@BOTH
@pytest.mark.parametrize("key", ["start_col_offset_idx", "start_row_offset_idx"])
@pytest.mark.parametrize("value", [None, "1", 1.0, -1, True, "missing"], ids=str)
def test_a_cell_without_a_usable_place_gives_the_table_as_words_with_a_warning(paged, key, value):
    rows = [["Jars", "Lids"], ["12 red", "15 red"], ["30 blue", "41 blue"]]
    b, ref = one_table(rows, paged)
    for cell in cells_of(b, ref):
        if value == "missing":
            del cell[key]
        else:
            cell[key] = value
    given = copy.deepcopy(b.d)
    tree = section_anything.section(b.d)
    body = " ".join(tree.section_bodies()[0])
    assert "|" not in body and all(body.count(text) == 1 for row in rows for text in row)
    assert tree.warnings[-1] == ("1 table has cells without a usable row or column number in the Docling document: its "
                                 "text is given as words, not as a Markdown table"
                                 + ("; any row of numbers alone is left out, as a page number is" if paged else ""))
    assert b.d == given


@BOTH
def test_one_cell_without_a_usable_column_is_not_lost(paged):
    """A cell in column -1 stands first in its row's words, as before tables were printed."""
    b, ref = one_table([["Jars", "Lids"], ["12 red", "15 red"]], paged)
    cells_of(b, ref)[3]["start_col_offset_idx"] = -1
    tree = section_anything.section(b.d)
    assert tree.section_bodies()[0][1] == "Jars Lids 15 red 12 red"
    assert "1 table has cells without" in tree.warnings[-1]


def test_two_such_tables_are_counted_in_one_warning():
    b, first = one_table([["Jars", "Lids"], ["12", "15"]], False)
    second = b.table([["Days", "Hours"], ["2", "9"]])
    for ref in (first, second):
        cells_of(b, ref)[0]["start_row_offset_idx"] = None
    assert section_anything.section(b.d).warnings[1:] == [
        "2 tables have cells without a usable row or column number in the Docling document: their text is given as words, not "
        "as a Markdown table"]


# -- With pages: tables that are page furniture, and rows that only look like it ---------------------


def with_a_table_on_every_page(rows_of, top: float, bottom: float, pages: int, first: bool = False) -> str:
    """The Markdown body of a document with a heading, prose on every page, and a table at one height of every page
    (`rows_of(page)`), read before the page's prose when `first`, else after it."""
    b = Paged(pages)
    for page in range(1, pages + 1):
        if first:
            b.on(page, top, bottom).table(rows_of(page))
        if page == 1:
            b.on(1, 0.18, 0.21).heading("Baking", 1)
        b.on(page, 0.23, 0.35).para(LOAVES * 6)
        if not first:
            b.on(page, top, bottom).table(rows_of(page))
    tree = section_anything.section(b.d)
    assert [s["title"] for s in tree.sections][-1] == "Baking"
    return tree.to_markdown(body=True)


@pytest.mark.parametrize("pages", [3, 5, 10])
@pytest.mark.parametrize(("top", "bottom"), [(0.02, 0.055), (0.02, 0.07), (0.03, 0.09), (0.04, 0.11), (0.03, 0.16),
                                             (0.92, 0.98), (0.84, 0.92)])
def test_a_page_head_or_foot_set_as_a_table_stays_out_of_the_text(pages, top, bottom):
    text = with_a_table_on_every_page(lambda page: [["Bakery handbook", "Copy 4"], ["Kitchen", f"Page {page} of {pages}"], ["", str(page)]],
                                      top, bottom, pages, first=top < 0.5)
    assert "Bakery" not in text and "Kitchen" not in text and "|" not in text


def test_a_page_head_set_as_a_table_does_not_cut_the_sentence_that_runs_over_the_pages():
    words = ("The bread is mixed in the morning and left to rise", "until the bowl is full, then it is shaped and baked",
             "on the lower shelf, and turned once so that the crust", "browns on every side before it is set on the rack",
             "to cool, and only then is it cut for the table.")
    b = Paged(5)
    for page, part in enumerate(words, start=1):
        b.on(page, 0.03, 0.09).table([["Bakery handbook", "Copy 4"], ["Kitchen", f"Page {page} of 5"]])
        if page == 1:
            b.on(1, 0.12, 0.15).heading("Baking", 1)
        b.on(page, 0.17 if page == 1 else 0.12, 0.90).para(part)
    tree = section_anything.section(b.d)
    assert tree.section_bodies() == [[" ".join(words)]]
    assert "Bakery handbook Copy 4\n" in tree.text  # the document text keeps every line


def with_a_head_on_every_page(rows_of, pages: int, size: tuple[float, float] = (W, H), foot: bool = False, row: float = 20.0,
                              edge: float = 36.0, chapters: tuple[str, ...] = ("Baking",), above: Any = None) -> str:
    """The Markdown body of a document with a table at the head (or `foot`) of every page: its rows are `row` points tall and start
    `edge` points from the page's edge. The chapters have the same number of pages, and one paragraph on each; `above(page)` is a line of
    text over the table."""
    b, height = Paged(pages, size), size[1]
    per = pages // len(chapters)
    for page in range(1, pages + 1):
        rows = rows_of(page)
        a, z = edge / height, (edge + row * len(rows)) / height
        if above is not None:
            b.on(page, max(a - 0.04, 0.0), a - 0.005).para(above(page))
        if not foot:
            b.on(page, a, z).table(rows)
        if (page - 1) % per == 0:
            b.on(page, 0.46, 0.49).heading(chapters[(page - 1) // per], 1)
        b.on(page, 0.50, 0.54).para(f"The {NAMES[page % 5]} bread is mixed in the morning, left to rise and then baked on shelf {NAMES[page // 5]}.")
        if foot:
            b.on(page, 1 - z, 1 - a).table(rows)
    tree = section_anything.section(b.d)
    assert [s["title"] for s in tree.sections if "front_matter" not in s["flags"]] == list(chapters)
    return tree.to_markdown(body=True)


NUMBERS = [["2024", "2025"], ["12", "15"]]
NAMES = ["Rye", "Oat", "Corn", "Malt", "Plain"]
HEAD = [["Made by", "Ann"], ["Checked by", "Ben"], ["Day", "4 May 2024"], ["Shelf", "Lower"]]


@pytest.mark.parametrize("foot", [False, True], ids=["head", "foot"])
@pytest.mark.parametrize("number", ["Page {}of5", "Page{}of5", "Sheet {}OF5", "handbook_p{}_final", "KH{}v2", "{}ème page", "{}st page", "стр.{}",
                                    "第{}页 共5页", "{}ページ", "{}쪽", "หน้า{}"])
def test_a_page_number_that_touches_a_letter_does_not_bring_a_page_head_back(number, foot):
    """In many scripts that is how a page number is written."""
    text = with_a_head_on_every_page(lambda page: [["Bakery handbook", "Copy 4"], ["Kitchen", number.format(page)]], 5, foot=foot)
    assert "Bakery" not in text and "|" not in text


@pytest.mark.parametrize("number", ["Page {}of99", "第{}页"])
def test_a_page_number_that_touches_a_letter_need_not_go_up_by_one(number):
    """A file that holds every second page of a book: in the margin, the words of a row are enough, whatever its numbers."""
    text = with_a_head_on_every_page(lambda page: [["Bakery handbook", "Copy 4"], ["Kitchen", number.format(28 + 2 * page)]], 5)
    assert "Bakery" not in text and "|" not in text


def test_a_page_head_that_names_its_part_by_a_roman_number_stays_out():
    text = with_a_head_on_every_page(lambda page: [["Bakery handbook", "Copy 4"], [f"Part {['I', 'II', 'III', 'IV', 'V'][page - 1]}", "Kitchen"]], 5)
    assert "Bakery" not in text and "|" not in text


@pytest.mark.parametrize("foot", [False, True], ids=["head", "foot"])
@pytest.mark.parametrize("rows", [2, 3, 4, 5, 6])
@pytest.mark.parametrize("size", [(842.0, 595.0), (960.0, 540.0), (595.0, 420.0)], ids=["A4 landscape", "slide", "A5 landscape"])
def test_a_page_head_that_is_tall_for_its_page_stays_out_when_it_holds_the_page_number(size, rows, foot):
    """The same rows take more of a low page's height. Page 4 has "Copy 4" too, and the last page's number is the number of pages."""
    for number in ("Page {} of 8", "第{}页 共8页", "Page {0} ({0})"):
        text = with_a_head_on_every_page(lambda page, n=number: [["Bakery handbook", "Copy 4"], ["Kitchen", n.format(page)], *HEAD][:rows], 8, size, foot)
        assert "Bakery" not in text and "|" not in text


SLIDE = (960.0, 540.0)


@pytest.mark.parametrize("rows_of", [
    lambda page: [["Loaf", "Sold"], ["Rye", str(90 + 7 * page)]],
    lambda page: [["Loaf", "Sold"], ["Rye", str(100 + page)]],
    lambda page: [["Loaf", "Rye"], ["Weight", "900 g"]],
], ids=["other numbers", "a number that goes up, but is not the page's own", "the same on every page, without its number"])
def test_that_far_into_the_page_a_small_table_is_data(rows_of):
    text = with_a_head_on_every_page(rows_of, 5, SLIDE, row=54.0, edge=54.0)
    assert text.count("\n| --- | --- |\n") == 4  # the one on page 1 stands before the first heading, in no section's text


def test_a_form_that_fills_most_of_every_page_is_no_page_head():
    """The same on every page but for the page's own number, and the first and last text there."""
    text = with_a_head_on_every_page(lambda page: [["Sheet", str(page)], *([f"{name} bread", "baked by"] for name in NAMES * 2)], 5, row=26.0, edge=30.0)
    assert text.count("| Rye bread | baked by |") == 8


@pytest.mark.parametrize("edge", [54.0, 24.0])
def test_a_table_with_the_page_number_under_a_line_of_text_is_data(edge):
    """Each page is about one loaf, whose number is the page's own, and the other values are the same. The line above says that the
    table is not the page's head, also when it stands so high that the rules for page heads leave it out."""
    text = with_a_head_on_every_page(lambda page: [["Loaf no.", str(page)], ["Weight", "900 g"], ["Keeps for", "3 days"]], 5, SLIDE, row=50.0, edge=edge,
                                     above=lambda page: f"{NAMES[page - 1]} bread")
    assert text.count("| Weight | 900 g |") == 4  # page 1's stands before the first heading


@pytest.mark.parametrize("rows_of", [
    lambda page: [["Week", "Loaves"], [str(page), f"{page * 37 % 90} sold"]],
    lambda page: [["Week", str(page)], ["Loaves so far", str(page + 40)]],
], ids=["another number that differs", "a second number that goes up with the pages"])
@pytest.mark.parametrize(("size", "edge", "row"), [((W, H), 79.0, 47.0), (SLIDE, 54.0, 54.0)], ids=["upright", "slide"])
def test_further_in_a_table_with_the_page_number_is_data_when_another_number_changes(size, edge, row, rows_of):
    """The first text on its page, and the number of the week is the page's own: every other number has to stay the same."""
    text = with_a_head_on_every_page(rows_of, 8, size, edge=edge, row=row)
    assert text.count("| Week |") == 7  # the one on page 1 stands before the first heading, in no section's text


@pytest.mark.parametrize("foot", [False, True], ids=["head", "foot"])
@pytest.mark.parametrize("size", [(W, H), (842.0, 595.0), (720.0, 540.0), SLIDE], ids=["upright", "A4 landscape", "slide 4:3", "slide 16:9"])
def test_how_far_in_a_table_that_changes_by_the_page_number_alone_is_taken_for_a_page_head(size, foot):
    """A known limit: one record on each page, whose number is the page's place in the file. Nothing else stands at the edge; the middle of
    the table is just less, then just more than a sixth of the page's longer side from it."""
    for inside in (3.0, -3.0):
        text = with_a_head_on_every_page(lambda page: [["Batch", str(page)], ["Oven", "north"]], 5, size, foot, edge=max(size) / 6 - 20.0 - inside)
        assert text.count("| Oven | north |") == (0 if inside > 0 else 5 if foot else 4)


@pytest.mark.parametrize("above", ["Bakery handbook", [["2024", "7"], ["12", "15"]]], ids=["a line that is left out", "a table of numbers, which is printed"])
def test_text_that_the_rules_for_page_furniture_read_as_their_own_does_not_stand_over_a_table(above):
    """The table under it counts as the first text on its page: the right answer for a page head in two parts, a known limit for a record."""
    b = Paged(6, SLIDE)
    b.on(1, 0.20, 0.23).heading("Mills", 1)
    b.on(1, 0.40, 0.60).para(LOAVES)
    for page in range(2, 7):
        b.on(page, 0.10, 0.18)
        b.para(above) if isinstance(above, str) else b.table(above)
        b.on(page, 0.20, 0.32).table([["Batch", str(page)], ["Oven", "north"]])
        b.on(page, 0.40, 0.60).para(f"The {NAMES[page - 2]} bread is mixed in the morning and left to rise.")
    text = section_anything.section(b.d).to_markdown(body=True)
    assert "Batch" not in text and "Bakery" not in text and text.count("| 2024 | 7 |") == (0 if isinstance(above, str) else 5)


@pytest.mark.parametrize(("line", "printed"), [(None, 0), ("{} loaves are on the shelf.", 5)], ids=["nothing under it", "a line of text under it"])
def test_a_table_with_the_page_number_at_the_foot_of_a_page(line, printed):
    """Page 4 holds nothing else. The line under the table is the lowest text of its page wherever Docling's reading order has it."""
    b = Paged(6, SLIDE)
    b.on(1, 0.20, 0.23).heading("Mills", 1)
    b.on(1, 0.40, 0.60).para(LOAVES)
    for page in range(2, 7):
        if line:
            b.on(page, 0.86, 0.90).para(line.format(NAMES[page - 2]))
        if line or page != 4:
            b.on(page, 0.40, 0.60).para(f"The {NAMES[page - 2]} bread is mixed in the morning and left to rise.")
        b.on(page, 0.70, 0.82).table([["Batch", str(page)], ["Oven", "north"]])
    text = section_anything.section(b.d).to_markdown(body=True)
    assert text.count("| Oven | north |") == printed


def test_a_page_number_beside_the_word_page_and_a_number_that_stays_are_a_page_head():
    """No row holds other words. The printed page numbers go up by two."""
    text = with_a_head_on_every_page(lambda page: [["Page", str(2 * page + 1)], ["", "12"]], 5)
    assert "|" not in text


@pytest.mark.parametrize("numbers", [["1", "4", "9", "16", "25"], ["i", "ii", "iii", "iv", "v"], ["1", "- 2 -", "3.4", "4 5 6", "7 - 8"]], ids=" ".join)
def test_a_row_of_numbers_says_nothing_against_a_page_head(numbers):
    text = with_a_head_on_every_page(lambda page: [["Bakery handbook", "Kitchen"], ["", numbers[page - 1]]], 5)
    assert "|" not in text


CHAPTERS = ("Mixing the bread", "Shaping the loaves", "Heating the oven", "Cleaning the trays")


@pytest.mark.parametrize("ahead", [0, 14])
@pytest.mark.parametrize(("size", "more"), [((W, H), []), (SLIDE, HEAD)], ids=["upright", "slide, six rows"])
def test_a_page_head_that_names_the_chapter_stays_out_also_in_chapters_of_two_pages(size, more, ahead):
    """The name stands on two pages only; that it is a heading of the document explains it. `ahead`: how far the printed page
    number is ahead of the page's place in the file."""
    def rows(page: int) -> list[list[str]]:
        return [["Bakery handbook", f"Page {page + ahead}"], [CHAPTERS[(page - 1) // 2], ""], *more]

    text = with_a_head_on_every_page(rows, 8, size, chapters=CHAPTERS)
    assert ("Bakery" in text) == (bool(more) and ahead > 0)  # that far into the page, only the page's own number is known
    assert text.count(f"## {CHAPTERS[1]}") == 1


@pytest.mark.parametrize("ahead", [0, 14])
@pytest.mark.parametrize("rows_of", [lambda n: [["Page", n], ["", n]], lambda n: [[n, ""], ["", n]], lambda n: [["Mixing the bread", ""], ["", n]]],
                         ids=["Page 3", "3", "a chapter and 3"])
def test_a_page_foot_that_holds_page_numbers_only_stays_out(rows_of, ahead):
    chapters = CHAPTERS[:1] if rows_of("3")[0][0].startswith("Mixing") else ("Baking",)
    assert "|" not in with_a_head_on_every_page(lambda page: rows_of(str(page + ahead)), 5, foot=True, row=12.0, chapters=chapters)


def test_a_number_of_thousands_of_digits_in_a_page_head_is_read_as_text():
    text = with_a_head_on_every_page(lambda page: [["Bakery handbook", "7" * 5000], ["Kitchen", f"Page {page}"], *HEAD], 4, SLIDE)
    assert "Bakery" not in text


@pytest.mark.parametrize("last", [lambda k: [["Total", str(4000 + 731 * k)]], lambda k: [["Rye", str(410 + 59 * k)], ["12", "15"]]], ids=["a total", "a name and a row of numbers"])
def test_the_last_rows_of_long_tables_under_a_group_title_are_data(last):
    """Each chapter has a table that fills a page and ends at the top of the next one, both times under its header row and a group
    title, the chapter's own name. The rules for page heads leave out all of these rows; the numbers beside them say that they are data."""
    b = Paged(12)
    for k, chapter in enumerate(CHAPTERS):
        page, lead = 3 * k + 1, [["Loaf", "Sold"], [chapter, ""]]
        b.on(page, 0.20, 0.23).heading(chapter, 1)
        b.on(page, 0.25, 0.28).para(LOAVES)
        b.on(page + 1, 0.05, 0.92).table([*lead, *([name, str(37 * page + 3 * n)] for n, name in enumerate(NAMES * 4))])
        b.on(page + 2, 0.05, 0.11).table([*lead, *last(k)])
        b.on(page + 2, 0.40, 0.50).para(LOAVES)
    text = section_anything.section(b.d).to_markdown(body=True)
    for k, chapter in enumerate(CHAPTERS):
        assert text.count(f"| Loaf | Sold |\n| --- | --- |\n| {chapter} |  |\n") == 2 and f"| {chapter} |  |\n| {last(k)[0][0]} | {last(k)[0][1]} |" in text


def test_last_rows_whose_names_stand_in_the_long_tables_are_data():
    """Every row at the top of pages 2, 4 and 6 repeats a row of a table that starts high on three pages or more, so the rules for page heads
    leave each of them out; but only the header row comes back in the margin itself."""
    b = Paged(6)
    b.on(1, 0.10, 0.13).heading("Counts", 1)
    for page in (1, 3, 5):
        b.on(page, 0.15 if page == 1 else 0.07, 0.92).table([["Loaf", "Sold"], *([name, str(100 * page + n)] for n, name in enumerate(NAMES * 3))])
        b.on(page + 1, 0.07, 0.11).table([["Loaf", "Sold"], [NAMES[page // 2], str(7 * page)]])
        b.on(page + 1, 0.40, 0.50).para(LOAVES)
    text = section_anything.section(b.d).to_markdown(body=True)
    assert text.count("| Loaf | Sold |\n") == 6 and all(f"| {NAMES[page // 2]} | {7 * page} |" in text for page in (1, 3, 5))


def test_a_title_row_that_repeats_its_section_heading_on_two_pages_is_data():
    """The rules for page heads leave out a line that repeats a heading on two pages; a head is known by three."""
    b = Paged(3)
    b.on(1, 0.20, 0.23).heading("Opening hours", 1)
    b.on(1, 0.30, 0.50).para(LOAVES * 6)
    for page, hours in ((2, ["9", "17"]), (3, ["10", "14"])):
        b.on(page, 0.05, 0.10).table([["Opening hours", ""], hours])
        b.on(page, 0.20, 0.40).para(LOAVES * 6)
    bodies = section_anything.section(b.d).section_bodies()[0]
    assert [p for p in bodies if p.startswith("|")] == [f"| Opening hours |  |\n| --- | --- |\n| {a} | {z} |" for a, z in (("9", "17"), ("10", "14"))]


@pytest.mark.parametrize(("rows_of", "first"), [
    (lambda page: NUMBERS, "| 2024 | 2025 |"),
    (lambda page: [["Loaf", "Weight"], [NAMES[page - 1], "900 g"]], "| Loaf | Weight |")], ids=["numbers alone", "a header row that repeats"])
@pytest.mark.parametrize(("top", "bottom"), [(0.05, 0.11), (0.40, 0.55), (0.90, 0.96)])
def test_a_table_of_data_on_every_page_is_printed_whole_also_at_the_edge(rows_of, first, top, bottom):
    """A row of numbers alone has the shape of a page number, and a header row printed at the same height on three pages in
    a row the shape of a running head; in a table both are rows of the table."""
    text = with_a_table_on_every_page(rows_of, top, bottom, 5)
    for page in range(1, 6):
        header, row = rows_of(page)
        assert f"| {' | '.join(header)} |\n| --- | --- |\n| {' | '.join(row)} |" in text
    assert text.count(first) == 5


def test_the_last_rows_of_a_long_table_stay_under_the_header_row_that_repeats_on_every_page():
    """The table fills pages 1 to 4 and ends in two rows of numbers at the top of page 5: its header row stands high on
    every page, but in tables that fill the page, so those last rows are no running head."""
    b = Paged(5)
    b.on(1, 0.10, 0.13).heading("Counts", 1)
    for page in range(1, 5):
        b.on(page, 0.15 if page == 1 else 0.07, 0.90).table([["Year", "Jars"], *([str(1900 + 10 * page + k), str(k * 7)] for k in range(10))])
    b.on(5, 0.07, 0.12).table([["Year", "Jars"], ["1950", "31"], ["1951", "45"]])
    b.on(5, 0.40, 0.50).para(LOAVES)
    bodies = section_anything.section(b.d).section_bodies()[0]
    assert "| Year | Jars |\n| --- | --- |\n| 1950 | 31 |\n| 1951 | 45 |" in bodies
    assert sum(p.count("| Year | Jars |") for p in bodies) == 5
    assert sum(p.count("\n") - 1 for p in bodies if p.startswith("| Year")) == 42  # every row of numbers


def test_a_table_is_left_out_as_a_whole_or_not_at_all():
    """A page head whose second row changes its words from page to page is not known from a table of data: it is printed
    whole, never one row of it."""
    text = with_a_table_on_every_page(lambda page: [["Bakery handbook", "Copy 4"], [f"{NAMES[page - 1]} bread", f"Page {page} of 5"]],
                                      0.03, 0.09, 5)
    for page in range(1, 6):
        assert f"| Bakery handbook | Copy 4 |\n| --- | --- |\n| {NAMES[page - 1]} bread | Page {page} of 5 |" in text


def test_a_page_head_set_as_a_table_on_two_pages_only_is_not_known_as_one():
    """Three pages are the least for a running head of any kind, as before."""
    text = with_a_table_on_every_page(lambda page: [["Bakery handbook", "Copy 4"], ["Kitchen", f"Page {page} of 2"]], 0.03, 0.09, 2)
    assert text.count("| Bakery handbook | Copy 4 |\n| --- | --- |\n| Kitchen | Page ") == 2


def test_two_cells_that_share_a_group_with_a_heading_are_both_read_from_it():
    """Both cells are printed empty, and what the group holds follows the first one's row, once."""
    b, ref = one_table([["Jar", "Lid"], ["plum", "red"], ["pear", "blue"]], False)
    group = b.group(ref)
    b.heading("Inside", 3, parent=group)
    b.para("Kept on the top shelf.", parent=group)
    for cell in (cells_of(b, ref)[2], cells_of(b, ref)[4]):  # "plum" and "pear"
        cell["ref"] = {"$ref": group}
    tree = section_anything.section(b.d)
    assert [s["title"] for s in tree.sections] == ["Shelf", "Inside"]
    assert tree.section_bodies() == [
        ["The jars on the shelf were counted at noon and again in the evening.", "Jar Lid red"], ["Kept on the top shelf.", "blue"]]


@pytest.mark.parametrize(("paged", "with_text", "expected"), [
    (False, 0, ["Jar Lid red", "Kept on the top shelf.", "blue"]), (False, 1, ["Jar Lid red blue", "Kept on the top shelf."]),
    (True, 0, ["Jar Lid red blue Kept on the top shelf."]), (True, 1, ["Jar Lid red blue Kept on the top shelf."])])
def test_a_table_with_two_cell_groups_stays_words_whichever_of_them_has_text(paged, with_text, expected):
    """The other group is empty. The order in which the groups are looked at can change with Python's hash seed, so each of them
    is once the one with text."""
    b, ref = one_table([["Jar", "Lid"], ["", "red"], ["", "blue"]], paged)
    groups = [b.group(ref), b.group(ref)]
    b.para("Kept on the top shelf.", parent=groups[with_text])
    for cell, group in zip((cells_of(b, ref)[2], cells_of(b, ref)[4]), groups, strict=True):
        cell["ref"] = {"$ref": group}
    assert last_paragraphs(b) == expected


def test_a_foot_table_that_the_line_rules_leave_out_only_in_part_is_printed_whole():
    """On three of twenty pages, near the foot: the row of numbers alone is left out as a page number would be, the row of words
    is not. So the table is data, although its words come back."""
    b = Paged(20)
    for n, name in enumerate("abcdefghijklmnopqrst", 1):
        b.on(n, 0.20, 0.30)
        if n == 1:
            b.heading("Yard", 1)
        b.para(f"The bread of day {name * 3} is mixed in the morning and left to rise until the bowl is full.")
        if n in (2, 9, 15):
            b.on(n, 0.85, 0.91)
            b.table([["Opens", "Closes"], ["9", "17"]])
    text = section_anything.section(b.d).to_markdown(body=True)
    assert text.count("\n\n| Opens | Closes |\n| --- | --- |\n| 9 | 17 |\n") == 3


def test_a_small_table_with_the_same_words_in_the_margin_of_every_page_is_taken_for_a_running_head():
    """A known limit: only the numbers differ, as they do in a page head. Further down the page the table is data."""
    def beds(page: int) -> list[list[str]]:
        return [["Bed", "Plants"], [str(page), str(page * 7)]]

    assert "Plants" not in with_a_table_on_every_page(beds, 0.05, 0.11, 5)
    assert with_a_table_on_every_page(beds, 0.40, 0.46, 5).count("| Bed | Plants |\n| --- | --- |\n") == 5


@pytest.mark.parametrize(("top", "bottom", "printed"), [(0.03, 0.12, False), (0.40, 0.55, True)])
def test_a_table_inside_a_picture_stays_out_near_the_edge_as_other_text_there_does(top, bottom, printed):
    b = Paged(1)
    b.on(1, 0.18, 0.21).heading("Signs", 1)
    b.on(1, 0.23, 0.35).para(LOAVES)
    b.on(1, top - 0.01, bottom + 0.01)
    picture = b._add("pictures", {"label": "picture", "captions": []}, "#/body")
    b.on(1, top, bottom).table(NUMBERS, picture)
    assert last_paragraphs(b) == (["| 2024 | 2025 |\n| --- | --- |\n| 12 | 15 |"] if printed else [])


def test_a_row_that_returns_does_not_change_the_other_paragraphs():
    """The usual line width, by which a short last line of a paragraph is known, does not count the wide rows of numbers
    that come back: the short label under the drawing still runs on into the next line, as before."""
    b = Paged(1)
    b.on(1, 0.10, 0.12).heading("Speed", 1)
    refs = [b.on(1, 0.20, 0.21).para("Frequency (per hour)"), b.on(1, 0.205, 0.215).para("Height of the wave")]
    for t in refs:
        b.d["texts"][int(t.rsplit("/", 1)[1])]["prov"][0]["bbox"]["r"] = 150.0
    b.on(1, 0.40, 0.60).table([[str(k), str(k * 3)] for k in range(1, 9)])
    bodies = section_anything.section(b.d).section_bodies()[0]
    assert bodies[0] == "Frequency (per hour) Height of the wave"
    assert bodies[1].startswith("| 1 | 3 |\n| --- | --- |\n| 2 | 6 |")


# -- The exports to other formats --------------------------------------------------------------------


class _Recorder:
    """The few docling-core names `to_docling_document()` uses, which only record what they are given."""

    def __init__(self, name: str) -> None:
        self.items: list[SimpleNamespace] = []

    def add_page(self, **_kw: Any) -> None:
        pass

    def add_text(self, label: str, text: str, prov: Any = None, parent: Any = None) -> SimpleNamespace:
        self.items.append(SimpleNamespace(label=label, text=text, prov=[prov] if prov else []))
        return self.items[-1]

    def add_heading(self, text: str, level: int, prov: Any = None, parent: Any = None) -> SimpleNamespace:
        return self.add_text("section_header", text, prov)


def _paged_hours() -> Builder:
    b, _ref = one_table(HOURS, True)
    b.on(1, 0.60, 0.65).para("The gate closes a little earlier on rainy days.")
    return b


def _spans_cover_the_text(items: list[Any]) -> None:
    assert [i.text for i in items if i.text.startswith("|")] == [HOURS_MD]
    for i in items:
        assert [tuple(p.charspan) for p in i.prov] == [(0, len(i.text))]


def test_the_docling_export_gives_a_table_paragraph_its_whole_character_span(monkeypatch):
    names = {n: (lambda **kw: SimpleNamespace(**kw)) for n in ("BoundingBox", "DocumentOrigin", "ProvenanceItem", "Size")}
    doc = ModuleType("docling_core.types.doc")
    vars(doc).update(names, CoordOrigin=SimpleNamespace(BOTTOMLEFT="BOTTOMLEFT"), DocItemLabel=SimpleNamespace(TITLE="title", TEXT="text"),
                     DoclingDocument=_Recorder)
    for name, module in (("docling_core", ModuleType("docling_core")), ("docling_core.types", ModuleType("docling_core.types")),
                         ("docling_core.types.doc", doc)):
        monkeypatch.setitem(sys.modules, name, module)
    _spans_cover_the_text(section_anything.section(_paged_hours().d).to_docling_document().items)


def test_the_docling_export_of_a_table_with_docling_core():
    pytest.importorskip("docling_core")
    _spans_cover_the_text(section_anything.section(_paged_hours().d).to_docling_document().texts)


@BOTH
def test_a_tree_pickled_before_tables_were_printed_loads_and_gives_words(paged):
    """An older release's object has no `rows` and no counts of tables; the attributes are taken away here as it lacks them."""
    b, _ref = one_table(HOURS, paged)
    tree = section_anything.section(b.d)
    for name in ("rows", "odd_tables", "tables_over_cap"):
        del tree.extraction._derived["docling"].__dict__[name]
    again = pickle.loads(pickle.dumps(tree))
    body = again.section_bodies()[0][1]
    assert body == ("Day Opens Closes Monday 9 17 Saturday 10 14")
    assert again.chunks()[0].text.endswith(body) and body in again.to_markdown(body=True) and again.sections == tree.sections
    assert body in [e["text"] for e in again.to_unstructured_elements()]
    new = section_anything.section(b.d)
    assert pickle.loads(pickle.dumps(new)).section_bodies()[0][1] == HOURS_MD == copy.deepcopy(new).section_bodies()[0][1]


def test_a_saved_extraction_keeps_the_words_only(tmp_path):
    """The saved file never held Docling's labels, and holds no cells either: a tree over it gives words."""
    from section_anything.extract import Extraction

    tree = section_anything.section(_paged_hours().d)
    tree.extraction.save(tmp_path / "ext.json")
    assert "Monday 9 17" in (tmp_path / "ext.json").read_text(encoding="utf-8")
    again = section_anything.SectionTree(sections=tree.sections, mode="free", model=None, pages=1, usage={}, seconds=0.0,
                                         extraction=Extraction.load(tmp_path / "ext.json"), resolved=tree.resolved)
    assert again.text == tree.text and "|" not in again.to_markdown(body=True)
