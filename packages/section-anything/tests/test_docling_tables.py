"""A Docling document's tables in the text exports: a table of two or more rows and columns is printed as a Markdown
table (one line per row, cells between bars, a rule line under the first row) in the section bodies, the body
Markdown, the chunks and the exports. The document text (`tree.text`), the sections and their spans are as before.
Here: what is printed, which tables stay words, and which are page furniture; the chunks are in test_table_chunks.
Docling JSON built by hand; no Docling run."""

from __future__ import annotations

import copy
import sys
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

import section_anything
from section_anything.chunking import MARKDOWN_TABLE

from test_docling_no_pages import Builder, outline

W, H = 612.0, 792.0
HOURS = [["Day", "Opens", "Closes"], ["Monday", "9", "17"], ["Saturday", "10", "14"]]
HOURS_MD = "| Day | Opens | Closes |\n| --- | --- | --- |\n| Monday | 9 | 17 |\n| Saturday | 10 | 14 |"
LOAVES = "The bread is mixed in the morning and left to rise until the bowl is full. "


class Paged(Builder):
    """A DoclingDocument's JSON with pages, built in reading order. `on(page, top, bottom)` gives the box of the items
    added next, its top and bottom as shares of the page's height from its top."""

    def __init__(self, pages: int = 1) -> None:
        super().__init__()
        self.d["pages"] = {str(n): {"size": {"width": W, "height": H}, "page_no": n} for n in range(1, pages + 1)}
        self.box: tuple[int, float, float] = (1, 0.0, 1.0)

    def on(self, page: int, top: float, bottom: float) -> Paged:
        self.box = (page, top, bottom)
        return self

    def _add(self, kind: str, obj: dict, parent: str) -> str:
        page, top, bottom = self.box
        prov = [] if kind == "groups" else [{
            "page_no": page, "charspan": [0, len(obj.get("text", ""))],
            "bbox": {"l": 72.0, "t": H * (1 - top), "r": 540.0, "b": H * (1 - bottom), "coord_origin": "BOTTOMLEFT"}}]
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
                                 "text is given as words, not as a Markdown table")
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


NUMBERS = [["2024", "2025"], ["12", "15"]]
NAMES = ["Rye", "Oat", "Corn", "Malt", "Plain"]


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


def test_a_saved_extraction_keeps_the_words_only(tmp_path):
    """The saved file never held Docling's labels, and holds no cells either: a tree over it gives words."""
    from section_anything.extract import Extraction

    tree = section_anything.section(_paged_hours().d)
    tree.extraction.save(tmp_path / "ext.json")
    assert "Monday 9 17" in (tmp_path / "ext.json").read_text(encoding="utf-8")
    again = section_anything.SectionTree(sections=tree.sections, mode="free", model=None, pages=1, usage={}, seconds=0.0,
                                         extraction=Extraction.load(tmp_path / "ext.json"), resolved=tree.resolved)
    assert again.text == tree.text and "|" not in again.to_markdown(body=True)
