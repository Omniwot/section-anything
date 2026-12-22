"""Offline tests in Free mode (no model, no network) on PDFs generated at test time."""

from __future__ import annotations

import asyncio
import logging

import pytest
import section_anything
from haystack import Document, Pipeline
from haystack.components.retrievers.in_memory import InMemoryBM25Retriever
from haystack.components.writers import DocumentWriter
from haystack.core.serialization import component_from_dict, component_to_dict
from haystack.dataclasses import ByteStream
from haystack.document_stores.in_memory import InMemoryDocumentStore
from haystack.utils import Secret

from haystack_integrations.components.converters.section_anything import SectionAnythingConverter

TYPE = "haystack_integrations.components.converters.section_anything.converter.SectionAnythingConverter"
KEYS = {"file_path", "section_index", "title", "number", "level", "heading_path", "page_start", "page_end",
        "page_number", "heading_bbox", "heading_page", "start", "end", "flags", "document_title", "mode", "model",
        "document_cost_usd"}


def test_one_document_per_section(paper_pdf):
    docs = SectionAnythingConverter().run(sources=[paper_pdf])["documents"]
    assert all(isinstance(d, Document) for d in docs)
    assert [d.meta["heading_path"] for d in docs] == [
        "A Study of Sectioning", "1 Introduction", "1 Introduction > 1.1 Scope",
        "2 Methods", "2 Methods > 2.1 Data", "3 Results",
    ]
    scope = docs[2]
    assert set(scope.meta) == KEYS
    assert scope.meta["file_path"] == "paper.pdf"  # the file name; store_full_path=True keeps the path
    assert (scope.meta["number"], scope.meta["title"], scope.meta["level"]) == ("1.1", "Scope", 2)
    assert (scope.meta["page_start"], scope.meta["page_end"], scope.meta["page_number"]) == (1, 1, 1)
    x0, y0, x1, y1 = (float(v) for v in scope.meta["heading_bbox"].split(","))  # flat: "x0,y0,x1,y1"
    assert scope.meta["heading_page"] == 1 and x0 == 72.0 and x0 < x1 < 612 and 0 < y0 < y1 < 792
    assert docs[4].meta["page_number"] == 2 and docs[4].meta["heading_page"] == 2
    assert scope.meta["document_title"] == "A Study of Sectioning"
    assert (scope.meta["mode"], scope.meta["model"], scope.meta["document_cost_usd"]) == ("free", None, 0.0)
    assert docs[0].meta["flags"] == "doc_title" and scope.meta["flags"] == ""


def test_metadata_is_flat(paper_pdf):
    """Scalars only: every document store takes them, and `meta_fields_to_embed` reads them as plain text."""
    for doc in SectionAnythingConverter().run(sources=[paper_pdf])["documents"]:
        assert all(v is None or isinstance(v, str | int | float) for v in doc.meta.values()), doc.meta


def test_text_is_the_library_body_export(paper_pdf):
    """With headings, the Documents put together are exactly `section-anything --body`."""
    docs = SectionAnythingConverter().run(sources=[paper_pdf])["documents"]
    tree = section_anything.section(paper_pdf)
    assert "\n\n".join(d.content for d in docs) + "\n" == tree.to_markdown(body=True)
    assert docs[2].content.startswith("### 1.1 Scope\n\nSectioning splits a long document")
    for d, sec in zip(docs, tree.sections, strict=True):
        assert (d.meta["start"], d.meta["end"]) == (sec["start"], sec["end"])


def test_without_headings_skips_sections_with_no_text(paper_pdf):
    docs = SectionAnythingConverter(include_heading=False).run(sources=[paper_pdf])["documents"]
    assert [d.meta["title"] for d in docs] == ["Introduction", "Scope", "Data", "Results"]
    assert docs[0].content.startswith("Sectioning splits a long document")
    assert docs[2].meta["heading_path"] == "2 Methods > 2.1 Data"  # the skipped heading stays in the path
    assert all(d.content.strip() and "#" not in d.content for d in docs)


def test_bytestreams_paths_and_meta(paper_pdf, tmp_path):
    stream = ByteStream(data=paper_pdf.read_bytes(), meta={"file_path": "/uploads/report.pdf", "origin": "upload"})
    other = tmp_path / "copy.pdf"
    other.write_bytes(paper_pdf.read_bytes())
    docs = SectionAnythingConverter().run(
        sources=[stream, str(other)], meta=[{"team": "a", "title": "not a section key"}, {"team": "b"}])["documents"]
    assert len(docs) == 12
    first, second = docs[2], docs[8]
    assert (first.meta["file_path"], first.meta["origin"], first.meta["team"]) == ("report.pdf", "upload", "a")
    assert first.meta["title"] == "Scope"  # the section keys take precedence over the caller's meta
    assert (second.meta["file_path"], second.meta["team"]) == ("copy.pdf", "b")
    assert first.content == second.content
    full = SectionAnythingConverter(store_full_path=True).run(sources=[stream, other], meta={"team": "c"})["documents"]
    assert {d.meta["file_path"] for d in full} == {"/uploads/report.pdf", str(other)}
    assert {d.meta["team"] for d in full} == {"c"}


def test_unreadable_sources_are_skipped_with_a_warning(paper_pdf, tmp_path, caplog):
    text = tmp_path / "notes.txt"
    text.write_text("not a PDF")
    sources = [tmp_path / "missing.pdf", text, ByteStream(data=b"hello"), 42, paper_pdf]
    with caplog.at_level(logging.WARNING):
        docs = SectionAnythingConverter().run(sources=sources)["documents"]
    assert len(docs) == 6 and {d.meta["file_path"] for d in docs} == {"paper.pdf"}
    skipped = [r.getMessage() for r in caplog.records if "Skipping it" in r.getMessage()]
    assert len(skipped) == 4
    assert "missing.pdf" in skipped[0] and "notes.txt" in skipped[1] and "a ByteStream" in skipped[2]
    assert "unsupported source type int" in skipped[3]


def test_limits_skip_the_document(paper_pdf, caplog):
    with caplog.at_level(logging.WARNING):
        docs = SectionAnythingConverter(section_kwargs={"max_pages": 1}).run(sources=[paper_pdf])["documents"]
    assert docs == [] and any("the limit is 1" in r.getMessage() for r in caplog.records)


def test_configuration_errors_are_raised(paper_pdf):
    with pytest.raises(section_anything.ConfigError, match="needs an API key"):
        SectionAnythingConverter(mode="quick").run(sources=[paper_pdf])  # refused before any call
    with pytest.raises(section_anything.UnpricedModelError):
        SectionAnythingConverter(mode="quick", api_key=Secret.from_token("sk-test-not-real"),
                                 section_kwargs={"model": "no-such-model"}).run(sources=[paper_pdf])
    with pytest.raises(section_anything.ConfigError, match="unknown mode"):
        SectionAnythingConverter(mode="fast").run(sources=[paper_pdf])


def test_unknown_options_fail_early():
    with pytest.raises(TypeError, match="max_usd_per_doc"):
        SectionAnythingConverter(section_kwargs={"max_usd_per_doc": 1.0})
    with pytest.raises(TypeError, match="max_char"):
        SectionAnythingConverter(chunk={"max_char": 500})
    with pytest.raises(TypeError, match="chunk is True, False or a dict"):
        SectionAnythingConverter(chunk=500)
    with pytest.raises(ValueError, match="Secret"):
        SectionAnythingConverter(section_kwargs={"api_key": "sk-test-not-real"})


def test_usage_is_refused():
    """One Usage shared by every file would count each file's cost against the next file's cap."""
    from section_anything.llm import Usage

    with pytest.raises(TypeError, match="usage= counts one run"):
        SectionAnythingConverter(section_kwargs={"usage": Usage()})


def test_api_key_never_reaches_documents_or_pipeline_files(paper_pdf, monkeypatch):
    key = "sk-test-not-real-0123456789"
    token = SectionAnythingConverter(api_key=Secret.from_token(key))  # free mode: the key is unused
    docs = token.run(sources=[paper_pdf])["documents"]
    assert all(key not in repr(d) for d in docs)
    with pytest.raises(ValueError, match="Cannot serialize token-based secret"):
        token.to_dict()
    monkeypatch.setenv("SECTIONANY_TEST_KEY", key)
    env = SectionAnythingConverter(api_key=Secret.from_env_var("SECTIONANY_TEST_KEY"))
    assert key not in repr(env.to_dict()) and "SECTIONANY_TEST_KEY" in repr(env.to_dict())
    assert all(key not in repr(d) for d in env.run(sources=[paper_pdf])["documents"])


def test_serialization_round_trip():
    converter = SectionAnythingConverter("standard", include_heading=False, chunk={"max_chars": 800, "length": len},
                                         store_full_path=True, api_key=Secret.from_env_var("SECTIONANY_API_KEY"),
                                         section_kwargs={"max_usd": 0.2, "model": "gpt-6-luna"})
    data = component_to_dict(converter, "converter")
    assert data == {"type": TYPE, "init_parameters": {
        "mode": "standard", "include_heading": False, "chunk": {"max_chars": 800, "length": "builtins.len"},
        "store_full_path": True,
        "api_key": {"type": "env_var", "env_vars": ["SECTIONANY_API_KEY"], "strict": True},
        "section_kwargs": {"max_usd": 0.2, "model": "gpt-6-luna"},
    }}
    back = component_from_dict(SectionAnythingConverter, data, "converter")
    assert back.to_dict() == data and back.chunk["length"] is len
    assert component_to_dict(SectionAnythingConverter(), "c")["init_parameters"] == {
        "mode": "free", "include_heading": True, "chunk": False, "store_full_path": False, "api_key": None,
        "section_kwargs": {}}


def test_indexing_pipeline_and_yaml(paper_pdf):
    """The converter in a pipeline, saved and loaded as YAML: haystack_integrations is a trusted module."""
    store = InMemoryDocumentStore()
    indexing = Pipeline()
    indexing.add_component("converter", SectionAnythingConverter())
    indexing.add_component("writer", DocumentWriter(document_store=store))
    indexing.connect("converter.documents", "writer.documents")
    assert indexing.run({"converter": {"sources": [paper_pdf]}}) == {"writer": {"documents_written": 6}}
    hit = InMemoryBM25Retriever(document_store=store).run(query="data")["documents"][0]
    assert (hit.meta["heading_path"], hit.meta["page_start"]) == ("2 Methods > 2.1 Data", 2)
    loaded = Pipeline.loads(indexing.dumps())
    assert isinstance(loaded.get_component("converter"), SectionAnythingConverter)


def test_run_async_gives_the_same_documents(paper_pdf):
    converter = SectionAnythingConverter()
    assert converter.__haystack_supports_async__
    docs = asyncio.run(converter.run_async(sources=[paper_pdf], meta={"team": "a"}))["documents"]
    assert docs == converter.run(sources=[paper_pdf], meta={"team": "a"})["documents"]


def test_real_pdf(real_pdf):
    docs = SectionAnythingConverter().run(sources=[real_pdf])["documents"]
    assert len(docs) >= 5
    assert all(1 <= d.meta["page_start"] <= d.meta["page_end"] for d in docs)


def test_chunks_with_a_size_cap(paper_pdf):
    docs = SectionAnythingConverter(chunk={"max_chars": 250, "min_chars": 0}).run(sources=[paper_pdf])["documents"]
    whole = SectionAnythingConverter(include_heading=False).run(sources=[paper_pdf])["documents"]
    assert len(docs) > len(whole) and all(len(d.content) <= 250 for d in docs)
    scope = next(d for d in docs if d.meta["heading_path"] == "1 Introduction > 1.1 Scope")
    assert scope.content.startswith("1 Introduction > 1.1 Scope\n\nSectioning splits")
    assert (scope.meta["title"], scope.meta["level"], scope.meta["chunk_index"]) == ("Scope", 2, 0)
    assert set(scope.meta) == (KEYS | {"chunk_index", "lead_in"}) - {"start", "end"}
    assert [d.meta["chunk_index"] for d in docs if d.meta["section_index"] == scope.meta["section_index"]] == [0, 1]
    assert all(d.meta["lead_in"] == "" for d in docs)  # off by default


def test_lead_in_is_passed_through_and_off_by_default(steps_pdf):
    small = {"max_chars": 60, "min_chars": 0}

    def item_b(chunk):
        docs = SectionAnythingConverter(chunk=chunk).run(sources=[steps_pdf])["documents"]
        return next(d for d in docs if "(b) Store every sample" in d.content)

    on, off = item_b({**small, "lead_in": True}), item_b(small)
    assert on.meta["lead_in"] == "Apply the following changes to the method:"
    assert on.content == "2 Changes\n\nApply the following changes to the method:\n(b) Store every sample at four degrees or below."
    assert off.meta["lead_in"] == ""
    assert off.content == "2 Changes\n\n(b) Store every sample at four degrees or below."


def test_only_public_library_names():
    """The package imports only names that section-anything promises (docs/STABILITY.md), so a 1.x release of the
    library cannot break it by moving a private one."""
    import ast
    import inspect

    import section_anything
    from haystack_integrations.components.converters.section_anything import _sections, converter

    for module in (_sections, converter):
        tree = ast.parse(inspect.getsource(module))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("section_anything"):
                assert node.module == "section_anything", node.module
                assert {a.name for a in node.names} <= set(section_anything.__all__)
            elif isinstance(node, ast.Import):
                assert all(a.name == "section_anything" or not a.name.startswith("section_anything.") for a in node.names)
            elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "section_anything":
                assert node.attr in section_anything.__all__, node.attr
