"""Notes set apart: `section(doc, separate_footnotes=True)` with a Docling document as the input.

The documents are DoclingDocument JSON built by hand (see test_docling_input), with made-up text.
"""

from __future__ import annotations

import collections
import json

import pytest

import section_anything
from section_anything.cli import main
from section_anything.footnotes import note_marker, references

from test_docling_input import docling_json, item

OPENING = "The garden committee met in the spring and agreed on a plan for the new beds."
CUT_A = "The plan sets out which beds will be planted first, and the committee chose to begin with"
CUT_B = "the beds nearest the gate, where the soil is best and the water is close."


def two_pages(note_top: float, note: str = "1 The gate faces the road on the east side.") -> dict:
    """M7 (a) and (b): one heading, a sentence that runs over the page break, a note on page 1 whose
    box ends `note_top` points above the bottom of the page (792 points high)."""
    return docling_json([
        item("section_header", "1 Planting", 740, 16, level=1),
        item("text", OPENING, 700, 30),
        item("text", CUT_A, 640, 30),
        item("footnote", note, note_top, 10),
        item("text", CUT_B, 740, 30, page=2),
        item("text", "Work starts in May.", 690, 14, page=2),
    ], pages=2)


def notes_of(tree) -> list[tuple[int, str, int]]:
    return [(k, n["text"], n["page"]) for k, s in enumerate(tree.sections) for n in s.get("footnotes", [])]


def chunk_notes(chunks) -> list[tuple[int, str]]:
    return [(c.section_index, n["text"]) for c in chunks for n in c.footnotes]


def section_texts(tree) -> list[str]:
    return [c.text for c in tree.chunks(max_chars=10**9, min_chars=0)]


# -- M7: the three hand-built cases ---------------------------------------------------------------


def test_a_note_above_the_margin_no_longer_cuts_the_sentence():
    doc = two_pages(note_top=0.11 * 792 + 10)
    off = section_anything.section(doc)
    assert not any(f"{CUT_A} {CUT_B}" in t for t in section_texts(off))  # the note sits between the two halves
    assert any("1 The gate faces the road" in t for t in section_texts(off))

    on = section_anything.section(doc, separate_footnotes=True)
    body = section_texts(on)
    assert any(f"{CUT_A} {CUT_B}" in t for t in body)  # one paragraph
    assert not any("The gate faces" in t for t in body)
    planting = next(k for k, s in enumerate(on.sections) if s["title"] == "Planting")
    assert notes_of(on) == [(planting, "1 The gate faces the road on the east side.", 1)]
    assert on.sections[planting]["footnotes"][0]["marker"] == "1"


def test_a_note_in_the_bottom_margin_is_kept():
    doc = two_pages(note_top=0.05 * 792 + 4)
    off = section_anything.section(doc)
    assert not any("The gate faces" in c.text for c in off.chunks())  # dropped with the page footers
    on = section_anything.section(doc, separate_footnotes=True)
    assert [t for _k, t, _p in notes_of(on)] == ["1 The gate faces the road on the east side."]
    assert [t for _k, t in chunk_notes(on.chunks())] == ["1 The gate faces the road on the east side."]
    assert any(f"{CUT_A} {CUT_B}" in t for t in section_texts(on))


@pytest.mark.parametrize("marked", ["the old shed1 stays", "the old shed 1 stays"])
def test_a_note_goes_to_the_section_whose_text_carries_its_marker(marked):
    doc = docling_json([
        item("section_header", "1 Tools", 740, 16, level=1),
        item("text", f"Members keep their tools in {marked} where it is until the autumn. " * 3, 700, 60),
        item("section_header", "2 Seeds", 600, 16, level=1),
        item("text", "Seeds are bought in bulk each winter and shared out at the first meeting. " * 3, 560, 60),
        item("footnote", "1 The shed is checked for damp twice a year.", 100, 10),
    ])
    on = section_anything.section(doc, separate_footnotes=True)
    tools = next(k for k, s in enumerate(on.sections) if s["title"] == "Tools")
    assert notes_of(on) == [(tools, "1 The shed is checked for damp twice a year.", 1)]
    assert on.sections[tools]["footnotes"][0]["found_by"] == "marker"
    chunks = on.chunks()
    holder = [c for c in chunks if c.footnotes]
    assert len(holder) == 1 and "the old shed" in holder[0].text and "Seeds are bought" not in holder[0].text
    assert marked in holder[0].text  # the marker stays in the running text

    # Where Docling put it (the plain rule) would be the second section.
    unmarked = json.loads(json.dumps(doc))
    unmarked["texts"][-1]["text"] = unmarked["texts"][-1]["orig"] = "The shed is checked for damp twice a year."
    plain = section_anything.section(unmarked, separate_footnotes=True)
    seeds = next(k for k, s in enumerate(plain.sections) if s["title"] == "Seeds")
    assert [(k, n["found_by"]) for k, _t, _p in notes_of(plain) for n in plain.sections[k]["footnotes"]] == [
        (seeds, "position")]


# -- M1: off is today ---------------------------------------------------------------------------


def test_off_changes_nothing():
    doc = two_pages(note_top=0.11 * 792 + 10)
    base = section_anything.section(doc)
    off = section_anything.section(doc, separate_footnotes=False)
    a, b = base.to_dict(), off.to_dict()
    a.pop("seconds"), b.pop("seconds")
    assert a == b and not any("footnotes" in s for s in off.sections)
    assert base.to_markdown(body=True) == off.to_markdown(body=True)
    assert [vars(c) for c in base.chunks()] == [vars(c) for c in off.chunks()]
    assert all(c.footnotes == [] for c in off.chunks())
    assert not off.separate_footnotes


def test_on_keeps_the_tree_and_its_text():
    doc = two_pages(note_top=0.11 * 792 + 10)
    off, on = section_anything.section(doc), section_anything.section(doc, separate_footnotes=True)
    assert on.text == off.text and on.warnings == off.warnings and on.possible_misses == off.possible_misses
    assert [{k: v for k, v in s.items() if k != "footnotes"} for s in on.sections] == off.sections
    raw = on.to_dict(text=True)["sections"][-1]["text"]
    assert raw == off.to_dict(text=True)["sections"][-1]["text"] and "The gate faces" in raw  # the extracted text
    assert "The gate faces" not in on.to_markdown(body=True)
    assert "The gate faces" in off.to_markdown(body=True)


# -- Every note once ------------------------------------------------------------------------------


def many_notes() -> dict:
    """Three sections over three pages, notes by marker and by position, a note that runs onto the
    next page (one item on two pages), and a table note."""
    texts = [
        item("section_header", "1 Paths", 740, 16, level=1),
        item("text", "The paths are laid with gravel2 so that they drain after rain and stay firm. " * 2, 700, 40),
        item("section_header", "2 Water", 640, 16, level=1),
        item("text", "Water comes from two butts by the shed. ( 3 ) They are emptied in winter. " * 2, 600, 40),
        item("table", "", 540, 40),
        item("footnote", "* Measured in the dry month.", 480, 10),
        item("footnote", "2 Gravel is bought from the local yard and", 120, 10),
        item("footnote", "( 3 ) Each butt holds two hundred litres.", 100, 10),
        item("text", "Each butt is checked for leaks in spring and in autumn, and the lids are kept on. " * 3, 740, 60,
             page=2),
        item("section_header", "3 Hedges", 640, 16, level=1, page=2),
        item("text", "The hedges are cut once a year after the birds have nested and the young have flown. " * 3,
             600, 60, page=2),
        item("footnote", "A note with no marker on its own.", 100, 10, page=2),
        item("text", "Cuttings go to the heap at the back of the plot. " * 2, 740, 40, page=3),
    ]
    doc = docling_json(texts, pages=3)
    # The gravel note runs onto page 2: one item with a part on each page.
    note = doc["texts"][6]
    whole = "2 Gravel is bought from the local yard and delivered in spring."
    note["text"] = note["orig"] = whole
    first = "2 Gravel is bought from the local yard and"
    note["prov"][0]["charspan"] = [0, len(first)]
    note["prov"].append({"page_no": 2, "bbox": {"l": 72.0, "t": 60.0, "r": 400.0, "b": 50.0, "coord_origin": "BOTTOMLEFT"},
                         "charspan": [len(first) + 1, len(whole)]})
    # The table and its note.
    table = doc["texts"][4]
    table.update({"label": "table", "data": {"table_cells": [
        {"start_row_offset_idx": 0, "start_col_offset_idx": 0, "text": "Butt"},
        {"start_row_offset_idx": 0, "start_col_offset_idx": 1, "text": "Litres*"},
        {"start_row_offset_idx": 1, "start_col_offset_idx": 0, "text": "East"},
        {"start_row_offset_idx": 1, "start_col_offset_idx": 1, "text": "200"}]}})
    return doc


def test_every_note_once_in_sections_and_on_chunks():
    on = section_anything.section(many_notes(), separate_footnotes=True)
    found = collections.Counter((t, p) for _k, t, p in notes_of(on))
    assert found == collections.Counter({
        ("* Measured in the dry month.", 1): 1, ("2 Gravel is bought from the local yard and", 1): 1,
        ("delivered in spring.", 2): 1, ("( 3 ) Each butt holds two hundred litres.", 1): 1,
        ("A note with no marker on its own.", 2): 1})
    titles = {k: s["title"] for k, s in enumerate(on.sections)}
    placed = {t: titles[k] for k, t, _p in notes_of(on)}
    assert placed["2 Gravel is bought from the local yard and"] == "Paths"
    assert placed["delivered in spring."] == "Paths"  # with its first part
    assert placed["( 3 ) Each butt holds two hundred litres."] == "Water"
    assert placed["* Measured in the dry month."] == "Water"  # the table's own note
    assert placed["A note with no marker on its own."] == "Hedges"  # where Docling put it
    for settings in ({}, {"max_chars": 120, "min_chars": 0}, {"max_chars": 80, "overlap_chars": 20}, {"min_chars": 5000}):
        chunks = on.chunks(**settings)
        assert collections.Counter(n["text"] for c in chunks for n in c.footnotes) == collections.Counter(
            t for _k, t, _p in notes_of(on)), settings
        assert not any(n["text"] in c.text for c in chunks for n in c.footnotes)
    small = on.chunks(max_chars=120, min_chars=0)
    gravel = next(c for c in small for n in c.footnotes if n["text"].startswith("2 Gravel"))
    assert "gravel2" in gravel.text


def test_notes_of_a_section_with_no_chunk_go_on_the_next_chunk():
    doc = docling_json([
        item("footnote", "1 Printed on recycled paper.", 100, 10),
        item("section_header", "1 Compost", 740, 16, page=2, level=1),
        item("text", "Compost is turned every month and used on the beds in spring. " * 3, 700, 60, page=2),
    ], pages=2)
    on = section_anything.section(doc, separate_footnotes=True)
    assert [t for _k, t, _p in notes_of(on)] == ["1 Printed on recycled paper."]
    chunks = on.chunks()
    assert [n["text"] for c in chunks for n in c.footnotes] == ["1 Printed on recycled paper."]


def test_page_furniture_labelled_as_a_note_is_left_out():
    pages = 4
    words = ["beans", "onions", "carrots", "leeks"]
    texts = []
    for p in range(1, pages + 1):
        top = 740 - 60 * p
        texts += [
            item("section_header", f"{p} The {words[p - 1]}", top, 16, page=p, level=1),
            item("text", f"The {words[p - 1]} grow in bed {p}, with a note{p} on the soil. " * 3, top - 40, 60, page=p),
            # notes of one shape at one height, above the margin: the repeated-shape rule drops them
            item("footnote", f"{p} ( {p} ) See the plot map, sheet {p + 10}.", 90, 8, page=p),
            item("footnote", "Shared under an open licence for any use.", 18, 8, page=p),  # repeated on every page
            item("footnote", f"- {p} -", 10, 6, page=p),  # a page number
        ]
    doc = docling_json(texts, pages=pages)
    assert not any("plot map" in c.text or "licence" in c.text for c in section_anything.section(doc).chunks())
    on = section_anything.section(doc, separate_footnotes=True)
    kept = [t for _k, t, _p in notes_of(on)]
    assert kept == [f"{p} ( {p} ) See the plot map, sheet {p + 10}." for p in range(1, pages + 1)]
    assert [on.sections[k]["title"] for k, _t, _p in notes_of(on)] == [f"The {w}" for w in words]


# -- Markers ------------------------------------------------------------------------------------------


def test_note_markers():
    assert note_marker("12 A note.").core == "12"
    assert note_marker("3Recombination is when ...").core == "3"
    assert (note_marker("( 4 ) A note.").kind, note_marker("( 4 ) A note.").core) == ("paren", "4")
    assert (note_marker("(**) A note.").kind, note_marker("(**) A note.").core) == ("paren", "**")
    assert (note_marker("∗ A note.").kind, note_marker("∗ A note.").core) == ("sym", "*")
    assert note_marker("² A note.").core == "2"
    assert note_marker("a Estimated value.").kind == "letter"
    assert note_marker("A note with no marker.") is None
    assert note_marker("2016 was a dry year.") is None


def test_references_in_a_line():
    def places(marker_text: str, line: str) -> list[tuple[str, int]]:
        """The text up to each place found, and its strength."""
        return [(line[:end], s) for end, s in references(note_marker(marker_text), line)]

    assert places("5 n", "the shed5 is old") == [("the shed5", 2)]
    assert places("5 n", "the plan is good. 5 Then we start") == [("the plan is good. 5", 1)]
    assert places("5 n", "beds were planted 5 in a row") == [("beds were planted 5", 0)]
    assert places("5 n", "1.5 metres, 5,000 seeds, pages 3-5, 5% more, 12/5 of them") == []
    assert places("5 n", "5 Beds are dug") == []  # a list or heading number
    assert places("2 n", "the soil in plot B2 drains well") == []  # a one-letter name with a number
    assert places("( 2 ) n", "as agreed ( 2 ), the plan") == [("as agreed ( 2 )", 2)]
    assert places("** n", "cost of water** 240") == [("cost of water**", 2)]
    assert places("* n", "cost of water** 240") == []
    # A marker of mixed symbols is matched as printed, and not by a run of only one of its symbols.
    assert places("*† Figures adjusted later.", "The total rose*† in the last year.") == [("The total rose*†", 2)]
    assert places("†‡ n", "the yield†‡ fell") == [("the yield†‡", 2)]
    assert places("†‡ n", "the yield†† fell") == []
    assert places("*† n", "the yield∗† fell") == [("the yield∗†", 2)]


# -- Inputs, the CLI and many documents ------------------------------------------------------------


def test_pdf_input_only_warns(plain_pdf):
    from test_docling_input import boxed

    from section_anything.extract import extract

    for opts in ({}, {"docling": docling_json(boxed(extract(plain_pdf).lines, {"Installing": "section_header"}))}):
        off = section_anything.section(plain_pdf, **opts)
        on = section_anything.section(plain_pdf, separate_footnotes=True, **opts)
        a, b = off.to_dict(), on.to_dict()
        a.pop("seconds"), b.pop("seconds")
        assert b.pop("warnings") == [*a.pop("warnings"), section_anything.api.NOTES_NEED_DOCLING]
        assert a == b and not on.separate_footnotes
        assert [vars(c) for c in off.chunks()] == [vars(c) for c in on.chunks()]


@pytest.mark.parametrize("bad", ["yes", 1, None, 0.0])
def test_a_value_other_than_true_or_false_is_refused(bad, plain_pdf):
    with pytest.raises(section_anything.ConfigError, match="separate_footnotes must be True or False"):
        section_anything.section(two_pages(100), separate_footnotes=bad)
    with pytest.raises(section_anything.ConfigError, match="separate_footnotes must be True or False"):
        section_anything.section_many([plain_pdf], separate_footnotes=bad)


def test_section_many_sets_notes_apart(tmp_path, plain_pdf):
    path = tmp_path / "plot.json"
    path.write_text(json.dumps(two_pages(0.11 * 792 + 10)), encoding="utf-8")
    results = list(section_anything.section_many([path, plain_pdf], separate_footnotes=True))
    assert [r.ok for r in results] == [True, True]
    assert [t for _k, t, _p in notes_of(results[0].tree)] == ["1 The gate faces the road on the east side."]
    assert results[1].tree.warnings[-1] == section_anything.api.NOTES_NEED_DOCLING
    plain = list(section_anything.section_many([path]))
    assert not any("footnotes" in s for s in plain[0].tree.sections)


def test_cli_separate_footnotes(tmp_path, capsys):
    path = tmp_path / "plot.json"
    path.write_text(json.dumps(two_pages(0.11 * 792 + 10)), encoding="utf-8")
    assert main([str(path), "--format", "json", "--separate-footnotes", "-q"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert [n["text"] for s in out["sections"] for n in s.get("footnotes", [])] == [
        "1 The gate faces the road on the east side."]
    assert main([str(path), "--body", "--separate-footnotes", "-q"]) == 0
    md = capsys.readouterr().out
    assert f"{CUT_A} {CUT_B}" in md and "The gate faces" not in md
    assert main([str(path), "--format", "json", "-q"]) == 0
    assert not any("footnotes" in s for s in json.loads(capsys.readouterr().out)["sections"])
    out_dir = tmp_path / "out"
    assert main([str(path), str(path), "-o", str(out_dir), "--format", "json", "--separate-footnotes", "-q"]) == 0
    written = json.loads((out_dir / "plot.json").read_text(encoding="utf-8"))
    assert any(s.get("footnotes") for s in written["sections"])


def test_exports_leave_the_notes_out():
    on = section_anything.section(two_pages(0.11 * 792 + 10), separate_footnotes=True)
    elements = on.to_unstructured_elements()
    assert not any("The gate faces" in e["text"] for e in elements)
    assert any(f"{CUT_A} {CUT_B}" in e["text"] for e in elements)
    off = section_anything.section(two_pages(0.11 * 792 + 10))
    assert any("The gate faces" in e["text"] for e in off.to_unstructured_elements())
    pytest.importorskip("docling_core")
    doc = on.to_docling_document()
    assert not any("The gate faces" in t.text for t in doc.texts)


def test_the_notes_leave_the_text_that_has_the_page_edge_paragraphs():
    """`section_bodies()` is the one source of section text: it keeps a paragraph that only reaches into
    the page's bottom band and, with the option on, leaves the note out; chunks and Markdown follow it."""
    edge = "The tools are kept in the shed by the gate and are counted at the end of each week."
    note = "1 The shed was built two years ago."
    doc = docling_json([
        item("section_header", "1 Planting", 740, 16, level=1),
        item("text", OPENING, 700, 30),
        item("text", "The committee keeps its tools in the shed1 and shares them between the beds.", 640, 30),
        item("footnote", note, 200, 10),
        item("text", edge, 80, 50),  # from 30 to 80 points on a page 792 high: reaches into the bottom band
        item("text", "Work starts in May.", 740, 14, page=2),
    ], pages=2)
    off = section_anything.section(doc)
    on = section_anything.section(doc, separate_footnotes=True)
    for tree, noted in ((off, True), (on, False)):
        bodies = "\n\n".join(p for paras in tree.section_bodies() for p in paras)
        assert edge in bodies and (note in bodies) is noted
        assert all(p in tree.to_markdown(body=True) for paras in tree.section_bodies() for p in paras)
        texts = "\n".join(section_texts(tree))
        assert edge in texts and (note in texts) is noted
    assert [t for _k, t, _p in notes_of(on)] == [note]
    assert [n["found_by"] for s in on.sections for n in s["footnotes"]] == ["marker"]
    small = on.chunks(max_chars=120, min_chars=0)
    holder = [c for c in small if c.footnotes]
    assert len(holder) == 1 and "shed1" in holder[0].text  # on the chunk whose text carries the marker
