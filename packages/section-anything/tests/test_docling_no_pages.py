"""A Docling document without pages as the input: one that Docling made from a Word, HTML, Markdown or plain-text
file, whose items carry no page provenance.

The documents here are DoclingDocument JSON built by hand in the shape Docling gives such files (a body tree of
headings, paragraphs, list groups and tables; headers, footers and notes in other content layers; ``pages`` empty;
no ``prov``), so no Docling run is needed. The check of `to_docling_document()` skips unless docling-core is
installed.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

import section_anything
from section_anything.cli import main
from section_anything.docling_input import extraction_from_docling, has_pages, hints_of
from section_anything.mcp_server import compact_outline

ROOT = {"children": [], "content_layer": "body", "name": "_root_", "label": "unspecified"}


class Builder:
    """A DoclingDocument's JSON without pages, built in reading order. Its schema version is one whose runs carry
    their own spaces, as the runs built here do."""

    def __init__(self, mimetype: str | None = None) -> None:
        self.d: dict[str, Any] = {
            "schema_name": "DoclingDocument", "version": "1.13.0", "name": "made-up",
            "body": {**ROOT, "self_ref": "#/body", "children": []},
            "furniture": {**ROOT, "self_ref": "#/furniture", "children": [], "content_layer": "furniture"},
            "groups": [], "texts": [], "pictures": [], "tables": [], "key_value_items": [], "form_items": [],
            "pages": {},
        }
        if mimetype:
            self.d["origin"] = {"mimetype": mimetype, "binary_hash": 1, "filename": "made-up"}

    def _node(self, ref: str) -> dict:
        if ref in ("#/body", "#/furniture"):
            return self.d[ref[2:]]
        _, kind, idx = ref.split("/")
        return self.d[kind][int(idx)]

    def _add(self, kind: str, obj: dict, parent: str) -> str:
        ref = f"#/{kind}/{len(self.d[kind])}"
        self.d[kind].append({"self_ref": ref, "parent": {"$ref": parent}, "children": [],
                             "content_layer": "body", **obj})
        self._node(parent)["children"].append({"$ref": ref})
        return ref

    def text(self, label: str, text: str, parent: str = "#/body", layer: str = "body", **kw: Any) -> str:
        return self._add("texts", {"label": label, "text": text, "orig": text, "prov": [], "content_layer": layer,
                                   **kw}, parent)

    def title(self, text: str) -> str:
        return self.text("title", text)

    def heading(self, text: str, level: int, parent: str = "#/body") -> str:
        return self.text("section_header", text, parent, level=level)

    def para(self, text: str, parent: str = "#/body") -> str:
        return self.text("text", text, parent)

    def group(self, parent: str = "#/body", label: str = "list") -> str:
        return self._add("groups", {"label": label, "name": label}, parent)

    def item(self, text: str, parent: str) -> str:
        return self.text("list_item", text, parent, enumerated=False, marker="-")

    def table(self, rows: list[list[str]], parent: str = "#/body") -> str:
        cells = [{"text": t, "start_row_offset_idx": r, "end_row_offset_idx": r + 1, "start_col_offset_idx": c,
                  "end_col_offset_idx": c + 1} for r, row in enumerate(rows) for c, t in enumerate(row)]
        return self._add("tables", {"label": "table", "prov": [], "captions": [], "references": [], "footnotes": [],
                                    "data": {"table_cells": cells, "num_rows": len(rows),
                                             "num_cols": max(map(len, rows))}}, parent)


def outline(tree) -> list[tuple[int, str, bool]]:
    """(level, heading, is the document title) per section, front matter as (0, "", False)."""
    return [(0, "", False) if "front_matter" in s["flags"] else
            (s["level"], (s["number"] + " " + s["title"]).strip(), "doc_title" in s["flags"]) for s in tree.sections]


def no_text_lost_or_doubled(tree, texts: list[str]) -> None:
    """Each of `texts` (the body, list and table text of the document) is in exactly one paragraph of one section's
    body, once."""
    paras = [p for body in tree.section_bodies() for p in body]
    for t in texts:
        assert sum(p.count(t) for p in paras) == 1, t


def page_values(obj: Any, path: str = "") -> list[tuple[str, Any]]:
    """Every value in `obj` under a key that names a page or a box, with where it is."""
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if "page" in k or k in ("heading_bbox", "coordinates", "prov"):
                out.append((f"{path}.{k}", v))
            out += page_values(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for k, v in enumerate(obj):
            out += page_values(v, f"{path}[{k}]")
    return out


def three_levels() -> tuple[dict, list[str]]:
    b = Builder()
    b.title("Field Guide to Quiet Lakes")
    b.para("A short guide written for this test.")
    one = b.heading("Shorelines", 1)
    b.para("Reeds grow where the water is shallow.", one)
    two = b.heading("Sandy banks", 2, one)
    b.para("Sand drains fast after rain.", two)
    b.heading("Pebbles", 3, two)
    b.para("Smooth pebbles collect in the bends.")
    b.heading("Open water", 1)
    b.para("The middle of the lake stays cold in summer.")
    return b.d, ["A short guide written for this test.", "Reeds grow where the water is shallow.",
                 "Sand drains fast after rain.", "Smooth pebbles collect in the bends.",
                 "The middle of the lake stays cold in summer."]


def test_headings_at_three_levels_come_out_with_their_levels_and_text():
    doc, texts = three_levels()
    tree = section_anything.section(doc)
    assert outline(tree) == [(1, "Field Guide to Quiet Lakes", True), (1, "Shorelines", False),
                             (2, "Sandy banks", False), (3, "Pebbles", False), (1, "Open water", False)]
    assert tree.section_bodies() == [["A short guide written for this test."],
                                     ["Reeds grow where the water is shallow."], ["Sand drains fast after rain."],
                                     ["Smooth pebbles collect in the bends."],
                                     ["The middle of the lake stays cold in summer."]]
    no_text_lost_or_doubled(tree, texts)
    assert [s["heading_path"] for s in tree.sections][3] == ["Shorelines", "Sandy banks", "Pebbles"]


def test_nested_lists_keep_every_item_once_and_in_order():
    b = Builder()
    b.heading("Packing list", 1)
    b.para("Bring what fits in one bag.")
    outer = b.group()
    b.item("A warm coat.", outer)
    inner = b.group(outer)
    b.item("Gloves for the morning.", inner)
    b.item("A hat with a brim.", inner)
    b.item("Two water bottles.", outer)
    b.heading("Leaving", 1)
    b.para("Lock the door behind you.")
    tree = section_anything.section(b.d)
    assert outline(tree) == [(1, "Packing list", False), (1, "Leaving", False)]
    assert tree.section_bodies()[0] == ["Bring what fits in one bag.", "A warm coat.", "Gloves for the morning.",
                                        "A hat with a brim.", "Two water bottles."]
    no_text_lost_or_doubled(tree, ["Bring what fits in one bag.", "A warm coat.", "Gloves for the morning.",
                                   "A hat with a brim.", "Two water bottles.", "Lock the door behind you."])


def test_a_table_is_one_paragraph_of_its_rows_in_its_section_printed_as_a_markdown_table():
    b = Builder()
    b.heading("Opening hours", 1)
    b.para("The hours change in winter.")
    b.table([["Day", "Opens", "Closes"], ["Monday", "9", "17"], ["Saturday", "10", "14"]])
    b.heading("Prices", 1)
    b.para("Entry is free on the first day of each month.")
    tree = section_anything.section(b.d)
    assert outline(tree) == [(1, "Opening hours", False), (1, "Prices", False)]
    assert tree.section_bodies()[0] == ["The hours change in winter.",
                                        "| Day | Opens | Closes |\n| --- | --- | --- |\n| Monday | 9 | 17 |\n"
                                        "| Saturday | 10 | 14 |"]
    no_text_lost_or_doubled(tree, ["The hours change in winter.", "| Day | Opens | Closes |", "| Monday | 9 | 17 |",
                                   "| Saturday | 10 | 14 |", "Entry is free on the first day of each month."])
    assert "Day Opens Closes\nMonday 9 17\nSaturday 10 14" in tree.text  # the document text is as before


LEAD = ("An opening paragraph before the only heading, about the shed, the garden and the path between them, "
        "written long enough to stand as front matter of its own: it says where the shed is, what it holds, who "
        "uses it on which days, and why the notes below were written down at all this spring, before the long "
        "summer.")


def test_one_heading_only():
    b = Builder()
    b.heading("Notes on the garden shed", 1)
    b.para("The shed roof needs new felt.")
    b.para("The door sticks when it rains.")
    tree = section_anything.section(b.d)
    assert outline(tree) == [(1, "Notes on the garden shed", False)]
    assert tree.section_bodies() == [["The shed roof needs new felt.", "The door sticks when it rains."]]
    lead = Builder()
    lead.para(LEAD)
    lead.heading("Notes on the garden shed", 1)
    lead.para("The shed roof needs new felt.")
    tree = section_anything.section(lead.d)
    assert outline(tree) == [(0, "", False), (1, "Notes on the garden shed", False)]  # 300 characters or more
    assert tree.section_bodies() == [[LEAD], ["The shed roof needs new felt."]]


def _empty_page(tmp_path) -> str:
    b = Builder("text/html")
    b.group()  # a list with no items: still no text
    b.text("title", "Page title only", layer="furniture")  # a web page's <title>, outside the body layer
    path = tmp_path / "empty.json"
    path.write_text(json.dumps(b.d), encoding="utf-8")
    return str(path)


def _good_doc(tmp_path) -> str:
    d, _texts = three_levels()
    path = tmp_path / "good.json"
    path.write_text(json.dumps(d), encoding="utf-8")
    return str(path)


def test_an_empty_document_is_refused_as_before(tmp_path, capsys):
    """No text in the body layer (nothing, an empty list, only a page title): PdfError "the Docling document has no
    text", exit 4 from the command line, as release 0.1.21 gives."""
    for d in (Builder().d, Builder("text/html").d):
        with pytest.raises(section_anything.PdfError, match="^the Docling document has no text$"):
            section_anything.section(d)
    assert main([_empty_page(tmp_path)]) == 4
    assert "the Docling document has no text" in capsys.readouterr().err


def test_a_batch_records_an_empty_document_as_failed_and_sections_the_next(tmp_path):
    results = list(section_anything.section_many([_empty_page(tmp_path), _good_doc(tmp_path)], "free",
                                                 on_error="record"))
    assert [r.tree is None for r in results] == [True, False]
    assert isinstance(results[0].error, section_anything.PdfError)
    assert [s["title"] for s in results[1].tree.sections][:2] == ["Field Guide to Quiet Lakes", "Shorelines"]


def test_the_command_line_with_two_files_sections_the_good_one_after_an_empty_one(tmp_path, capsys):
    out = tmp_path / "out"
    assert main([_empty_page(tmp_path), _good_doc(tmp_path), "-o", str(out)]) == 4  # one failed
    err = capsys.readouterr().err
    assert "1 done, 1 failed" in err and "the Docling document has no text" in err
    assert [p.name for p in out.iterdir()] == ["good.md"]


def test_headings_of_one_level_are_all_top_level_and_a_title_repeated_keeps_its_place():
    b = Builder()
    for part in ("North wing", "South wing"):
        b.heading(part, 1)
        b.para(f"Rooms of the {part.lower()}.")
        b.heading("Summary", 2)
        b.para(f"The {part.lower()} needs paint.")
    tree = section_anything.section(b.d)
    assert outline(tree) == [(1, "North wing", False), (2, "Summary", False), (1, "South wing", False),
                             (2, "Summary", False)]
    assert tree.section_bodies() == [["Rooms of the north wing."], ["The north wing needs paint."],
                                     ["Rooms of the south wing."], ["The south wing needs paint."]]
    flat = Builder()
    for name in ("Kitchen", "Hall", "Cellar"):
        flat.heading(name, 1)
        flat.para(f"Notes about the {name.lower()}.")
    assert outline(section_anything.section(flat.d)) == [(1, "Kitchen", False), (1, "Hall", False),
                                                         (1, "Cellar", False)]


def test_page_headers_and_footers_labelled_by_docling_stay_out_and_no_rule_guesses_more():
    """Without pages no line is furniture for its place or for repeating: a line that is only a number and the
    same short line many times stay in the text."""
    b = Builder()
    b.text("page_header", "Running title", "#/furniture", layer="furniture")
    b.heading("Counting", 1)
    b.para("12")
    for k in range(4):
        b.para("Same line again.")
        b.para(f"Step {k} of the count.")
    b.text("page_footer", "Page 1", "#/furniture", layer="furniture")
    tree = section_anything.section(b.d)
    ext = tree.extraction
    assert "Running title" not in tree.text and "Page 1" not in tree.text  # outside the body layer: not read
    from section_anything.structure import furniture_of, text_furniture_of

    assert furniture_of(ext) == text_furniture_of(ext) == set()
    paras = [p for body in tree.section_bodies() for p in body]
    assert "12" in paras and sum(p == "Same line again." for p in paras) == 4


def test_no_page_and_no_box_in_any_output():
    doc, _texts = three_levels()
    tree = section_anything.section(doc)
    assert tree.pages == 0 and not has_pages(tree.extraction)
    assert any("no page numbers" in w for w in tree.warnings)
    out = json.loads(tree.to_json(text=True, references=True))
    assert out["pages"] == 0
    assert out["page_labels"] == [] and out["page_labels_from"] is None
    for where, value in page_values({k: v for k, v in out.items() if k not in ("pages", "page_labels")}):
        assert value is None, where
    assert all(s["page_start"] is None and s["page_end"] is None and s["heading_bbox"] is None
               for s in tree.sections)
    chunks = tree.chunks(max_chars=60, min_chars=0)
    assert len(chunks) > 1
    for c in chunks:
        assert (c.page_start, c.page_end, c.text_page_start, c.text_page_end) == (None,) * 4
        assert c.page_start_label is None and c.text_page_end_label is None
        assert tree.text[c.start:c.end].split()[0] in c.text  # the span is kept
    md = tree.to_markdown(body=True)
    assert md.startswith("# Field Guide to Quiet Lakes\n\n") and "#### Pebbles" in md and "p." not in md
    for el in tree.to_unstructured_elements("made-up.docx"):
        assert "page_number" not in el["metadata"] and "coordinates" not in el["metadata"]
        assert "filetype" not in el["metadata"]  # the source's type is not known here; never "application/pdf"
    assert "(p." not in compact_outline(tree.sections, tree.mode, tree.pages)
    for m in tree.possible_misses:
        assert m["page"] is None


def test_the_source_type_from_docling_is_the_exported_file_type():
    b = Builder(mimetype="text/html")
    b.heading("Visiting hours", 1)
    b.para("Visitors are welcome in the afternoon.")
    tree = section_anything.section(b.d)
    assert {el["metadata"]["filetype"] for el in tree.to_unstructured_elements()} == {"text/html"}


def test_references_and_notes_have_no_page():
    b = Builder()
    b.heading("1 Scope", 1)
    b.para("This note covers the shed. See Section 2 for the tools.")
    b.para("The roof leaks in one corner.3")
    b.heading("2 Tools", 1)
    b.para("A ladder and a hammer.")
    b.text("footnote", "3 Only after heavy rain.")  # a note in the body layer (Word's own notes are left out)
    tree = section_anything.section(b.d, separate_footnotes=True)
    refs = tree.references()
    assert refs and all(r["page"] is None for r in refs)
    assert any(r["status"] == "resolved" and r["targets"] == [1] for r in refs)
    notes = tree.sections[0]["footnotes"]
    assert [(n["text"], n["page"], n["found_by"]) for n in notes] == [("3 Only after heavy rain.", None, "marker")]
    assert all(c.page_start is None for c in tree.chunks())


def test_levels_as_sizes_and_the_extraction_itself():
    doc, _texts = three_levels()
    ext = extraction_from_docling(doc)
    hints = hints_of(ext)
    assert hints.no_pages and hints.lines_from_docling and len(ext.pages) == 1
    sizes = {ln.text: ln.size for ln in ext.lines}
    assert sizes["Field Guide to Quiet Lakes"] > sizes["Shorelines"] > sizes["Sandy banks"] > sizes["Pebbles"] > 10
    assert [o.level for o in ext.outline] == [1, 1, 2, 3, 1]
    assert [ln.text for ln in ext.lines][:3] == ["Field Guide to Quiet Lakes", "A short guide written for this test.",
                                                 "Shorelines"]
    by_size = extraction_from_docling(doc, levels="size")
    assert by_size.outline == [] and [ln.size for ln in by_size.lines] == [ln.size for ln in ext.lines]


def test_a_document_with_page_provenance_still_takes_the_paged_path():
    doc, _texts = three_levels()
    doc["pages"] = {"1": {"size": {"width": 612.0, "height": 792.0}, "page_no": 1}}
    first = doc["texts"][0]
    first["prov"] = [{"page_no": 1, "bbox": {"l": 72, "t": 700, "r": 400, "b": 680, "coord_origin": "BOTTOMLEFT"},
                      "charspan": [0, len(first["text"])]}]
    ext = extraction_from_docling(doc)
    # As before: in a document with pages, an item without a page is not read (a known gap).
    assert has_pages(ext) and [ln.text for ln in ext.lines] == [first["text"]]


def test_as_hints_for_a_pdf_it_gives_none(plain_pdf):
    doc, _texts = three_levels()
    alone = section_anything.section(plain_pdf)
    hinted = section_anything.section(plain_pdf, docling=doc)
    assert outline(hinted) == outline(alone)


def test_cli_reads_the_json_and_says_no_pages(tmp_path, capsys):
    doc, _texts = three_levels()
    path = tmp_path / "made-up.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    assert main([str(path)]) == 0
    captured = capsys.readouterr()
    assert "## Shorelines" in captured.out and "no pages" in captured.err


def test_docling_export_has_no_provenance_and_no_pages():
    pytest.importorskip("docling_core")
    doc, _texts = three_levels()
    tree = section_anything.section(doc)
    out = tree.to_docling_document()
    assert not out.pages and all(not t.prov for t in out.texts)
    again = section_anything.section(out)
    assert outline(again) == outline(tree)
