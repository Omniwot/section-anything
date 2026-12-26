"""Docling's output as input: a DoclingDocument as the lines (no PDF text layer needed), or as hints
for a PDF's own lines.

The documents here are DoclingDocument JSON built by hand, with boxes taken from our own extraction
of the test PDF, so no Docling run is needed. The round trip through `to_docling_document()` skips
unless docling-core is installed.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

import section_anything
from section_anything.cli import main
from section_anything.docling_input import attach_hints, extraction_from_docling, is_docling_document
from section_anything.extract import Line, extract
from section_anything.strategies.rules import candidates

from conftest import body, write_pdf

PAGE = {"width": 612.0, "height": 792.0}


def docling_json(items: list[dict[str, Any]], pages: int = 1, page: dict | None = None) -> dict[str, Any]:
    """A DoclingDocument's JSON with one text item per entry: {label, text, page, box (l, b, r, t)
    and, for a section header, level}; page headers and footers go to the furniture tree."""
    texts, body_refs, furniture_refs = [], [], []
    for k, it in enumerate(items):
        furniture = it["label"] in ("page_header", "page_footer")
        left, b, r, t = it["box"]
        texts.append({
            "self_ref": f"#/texts/{k}", "parent": {"$ref": "#/furniture" if furniture else "#/body"}, "children": [],
            "content_layer": "furniture" if furniture else "body", "label": it["label"],
            "prov": [{"page_no": it.get("page", 1), "bbox": {"l": left, "t": t, "r": r, "b": b, "coord_origin": "BOTTOMLEFT"},
                      "charspan": [0, len(it["text"])]}],
            "orig": it["text"], "text": it["text"], **({"level": it["level"]} if "level" in it else {}),
        })
        (furniture_refs if furniture else body_refs).append({"$ref": f"#/texts/{k}"})
    root = {"children": [], "content_layer": "body", "name": "_root_", "label": "unspecified"}
    return {
        "schema_name": "DoclingDocument", "version": "1.10.0", "name": "test",
        "body": {**root, "self_ref": "#/body", "children": body_refs},
        "furniture": {**root, "self_ref": "#/furniture", "children": furniture_refs, "content_layer": "furniture"},
        "groups": [], "texts": texts, "pictures": [], "tables": [], "key_value_items": [], "form_items": [],
        "pages": {str(n): {"size": page or PAGE, "page_no": n} for n in range(1, pages + 1)},
    }


def item(label: str, text: str, top: float, height: float = 12.0, page: int = 1, **kw: Any) -> dict[str, Any]:
    return {"label": label, "text": text, "page": page, "box": (72.0, top - height, 400.0, top), **kw}


SCANNED = docling_json([
    item("page_header", "Annual Report 2026", 770, 8),
    item("title", "Annual Report", 720, 24),
    item("section_header", "1 Overview", 680, level=1),
    item("text", "The year in brief. " * 8, 660, 40),
    item("section_header", "1.1 Highlights", 610, level=2),
    item("text", "Revenue grew and costs fell. " * 6, 590, 40),
    item("section_header", "2 Outlook", 540, level=1),
    item("text", "Next year we expect more of the same. " * 5, 520, 40),
    item("page_footer", "Page 1", 30, 8),
])


def headings(tree) -> list[tuple[int, str]]:
    return [(s["level"], (s["number"] + " " + s["title"]).strip()) for s in tree.sections
            if "front_matter" not in s["flags"]]


# -- A DoclingDocument as the input --------------------------------------------------------------


def test_docling_document_alone_gives_its_headings_and_levels():
    assert is_docling_document(SCANNED)
    tree = section_anything.section(SCANNED)
    assert headings(tree) == [(1, "Annual Report"), (1, "1 Overview"), (2, "1.1 Highlights"), (1, "2 Outlook")]
    assert "doc_title" in tree.sections[0]["flags"]
    assert tree.text.startswith("Annual Report 2026\nAnnual Report\n1 Overview")  # page header first
    assert tree.text.endswith("Page 1")  # page footer last
    overview = next(s for s in tree.sections if s["title"] == "Overview")
    assert tree.text[overview["start"]:overview["end"]].startswith("1 Overview\nThe year in brief.")


def test_extraction_from_docling_marks_furniture_and_headings():
    ext = extraction_from_docling(SCANNED)
    found = {ln.text for ln, _ in candidates(ext)}
    assert found == {"Annual Report", "1 Overview", "1.1 Highlights", "2 Outlook"}  # not the page header or footer
    assert [ln.page for ln in ext.lines] == [1] * 9
    assert [(o.level, o.title) for o in ext.outline] == [  # Docling's levels act as the outline
        (1, "Annual Report"), (1, "1 Overview"), (2, "1.1 Highlights"), (1, "2 Outlook")]


def test_flat_levels_come_from_box_heights():
    """Docling's default pipeline gives every header level 1: the box heights decide, and heights
    within 10% of each other are one size."""
    doc = docling_json([
        item("section_header", "Part One", 700, 24, level=1),
        item("text", "Body text of part one. " * 5, 670, 30),
        item("section_header", "Background", 620, 14, level=1),
        item("text", "Body text of the background. " * 5, 600, 30),
        item("section_header", "Method", 550, 15, level=1),  # one size with "Background"
        item("text", "Body text of the method. " * 5, 530, 30),
        item("section_header", "Part Two", 480, 23, level=1),
        item("text", "Body text of part two. " * 5, 450, 30),
    ])
    tree = section_anything.section(doc)
    assert headings(tree) == [(1, "Part One"), (2, "Background"), (2, "Method"), (1, "Part Two")]


def test_docling_document_errors():
    with pytest.raises(section_anything.PdfError, match="no text"):
        section_anything.section(docling_json([]))
    assert not is_docling_document({"schema_name": "Other"})
    with pytest.raises(section_anything.PdfTooLarge):
        section_anything.section(docling_json([item("text", "x " * 5, 700)], pages=3), max_pages=2)


# -- The page's top and bottom bands ------------------------------------------------------------
# A line of body size whose box reaches into the top or bottom 6% of a page is page furniture when
# sections are found (`furniture_of`). A Docling line is a whole box (a paragraph, a list item, a
# table row with its table's box), so the text exports (`text_furniture_of`) leave out a Docling
# line only when its whole box lies inside the band; the sections stay as they were.

H = PAGE["height"]


def at(label: str, text: str, top: float, bottom: float, **kw: Any) -> dict[str, Any]:
    """An item whose box runs from `top` to `bottom`, as shares of the page's height from its top."""
    return {"label": label, "text": text, "page": 1, "box": (72.0, H * (1 - bottom), 540.0, H * (1 - top)), **kw}


def with_table(doc: dict[str, Any], rows: list[list[str]], top: float, bottom: float) -> dict[str, Any]:
    """`doc` with a table at the end of its body, its box from `top` to `bottom` of page 1."""
    cells = [{"text": t, "start_row_offset_idx": r, "end_row_offset_idx": r + 1, "start_col_offset_idx": c,
              "end_col_offset_idx": c + 1} for r, row in enumerate(rows) for c, t in enumerate(row)]
    doc["tables"].append({
        "self_ref": "#/tables/0", "parent": {"$ref": "#/body"}, "children": [], "content_layer": "body",
        "label": "table", "prov": [{"page_no": 1, "bbox": {"l": 72.0, "t": H * (1 - top), "r": 540.0,
                                                            "b": H * (1 - bottom), "coord_origin": "BOTTOMLEFT"},
                                    "charspan": [0, 0]}],
        "data": {"table_cells": cells, "num_rows": len(rows), "num_cols": len(rows[0])},
    })
    doc["body"]["children"].append({"$ref": "#/tables/0"})
    return doc


def chunk_text(tree) -> str:
    return "\n".join(c.text for c in tree.chunks())


def test_a_paragraph_that_reaches_into_the_top_band_is_kept():
    """A paragraph whose box runs from 4% to 30% below the top of the page is the section's text,
    not a running head."""
    para = "The opening paragraph of the guide explains how the parts fit together. " * 6
    doc = docling_json([at("section_header", "Getting started", 0.005, 0.035, level=1),
                        at("text", para.strip(), 0.04, 0.30)])
    tree = section_anything.section(doc)
    assert headings(tree) == [(1, "Getting started")]
    chunks = tree.chunks()
    assert len(chunks) == 1 and chunks[0].heading_path == ["Getting started"]
    assert para.strip() in chunks[0].text
    assert para.strip() in tree.to_markdown(body=True)


def test_section_bodies_are_the_text_of_every_body_export():
    """`section_bodies()` is where the body exports and the integrations take a section's text: with
    a paragraph reaching into the bottom band, heading lines and bodies joined give
    `to_markdown(body=True)`, and the paragraph is in its section's body."""
    from section_anything.export import heading_text, markdown_hashes

    foot = "The closing paragraph sits low on the page and runs into its last few lines. " * 4
    doc = docling_json([at("section_header", "Getting started", 0.10, 0.13, level=1),
                        at("text", "The first paragraph of the guide, in plain words. " * 4, 0.15, 0.25),
                        at("text", foot.strip(), 0.85, 0.97)])
    tree = section_anything.section(doc)
    bodies = tree.section_bodies()
    assert len(bodies) == len(tree.sections) and foot.strip() in bodies[-1]
    parts = []
    for sec, paras in zip(tree.sections, bodies, strict=True):
        if "front_matter" not in sec["flags"]:
            parts.append(f"{markdown_hashes(sec)} {heading_text(sec)}")
        parts.extend(paras)
    assert "\n\n".join(parts) + "\n" == tree.to_markdown(body=True)


def test_a_short_line_wholly_inside_the_bottom_band_is_furniture():
    """A line Docling labels as text whose whole box lies in the bottom 3% of the page (a footer it
    did not recognise) stays out of every chunk."""
    doc = docling_json([at("section_header", "Getting started", 0.10, 0.13, level=1),
                        at("text", "The first paragraph of the guide, in plain words. " * 4, 0.15, 0.25),
                        at("text", "Prepared for the reading group", 0.975, 0.99)])
    tree = section_anything.section(doc)
    assert "Prepared for the reading group" in tree.text  # still in the text the offsets refer to
    assert "Prepared for the reading group" not in chunk_text(tree)
    assert "Prepared for the reading group" not in tree.to_markdown(body=True)


def test_a_table_that_reaches_into_the_bottom_band_is_kept():
    """Every row of a table carries the table's box; a table that runs into the bottom band is
    content, row by row."""
    rows = [["Colour", "Count"], ["Amber", "12"], ["Blue", "7"], ["Green", "30"]]
    doc = docling_json([at("section_header", "Results", 0.10, 0.13, level=1),
                        at("text", "The counts below come from one afternoon of sorting. " * 3, 0.15, 0.22)])
    tree = section_anything.section(with_table(doc, rows, 0.70, 0.97))
    text = chunk_text(tree)
    for row in ("| Colour | Count |", "| Amber | 12 |", "| Blue | 7 |", "| Green | 30 |"):
        assert row in text


def test_rows_near_the_edge_come_back_in_the_text_but_do_not_change_the_sections():
    """A contents-like table whose box reaches into the bottom band: its rows are in the chunk text,
    but the sections are found as if the rows were not there, so the table is not read as a
    contents list."""
    from section_anything.structure import furniture_of, text_furniture_of

    rows = [["1 Scope"], ["2 Terms"], ["3 Method"]]
    items = [at("section_header", "Overview", 0.10, 0.13, level=1),
             at("text", "This guide has three short parts, listed below. " * 3, 0.15, 0.22)]
    for k, title in enumerate(("1 Scope", "2 Terms", "3 Method")):
        items += [{**at("section_header", title, 0.10 + 0.25 * k, 0.13 + 0.25 * k, level=1), "page": 2},
                  {**at("text", f"The words of part {k + 1}, in plain sentences. " * 3, 0.15 + 0.25 * k,
                        0.22 + 0.25 * k), "page": 2}]
    with_rows = with_table(docling_json(items, pages=2), rows, 0.60, 0.97)
    without = docling_json(items, pages=2)
    tree = section_anything.section(with_rows)
    assert headings(tree) == headings(section_anything.section(without))
    pages = [s["page_start"] for s in section_anything.section(without).sections]
    assert [s["page_start"] for s in tree.sections] == pages
    assert tree.to_dict()["sections"][0]["title"] == "Overview"
    ext = tree.extraction
    table = {ln.i for ln in ext.lines if ln.text in ("1 Scope", "2 Terms", "3 Method") and ln.page == 1}
    assert len(table) == 3 and table <= furniture_of(ext) and not table & text_furniture_of(ext)
    overview = tree.chunks(min_chars=0)[0]  # the first section's own chunk
    assert overview.heading_path[-1] == "Overview"
    assert all(r in overview.text for r in ("1 Scope", "2 Terms", "3 Method"))


def test_page_numbers_and_headings_at_the_edge_keep_the_plain_test():
    """A Roman page number whose box only reaches into the band is still furniture, and so is a
    small line Docling labels a heading: such a line at the page's edge can as well be a running
    head or a table's title, so it keeps the plain test."""
    doc = docling_json([at("section_header", "Getting started", 0.10, 0.13, level=1),
                        at("text", "The first paragraph of the guide, in plain words. " * 4, 0.15, 0.25),
                        at("section_header", "Notes on the margin", 0.05, 0.065, level=1),
                        at("text", "xvii", 0.93, 0.95)])
    tree = section_anything.section(doc)
    assert headings(tree) == [(1, "Getting started")]
    text = chunk_text(tree)
    assert "xvii" not in text and "Notes on the margin" not in text


def inside_picture(doc: dict[str, Any], texts: list[int], top: float, bottom: float) -> dict[str, Any]:
    """`doc` with a picture from `top` to `bottom` of page 1 that takes the text items `texts` out of
    the body as its children, as Docling does with text it reads inside a picture."""
    ref = f"#/pictures/{len(doc['pictures'])}"
    kids = [{"$ref": f"#/texts/{k}"} for k in texts]
    doc["pictures"].append({
        "self_ref": ref, "parent": {"$ref": "#/body"}, "children": kids, "content_layer": "body", "label": "picture",
        "prov": [{"page_no": 1, "bbox": {"l": 72.0, "t": H * (1 - top), "r": 540.0, "b": H * (1 - bottom),
                                         "coord_origin": "BOTTOMLEFT"}, "charspan": [0, 0]}],
        "captions": [], "references": [], "footnotes": [], "annotations": [],
    })
    for k in texts:
        doc["texts"][k]["parent"] = {"$ref": ref}
    first = doc["body"]["children"].index(kids[0])
    doc["body"]["children"] = [c for c in doc["body"]["children"] if c not in kids]
    doc["body"]["children"].insert(first, {"$ref": ref})
    return doc


def test_text_inside_a_picture_near_the_edge_stays_out_of_the_text():
    """A short text item that Docling places inside a picture and whose box only reaches into the
    band is in no chunk: near the page's edge it is most often a scrap of a logo or a decoration.
    The same kind of item in the middle of the page is in the text, as it always was."""
    from section_anything.structure import furniture_of, text_furniture_of

    doc = docling_json([at("text", "Maple Lane Press", 0.05, 0.08),  # inside the picture at the top
                        at("section_header", "Getting started", 0.10, 0.13, level=1),
                        at("text", "The first paragraph of the guide, in plain words. " * 4, 0.15, 0.25),
                        at("text", "Step two: stir", 0.42, 0.44)])  # inside the picture in the middle
    doc = inside_picture(inside_picture(doc, [0], 0.03, 0.09), [3], 0.40, 0.60)
    tree = section_anything.section(doc)
    assert headings(tree) == [(1, "Getting started")]
    assert "Maple Lane Press" in tree.text  # still in the text the offsets refer to
    assert "Maple Lane Press" not in chunk_text(tree)
    assert "Maple Lane Press" not in tree.to_markdown(body=True)
    assert "Step two: stir" in chunk_text(tree)
    ext = tree.extraction
    scrap = next(ln.i for ln in ext.lines if ln.text == "Maple Lane Press")
    assert scrap in furniture_of(ext) and scrap in text_furniture_of(ext)


def test_a_caption_stored_under_its_picture_comes_back_near_the_edge():
    """Docling stores a picture's caption as a child of the picture. A caption describes the picture
    and is not text read out of it: one that reaches into the band is in its section's chunk, while
    a short text item of the same picture is still in no chunk."""
    caption = "Figure 3: the stall on the corner, seen from the bridge in early spring."
    doc = docling_json([at("section_header", "Getting started", 0.10, 0.13, level=1),
                        at("text", "The first paragraph of the guide, in plain words. " * 4, 0.15, 0.25),
                        at("text", "Fresh bread", 0.925, 0.945),
                        at("caption", caption, 0.93, 0.955)])
    doc = inside_picture(doc, [2, 3], 0.80, 0.96)
    doc["pictures"][0]["captions"] = [{"$ref": "#/texts/3"}]
    tree = section_anything.section(doc)
    assert headings(tree) == [(1, "Getting started")]
    chunks = tree.chunks()
    assert len(chunks) == 1 and chunks[0].heading_path == ["Getting started"]
    assert caption in chunks[0].text and caption in tree.to_markdown(body=True)
    assert "Fresh bread" not in chunks[0].text and "Fresh bread" not in tree.to_markdown(body=True)


def test_text_in_a_group_inside_a_picture_counts_as_inside_it():
    """Docling can put a picture's text in a group under the picture: any parent up to the body counts."""
    doc = inside_picture(docling_json([at("section_header", "Getting started", 0.10, 0.13, level=1),
                                       at("text", "The first paragraph of the guide, in plain words. " * 4, 0.15, 0.25),
                                       at("list_item", "Fresh every morning", 0.92, 0.95)]), [2], 0.90, 0.97)
    doc["groups"].append({"self_ref": "#/groups/0", "parent": {"$ref": "#/pictures/0"}, "children": [{"$ref": "#/texts/2"}],
                          "content_layer": "body", "name": "list", "label": "list"})
    doc["pictures"][0]["children"] = [{"$ref": "#/groups/0"}]
    doc["texts"][2]["parent"] = {"$ref": "#/groups/0"}
    assert "Fresh every morning" not in chunk_text(section_anything.section(doc))


def test_body_items_near_the_edge_come_back_with_a_picture_on_the_page():
    """Only text inside a picture is held back. On the same page a paragraph of the body that reaches
    into the band is in its section's chunk, a table that reaches into it gives its rows, and a
    picture's caption that is an item of the body, not a child of the picture, is in the text."""
    para = "The opening paragraph of the guide explains how the parts fit together. " * 6
    doc = docling_json([at("section_header", "Getting started", 0.005, 0.035, level=1),
                        at("text", para.strip(), 0.04, 0.30),
                        at("text", "Open daily", 0.40, 0.42),  # inside the picture
                        at("caption", "Figure 1: the front of the shop on a market day.", 0.52, 0.55),
                        at("section_header", "Counts", 0.58, 0.61, level=1),
                        at("text", "The counts below come from one afternoon of sorting. " * 3, 0.62, 0.68),
                        at("text", "Hand made", 0.93, 0.95),  # inside the picture at the foot
                        at("caption", "Figure 2: the sign above the door of the shop.", 0.925, 0.955)])
    doc = inside_picture(inside_picture(doc, [2], 0.38, 0.50), [6], 0.91, 0.96)
    doc["pictures"][0]["captions"] = [{"$ref": "#/texts/3"}]
    doc["pictures"][1]["captions"] = [{"$ref": "#/texts/7"}]
    tree = section_anything.section(with_table(doc, [["Colour", "Count"], ["Amber", "12"], ["Blue", "7"]], 0.70, 0.97))
    assert headings(tree) == [(1, "Getting started"), (1, "Counts")]
    first, second = tree.chunks(min_chars=0)
    assert first.heading_path == ["Getting started"] and second.heading_path == ["Counts"]
    assert para.strip() in first.text and "Open daily" in first.text
    assert "Figure 1: the front of the shop on a market day." in first.text
    for row in ("| Colour | Count |", "| Amber | 12 |", "| Blue | 7 |", "Figure 2: the sign above the door of the shop."):
        assert row in second.text
    assert "Hand made" not in chunk_text(tree)


def test_pdf_lines_in_the_band_stay_furniture_with_or_without_hints(tmp_path):
    """For a PDF's own lines, with Docling's output as hints or without, a body line that reaches
    into the bottom band is furniture as before, though its box is not wholly inside it. On a single
    page no edge position comes back on three pages, so the text leaves it out too."""
    from section_anything.structure import furniture_of, text_furniture_of

    last = "A closing line printed close to the foot of the page."
    pdf = write_pdf(tmp_path / "long.pdf", [[("Getting started", 14, True), *body(38), (last, 10, False)]])
    lines = extract(pdf).lines
    foot = next(ln for ln in lines if ln.text == last)
    assert foot.y0 < 0.06 * H < foot.y1  # it reaches into the bottom band, but not wholly inside it
    hints = docling_json(boxed(lines, {"Getting started": "section_header"}))
    for tree in (section_anything.section(pdf), section_anything.section(pdf, docling=hints)):
        assert text_furniture_of(tree.extraction) == furniture_of(tree.extraction)
        assert foot.i in furniture_of(tree.extraction)
        assert last not in chunk_text(tree)


def test_round_trip_through_our_own_docling_export(paper_pdf):
    pytest.importorskip("docling_core")
    tree = section_anything.section(paper_pdf)
    again = section_anything.section(tree.to_docling_document(paper_pdf))  # the DoclingDocument object
    assert headings(again) == headings(tree)


# -- Dashes at the end of an item or a row ---------------------------------------------------------
# A line that ends in "--" can be a command option broken after its dashes ("--" / "port"), which a PDF's own lines show
# by their places on the page. A Docling line is a whole item or a whole table row and has no such places.

SETTINGS = [["Setting", "Meaning", "Default"], ["host", "name to answer to", "--"], ["port", "number to listen on", "--"],
            ["timeout", "seconds to wait", "30"], ["logfile", "where the log goes", "--"],
            ["verbose", "print each request", "no"]]
SETTINGS_TEXT = ("Setting Meaning Default host name to answer to -- port number to listen on -- timeout seconds to wait 30 "
                 "logfile where the log goes -- verbose print each request no")
SETTINGS_TABLE = ("| Setting | Meaning | Default |\n| --- | --- | --- |\n| host | name to answer to | -- |\n"
                  "| port | number to listen on | -- |\n| timeout | seconds to wait | 30 |\n"
                  "| logfile | where the log goes | -- |\n| verbose | print each request | no |")


def settings_trees() -> list[tuple[Any, str]]:
    """The guide of `settings_doc` with its table as it is printed: as a Markdown table, and as words when the bars
    would take the text over the limit on characters."""
    printed = section_anything.section(settings_doc(), "free")
    return [(printed, SETTINGS_TABLE), (section_anything.section(settings_doc(), "free", max_chars=len(printed.text)), SETTINGS_TEXT)]


def settings_doc() -> dict[str, Any]:
    """A guide whose text prints the options --port, --timeout and --verbose, and a table of settings with the same
    names, "--" standing for "no default"."""
    return with_table(docling_json([
        at("section_header", "1 Running the server", 0.10, 0.12, level=1),
        at("text", "Start it with server --port 8080 --timeout 30 when both values are fixed. The switch --verbose prints "
                   "each request.", 0.14, 0.18),
        at("section_header", "2 Settings file", 0.22, 0.24, level=1),
        at("text", "Each setting has a line of its own. Two dashes mean that there is no default.", 0.26, 0.29),
    ]), SETTINGS, 0.32, 0.45)


def test_a_table_row_that_ends_in_dashes_is_not_joined_to_the_next_row():
    for tree, table in settings_trees():
        assert headings(tree) == [(1, "1 Running the server"), (1, "2 Settings file")]
        assert tree.section_bodies()[-1] == ["Each setting has a line of its own. Two dashes mean that there is no default.",
                                             table]
        assert table in tree.to_markdown(body=True)
        assert table in chunk_text(tree)
        assert table in [e["text"] for e in tree.to_unstructured_elements()]


def test_a_table_row_that_ends_in_dashes_is_not_joined_in_the_docling_export():
    pytest.importorskip("docling_core")
    for tree, table in settings_trees():
        assert table in [t.text for t in tree.to_docling_document().texts]


def test_an_item_that_ends_in_dashes_is_not_joined_to_the_next_item():
    """Items one under another, and a paragraph that Docling stores as one item on two pages."""
    doc = docling_json([
        at("section_header", "1 Settings", 0.10, 0.12, level=1),
        at("text", "Start it with server --port 8080 --timeout 30 when both values are fixed, in this order", 0.14, 0.155),
        at("list_item", "host --", 0.16, 0.175), at("list_item", "port --", 0.18, 0.195),
        at("list_item", "timeout 30", 0.20, 0.215),
    ], pages=2)
    assert "host -- port -- timeout 30" in section_anything.section(doc, "free").to_markdown(body=True)
    split = doc["texts"][-1]
    split["text"] = split["orig"] = "To leave a port free omit -- port and go on"
    split["prov"] = [{**split["prov"][0], "charspan": [0, 28]}, {**split["prov"][0], "page_no": 2, "charspan": [29, 43]}]
    assert "omit -- port and go on" in section_anything.section(doc, "free").to_markdown(body=True)


def test_an_option_broken_between_two_items_is_joined_beside_a_printed_table():
    """The words around a table are joined as in any other text, by what the document prints."""
    doc = docling_json([
        at("section_header", "1 Running the server", 0.10, 0.12, level=1),
        at("text", "Start it with server --max-wait-ms 30 when the network is slow.", 0.14, 0.155),
        at("section_header", "2 Settings file", 0.22, 0.24, level=1),
        at("text", "Every setting can be left out, and so can the option --max-wait-", 0.26, 0.275),
        at("text", "ms when the network is fast", 0.28, 0.295),
    ])
    tree = section_anything.section(with_table(doc, SETTINGS, 0.32, 0.45), "free")
    assert tree.section_bodies()[-1] == ["Every setting can be left out, and so can the option --max-wait-ms when the network is fast",
                                         SETTINGS_TABLE]


# -- Hints for a PDF's own lines -----------------------------------------------------------------


def boxed(lines: list[Line], labels: dict[str, str], dx: float = 0.0, dy: float = 0.0) -> list[dict]:
    """Docling items over our own lines, labelled by text (default `text`), shifted by (dx, dy)."""
    return [{"label": labels.get(ln.text, "text"), "text": ln.text, "page": ln.page,
             "box": (ln.x0 - dx, ln.y0 - dy, ln.x1 - dx, ln.y1 - dy)} for ln in lines]


def test_hints_make_headers_candidates_and_veto_body_lines(plain_pdf):
    labels = {"Getting started": "section_header", "Installing": "section_header", "Report title": "page_footer"}
    plain = section_anything.section(plain_pdf)
    assert [t for _, t in headings(plain)] == ["Note well"]  # bold: the only styled line

    lines = extract(plain_pdf).lines
    tree = section_anything.section(plain_pdf, docling=docling_json(boxed(lines, labels)))
    assert [t for _, t in headings(tree)] == ["Getting started", "Installing"]  # "Note well" is text to Docling

    ext = extract(plain_pdf)
    hints = attach_hints(ext, docling_json(boxed(lines, labels)), veto=False)
    assert {ext.lines[i].text for i in hints.headers} == {"Getting started", "Installing"}
    assert {ext.lines[i].text for i in hints.furniture} == {"Report title"}
    assert not hints.body
    assert {ln.text for ln, _ in candidates(ext)} == {"Getting started", "Note well", "Installing"}


def test_hints_find_a_cropped_page(plain_pdf):
    """Docling measures from the crop box: its boxes are shifted against ours."""
    lines = extract(plain_pdf).lines
    labels = {"Getting started": "section_header", "Installing": "section_header"}
    doc = docling_json(boxed(lines, labels, dx=50, dy=80), page={"width": 500.0, "height": 650.0})
    tree = section_anything.section(plain_pdf, docling=doc)
    assert [t for _, t in headings(tree)] == ["Getting started", "Installing"]


def test_two_docling_headers_on_adjacent_lines_stay_two(tmp_path):
    pdf = write_pdf(tmp_path / "act.pdf", [[
        ("CHAPTER 1", 10, True), ("Definitions", 10, True), *body(3),
        ("Purpose of this Act", 10, True), ("Application", 10, True), *body(3),
    ]])
    lines = extract(pdf).lines
    one = section_anything.section(pdf)
    assert "Purpose of this Act Application" in [t for _, t in headings(one)]  # same style, adjacent: one heading
    labels = dict.fromkeys(["CHAPTER 1", "Definitions", "Purpose of this Act", "Application"], "section_header")
    items = boxed(lines, labels)
    joined = next(k for k, it in enumerate(items) if it["text"] == "CHAPTER 1")  # Docling's own two-line header
    head, title = items[joined], items[joined + 1]
    items[joined:joined + 2] = [{**head, "text": "CHAPTER 1 Definitions",
                                 "box": (head["box"][0], title["box"][1], max(head["box"][2], title["box"][2]), head["box"][3])}]
    tree = section_anything.section(pdf, docling=docling_json(items))
    assert [t for _, t in headings(tree)] == ["CHAPTER 1 Definitions", "Purpose of this Act", "Application"]


def test_a_label_and_its_title_in_two_docling_items_are_one_heading(tmp_path):
    """EU regulations: Docling gives "Article 3" and its title an item each (F054)."""
    pdf = write_pdf(tmp_path / "reg.pdf", [[
        ("CHAPTER II", 10, False), ("Article 3", 10, False), ("Subject matter", 10, True), *body(3),
        ("Article 4", 10, False), ("Definitions", 10, True), *body(3),
    ]])
    lines = extract(pdf).lines
    labels = dict.fromkeys(["CHAPTER II", "Article 3", "Subject matter", "Article 4", "Definitions"], "section_header")
    tree = section_anything.section(pdf, docling=docling_json(boxed(lines, labels)))
    # A bare label never takes another bare label as its title.
    assert [t for _, t in headings(tree)] == ["CHAPTER II", "Article 3 Subject matter", "Article 4 Definitions"]


def test_lines_docling_did_not_box_keep_their_own_style(plain_pdf):
    """The veto only drops lines Docling labels as body text: a styled line outside every Docling
    box (Docling missed it) is still a heading."""
    lines = extract(plain_pdf).lines
    labels = {"Getting started": "section_header", "Installing": "section_header"}
    items = [it for it in boxed(lines, labels) if it["text"] != "Note well"]
    tree = section_anything.section(plain_pdf, docling=docling_json(items))
    assert [t for _, t in headings(tree)] == ["Getting started", "Note well", "Installing"]


def test_docling_with_no_headers(plain_pdf):
    """Docling saw only body text: as hints, its body labels drop the one bold line (strict mode);
    as the input, the document has no headings."""
    lines = extract(plain_pdf).lines
    assert headings(section_anything.section(plain_pdf, docling=docling_json(boxed(lines, {})))) == []
    text_only = docling_json([item("text", "Plain text without any heading. " * 4, 700, 40),
                              item("text", "More plain text on the same page. " * 4, 640, 40)])
    tree = section_anything.section(text_only)
    assert headings(tree) == [] and tree.text.startswith("Plain text without any heading.")


def test_empty_docling_document_gives_no_hints(plain_pdf):
    """Docling found no text at all (say, it ran without OCR on images): nothing is labelled."""
    alone = section_anything.section(plain_pdf)
    assert headings(section_anything.section(plain_pdf, docling=docling_json([]))) == headings(alone)


def test_hints_from_another_pdf_are_refused(plain_pdf, tmp_path):
    """Docling's output of another PDF would label lines at random: its boxes sit over our lines
    but hold other text."""
    other = write_pdf(tmp_path / "other.pdf", [[(f"Line {k} of a different document entirely", 10, k == 0)
                                                for k in range(12)]])
    wrong = docling_json(boxed(extract(other).lines, {"Line 0 of a different document entirely": "section_header"}))
    with pytest.raises(section_anything.ConfigError, match="does not look like Docling's output of this PDF"):
        section_anything.section(plain_pdf, docling=wrong)


def test_page_counts_that_differ(tmp_path):
    """Docling read page 2 only (a page range): page 2 gets hints, page 1 keeps its own styles.
    A document whose pages the PDF does not have is refused."""
    pdf = write_pdf(tmp_path / "two.pdf", [
        [("Bold opening", 10, True), *body(3)],
        [("Plain heading", 10, False), *body(3)],
    ])
    lines = extract(pdf).lines
    doc = docling_json(boxed([ln for ln in lines if ln.page == 2], {"Plain heading": "section_header"}), pages=2)
    del doc["pages"]["1"]
    tree = section_anything.section(pdf, docling=doc)
    assert [t for _, t in headings(tree)] == ["Bold opening", "Plain heading"]

    beyond = docling_json([{**it, "page": 3} for it in boxed(lines, {})], pages=3)
    with pytest.raises(section_anything.ConfigError, match="none of the PDF's lines"):
        section_anything.section(pdf, docling=beyond)


def test_docling_json_files(plain_pdf, tmp_path):
    scan = tmp_path / "scan.json"
    scan.write_text(json.dumps(SCANNED), encoding="utf-8")
    assert is_docling_document(scan) and is_docling_document(str(scan))
    assert headings(section_anything.section(scan)) == headings(section_anything.section(SCANNED))

    hints = tmp_path / "plain.json"
    labels = {"Getting started": "section_header", "Installing": "section_header"}
    hints.write_text(json.dumps(docling_json(boxed(extract(plain_pdf).lines, labels))), encoding="utf-8")
    assert [t for _, t in headings(section_anything.section(plain_pdf, docling=str(hints)))] == [
        "Getting started", "Installing"]

    (tmp_path / "bad.json").write_text("{not json", encoding="utf-8")
    (tmp_path / "other.json").write_text('{"schema_name": "Other"}', encoding="utf-8")
    for path, message in [(tmp_path / "bad.json", "is not JSON"), (tmp_path / "other.json", "not a DoclingDocument"),
                          (tmp_path / "missing.json", "cannot read the Docling JSON")]:
        with pytest.raises(section_anything.ConfigError, match=message):
            section_anything.section(plain_pdf, docling=path)
    with pytest.raises(TypeError, match="expected a DoclingDocument"):
        section_anything.section(plain_pdf, docling=42)
    broken = docling_json([item("section_header", "1 Overview", 680)])
    broken["body"]["children"].append({"$ref": "#/texts/7"})  # no such item
    with pytest.raises(section_anything.ConfigError, match="malformed DoclingDocument JSON"):
        section_anything.section(broken)


def test_docling_document_object_as_hints(plain_pdf):
    pytest.importorskip("docling_core")
    from docling_core.types.doc import DoclingDocument

    labels = {"Getting started": "section_header", "Installing": "section_header"}
    doc = DoclingDocument.model_validate(docling_json(boxed(extract(plain_pdf).lines, labels)))
    assert [t for _, t in headings(section_anything.section(plain_pdf, docling=doc))] == [
        "Getting started", "Installing"]


def test_docling_hints_are_per_pdf(plain_pdf):
    with pytest.raises(section_anything.ConfigError, match="already a Docling document"):
        section_anything.section(SCANNED, docling=SCANNED)
    with pytest.raises(section_anything.ConfigError, match="Docling's output of one PDF"):
        list(section_anything.section_many([plain_pdf], docling=SCANNED))


def test_cli_docling(plain_pdf, tmp_path, capsys):
    hints = tmp_path / "plain.json"
    labels = {"Getting started": "section_header", "Installing": "section_header"}
    hints.write_text(json.dumps(docling_json(boxed(extract(plain_pdf).lines, labels))), encoding="utf-8")
    assert main([str(plain_pdf), "--docling", str(hints), "-q"]) == 0
    assert capsys.readouterr().out == "## Getting started\n## Installing\n"  # "#" is kept for a document title

    scan = tmp_path / "scan.json"
    scan.write_text(json.dumps(SCANNED), encoding="utf-8")
    assert main([str(scan), "--format", "json", "-q"]) == 0
    assert [s["title"] for s in json.loads(capsys.readouterr().out)["sections"]] == [
        "Annual Report", "Overview", "Highlights", "Outlook"]

    assert main([str(plain_pdf), "--docling", str(scan)]) == 2  # another document's output
    assert "does not look like" in capsys.readouterr().err
    assert main([str(tmp_path), "-o", str(tmp_path / "out"), "--docling", str(hints)]) == 2
    assert "--docling: only for a single PDF" in capsys.readouterr().err
