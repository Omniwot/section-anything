"""Offline tests in Free mode (no model, no network) on a PDF generated at test time."""

from __future__ import annotations

import asyncio

import pytest
import section_anything
from langchain_core.documents import Document

from langchain_section_anything import SectionAnythingLoader
from section_anything.chunking import Chunk
from langchain_section_anything._sections import chunk_records

KEYS = {"source", "section_index", "title", "number", "level", "heading_path", "page_start", "page_end", "heading_bbox",
        "start", "end", "flags", "document_title", "mode", "model", "document_cost_usd"}


def test_one_document_per_section(paper_pdf):
    docs = SectionAnythingLoader(paper_pdf).load()
    assert all(isinstance(d, Document) for d in docs)
    assert [d.metadata["heading_path"] for d in docs] == [
        ["A Study of Sectioning"], ["1 Introduction"], ["1 Introduction", "1.1 Scope"],
        ["2 Methods"], ["2 Methods", "2.1 Data"], ["3 Results"],
    ]
    scope = docs[2]
    assert set(scope.metadata) == KEYS
    assert scope.metadata["source"] == str(paper_pdf)
    assert (scope.metadata["number"], scope.metadata["title"], scope.metadata["level"]) == ("1.1", "Scope", 2)
    assert (scope.metadata["page_start"], scope.metadata["page_end"]) == (1, 1)
    box = scope.metadata["heading_bbox"]  # where "1.1 Scope" is printed, PDF points from the page's bottom left
    assert box["page"] == 1 and box["x0"] == 72.0 and 72.0 < box["x1"] < 612 and 0 < box["y0"] < box["y1"] < 792
    assert docs[4].metadata["page_start"] == 2 and docs[4].metadata["heading_bbox"]["page"] == 2
    assert scope.metadata["document_title"] == "A Study of Sectioning"
    assert (scope.metadata["mode"], scope.metadata["model"], scope.metadata["document_cost_usd"]) == ("free", None, 0.0)
    assert docs[0].metadata["flags"] == ["doc_title"]


def test_text_is_the_library_body_export(paper_pdf):
    """With headings, the Documents put together are exactly `section-anything --body`."""
    docs = SectionAnythingLoader(paper_pdf).load()
    tree = section_anything.section(paper_pdf)
    assert "\n\n".join(d.page_content for d in docs) + "\n" == tree.to_markdown(body=True)
    assert docs[2].page_content.startswith("### 1.1 Scope\n\nSectioning splits a long document")
    assert docs[2].page_content.count("1.1 Scope") == 1
    for d, sec in zip(docs, tree.sections, strict=True):
        assert (d.metadata["start"], d.metadata["end"]) == (sec["start"], sec["end"])


def test_without_headings_skips_sections_with_no_text(paper_pdf):
    docs = SectionAnythingLoader(paper_pdf, include_heading=False).load()
    titles = [d.metadata["title"] for d in docs]
    assert titles == ["Introduction", "Scope", "Data", "Results"]  # the title and "2 Methods" have no text
    assert docs[0].page_content.startswith("Sectioning splits a long document")
    assert docs[2].metadata["heading_path"] == ["2 Methods", "2.1 Data"]  # the skipped heading stays in the path
    assert all(d.page_content.strip() and "#" not in d.page_content for d in docs)


def test_several_files_and_lazy_loading(paper_pdf, tmp_path):
    other = tmp_path / "copy.pdf"
    other.write_bytes(paper_pdf.read_bytes())
    loader = SectionAnythingLoader([paper_pdf, str(other)])
    it = loader.lazy_load()
    assert next(it).metadata["source"] == str(paper_pdf)
    docs = loader.load()
    assert len(docs) == 12 and docs[-1].metadata["source"] == str(other)


def test_async_load(paper_pdf):
    docs = asyncio.run(SectionAnythingLoader(paper_pdf).aload())
    assert len(docs) == 6 and docs[1].metadata["title"] == "Introduction"


def test_options_pass_through(paper_pdf):
    with pytest.raises(section_anything.PdfTooLarge):
        SectionAnythingLoader(paper_pdf, max_pages=1).load()
    with pytest.raises(section_anything.ConfigError, match="needs an API key"):
        SectionAnythingLoader(paper_pdf, mode="quick").load()  # refused before any call
    with pytest.raises(section_anything.UnpricedModelError):
        SectionAnythingLoader(paper_pdf, mode="quick", api_key="sk-test-not-real", model="no-such-model").load()


def test_unknown_option_fails_early(paper_pdf):
    with pytest.raises(TypeError, match="max_usd_per_doc"):
        SectionAnythingLoader(paper_pdf, max_usd_per_doc=1.0)


def test_usage_is_refused(paper_pdf):
    """One Usage shared by every file would count each file's cost against the next file's cap."""
    from section_anything.llm import Usage

    with pytest.raises(TypeError, match="usage= counts one run"):
        SectionAnythingLoader(paper_pdf, usage=Usage())
    assert len(SectionAnythingLoader(paper_pdf, usage=None).load()) == 6  # None is the default: allowed


def test_api_key_never_reaches_documents(paper_pdf):
    key = "sk-test-not-real-0123456789"
    loader = SectionAnythingLoader(paper_pdf, api_key=key)  # free mode: the key is unused
    docs = loader.load()
    assert key not in repr(loader)
    assert all(key not in repr(d) for d in docs)


def test_real_pdf(real_pdf):
    docs = SectionAnythingLoader(real_pdf).load()
    assert len(docs) >= 5
    assert all(1 <= d.metadata["page_start"] <= d.metadata["page_end"] for d in docs)


def test_chunks_with_a_size_cap(paper_pdf):
    docs = SectionAnythingLoader(paper_pdf, chunk={"max_chars": 250, "min_chars": 0}).load()
    whole = SectionAnythingLoader(paper_pdf, include_heading=False).load()
    assert len(docs) > len(whole) and all(len(d.page_content) <= 250 for d in docs)
    scope = next(d for d in docs if d.metadata["heading_path"] == ["1 Introduction", "1.1 Scope"])
    assert scope.page_content.startswith("1 Introduction > 1.1 Scope\n\nSectioning splits")
    assert (scope.metadata["title"], scope.metadata["level"], scope.metadata["chunk_index"]) == ("Scope", 2, 0)
    assert set(scope.metadata) == (KEYS | {"chunk_index", "lead_in"}) - {"start", "end"}
    assert [d.metadata["chunk_index"] for d in docs if d.metadata["section_index"] == scope.metadata["section_index"]] == [0, 1]
    assert SectionAnythingLoader(paper_pdf, chunk=True).load()[2].page_content.startswith("1 Introduction > 1.1 Scope")


class _StubTree:
    """Records the options `chunk_records` passes to `chunks`; one section, one chunk."""

    sections = [{"title": "Intro", "number": "1", "level": 1, "flags": [], "page_start": 1, "page_end": 1}]
    mode, model, cost_usd = "free", None, 0.0

    def __init__(self):
        self.calls = []

    def chunks(self, **options):
        self.calls.append(options)
        return [Chunk("some text", ["1 Intro"], 0, 0, 1, 1)]


def test_lead_in_option_is_off_by_default_and_passed_only_when_on():
    tree = _StubTree()
    chunk_records(tree, True)
    chunk_records(tree, {"max_chars": 500, "lead_in": False})
    chunk_records(tree, {"lead_in": True})
    assert tree.calls == [{"prefix": True}, {"prefix": True, "max_chars": 500}, {"prefix": True, "lead_in": True}]
    assert chunk_records(tree, True)[0].metadata["lead_in"] == ""


def test_only_public_library_names():
    """The package imports only names that section-anything promises (docs/STABILITY.md), so a 1.x release of the
    library cannot break it by moving a private one."""
    import ast
    import inspect

    import section_anything
    from langchain_section_anything import _sections, document_loaders

    for module in (_sections, document_loaders):
        tree = ast.parse(inspect.getsource(module))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("section_anything"):
                assert node.module == "section_anything", node.module
                assert {a.name for a in node.names} <= set(section_anything.__all__)
            elif isinstance(node, ast.Import):
                assert all(a.name == "section_anything" or not a.name.startswith("section_anything.") for a in node.names)
            elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "section_anything":
                assert node.attr in section_anything.__all__, node.attr
