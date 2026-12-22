"""Offline tests in Free mode (no model, no network) on a PDF generated at test time."""

from __future__ import annotations

import asyncio

import pytest
import section_anything
from llama_index.core import SimpleDirectoryReader
from llama_index.core.readers.base import BaseReader
from llama_index.core.schema import Document, MetadataMode, NodeRelationship
from llama_index.core.vector_stores.utils import node_to_metadata_dict

from llama_index.readers.section_anything import SectionAnythingReader
from section_anything.chunking import Chunk
from llama_index.readers.section_anything._sections import chunk_records

KEYS = {"file_path", "file_name", "section_index", "title", "number", "level", "heading_path", "page_start",
        "page_end", "heading_bbox", "heading_page", "start", "end", "flags", "document_title", "mode", "model", "document_cost_usd"}


def test_one_document_per_section(paper_pdf):
    reader = SectionAnythingReader()
    assert isinstance(reader, BaseReader)
    docs = reader.load_data(paper_pdf)
    assert all(isinstance(d, Document) for d in docs)
    assert [d.metadata["heading_path"] for d in docs] == [
        "A Study of Sectioning", "1 Introduction", "1 Introduction > 1.1 Scope",
        "2 Methods", "2 Methods > 2.1 Data", "3 Results",
    ]
    scope = docs[2]
    assert set(scope.metadata) == KEYS
    assert scope.metadata["file_path"] == str(paper_pdf) and scope.metadata["file_name"] == "paper.pdf"
    assert (scope.metadata["number"], scope.metadata["title"], scope.metadata["level"]) == ("1.1", "Scope", 2)
    assert (scope.metadata["page_start"], scope.metadata["page_end"]) == (1, 1)
    x0, y0, x1, y1 = (float(v) for v in scope.metadata["heading_bbox"].split(","))  # flat: "x0,y0,x1,y1"
    assert scope.metadata["heading_page"] == 1 and x0 == 72.0 and x0 < x1 < 612 and 0 < y0 < y1 < 792
    assert (scope.metadata["mode"], scope.metadata["model"], scope.metadata["document_cost_usd"]) == ("free", None, 0.0)
    assert docs[0].metadata["flags"] == "doc_title"
    assert scope.id_ == f"{paper_pdf}_part_2"


def test_metadata_is_flat_for_vector_stores(paper_pdf):
    for doc in SectionAnythingReader().load_data(paper_pdf):
        node_to_metadata_dict(doc, flat_metadata=True)  # raises on lists or dicts


def test_embeddings_see_the_heading_path_only(paper_pdf):
    scope = SectionAnythingReader().load_data(paper_pdf)[2]
    embed = scope.get_content(MetadataMode.EMBED)
    assert "heading_path: 1 Introduction > 1.1 Scope" in embed
    assert "page_start" not in embed and "file_path" not in embed and "mode:" not in embed
    llm = scope.get_content(MetadataMode.LLM)
    assert "page_start: 1" in llm and "file_name: paper.pdf" in llm and "section_index" not in llm


def test_text_is_the_library_body_export(paper_pdf):
    docs = SectionAnythingReader().load_data(paper_pdf)
    tree = section_anything.section(paper_pdf)
    assert "\n\n".join(d.text for d in docs) + "\n" == tree.to_markdown(body=True)
    assert docs[2].text.startswith("### 1.1 Scope\n\nSectioning splits a long document")


def test_relationships(paper_pdf):
    docs = SectionAnythingReader().load_data(paper_pdf)
    rel = NodeRelationship
    methods, data = docs[3], docs[4]
    assert data.relationships[rel.PARENT].node_id == methods.id_
    assert [c.node_id for c in methods.relationships[rel.CHILD]] == [data.id_]
    assert rel.PARENT not in methods.relationships  # top level; the title is not a parent
    assert data.relationships[rel.PREVIOUS].node_id == methods.id_
    assert methods.relationships[rel.NEXT].node_id == data.id_
    assert rel.PREVIOUS not in docs[0].relationships and rel.NEXT not in docs[-1].relationships
    plain = SectionAnythingReader(relationships=False).load_data(paper_pdf)
    assert all(not d.relationships for d in plain)


def test_without_headings_skips_sections_with_no_text(paper_pdf):
    docs = SectionAnythingReader(include_heading=False).load_data(paper_pdf)
    assert [d.metadata["title"] for d in docs] == ["Introduction", "Scope", "Data", "Results"]
    assert docs[2].metadata["heading_path"] == "2 Methods > 2.1 Data"
    assert NodeRelationship.PARENT not in docs[2].relationships  # its parent has no Document
    assert docs[1].relationships[NodeRelationship.PARENT].node_id == docs[0].id_


def test_simple_directory_reader(paper_pdf):
    reader = SectionAnythingReader()
    docs = SimpleDirectoryReader(input_files=[paper_pdf], file_extractor={".pdf": reader},
                                 filename_as_id=True).load_data()
    assert len(docs) == 6
    assert docs[2].metadata["heading_path"] == "1 Introduction > 1.1 Scope"
    assert "file_size" in docs[2].metadata  # SimpleDirectoryReader's own metadata is merged
    ids = {d.id_ for d in docs}  # filename_as_id keeps the ids, so the links still resolve
    assert all(d.relationships[NodeRelationship.PREVIOUS].node_id in ids for d in docs[1:])


def test_extra_info_and_async(paper_pdf):
    docs = asyncio.run(SectionAnythingReader().aload_data(paper_pdf, extra_info={"collection": "papers"}))
    assert len(docs) == 6 and all(d.metadata["collection"] == "papers" for d in docs)


def test_fsspec_filesystem(paper_pdf):
    from fsspec.implementations.memory import MemoryFileSystem

    fs = MemoryFileSystem()
    fs.pipe("/bucket/remote.pdf", paper_pdf.read_bytes())
    docs = SectionAnythingReader().load_data("/bucket/remote.pdf", fs=fs)
    assert len(docs) == 6 and docs[0].metadata["file_name"] == "remote.pdf"


def test_options_pass_through(paper_pdf):
    with pytest.raises(section_anything.PdfTooLarge):
        SectionAnythingReader(max_pages=1).load_data(paper_pdf)
    with pytest.raises(section_anything.ConfigError, match="needs an API key"):
        SectionAnythingReader(mode="quick").load_data(paper_pdf)  # refused before any call
    with pytest.raises(section_anything.UnpricedModelError):
        SectionAnythingReader(mode="quick", api_key="sk-test-not-real", model="no-such-model").load_data(paper_pdf)
    with pytest.raises(TypeError, match="max_usd_per_doc"):
        SectionAnythingReader(max_usd_per_doc=1.0)


def test_usage_is_refused(paper_pdf):
    """One Usage shared by every file would count each file's cost against the next file's cap."""
    from section_anything.llm import Usage

    with pytest.raises(TypeError, match="usage= counts one run"):
        SectionAnythingReader(usage=Usage())
    assert len(SectionAnythingReader(usage=None).load_data(paper_pdf)) == 6  # None is the default: allowed


def test_api_key_never_reaches_documents(paper_pdf):
    key = "sk-test-not-real-0123456789"
    reader = SectionAnythingReader(api_key=key)  # free mode: the key is unused
    docs = reader.load_data(paper_pdf)
    assert key not in repr(reader)
    assert all(key not in d.model_dump_json() for d in docs)


def test_real_pdf(real_pdf):
    docs = SectionAnythingReader().load_data(real_pdf)
    assert len(docs) >= 5
    assert all(1 <= d.metadata["page_start"] <= d.metadata["page_end"] for d in docs)


def test_chunks_with_a_size_cap(paper_pdf):
    docs = SectionAnythingReader(chunk={"max_chars": 250, "min_chars": 0}).load_data(paper_pdf)
    whole = SectionAnythingReader(include_heading=False).load_data(paper_pdf)
    assert len(docs) > len(whole) and all(len(d.text) <= 250 for d in docs)
    scope = next(d for d in docs if d.metadata["heading_path"] == "1 Introduction > 1.1 Scope")
    assert scope.text.startswith("1 Introduction > 1.1 Scope\n\nSectioning splits")
    assert (scope.metadata["title"], scope.metadata["level"], scope.metadata["chunk_index"]) == ("Scope", 2, 0)
    assert set(scope.metadata) == (KEYS | {"chunk_index", "lead_in"}) - {"start", "end"}
    assert NodeRelationship.PARENT not in scope.relationships and NodeRelationship.NEXT in scope.relationships
    for doc in docs:
        node_to_metadata_dict(doc, flat_metadata=True)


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
    from llama_index.readers.section_anything import _sections, base

    for module in (_sections, base):
        tree = ast.parse(inspect.getsource(module))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("section_anything"):
                assert node.module == "section_anything", node.module
                assert {a.name for a in node.names} <= set(section_anything.__all__)
            elif isinstance(node, ast.Import):
                assert all(a.name == "section_anything" or not a.name.startswith("section_anything.") for a in node.names)
            elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "section_anything":
                assert node.attr in section_anything.__all__, node.attr
