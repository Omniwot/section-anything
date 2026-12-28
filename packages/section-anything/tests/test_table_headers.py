"""A table that is cut into several chunks: the later pieces start with the table's header (`chunks(repeat_table_header=True)`,
the default). Only rows that Docling marks as column headers are a header. The repeated header is no text of that place: a chunk's
span, pages, notes and lead-in are those of its own text.
Docling JSON built by hand; no Docling run."""

from __future__ import annotations

import random
import re
from types import SimpleNamespace

import pytest

import section_anything
from section_anything import chunk_sections
from section_anything.chunking import _pack
from section_anything.docling_input import extraction_from_docling, hints_of
from section_anything.export import reflow_paragraphs

from test_docling_no_pages import Builder
from test_docling_tables import Paged, cells_of
from test_table_chunks import LONG, NOON, markdown, tokens

BEDS = [["Bed", "Plant", "Water"]] + [[f"Bed {k}", f"Plant {k}", f"{k} cans"] for k in range(1, 40)]
HEAD = "| Bed | Plant | Water |\n| --- | --- | --- |"


def add(b: Builder, rows: list[list[str]], marked: int | set[int] = 1, cells: set[tuple[int, int]] | None = None) -> None:
    """A table whose first `marked` rows (or the rows of a set) are column headers to Docling; `cells`: single cells instead."""
    where = set(range(marked)) if isinstance(marked, int) else marked
    for c in cells_of(b, b.table(rows)):
        at = (c["start_row_offset_idx"], c["start_col_offset_idx"])
        c["column_header"] = at in cells if cells is not None else at[0] in where


def tree_of(*parts: str | list[list[str]], **kw) -> section_anything.SectionTree:
    b = Builder()
    b.heading("Garden", 1)
    for part in parts:
        b.para(part) if isinstance(part, str) else add(b, part, **kw)
    return section_anything.section(b.d)


def fields(chunks) -> list[dict]:
    return [vars(c) for c in chunks]


def later(tree, **options) -> list:
    """The chunks whose own text starts in the table, after its first row."""
    return [c for c in tree.chunks(min_chars=0, **options) if tree.text[c.start:].startswith(("Bed ", "No ")) and not tree.text[c.start:].startswith("Bed Plant")]


# -- What is repeated -----------------------------------------------------------------------------------


@pytest.mark.parametrize("paged", [False, True], ids=["without pages", "with pages"])
def test_every_later_piece_starts_with_the_header_and_its_rule_line(paged):
    b = Paged() if paged else Builder()
    if isinstance(b, Paged):
        b.on(1, 0.10, 0.13)
    b.heading("Garden", 1)
    if isinstance(b, Paged):
        b.on(1, 0.20, 0.80)
    add(b, BEDS)
    chunks = section_anything.section(b.d).chunks(max_chars=300, min_chars=0)
    rows = markdown(BEDS)[2:]
    assert len(chunks) > 3 and all(len(c.text) <= 300 for c in chunks)
    assert all(c.text.startswith(f"{HEAD}\n| Bed ") and c.text.count(HEAD) == 1 for c in chunks)
    assert [line for c in chunks for line in c.text.split("\n")[2:]] == rows  # every row once, whole


def test_it_can_be_turned_off_and_then_no_chunk_repeats_text():
    tree = tree_of(NOON, BEDS, NOON * 3)
    chunks = tree.chunks(max_chars=300, min_chars=0, repeat_table_header=False)
    assert "\n".join(c.text for c in chunks if "|" in c.text).count(HEAD) == 1
    assert fields(chunks) == fields(tree_of(NOON, BEDS, NOON * 3, marked=0).chunks(max_chars=300, min_chars=0))


@pytest.mark.parametrize("marked", [0, {3}, {1, 2}, 40], ids=["no row", "a row further down", "not the first row", "every row"])
def test_a_first_row_that_is_no_header_is_not_repeated(marked):
    tree = tree_of(NOON, BEDS, marked=marked)
    chunks = tree.chunks(max_chars=300, min_chars=0)
    assert len(chunks) > 3 and sum("| Bed | Plant |" in c.text for c in chunks) == 1
    assert fields(chunks) == fields(tree.chunks(max_chars=300, min_chars=0, repeat_table_header=False))


def test_one_marked_cell_makes_a_header_row():
    """Docling often leaves the first cell of a header row without the mark."""
    assert all(c.text.startswith(HEAD) for c in tree_of(BEDS, cells={(0, 2)}).chunks(max_chars=300, min_chars=0))


@pytest.mark.parametrize("mark", [1, "true", "false", [0]], ids=repr)
def test_only_the_json_value_true_marks_a_header_cell(mark):
    """Docling writes true or false. Anything else (JSON edited by hand) is no mark."""
    b = Builder()
    b.heading("Garden", 1)
    for c in cells_of(b, b.table(BEDS)):
        c["column_header"] = mark if c["start_row_offset_idx"] == 0 else False
    chunks = section_anything.section(b.d).chunks(max_chars=300, min_chars=0)
    assert len(chunks) > 3 and [c.text.startswith(HEAD) for c in chunks] == [True] + [False] * (len(chunks) - 1)


def test_several_header_rows_are_repeated_together_with_the_rule_line_under_the_first():
    rows = [["", "Morning", ""], ["Bed", "Cans", "Who"], *([f"No {k}", str(k % 4), "Ann"] for k in range(40))]
    head = "|  | Morning |  |\n| --- | --- | --- |\n| Bed | Cans | Who |"
    tree = tree_of(NOON * 6, rows, marked=2)
    for cap in range(200, 330):
        chunks = tree.chunks(max_chars=cap, min_chars=0)
        inside = [c for c in chunks if "| No " in c.text]
        assert len(inside) > 3 and all(f"{head}\n| No " in c.text and c.text.count("Morning") == 1 for c in inside)
        assert len(inside) == sum("Morning" in c.text for c in chunks)  # no chunk holds the header, or a part of it, alone
        assert all(len(c.text) <= cap for c in chunks)


def spanned(rows: list[list[str]], marked: int, spans: dict[tuple[int, int], int]) -> section_anything.SectionTree:
    """A table whose cells at `spans` (row, column) reach over that many columns; the empty cells they cover are none."""
    b = Builder()
    b.heading("Garden", 1)
    ref = b.table(rows)
    cells = cells_of(b, ref)
    for c in list(cells):
        r, k = c["start_row_offset_idx"], c["start_col_offset_idx"]
        c["column_header"] = r < marked
        if (r, k) in spans:
            c["end_col_offset_idx"] = k + spans[r, k]
        elif any(r == i and j < k < j + n for (i, j), n in spans.items()):
            cells.remove(c)
    return section_anything.section(b.d)


@pytest.mark.parametrize(("titles", "over"), [([["Beds of the north garden", "", ""]], 3), ([["Beds of the north garden", "", ""]], 2), ([["", "Beds", ""]], 2),
                                              ([["Beds of the north garden", "", ""], ["Second count", "", ""]], 3)],
                         ids=["over all columns", "over two of three", "not from the first column", "two titles"])
def test_a_title_in_one_cell_over_several_columns_is_no_header(titles, over):
    first = titles[0].index(next(filter(None, titles[0])))
    tree = spanned([*titles, *BEDS[1:]], len(titles), {(n, first): over for n in range(len(titles))})
    chunks = tree.chunks(max_chars=300, min_chars=0)
    assert len(chunks) > 3 and sum(titles[0][first] in c.text for c in chunks) == 1
    assert fields(chunks) == fields(tree.chunks(max_chars=300, min_chars=0, repeat_table_header=False))


@pytest.mark.parametrize("title_first", [True, False], ids=["above the names", "under the names"])
def test_a_title_beside_a_row_of_names_is_repeated_with_them(title_first):
    head = [["Beds of the north garden", "", ""], BEDS[0]] if title_first else [BEDS[0], ["Beds of the north garden", "", ""]]
    tree = spanned([*head, *BEDS[1:]], 2, {(0 if title_first else 1, 0): 3})
    lines = markdown(head)
    assert len(lines) == 3 and all(c.text.startswith("\n".join([*lines, "| Bed "])) for c in tree.chunks(max_chars=350, min_chars=0))


@pytest.mark.parametrize("row", [["Bed", "", ""], ["", "", "Water"]], ids=["the first column", "the last column"])
def test_a_single_name_over_its_own_column_is_a_header(row):
    chunks = tree_of([row, *BEDS[1:]]).chunks(max_chars=300, min_chars=0)
    assert len(chunks) > 3 and all(c.text.startswith("\n".join([*markdown([row]), "| Bed "])) for c in chunks)


def test_two_names_over_several_columns_are_a_header_and_so_is_one_whose_width_is_not_given():
    tree = spanned([["Bed", "Morning", ""], *BEDS[1:]], 1, {(0, 1): 2})
    assert all(c.text.startswith("| Bed | Morning |  |\n") for c in tree.chunks(max_chars=300, min_chars=0))
    b = Builder()
    b.heading("Garden", 1)
    ref = b.table([["Bed", "", ""], *BEDS[1:]])
    for c in cells_of(b, ref):
        c["column_header"] = c["start_row_offset_idx"] == 0
    del cells_of(b, ref)[0]["end_col_offset_idx"]  # JSON edited by hand
    assert all(c.text.startswith("| Bed |  |  |\n") for c in section_anything.section(b.d).chunks(max_chars=300, min_chars=0))


def test_a_third_of_the_room_of_a_chunk_is_the_most_a_header_may_take():
    assert len(HEAD) == 43
    for cap, overlap, repeated in ((129, 0, True), (128, 0, False), (159, 30, True), (158, 30, False)):
        tree = tree_of(BEDS)
        options = dict(max_chars=cap, min_chars=0, overlap_chars=overlap)
        chunks = tree.chunks(**options)
        assert all(c.text.startswith(HEAD) for c in chunks[1:]) == repeated
        assert (fields(chunks) == fields(tree.chunks(**options, repeat_table_header=False))) != repeated


def test_a_table_without_a_header_after_one_that_has_one():
    b = Builder()
    b.heading("Garden", 1)
    add(b, BEDS)
    add(b, [[f"Tool {k}", f"Shelf {k}"] for k in range(30)], marked=0)
    chunks = section_anything.section(b.d).chunks(max_chars=250, min_chars=0)
    assert sum("| Tool 0 |" in c.text for c in chunks) == 1 and sum(HEAD in c.text for c in chunks) > 3


def test_a_table_that_fits_and_text_beside_a_table_are_as_without_it():
    small = tree_of(NOON, BEDS[:5], NOON * 9)
    assert fields(small.chunks(max_chars=300)) == fields(small.chunks(max_chars=300, repeat_table_header=False))
    chunks = tree_of(NOON * 9, BEDS, NOON * 9).chunks(max_chars=300, min_chars=0)
    assert not any(HEAD in c.text for c in chunks if "| Bed " not in c.text)


def test_two_tables_have_their_own_headers():
    tools = [["Tool", "Shelf"]] + [[f"Tool {k}", f"Shelf {k}"] for k in range(30)]
    for c in tree_of(BEDS, tools).chunks(max_chars=250, min_chars=0):
        for block in c.text.split("\n\n"):
            assert block.startswith(HEAD if "Plant" in block else "| Tool | Shelf |\n| --- | --- |")


def test_only_a_table_printed_from_its_first_row_with_a_row_under_the_header_has_one():
    """A section can start or end inside a table: each part is printed as a table of its own."""
    lines = [SimpleNamespace(i=i, text=t, x0=0.0, x1=9.0) for i, t in enumerate(("a b", "c d", "1 2", "3 4"), start=5)]
    rows = {ln.i: (7, tuple(ln.text.split())) for ln in lines}
    for first, last, header in ((0, 4, 2), (0, 3, 2), (0, 2, 0), (0, 1, 0), (1, 4, 0), (2, 4, 0)):
        (para,) = reflow_paragraphs(lines[first:last], rows=rows, heads={5: 2})
        assert para.header == header and para.text.count("---") == 2
    assert reflow_paragraphs(lines, rows=rows)[0].header == 0  # a source that marks no header


@pytest.mark.parametrize("paged", [False, True], ids=["without pages", "with pages"])
def test_the_lines_know_the_first_row_of_a_table_that_has_a_header(paged):
    b = Paged() if paged else Builder()
    for marked in (1, 0, 2, 3):
        add(b, [["Bed", "Cans"], ["left", "right"], ["1", "2"]], marked=marked)
    hints = hints_of(extraction_from_docling(b.d))
    assert sorted(hints.rows) == list(range(12)) and hints.table_heads == {0: 1, 6: 2}  # none when every row is marked


def test_a_header_under_a_heading_without_a_letter_and_in_merged_sections():
    b = Builder()
    b.heading("* * *", 1)
    add(b, BEDS)
    b.heading("Next", 1)
    b.para(NOON)
    chunks = section_anything.section(b.d).chunks(max_chars=300, min_chars=0)
    assert chunks[0].text.startswith(f"* * *\n{HEAD}") and all(c.text.startswith(HEAD) for c in chunks[1:] if "| Bed " in c.text)
    b = Builder()
    b.heading("Garden", 1)
    b.heading("Tools", 2)
    b.para("Two spades.")
    b.heading("Beds", 2)
    add(b, BEDS)
    chunks = [c for c in section_anything.section(b.d).chunks(max_chars=300, min_chars=100) if "| Bed " in c.text]
    assert chunks[0].text.startswith("Tools\n\nTwo spades.\n\nBeds\n\n| Bed") and all(c.text.startswith(HEAD) for c in chunks[1:])


def test_chunk_sections_repeats_nothing_as_plain_text_marks_no_header():
    text = "\n".join(markdown(BEDS))
    chunks = chunk_sections([{"title": "Garden", "level": 1, "text": f"Garden\n{text}"}], max_chars=300, min_chars=0)
    assert len(chunks) > 3 and "\n".join(c.text for c in chunks) == text


# -- Rows too long to stand beside the header ---------------------------------------------------------------


def test_a_row_that_fits_a_chunk_only_without_the_header_is_cut_and_each_part_stands_under_it():
    remark = " ".join(f"Bed {k} is dug by hand." for k in range(12))  # with the bars more than 300 less the header, less than 300
    for place in (1, 5):  # the first row and a later one
        rows = [list(r) for r in BEDS[:10]]
        rows[place][2] = remark
        assert 300 - 44 < len(f"| Bed {place} | Plant {place} | {remark} |") <= 300
        tree = tree_of(rows)
        chunks = tree.chunks(max_chars=300, min_chars=0)
        assert all(c.text.startswith(f"{HEAD}\n") and len(c.text) <= 300 for c in chunks)
        assert not any(c.text == HEAD for c in chunks)
        ends = [c.text for c in chunks if c.text.endswith(".")]
        assert len(ends) == 1  # cut once, at the end of a sentence
        assert " ".join(tree.text[c.start:c.end] for c in chunks).split() == tree.text.split("\n", 1)[1].split()


def test_no_chunk_ends_with_the_header_when_the_first_row_does_not_fit_beside_it():
    remark = " ".join(f"cup{k}" for k in range(47))  # one sentence; its row fits a chunk, but not with the header
    rows = [["Bed", "Cans"], ["1", remark], ["2", "5"]]
    assert 300 - 25 < len(f"| 1 | {remark} |") <= 300
    for size in range(120, 290, 2):
        chunks = tree_of((NOON * 9)[:size].strip(), rows).chunks(max_chars=300, min_chars=0)
        assert not any(c.text.endswith("| --- | --- |") for c in chunks) and all(len(c.text) <= 300 for c in chunks)


def test_a_first_row_of_empty_cells_does_not_leave_the_header_alone():
    rows = [["A", "B", "C"], ["", "", " ".join(f"word{k}" for k in range(60))], ["1", "2", "3"]]
    for cap in range(110, 160):
        chunks = tree_of(rows).chunks(max_chars=cap, min_chars=0)
        assert all(c.text.startswith("| A | B | C |") and re.search(r"\w", c.text.split("\n")[2]) and len(c.text) <= cap for c in chunks)


# -- With a repeated tail --------------------------------------------------------------------------------


def test_the_header_stands_before_the_repeated_tail_and_only_once():
    tree = tree_of(NOON, BEDS, NOON * 4)
    kinds = set()
    for cap in range(200, 420, 7):
        for overlap in (30, 60, 66):
            chunks = tree.chunks(max_chars=cap, min_chars=0, overlap_chars=overlap)
            assert all(len(c.text) <= cap for c in chunks)
            for c in chunks:
                own = tree.text[c.start:c.end]
                assert c.text.count("| Bed | Plant |") <= 1
                if own.startswith("Bed ") and not own.startswith("Bed Plant"):
                    assert c.text.startswith(f"{HEAD}\n| Bed ")
                    kinds.add(c.text.split("\n")[2].startswith(f"| {own[:6].strip()} |"))
                elif "|" in c.text and "Bed Plant" not in own:
                    assert c.text.startswith("| Bed ") and HEAD not in c.text  # rows repeated before the text after the table
                    kinds.add("after")
    assert kinds == {True, False, "after"}


def test_a_long_tail_that_holds_a_part_of_the_tail_before_starts_at_a_row():
    tree = tree_of(BEDS)
    for cap in range(280, 330):
        chunks = tree.chunks(max_chars=cap, min_chars=0, overlap_chars=150)
        assert len(chunks) > 8 and all(line in markdown(BEDS) for c in chunks for line in c.text.split("\n"))
        assert all(len(c.text) <= cap and c.text.startswith(HEAD) for c in chunks)


def test_the_tail_is_as_many_rows_as_the_overlap_holds():
    """Also when the piece before starts with the header and a tail of its own."""
    tree = tree_of(BEDS)
    for cap in range(280, 330, 7):
        for overlap in range(30, 200, 9):
            if 3 * len(HEAD) > cap - overlap:
                continue
            chunks = tree.chunks(max_chars=cap, min_chars=0, overlap_chars=overlap)
            for before, c in zip(chunks, chunks[1:], strict=False):
                rows, own = before.text.split("\n")[2:], tree.text[c.start:c.end].count("\n") + 1
                most = max(k for k in range(len(rows) + 1) if len("\n".join(rows[len(rows) - k:])) < overlap)
                assert c.text.split("\n")[2:-own] == rows[len(rows) - most:]


def test_a_tail_that_reaches_back_to_the_header_is_not_given_it_again():
    rows = [["A", "B"], ["1", "2"], *([str(k), " ".join(["word"] * 20)] for k in range(5))]
    head = "| A | B |\n| --- | --- |"
    starts = set()
    for size, overlap in ((size, overlap) for size in range(60, 150) for overlap in (36, 60)):
        tree = tree_of((NOON * 5)[:size].strip(), rows)
        chunks = tree.chunks(max_chars=200, min_chars=0, overlap_chars=overlap)
        second = next(c for c in chunks if tree.text[c.start:].startswith("0 word"))
        assert all(c.text.count(head) == 1 for c in chunks if "| " in c.text) and all(len(c.text) <= 200 for c in chunks)
        if second.text.count("| 1 | 2 |"):
            starts.add("table" if second.text.startswith(f"{head}\n| 1 | 2 |\n| 0 |") else "words above" if f"\n\n{head}\n| 1 | 2 |\n| 0 |" in second.text else "?")
    assert starts == {"table", "words above"}


def test_nothing_changes_when_no_chunk_starts_further_down_in_the_table():
    """The table is over the room of a chunk (`max_chars` less the overlap), but whole in one, so no header is repeated. The next
    chunk, of text or of another table, gets the same tail of rows as without the setting."""
    remark = " ".join(f"cup{k}" for k in range(20))
    checked, tails = 0, set()
    for rows, marked in (([["", "Morning"], ["Bed", "Cans"], ["1", "2"], ["3", remark]], 2), ([["Bed", "Cans"], ["1", remark], ["2", "5"]], 1), ([["Bed", "Cans"], ["2", "5"], ["1", remark]], 1)):
        for after in (NOON * 9, [["Tool", "Shelf " * 90], ["rake", "left"], ["hoe", "right"]]):
            tree = tree_of(rows, after, marked=marked)
            size, end = len("\n".join(markdown(rows))), tree.text.index("Tool" if isinstance(after, list) else "The readings")
            for cap in range(size, 330, 3):
                for overlap in range(cap - size + 1, 2 * cap // 3, 5):
                    options = dict(max_chars=cap, min_chars=0, overlap_chars=overlap)
                    off = tree.chunks(**options, repeat_table_header=False)
                    if off[1].start >= end:
                        assert fields(tree.chunks(**options)) == fields(off)
                        checked += 1
                        tails.add(off[1].text.split("\n")[0])
    assert checked > 500 and {"| Bed | Cans |", "| 2 | 5 |"} <= tails


def test_chunks_before_the_first_table_that_is_cut_stay_as_they_are():
    """Also a table over the room of a chunk that is whole in one: its rows are not cut for a header that no chunk repeats."""
    remark = " ".join(f"cup{k}" for k in range(20))
    tree = tree_of([["Bed", "Cans"], ["2", "5"], ["1", remark]], BEDS)
    size = len("\n".join(markdown([["Bed", "Cans"], ["2", "5"], ["1", remark]])))
    for overlap in range(1, 29):
        options = dict(max_chars=size + 1, min_chars=0, overlap_chars=overlap)
        on, off = tree.chunks(**options), tree.chunks(**options, repeat_table_header=False)
        assert on[0].text.endswith("cup19 |") and fields(on[:1]) == fields(off[:1]) and any(HEAD in c.text for c in on[2:])


def test_a_row_that_is_cut_goes_on_under_the_header_after_a_tail_of_its_words():
    remark = " ".join(f"cup{k}" for k in range(40))
    tree = tree_of([["Bed", "Cans"], *([str(k), "2"] for k in range(9)), ["9", remark], ["10", "5"]])
    chunks = tree.chunks(max_chars=290, min_chars=0, overlap_chars=30)
    head = "| Bed | Cans |\n| --- | --- |"
    assert len(f"| 9 | {remark} |") <= 260 < len(f"{head}\n| 9 | {remark} |")
    at = next(n for n, c in enumerate(chunks) if tree.text[c.start:].startswith("cup"))
    first = tree.text[chunks[at].start:].split()[0]
    tail = chunks[at].text[len(head) + 1:chunks[at].text.index(first)].split()
    assert chunks[at].text.startswith(f"{head}\ncup") and len(tail) > 2 and chunks[at - 1].text.endswith(" ".join(tail))


# -- What does not count the repeated header -----------------------------------------------------------------


def test_the_span_the_pages_and_the_notes_are_those_of_the_chunks_own_text():
    b = Paged(3)
    b.on(1, 0.10, 0.13).heading("Garden", 1)
    b.on(1, 0.20, 0.80)
    add(b, [["Bed1", "Plant", "Water"], *BEDS[1:]])
    b.on(1, 0.82, 0.84).text("footnote", "1 Counted from the gate.")
    b.on(2, 0.20, 0.80)
    add(b, [["Tool", "Shelf"], *([f"Tool {k}", f"Shelf {k}"] for k in range(40))])
    tree = section_anything.section(b.d, separate_footnotes=True)
    chunks = tree.chunks(max_chars=300, min_chars=0)
    at = 0
    for c in chunks:
        own = tree.text[c.start:c.end]
        assert own.startswith(("Bed1 Plant Water\n", "Tool Shelf\n", "Bed ", "Tool ")) and c.start >= at
        assert c.text_page_start == (1 if own.startswith("Bed") else 2) and (c.page_start, c.page_end) == (1, 2)
        at = c.end
    assert [bool(c.footnotes) for c in chunks] == [True] + [False] * (len(chunks) - 1)  # on the header's own chunk


def test_the_heading_path_stands_above_the_header():
    tree = tree_of(BEDS)
    plain, prefixed = tree.chunks(max_chars=300), tree.chunks(max_chars=300, prefix=True)
    assert [c.text for c in prefixed] == [f"Garden\n\n{c.text}" for c in plain] and plain[1].text.startswith(HEAD)


@pytest.mark.parametrize("header", [["Job", "Where", "see Section 2"], ["Job", "see Section", "2"]], ids=["in one cell", "in two cells"])
def test_a_reference_in_the_header_is_listed_with_every_chunk_that_shows_it(header):
    """As one in a repeated tail is: `referenced` goes by the chunk's text."""
    b = Builder()
    b.heading("1 Jobs", 1)
    b.para(NOON * 4)
    add(b, [header, *([f"Job {k}", "ask Ann", "-"] for k in range(30))])
    b.para(NOON * 4)
    b.heading("2 Watering", 1)
    b.para("Water in the evening, two cans for each bed, and more in a dry week. Fill the cans before you leave.")
    tree = section_anything.section(b.d)
    for overlap in (0, 50):
        chunks = tree.chunks(max_chars=260, min_chars=0, expand_references=3, overlap_chars=overlap)
        shown = [c for c in chunks if "see Section" in c.text]
        assert len(shown) > 3 and all([r["heading_path"] for r in c.referenced] == [["2 Watering"]] for c in shown)
        assert not any(c.referenced for c in chunks if c not in shown)


@pytest.mark.parametrize("rows", [[["Job", "Where", "No", "Who", "Tools", "Remark"], ["Water", "see Section", "2", "", "", " ".join(f"word{k}" for k in range(60))]],
                                  [["Job and the time of day", "see Section", "2"], ["Dig", " ".join(f"word{k}" for k in range(60)), "-"]]], ids=["before empty cells", "in a header row too long to repeat"])
def test_a_reference_in_two_cells_of_a_repeated_part_of_a_table_is_listed(rows):
    """Where the table is cut, empty cells or the rule line are left out: the repeated words do not stand right before the chunk's own."""
    b = Builder()
    b.heading("1 Jobs", 1)
    add(b, rows)
    b.heading("2 Watering", 1)
    b.para("Water in the evening, two cans for each bed, and more in a dry week. Fill the cans before you leave.")
    tree, repeated = section_anything.section(b.d), 0
    for cap in range(70, 330):
        for c in tree.chunks(max_chars=cap, min_chars=0, overlap_chars=30, expand_references=3)[:-1]:
            shown = "see Section | 2" in c.text
            assert [r["heading_path"] for r in c.referenced] == ([["2 Watering"]] if shown else [])
            repeated += shown and "Section 2" not in tree.text[c.start:c.end]
    assert repeated > 3


@pytest.mark.parametrize("header", [["No", "Do this in order:"], ["Do this in order:", "No"]], ids=["second cell", "first cell"])
def test_a_header_with_the_same_words_does_not_take_a_lead_in_away(header):
    first = header[0] != "No"
    row = [f"Do this in order: (a) {LONG} (b) {LONG}", "7"] if first else ["7", f"Do this in order: (a) {LONG} (b) {LONG}"]
    chunks = tree_of([header, row, ["8", "none"]]).chunks(max_chars=150, min_chars=0, lead_in=True)
    second = next(c for c in chunks if "\n(b)" in c.text)
    lead = "| Do this in order:" if first else "| 7 | Do this in order:"
    assert second.text.startswith(f"| {header[0]} | {header[1]} |\n| --- | --- |\n(b)") and second.lead_in == lead
    assert second.prefixed_text.startswith(f"Garden\n\n{lead}\n| {header[0]} |")


def test_every_item_of_a_list_in_a_cell_goes_by_its_own_row():
    """Not only the last chunk of the table: "(b)" and "(c)" each start a chunk."""
    for before, lead in (("In the morning", ""), ("Do this at noon:", "| Yard | Do this at noon:")):
        rows = [["Room", "Remark"], ["Oven", f"Do this at night: (a) {LONG}"], ["Yard", f"{before} (a) {LONG} (b) {LONG} (c) {LONG}"], ["Hall", "none"]]
        chunks = tree_of(rows).chunks(max_chars=140, min_chars=0, lead_in=True)
        found = {c.text.split("\n")[2][:3]: c.lead_in for c in chunks if c.text.split("\n")[2].startswith(("(b)", "(c)"))}
        assert found == {"(b)": lead, "(c)": lead}


def test_a_cut_row_of_a_table_that_is_the_content_of_a_list_item_keeps_the_lead_in_of_that_list():
    """The item's marker stands alone on the line above the table."""
    rows = [["Bed", "Cans"], ["1", "2"], ["3", f"{LONG} {LONG} {LONG}"], ["4", "5"]]
    chunks = tree_of("Count the cans before noon:", "(a)", rows, "(b)", NOON).chunks(max_chars=120, min_chars=0, lead_in=True)
    inside = [c for c in chunks if c.text.startswith("| Bed | Cans |")]
    assert any("\nwash" in c.text for c in inside) and all(c.lead_in == "Count the cans before noon:" for c in inside)


# -- By token count, and by the thousand ------------------------------------------------------------------------


def test_the_limit_holds_in_the_units_of_the_counter():
    for cap in range(60, 100):
        chunks = tree_of(BEDS).chunks(max_chars=cap, min_chars=0, length=tokens)
        assert tokens(HEAD) * 3 == 60 and all(c.text.startswith(HEAD) and tokens(c.text) <= cap for c in chunks)


def test_a_piece_knows_its_header_and_how_much_it_repeats():
    text = "\n".join(markdown(BEDS))
    pieces = _pack(text, 300, 40, len, {0: len(HEAD)})
    assert pieces[0].header is None and pieces[0].shown == 0
    for before, p in zip(pieces, pieces[1:], strict=False):
        assert p.header == (0, len(HEAD)) and p.text.startswith(f"{HEAD}\n")
        assert text[p.at:p.stop] == p.text[p.shown:] and text[:before.stop].endswith(p.text[len(HEAD) + 1:p.shown].rstrip("\n"))


@pytest.mark.parametrize("seed", range(80))
def test_random_tables_own_text_covers_the_table_once_and_the_header_is_the_only_addition(seed):
    rnd = random.Random(seed)
    width, marked = rnd.randint(2, 6), rnd.randint(0, 3)
    rows = [[f"h{r}c{c}" * rnd.randint(1, 4) for c in range(width)] for r in range(marked)]
    rows += [[rnd.choice(["", "x", " ".join(f"r{r}w{k}" for k in range(rnd.choice([1, 2, 5, 40])))]) for _ in range(width - 1)] + [f"r{r}"] for r in range(rnd.randint(3, 25))]
    tree = tree_of(NOON, rows, NOON * 2, marked=marked)
    lines = markdown(rows)
    head = "\n".join(lines[:marked + 1])
    for cap, overlap in ((rnd.randint(60, 200), 0), (rnd.randint(200, 900), 0), (rnd.randint(200, 900), 50)):
        repeated = bool(marked) and 3 * len(head) <= cap - overlap
        got = ""
        table = tree.text.index("\n" + "".join(" ".join(filter(None, rows[0]))[:9])) + 1
        for c in tree.chunks(max_chars=cap, min_chars=0, overlap_chars=overlap):
            own = "".join(tree.text[c.start:c.end].split())
            got += own
            body = c.text
            if repeated and table + len(" ".join(filter(None, rows[0]))) < c.start <= tree.text.rindex(f"r{len(rows) - marked - 1}"):
                assert body.startswith(f"{head}\n")
                body = body[len(head) + 1:] if c.text.count(head) == 1 and not overlap else body
            shown = re.sub(r"\s|\|", "", "".join(x for x in body.split("\n") if x != lines[1]))
            assert len(c.text) <= cap and (shown.endswith(own) if overlap else shown == own)
        assert got == "".join(tree.text.split("\n", 1)[1].split())
