"""Chunks of a section with a Markdown table, and the places they come from.

A printed table row has characters its line in the document text does not have: bars, the spaces beside them, empty cells, a
backslash before a bar in a cell, and the rule line under the first row. So every place in the document text that a chunk, a
note or an export gives has to be read off the row's cells, not counted along the printed row. The checks here do not use the
library's own map: they know the cells and find them in the text.
Docling JSON built by hand; no Docling run."""

from __future__ import annotations

import random
import re

import pytest

import section_anything
from section_anything import chunk_sections

from test_docling_no_pages import Builder
from test_docling_tables import Paged

STATIONS = [["Station", "Town", "Reading"]] + [[f"Station {k}", f"Town of {k}", f"{k * 7} units"] for k in range(1, 40)]
NOON = "The readings were taken at noon. "


def markdown(rows: list[list[str]]) -> list[str]:
    """The lines of a printed table: header row, rule line, rows."""
    lines = ["| " + " | ".join(cell.replace("|", "\\|") for cell in row) + " |" for row in rows]
    return [lines[0], "|" + " --- |" * len(rows[0]), *lines[1:]]


def section_of(*parts: str | list[list[str]]) -> section_anything.SectionTree:
    """A document without pages: one heading, then paragraphs (text) and tables (rows)."""
    b = Builder()
    b.heading("Readings", 1)
    for part in parts:
        b.para(part) if isinstance(part, str) else b.table(part)
    return section_anything.section(b.d)


def words(text: str) -> list[str]:
    return re.findall(r"\w+", text)


def tokens(text: str) -> int:
    return len(re.findall(r"\w+|[^\w\s]", text))


# -- Between rows, never inside one ------------------------------------------------------------------


def test_a_long_table_is_cut_between_rows_and_every_row_is_in_one_chunk():
    chunks = section_of(STATIONS).chunks(max_chars=400, min_chars=50)
    header, rule, *rows = markdown(STATIONS)
    assert len(chunks) > 3 and all(len(c.text) <= 400 for c in chunks)
    assert "\n".join(c.text for c in chunks) == "\n".join([header, rule, *rows])
    assert chunks[0].text.startswith(f"{header}\n{rule}\n{rows[0]}\n")
    assert not any(header in c.text for c in chunks[1:])  # the header row is not repeated


def test_a_table_that_fits_the_limit_stays_in_one_chunk():
    small = STATIONS[:9]
    table = "\n".join(markdown(small))
    for size in range(0, 1200, 50):
        chunks = section_of(*([(NOON * 60)[:size].strip()] if size else []), small, NOON * 20).chunks(max_chars=600, min_chars=0)
        assert sum(table in c.text for c in chunks) == 1


@pytest.mark.parametrize("cap", [500, 1000, 2000])
def test_the_header_row_its_rule_line_and_the_first_row_are_not_parted(cap):
    """Whatever room the text before the table leaves: with none for the first row, the table starts in the next chunk."""
    header, rule, first, *_rest = markdown(STATIONS)
    for size in range(cap - 120, cap, 3):
        chunks = section_of((NOON * 80)[:size].rstrip(), STATIONS * 3).chunks(max_chars=cap)
        at = next(n for n, c in enumerate(chunks) if header in c.text)
        assert f"{header}\n{rule}\n{first}" in chunks[at].text
        assert not any(c.text.startswith(rule) or c.text.endswith((header, rule)) for c in chunks)
        assert all(len(c.text) <= cap for c in chunks)


def test_the_header_row_and_the_rule_line_stay_with_the_start_of_a_first_row_over_the_cap():
    rows = [["No", "Remark"], ["1", " ".join(f"word{k}" for k in range(90))], ["2", "none"]]
    header, rule, *_rest = markdown(rows)
    chunks = section_of(rows).chunks(max_chars=200, min_chars=0)
    assert chunks[0].text.startswith(f"{header}\n{rule}\n| 1 | word0 word1 ")
    assert [w for c in chunks for w in words(c.text)] == words(" ".join(" ".join(row) for row in rows))
    assert chunks[-1].text.endswith("|\n| 2 | none |")


def test_a_header_row_too_long_for_a_chunk_leaves_the_rule_line_out():
    """Twenty columns under a cap of 90 characters: header row and rule line cannot stand in one chunk, so no chunk has a rule
    line, and none is without text."""
    rows = [[f"Head {c}" for c in range(20)], [f"v{c}" for c in range(20)]]
    chunks = section_of(rows).chunks(max_chars=90, min_chars=0)
    assert all(len(c.text) <= 90 and words(c.text) and "---" not in c.text for c in chunks)
    assert [w for c in chunks for w in words(c.text)] == words(" ".join(" ".join(row) for row in rows))


def test_empty_cells_alone_never_make_a_chunk():
    """Nor do they fill one: a row over the cap is cut at its empty cells, which are left out there."""
    rows = [["Name"] + [f"D{k}" for k in range(1, 41)] + ["Note"], ["Ann"] + [""] * 40 + ["Ann waters the beds in the evening."]]
    chunks = section_of(rows).chunks(max_chars=70, min_chars=0)
    assert [c.text for c in chunks][-1] == "| Ann waters the beds in the evening. |"
    assert chunks[-2].text.endswith(" | Note |\n| Ann |")
    assert [w for c in chunks for w in words(c.text)] == words(" ".join(" ".join(row) for row in rows))


def test_a_cut_does_not_part_a_backslash_from_the_bar_it_stands_before():
    rows = [["Sign", "Use"], ["1", "a|b" * 60]]
    for cap in range(20, 60):
        chunks = section_of(rows).chunks(max_chars=cap, min_chars=0)
        assert not any(c.text.endswith("\\") or c.text.startswith("|b") for c in chunks)
        assert "".join(re.sub(r"\s|(?<!\\)\||---|\\", "", c.text) for c in chunks) == "SignUse1" + "a|b" * 60


def test_chunk_sections_cuts_a_markdown_table_in_its_input_the_same_way():
    table = "\n".join(markdown(STATIONS))
    chunks = chunk_sections([{"number": "", "title": "Readings", "level": 1, "text": f"Readings\n{NOON}\n\n{table}"}], max_chars=400, min_chars=0)
    tree = section_of(NOON.strip(), STATIONS).chunks(max_chars=400, min_chars=0)
    assert [c.text for c in chunks] == [c.text for c in tree]


def test_a_paragraph_with_line_breaks_that_is_no_table_is_still_cut_at_sentences():
    """Lines of a poem, and lines between bars without a rule line under the first."""
    for line in ("Line {} of a poem. It has two sentences.", "| Line {} | of a list. |"):
        text = "\n".join(line.format(k) for k in range(40))
        pieces = chunk_sections([{"title": "Poem", "level": 1, "text": text}], max_chars=300, min_chars=10)
        sentences = re.split(r"(?<=[.!?])\s+", text)
        packed, size = [[]], 0
        for sentence in sentences:  # greedy, joined by a space
            if packed[-1] and size + 1 + len(sentence) > 300:
                packed.append([])
            packed[-1].append(sentence)
            size = len(" ".join(packed[-1]))
        assert [c.text for c in pieces] == [" ".join(p) for p in packed] and len(pieces) >= 4


# -- Overlap ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("overlap", [30, 60, 150])
def test_a_repeated_tail_starts_at_the_start_of_a_row(overlap):
    printed = markdown(STATIONS)
    chunks = section_of(NOON.strip(), STATIONS, NOON.strip()).chunks(max_chars=400, overlap_chars=overlap, min_chars=0)
    lines = [line for c in chunks for line in c.text.split("\n") if line]
    assert set(lines) == {NOON.strip(), *printed}
    assert all(len(c.text) <= 400 and not c.text.startswith(printed[1]) for c in chunks)
    repeated = len(lines) - len(printed) - 2
    assert repeated == 0 if overlap == 30 else repeated >= len(chunks) - 2  # a row has about 35 characters
    for before, after in zip(chunks, chunks[1:], strict=False):
        assert before.end <= after.start  # the span leaves the repeated rows out


def test_a_repeated_tail_inside_a_row_over_the_cap_starts_at_a_word():
    rows = [["No", "Remark"], ["1", " ".join(f"word{k}" for k in range(200))]]
    chunks = section_of(rows).chunks(max_chars=300, overlap_chars=50, min_chars=0)
    for before, after in zip(chunks, chunks[1:], strict=False):
        own = after.text.index(section_of(rows).text[after.start:after.end].split()[0])
        assert own > 0 and before.text.endswith(after.text[:own].strip()) and after.text.startswith("word")


# -- Places in the document text ---------------------------------------------------------------------------


def test_a_piece_cut_inside_a_long_row_has_the_span_of_its_own_words():
    remark = " ".join(f"word{k}" for k in range(400))
    head = ["No", "Room", "Wall", "Floor", "Door", "Lamp", "Key", "Remarks"]
    for rows in ([head, ["1", "Hall", "white", "oak", "red", "yes", "", remark], ["2", "Attic", "blue", "pine", "red", "no", "", "none"]],
                 [head, ["1", "Hall", "white", "oak", "red", "yes", "", remark]]):
        tree = section_of(rows)
        chunks = tree.chunks()
        assert len(chunks) == 2
        for c in chunks:
            assert c.start < c.end and words(tree.text[c.start:c.end]) == words(c.text)


def test_a_note_goes_on_the_chunk_that_holds_its_marker_in_a_long_row():
    for lead in range(20, 90):
        filler = ("one two three four five six " * 8)[:lead].rstrip()
        b = Paged()
        b.on(1, 0.10, 0.13).heading("Tools", 1)
        b.on(1, 0.15, 0.20).para("The tools hang on the wall in the order in which they are used in the shed.")
        b.on(1, 0.30, 0.45).table([["No", "A", "B", "C", "D", "E", "F", "Remark"],
                                   ["1", "x", "x", "x", "x", "x", "x", f"{filler} the small rake7 is kept apart from all the other tools"]])
        b.on(1, 0.80, 0.83).text("footnote", "7 Bought second hand in spring.")
        tree = section_anything.section(b.d, separate_footnotes=True)
        on = [c for c in tree.chunks(max_chars=100, min_chars=0) if c.footnotes]
        assert len(on) == 1 and "rake7" in on[0].text and on[0].footnotes[0]["found_by"] == "marker"


def test_a_note_without_a_marker_goes_on_the_chunk_with_the_last_row_of_the_table_before_it():
    """Also when that row is numbers alone, which the rules for page numbers would leave out."""
    b = Paged()
    b.on(1, 0.10, 0.13).heading("Counts", 1)
    b.on(1, 0.20, 0.70).table([["Year", "Jars"], *([str(1900 + k), str(k * 3)] for k in range(60))])
    b.on(1, 0.72, 0.74).text("footnote", "Counted at the end of each year.")
    tree = section_anything.section(b.d, separate_footnotes=True)
    chunks = tree.chunks(max_chars=200, min_chars=0)
    assert len(chunks) > 4 and [bool(c.footnotes) for c in chunks] == [False] * (len(chunks) - 1) + [True]
    assert "| 1959 | 177 |" in chunks[-1].text


@pytest.mark.parametrize("overlap", [0, 60])
def test_a_reference_that_stands_in_two_cells_is_listed_with_its_chunk(overlap):
    b = Builder()
    b.heading("1 Where to look", 1)
    b.para("This page says where each job is described. " * 6)
    b.table([["Job", "Where", "Number", "Who"], ["Watering", "see Section", "3", "Ann"], ["Digging", "see Section 2", "", "Ben"]])
    b.para("Ask at the shed when a job is not on the list. " * 6)
    b.heading("2 Digging", 1)
    b.para("Dig one spade deep and turn the soil over once. Leave it for a week before anything is planted in it.")
    b.heading("3 Watering", 1)
    b.para("Water in the evening, two cans for each bed, and more in a dry week. Fill the cans before you leave.")
    tree = section_anything.section(b.d)
    assert [r["text"] for r in tree.references()] == ["Section 3", "Section 2"]
    for c in tree.chunks(max_chars=300, expand_references=5, overlap_chars=overlap):
        expected = [path for row, path in (("| Watering | see Section | 3 |", ["3 Watering"]), ("| Digging | see Section 2 |", ["2 Digging"])) if row in c.text]
        assert [r["heading_path"] for r in c.referenced] == expected


ODD = ["a|b", "a\\|b", "c:\\dir\\", "|", "||", "\\", "`x|y`", "two\nlines", "  spaced  ", "12", "2024", "-", "re-", "x" * 40, "a\x00b"]


def random_document(rnd: random.Random) -> tuple[Builder, list[str], list[list[str]]]:
    """A document of paragraphs and tables with or without pages, the lines of its text, and each table's printed lines."""
    b = Paged(40) if rnd.random() < 0.5 else Builder()
    page, top, n = 1, 0.15, 0
    lines, printed = ["Part one"], []

    def place(height: float) -> None:
        nonlocal page, top
        if isinstance(b, Paged):
            if top + height > 0.85:
                page, top = page + 1, 0.15
            b.on(page, top, top + height)
            top += height + 0.04

    place(0.03)
    b.heading("Part one", 1)
    for _ in range(rnd.randint(1, 5)):
        if rnd.random() < 0.4:
            text = " ".join(f"p{len(lines)}w{k}" for k in range(rnd.randint(3, 80))) + "."
            place(0.08)
            b.para(text)
            lines.append(text)
            continue
        rows = []
        for _row in range(rnd.randint(2, 14)):
            row = []
            for _cell in range(rnd.choice([2, 3, 5, 9]) if not rows else len(rows[0])):
                n += 1
                x = rnd.random()
                row.append("" if x < 0.3 else rnd.choice(ODD) if x < 0.4 else " ".join(f"c{n}x{k}" for k in range(60 if x > 0.98 else rnd.randint(1, 3))))
            row[0] = row[0] or f"r{n}"
            rows.append(row)
        place(0.2)
        b.table(rows)
        clean = [[" ".join(cell.replace("\x00", "").split()) for cell in row] for row in rows]
        lines += [" ".join(cell for cell in row if cell) for row in clean]
        printed.append(markdown(clean))
    return b, lines, printed


def text_of(chunk: str, rules: set[str]) -> str:
    """The characters of a chunk's text without white space and without what the printing of a table adds."""
    kept = "\n".join(line for line in chunk.split("\n") if line not in rules)
    return re.sub(r"\s", "", re.sub(r"(?<!\\)\||\\(?=\|)", "", kept))


@pytest.mark.parametrize("seed", range(120))
def test_every_chunk_is_its_span_of_the_document_text(seed):
    """For random tables, with rows longer than the cap: a chunk's own text is the document text of its span, white space and
    the printing of the table aside; the spans go forward and miss nothing; rows that fit the limit are whole; no chunk is over the
    cap; and the header row keeps its rule line."""
    rnd = random.Random(seed)
    b, lines, printed = random_document(rnd)
    tree = section_anything.section(b.d)
    assert tree.text == "\n".join(lines)
    bodies = tree.section_bodies()[0] if tree.sections else []
    assert [p.split("\n") for p in bodies if p.startswith("|") and "\n" in p] == (printed if bodies else [])
    whole = "".join(tree.text.split("\n", 1)[1].split())
    rules = {table[1] for table in printed}
    for length, cap in ((len, rnd.randint(25, 150)), (len, rnd.randint(150, 900)), (tokens, rnd.randint(12, 200))):
        for overlap in (0, cap // 5):
            at, end, before = 0, 0, ""
            chunks = tree.chunks(max_chars=cap, min_chars=0, overlap_chars=overlap, length=length)
            for c in chunks:
                assert length(c.text) <= cap
                text, own = text_of(c.text, rules), "".join(tree.text[c.start:c.end].split())
                assert end <= c.start < c.end and own and text.endswith(own) and (overlap or text == own)
                assert tree.text[c.start] == own[0] and tree.text[c.end - 1] == own[-1]
                assert whole.startswith(own, at) and before.endswith(text[:len(text) - len(own)])
                at, end, before = at + len(own), c.end, text
                shown = c.text.split("\n")
                assert shown[0] not in rules
                for table in printed:
                    for row in table[:1] + table[2:]:  # a row that fits the limit is there whole or not at all
                        if length(row) <= cap - overlap:
                            own_words = [w for w in words(row) if w[0] in "cr" and "x" in w]
                            assert not own_words or (row in shown) == (own_words[0] in words(c.text))
                    if table[0] in shown and length(f"{table[0]}\n{table[1]}") <= cap - overlap:
                        assert shown[shown.index(table[0]) + 1] == table[1]
            assert at == len(whole) or not tree.sections
