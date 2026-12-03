"""Pages whose text cannot be read are named in `SectionTree.warnings`, in the JSON output and in a
logged warning, when other pages do have text. The PDFs are written by hand."""

from __future__ import annotations

import json
import logging

import pytest

from section_anything import PdfError, SectionTree, section
from section_anything.api import _page_list
from section_anything.cli import main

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
