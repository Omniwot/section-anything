"""A Docling document's tables in the text exports: a table of two or more rows and columns is printed as a Markdown
table (one line per row, cells between bars, a rule line under the first row) in the section bodies, the body
Markdown and the chunks. The document text (`tree.text`), the sections and their spans are as before. Docling
JSON built by hand; no Docling run."""

from __future__ import annotations

import section_anything
from section_anything.chunking import MARKDOWN_TABLE

from test_docling_input import at, docling_json, headings, with_table
from test_docling_no_pages import Builder, outline

HOURS = [["Day", "Opens", "Closes"], ["Monday", "9", "17"], ["Saturday", "10", "14"]]
HOURS_MD = "| Day | Opens | Closes |\n| --- | --- | --- |\n| Monday | 9 | 17 |\n| Saturday | 10 | 14 |"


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


def test_a_bar_inside_a_cell_is_escaped_and_an_empty_cell_stays_a_cell():
    b = Builder()
    b.heading("Signs", 1)
    b.table([["Sign", "Meaning"], ["a|b", "either"], ["", "blank"]])
    body = section_anything.section(b.d).section_bodies()[0]
    assert body == ["| Sign | Meaning |\n| --- | --- |\n| a\\|b | either |\n|  | blank |"]


def test_a_cell_that_spans_columns_sits_in_its_first_column():
    b = Builder()
    b.heading("Shifts", 1)
    ref = b.table([["Name", "Week", ""], ["Ann", "Mon", "Tue"]])
    cells = b.d["tables"][int(ref.rsplit("/", 1)[1])]["data"]["table_cells"]
    cells[:] = [c for c in cells if c["text"]]
    cells[1]["end_col_offset_idx"] = 3  # "Week" over two columns
    body = section_anything.section(b.d).section_bodies()[0]
    assert body == ["| Name | Week |  |\n| --- | --- | --- |\n| Ann | Mon | Tue |"]


def test_one_column_or_one_row_stays_a_line_of_words():
    b = Builder()
    b.heading("Notes", 1)
    b.table([["Keep the lid closed"], ["Feed twice a day"]])
    b.table([["Only", "one", "row"]])
    body = section_anything.section(b.d).section_bodies()[0]
    assert body == ["Keep the lid closed Feed twice a day", "Only one row"]


def test_a_table_whose_cell_holds_its_own_blocks_stays_a_line_of_words():
    """A table used for layout (a cell whose text is read from blocks of its own after the row) is not printed as a
    Markdown table."""
    b = Builder()
    b.heading("Layout", 1)
    ref = b.table([["Left", ""], ["Bottom", "Right"]])
    table = b.d["tables"][int(ref.rsplit("/", 1)[1])]
    group = b.group(ref, "unspecified")
    b.para("A paragraph inside the cell.", group)
    table["data"]["table_cells"][1]["ref"] = {"$ref": group}
    body = section_anything.section(b.d).section_bodies()[0]
    assert "|" not in "".join(body)
    assert "A paragraph inside the cell." in body


def test_two_tables_in_a_row_are_two_markdown_tables():
    b = Builder()
    b.heading("Two", 1)
    b.table([["A", "B"], ["1", "2"]])
    b.table([["C", "D"], ["3", "4"]])
    body = section_anything.section(b.d).section_bodies()[0]
    assert body == ["| A | B |\n| --- | --- |\n| 1 | 2 |", "| C | D |\n| --- | --- |\n| 3 | 4 |"]


def test_a_long_table_is_cut_between_rows_in_the_chunks():
    b = Builder()
    b.heading("Readings", 1)
    rows = [["Station", "Reading"]] + [[f"Station number {k}", f"{k * 7} units"] for k in range(1, 80)]
    b.table(rows)
    tree = section_anything.section(b.d)
    chunks = tree.chunks(max_chars=400, min_chars=50)
    assert len(chunks) > 3
    for c in chunks:
        assert len(c.text) <= 400
        assert all(line.startswith("| ") and line.endswith(" |") for line in c.text.split("\n"))
    every = [line for c in chunks for line in c.text.split("\n")]
    for station, reading in rows[1:]:
        assert every.count(f"| {station} | {reading} |") == 1
    assert chunks[0].text.startswith("| Station | Reading |\n| --- | --- |\n")


def test_a_paragraph_with_line_breaks_that_is_no_table_is_still_cut_at_sentences():
    from section_anything import chunk_sections

    text = "\n".join(f"Line {k} of a poem. It has two sentences." for k in range(40))
    pieces = chunk_sections([{"title": "Poem", "level": 1, "text": text}], max_chars=300, min_chars=10)
    assert any(" It has two sentences.\nLine" in c.text or c.text.endswith("of a poem.") for c in pieces)


# -- With pages: rows that look like page numbers or running heads ----------------------------------------------


def test_rows_of_numbers_alone_and_a_repeated_header_row_stay_in_the_text():
    """A row of numbers alone ("2024 2025") has the shape of a page number, and a header row printed at the same
    height on three pages in a row the shape of a running head; in a table Docling labels, both are rows of the
    table in the text exports. The sections are found as before."""
    rows = [["2024", "2025"], ["12", "15"], ["30", "41"]]
    names = {1: ("Roses", "red"), 2: ("Tulips", "yellow"), 3: ("Ferns", "green")}
    items = []
    for page, (name, colour) in names.items():
        items.append({**at("section_header", name, 0.10 + 0.01 * page, 0.13 + 0.01 * page, level=1), "page": page})
        items.append({**at("text", f"The {colour} {name.lower()} were counted in the yearly survey of the garden. " * 3,
                           0.15 + 0.01 * page, 0.22 + 0.01 * page), "page": page})
    doc = docling_json(items, pages=3)
    for page in (1, 2, 3):
        with_table(doc, rows, 0.40, 0.55)
        table = doc["tables"][-1]
        table["self_ref"] = f"#/tables/{page - 1}"
        table["prov"][0]["page_no"] = page
        doc["body"]["children"][-1] = {"$ref": f"#/tables/{page - 1}"}
    # reading order: each part's heading, its paragraph, then its table
    body = doc["body"]["children"]
    texts, tables = [c for c in body if "/texts/" in c["$ref"]], [c for c in body if "/tables/" in c["$ref"]]
    doc["body"]["children"] = [x for k in range(3) for x in (texts[2 * k], texts[2 * k + 1], tables[k])]
    tree = section_anything.section(doc)
    assert headings(tree) == [(1, "Roses"), (1, "Tulips"), (1, "Ferns")]
    for body_paras in tree.section_bodies():
        assert body_paras[-1] == "| 2024 | 2025 |\n| --- | --- |\n| 12 | 15 |\n| 30 | 41 |"
