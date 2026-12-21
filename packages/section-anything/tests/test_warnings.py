"""Pages whose text cannot be read are named in `SectionTree.warnings`, in the JSON output and in a
logged warning, when other pages do have text; so is an outline cut at the bookmark limit. The PDFs
are written by hand."""

from __future__ import annotations

import json
import logging

import pytest

import section_anything.extract as extract_module
from section_anything import PdfError, SectionTree, Settings, section
from section_anything.api import _page_list
from section_anything.cli import main
from section_anything.extract import OUTLINE_MAX, Extraction, read_outline

from conftest import body, write_pdf


@pytest.fixture
def gappy_pdf(tmp_path):
    """Five pages; pages 2, 4 and 5 are blank."""
    return write_pdf(tmp_path / "gappy.pdf", [
        [("1 Introduction", 14, True), *body(4)], [], [("2 Methods", 14, True), *body(4)], [], [],
    ])


def test_pages_without_text_are_named_in_the_result_and_logged(gappy_pdf, caplog):
    with caplog.at_level(logging.WARNING, logger="section_anything.api"):
        tree = section(gappy_pdf)
    assert len(tree.warnings) == 1
    assert tree.warnings[0].startswith("no readable text on 3 of 5 pages (pages 2, 4-5): ")
    assert [r.getMessage() for r in caplog.records if r.name == "section_anything.api"] == tree.warnings
    assert tree.to_dict()["warnings"] == tree.warnings
    assert json.loads(tree.to_json())["warnings"] == tree.warnings


def test_the_sections_are_the_same_with_or_without_the_warning(gappy_pdf):
    tree = section(gappy_pdf)
    assert [s["title"] for s in tree.sections if "front_matter" not in s["flags"]] == ["Introduction", "Methods"]
    assert tree.pages == 5


def test_no_warning_when_every_page_has_text(paper_pdf, caplog):
    with caplog.at_level(logging.WARNING, logger="section_anything.api"):
        tree = section(paper_pdf)
    assert tree.warnings == [] and tree.to_dict()["warnings"] == []
    assert not [r for r in caplog.records if r.name == "section_anything.api"]


def test_a_pdf_with_no_text_at_all_is_still_an_error(tmp_path):
    with pytest.raises(PdfError, match="no text layer"):
        section(write_pdf(tmp_path / "blank.pdf", [[], []]))


def test_a_single_page_is_named_as_one_page(tmp_path):
    tree = section(write_pdf(tmp_path / "one.pdf", [[("1 Introduction", 14, True), *body(4)], []]))
    assert tree.warnings[0].startswith("no readable text on 1 of 2 pages (page 2): ")


def test_long_page_lists_are_cut_and_counted():
    assert _page_list([2, 4, 5, 6, 9]) == "2, 4-6, 9"
    assert _page_list(list(range(1, 40, 2)), limit=3) == "1, 3, 5 and 17 more"


def test_the_json_schema_and_the_command_line_json_carry_the_warnings(gappy_pdf, capsys):
    assert SectionTree.json_schema()["properties"]["warnings"] == {"items": {"type": "string"}, "title": "Warnings", "type": "array"}
    assert main([str(gappy_pdf), "--format", "json", "-q"]) == 0
    assert json.loads(capsys.readouterr().out)["warnings"][0].startswith("no readable text on 3 of 5 pages")


def _bookmarked_pdf(path, bookmarks: int):
    """Two pages of numbered sections and `bookmarks` bookmarks, all pointing at the first page."""
    src = write_pdf(path, [[("1 Introduction", 14, True), *body(4)], [("2 Methods", 14, True), *body(4)]]).read_bytes()
    head = src[:src.index(b"xref\n")]
    objects = [part.split(b"\nendobj\n")[0].split(b" 0 obj\n", 1)[1] for part in head.split(b"endobj\n")[:-1]]
    page = next(k for k, o in enumerate(objects, 1) if b"/Type /Page " in o)
    root = len(objects) + 1
    first = root + 1
    objects.append(b"<< /Type /Outlines /First %d 0 R /Last %d 0 R /Count %d >>" % (first, first + bookmarks - 1, bookmarks))
    for k in range(bookmarks):
        links = (b" /Prev %d 0 R" % (first + k - 1) if k else b"") + (b" /Next %d 0 R" % (first + k + 1) if k < bookmarks - 1 else b"")
        objects.append(b"<< /Title (Entry %d) /Parent %d 0 R /Dest [%d 0 R /XYZ 72 700 0]%s >>" % (k + 1, root, page, links))
    objects[0] = objects[0].replace(b" >>", b" /Outlines %d 0 R >>" % root)
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for n, obj in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % n + obj + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    path.write_bytes(bytes(out))
    return path


def test_an_outline_over_the_bookmark_limit_is_cut_with_a_warning(tmp_path, caplog):
    pdf = _bookmarked_pdf(tmp_path / "many.pdf", OUTLINE_MAX + 1)
    with caplog.at_level(logging.WARNING, logger="section_anything.api"):
        tree = section(pdf)  # through the worker process, as by default
    assert tree.extraction.outline_cut and len(tree.extraction.outline) == OUTLINE_MAX
    assert tree.warnings == [
        "the PDF has more than 5,000 bookmarks and only the first 5,000 were read (up to page 1): the pages after "
        "that have no bookmarks to go by, so sections there can be missing"]
    assert tree.warnings[0] in caplog.text
    assert len(read_outline(pdf)) == OUTLINE_MAX


def test_an_outline_at_the_bookmark_limit_is_whole(tmp_path, monkeypatch):
    monkeypatch.setattr(extract_module, "OUTLINE_MAX", 4)
    pdf = _bookmarked_pdf(tmp_path / "four.pdf", 4)
    tree = section(pdf, settings=Settings(isolate_extraction=False))
    assert not tree.extraction.outline_cut and len(tree.extraction.outline) == 4 and tree.warnings == []
    cut = section(_bookmarked_pdf(tmp_path / "five.pdf", 5), settings=Settings(isolate_extraction=False))
    assert cut.extraction.outline_cut and [o.title for o in cut.extraction.outline] == [f"Entry {k}" for k in range(1, 5)]
    assert cut.warnings[0].startswith("the PDF has more than 4 bookmarks and only the first 4 were read")


def test_the_cut_survives_saving_and_loading_an_extraction(tmp_path, monkeypatch):
    monkeypatch.setattr(extract_module, "OUTLINE_MAX", 2)
    ext = extract_module.extract(_bookmarked_pdf(tmp_path / "three.pdf", 3))
    ext.save(tmp_path / "ext.json")
    assert Extraction.load(tmp_path / "ext.json").outline_cut
    whole = extract_module.extract(_bookmarked_pdf(tmp_path / "two.pdf", 2))
    whole.save(tmp_path / "whole.json")
    assert "outline_cut" not in json.loads((tmp_path / "whole.json").read_text())
    assert not Extraction.load(tmp_path / "whole.json").outline_cut


def _headless_pdf(path):
    """Two pages of plain body text and no heading at all."""
    return write_pdf(path, [body(6), body(5)])


def test_no_heading_gives_a_warning_and_nothing_else_changes(tmp_path, caplog):
    from section_anything.api import NO_SECTIONS

    with caplog.at_level(logging.WARNING, logger="section_anything.api"):
        tree = section(_headless_pdf(tmp_path / "plain.pdf"))
    assert tree.sections == [] and tree.chunks() == [] and tree.to_markdown(body=True) == ""
    assert tree.warnings == [NO_SECTIONS]
    assert NO_SECTIONS.startswith("no heading was found") and "tree.text" in NO_SECTIONS
    assert [r.getMessage() for r in caplog.records if r.name == "section_anything.api"] == [NO_SECTIONS]  # once
    assert body(1)[0][0] in tree.text  # the text is all there
    assert json.loads(tree.to_json())["warnings"] == [NO_SECTIONS]


def test_no_heading_warning_only_when_there_are_no_sections(paper_pdf, front_matter_pdf):
    from section_anything.api import NO_SECTIONS

    for pdf in (paper_pdf, front_matter_pdf):
        tree = section(pdf)
        assert tree.sections and NO_SECTIONS not in tree.warnings


def test_no_heading_on_the_command_line(tmp_path, capsys):
    from section_anything.api import NO_SECTIONS

    pdf = _headless_pdf(tmp_path / "plain.pdf")
    assert main([str(pdf), "--format", "json", "-q"]) == 0  # the exit code is unchanged
    out = json.loads(capsys.readouterr().out)
    assert out["warnings"] == [NO_SECTIONS] and out["sections"] == []
