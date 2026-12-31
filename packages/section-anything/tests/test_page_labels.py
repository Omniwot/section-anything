"""Page labels (`page_labels`, and the labels of a section's and a chunk's pages): the ones a PDF declares in its own table."""

from __future__ import annotations

import json
import pickle

import pytest
from pydantic import TypeAdapter

from section_anything import Extraction, Settings, chunk_sections, extract_pdf, section
from section_anything.api import LABEL_KEYS, SectionTree, TreeDict
from section_anything.cli import main
from section_anything.extract import LABEL_MAX, Line, Page, extract, page_labels, read_page_labels

from conftest import BODY
from test_page_box import _write

IN_PROCESS = Settings(isolate_extraction=False)
ROMAN_THEN_NUMBERS = b"<< /Nums [0 << /S /r >> 2 << /S /D /St 1 >> 4 << /S /D /P (A-) /St 3 >>] >>"


def lines_page(top: float = 700.0, n: int = 6, x: float = 72.0, step: float = 14.0) -> list[tuple]:
    return [(x, top - step * k, BODY[k % 4], False) for k in range(n)]


def pages_of(n: int) -> list[list[tuple]]:
    """Pages that each start with a heading of their own."""
    words = ["Opening", "Tools", "Methods", "Results", "Notes", "Closing"]
    return [[(72, 700 - k % 5, f"{k} {words[k % 6]} {chr(96 + k % 26)}", False, 14), *lines_page(676)] for k in range(1, n + 1)]


def test_labels_of_the_pdfs_own_table(tmp_path):
    pdf = _write(tmp_path / "a.pdf", pages_of(6), [(0, 0)] * 6, labels=ROMAN_THEN_NUMBERS)
    tree = section(pdf, settings=IN_PROCESS)
    assert tree.page_labels == ["i", "ii", "1", "2", "A-3", "A-4"] and tree.page_labels_from == "pdf"
    assert len(tree.sections) == 6
    for s in tree.sections:
        assert (s["page_start_label"], s["page_end_label"]) == (
            tree.page_labels[s["page_start"] - 1], tree.page_labels[s["page_end"] - 1])
    for c in tree.chunks():
        assert (c.page_start_label, c.page_end_label, c.text_page_start_label, c.text_page_end_label) == tuple(
            tree.page_labels[p - 1] for p in (c.page_start, c.page_end, c.text_page_start, c.text_page_end))
    out = json.loads(tree.to_json())
    assert out["page_labels"] == tree.page_labels and out["page_labels_from"] == "pdf"


def test_a_section_over_two_pages_has_the_label_of_each(tmp_path):
    """A section and a chunk that start on page "ii" and end on page "1": the start label is the first page's, the end label
    the last one's. A chunk with a part of the section keeps the section's two labels, and has those of its own text apart."""
    words = ["one", "two", "three", "four", "five", "six"]  # each page has lines of its own: repeated ones are running heads
    pages = [[page[0], *((72, 676 - 14 * k, f"Line {word} speaks of {topic} and of little else.", False) for k, word in enumerate(words))]
             for page, topic in zip(pages_of(4), ("rivers", "bridges", "gardens", "clocks"), strict=True)]
    del pages[2][0]  # no heading: the section of page 2 goes on
    tree = section(_write(tmp_path / "a.pdf", pages, [(0, 0)] * 4, labels=ROMAN_THEN_NUMBERS), settings=IN_PROCESS)
    assert [(s["page_start"], s["page_end"]) for s in tree.sections] == [(1, 1), (2, 3), (4, 4)]
    assert [(s["page_start_label"], s["page_end_label"]) for s in tree.sections] == [("i", "i"), ("ii", "1"), ("2", "2")]

    def labels(max_chars: int) -> list[tuple]:
        return [(c.page_start_label, c.page_end_label, c.text_page_start_label, c.text_page_end_label)
                for c in tree.chunks(max_chars=max_chars, min_chars=0) if c.section_index == 1]

    assert labels(5000) == [("ii", "1", "ii", "1")]
    parts = labels(150)
    assert parts[0] == ("ii", "1", "ii", "ii") and parts[-1] == ("ii", "1", "1", "1")


def test_letter_labels_repeat_the_letter_and_an_empty_label_is_none(tmp_path):
    pdf = _write(tmp_path / "a.pdf", pages_of(30), [(0, 0)] * 30, labels=b"<< /Nums [0 << >> 1 << /S /a >>] >>")
    labels = extract(pdf).page_labels
    assert labels[0] is None and labels[1:3] == ["a", "b"] and labels[26:30] == ["z", "aa", "bb", "cc"]


def test_a_label_has_no_control_characters_line_breaks_or_tabs(tmp_path):
    pdf = _write(tmp_path / "a.pdf", pages_of(2), [(0, 0)] * 2, labels=b"<< /Nums [0 << /S /D /P (a\\002b\\n\\tc\\r-) >>] >>")
    assert extract(pdf).page_labels == ["abc-1", "abc-2"]


def test_a_table_of_empty_labels_gives_none(tmp_path):
    pdf = _write(tmp_path / "a.pdf", pages_of(5), [(0, 0)] * 5, labels=b"<< /Nums [0 << >>] >>")
    tree = section(pdf, settings=IN_PROCESS)
    assert tree.page_labels == [] and tree.page_labels_from is None


@pytest.mark.parametrize("table", [b"", b"<< >>", b"(broken)", b"<< /Nums [0 << /S /D /P (" + b"x" * (LABEL_MAX + 1) + b") >>] >>"])
def test_no_table_or_a_damaged_one_gives_no_label_and_never_the_physical_number(tmp_path, table):
    tree = section(_write(tmp_path / "a.pdf", pages_of(2), [(0, 0)] * 2, labels=table), settings=IN_PROCESS)
    assert tree.page_labels == [] and tree.page_labels_from is None
    assert all(s["page_start_label"] is None for s in tree.sections) and tree.sections[0]["page_start"] == 1
    assert all(c.text_page_start_label is None for c in tree.chunks())


@pytest.mark.parametrize("nums", [b"0 << /S /r /St 0 >>", b"0 << /S /R /St 4000 >>", b"0 << /S /a /St 0 >>"])
def test_a_label_table_that_cannot_be_counted_does_not_stop_the_reading(tmp_path, nums):
    pages = pages_of(40)
    plain = extract(_write(tmp_path / "a.pdf", pages, [(0, 0)] * 40))
    odd = _write(tmp_path / "b.pdf", pages, [(0, 0)] * 40, labels=b"<< /Nums [" + nums + b"] >>")
    assert extract(odd).lines == plain.lines
    assert extract_pdf(odd, settings=Settings(page_workers=2)).lines == plain.lines


def test_a_label_table_that_holds_itself_gives_no_labels(tmp_path):
    pdf = _write(tmp_path / "a.pdf", pages_of(2), [(0, 0)] * 2, labels=b"1 0 R /Kids [1 0 R]")  # the catalog, its own child
    ext = extract(pdf)
    assert len(ext.pages) == 2 and ext.lines and ext.page_labels == []


def test_a_page_before_the_tables_first_entry_has_no_label(tmp_path):
    pdf = _write(tmp_path / "a.pdf", pages_of(4), [(0, 0)] * 4, labels=b"<< /Nums [2 << /S /D /St 7 >>] >>")
    assert extract(pdf).page_labels == [None, None, "7", "8"]


def test_another_page_count_gives_no_labels(tmp_path):
    pdf = _write(tmp_path / "a.pdf", pages_of(3), [(0, 0)] * 3, labels=ROMAN_THEN_NUMBERS)
    assert read_page_labels(pdf, 3, 0) == ["i", "ii", "1"] and read_page_labels(pdf, 4, 0) == []
    assert read_page_labels(tmp_path / "missing.pdf", 3, 0) == [] and read_page_labels(pdf, 3, None) == []


def test_the_saved_file_has_the_labels_only_when_the_pdf_declares_them(tmp_path):
    plain = extract(_write(tmp_path / "a.pdf", pages_of(3), [(0, 0)] * 3))
    plain.save(tmp_path / "a.json")
    assert "page_labels" not in json.loads((tmp_path / "a.json").read_text())
    own = extract(_write(tmp_path / "b.pdf", pages_of(3), [(0, 0)] * 3, labels=ROMAN_THEN_NUMBERS))
    own.save(tmp_path / "b.json")
    raw = json.loads((tmp_path / "b.json").read_text())
    assert raw.pop("page_labels") == ["i", "ii", "1"] and raw == json.loads((tmp_path / "a.json").read_text())
    back = Extraction.load(tmp_path / "b.json")
    back.save(tmp_path / "c.json")
    assert back.page_labels == ["i", "ii", "1"] and (tmp_path / "c.json").read_bytes() == (tmp_path / "b.json").read_bytes()
    assert Extraction.load(tmp_path / "a.json").page_labels == []


def test_a_tree_and_an_extraction_pickled_before_labels_still_work(tmp_path):
    """An older release's objects have no label attributes, and its sections no label keys; they are taken away here."""
    tree = section(_write(tmp_path / "a.pdf", pages_of(3), [(0, 0)] * 3, labels=ROMAN_THEN_NUMBERS), settings=IN_PROCESS)
    new = pickle.loads(pickle.dumps(tree))
    assert new.page_labels == ["i", "ii", "1"] and new.page_labels_from == "pdf" and new.to_json() == tree.to_json()
    plain = without_new_keys(tree.to_dict())
    chunks = [c.text for c in tree.chunks()]
    del tree.page_labels, tree.page_labels_from, tree.extraction.page_labels
    tree.sections = plain["sections"]
    old = pickle.loads(pickle.dumps(tree))
    assert old.page_labels == [] and old.page_labels_from is None and old.extraction.page_labels == []
    assert without_new_keys(old.to_dict()) == plain and json.loads(old.to_json())["page_labels"] == []
    assert [c.text for c in old.chunks()] == chunks and all(c.page_start_label is None for c in old.chunks())
    old.extraction.save(tmp_path / "old.json")
    assert "page_labels" not in json.loads((tmp_path / "old.json").read_text())
    ext = pickle.loads(pickle.dumps(tree.extraction))  # an extraction on its own
    ext.save(tmp_path / "ext.json")
    assert ext.page_labels == [] and (tmp_path / "ext.json").read_bytes() == (tmp_path / "old.json").read_bytes()


def test_page_workers_read_the_same_labels(tmp_path):
    pdf = _write(tmp_path / "a.pdf", pages_of(40), [(0, 0)] * 40, labels=ROMAN_THEN_NUMBERS)
    one, two = section(pdf), section(pdf, page_workers=2)
    assert one.page_labels == two.page_labels and one.page_labels[4] == "A-3" and len(one.page_labels) == 40
    assert one.sections == two.sections and [vars(c) for c in one.chunks()] == [vars(c) for c in two.chunks()]


def test_labels_go_by_the_page_number_when_a_document_starts_at_a_later_page():
    pages = [Page(n, 600.0, 800.0, 0.0, 0.0, 0, True) for n in (3, 4)]
    lines = [Line(0, 3, "Words", 50.0, 700.0, 90.0, 710.0, 10.0, False, 0, 5, [])]
    assert page_labels(Extraction(pages, lines, "Words")) == ([], None)
    assert page_labels(Extraction(pages, lines, "Words", page_labels=[None, None, "9"])) == ([None, None, "9", None], "pdf")


def test_the_command_lines_json_has_the_labels(tmp_path, capsys):
    pdf = _write(tmp_path / "a.pdf", pages_of(3), [(0, 0)] * 3, labels=ROMAN_THEN_NUMBERS)
    assert main([str(pdf), "--format", "json", "-q"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["page_labels"] == ["i", "ii", "1"] and out["page_labels_from"] == "pdf"
    assert out["sections"][2]["page_start_label"] == "1"


def test_plain_dicts_and_trees_from_json(paper_pdf):
    tree = section(paper_pdf)
    back = json.loads(tree.to_json(text=True))
    TypeAdapter(TreeDict).validate_python(back)
    for c in chunk_sections(back["sections"]):
        assert c.page_start_label is None
    labelled = [{**s, "page_start_label": "iv", "page_end_label": "iv"} for s in back["sections"][:1]]
    assert chunk_sections(labelled)[0].page_start_label == "iv"
    old = [{k: v for k, v in s.items() if k not in ("page_start_label", "page_end_label")} for s in back["sections"]]
    again = SectionTree(sections=old, mode="free", model=None, pages=2, usage={}, seconds=0.0)
    assert all(s["page_start_label"] is None for s in again.sections)


def without_new_keys(tree_dict: dict) -> dict:
    """The result as 0.1.31 wrote it."""
    old = {k: v for k, v in tree_dict.items() if k not in LABEL_KEYS}
    return {**old, "sections": [{k: v for k, v in s.items() if k not in LABEL_KEYS} for s in old["sections"]]}


def test_json_fits_the_schema_with_and_without_the_new_keys(paper_pdf):
    """JSON written before the new keys fits the new schema and type, and JSON with them fits the schema without them."""
    new = json.loads(section(paper_pdf).to_json(text=True))
    old = without_new_keys(new)
    assert set(new) - set(old) == {"page_labels", "page_labels_from"}
    assert set(new["sections"][0]) - set(old["sections"][0]) == {"page_start_label", "page_end_label"}
    schema = SectionTree.json_schema()
    before = json.loads(json.dumps(schema))
    for part in (before, before["$defs"]["Section"]):
        assert LABEL_KEYS & set(part["properties"]) and not LABEL_KEYS & set(part["required"])
        for key in LABEL_KEYS & set(part["properties"]):
            del part["properties"][key]
    for data in (new, old):
        TypeAdapter(TreeDict).validate_python(data)
        for against in (schema, before):
            assert against.get("additionalProperties") is not False
            pytest.importorskip("jsonschema").validate(data, against)
