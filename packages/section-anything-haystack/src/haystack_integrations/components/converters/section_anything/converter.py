"""Haystack converter: one `Document` per PDF section, found by Section Anything."""

# No `from __future__ import annotations` here: Haystack builds a component's input sockets from the
# annotations of `run`, so they stay real types.

import inspect
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import section_anything
from haystack import Document, component, default_from_dict, default_to_dict, logging
from haystack.components.converters.utils import normalize_metadata
from haystack.dataclasses import ByteStream
from haystack.utils import Secret, deserialize_callable, deserialize_secrets_inplace, serialize_callable
from section_anything import ConfigError, SectionAnythingError, SectionTree

from haystack_integrations.components.converters.section_anything._sections import (
    chunk_records,
    section_options,
    section_records,
)

logger = logging.getLogger(__name__)

CHUNK_OPTIONS = frozenset(inspect.signature(SectionTree.chunks).parameters) - {"self"}


@component
class SectionAnythingConverter:
    """
    Converts PDFs into one Document per section, found by Section Anything.

    A Document holds one section's text, from its heading to the next heading, reflowed into paragraphs with
    running headers and footers removed. Its metadata gives the heading path, level, numbering, title, pages and
    character span. The default mode, "free", runs locally with rules only (bookmarks, table of contents,
    typography and numbering), calls no model and costs nothing.

    Usage example:
    ```python
    from haystack_integrations.components.converters.section_anything import SectionAnythingConverter

    converter = SectionAnythingConverter()
    documents = converter.run(sources=["paper.pdf"])["documents"]
    print(documents[2].meta["heading_path"])  # 1 Introduction > 1.1 Scope
    ```
    """

    def __init__(
        self,
        mode: str = "free",
        *,
        include_heading: bool = True,
        chunk: bool | dict[str, Any] = False,
        store_full_path: bool = False,
        api_key: Secret | None = None,
        section_kwargs: dict[str, Any] | None = None,
    ) -> None:
        """
        Create a SectionAnythingConverter.

        :param mode:
            "free" (default: rules only, no model, $0), "quick" (a small model reviews candidate heading lines),
            "standard" (a model reads every line), "auto" (free, then quick when Free is unsure) or
            "local:<ollama model>". See the section-anything README for what each mode sends where.
        :param include_heading:
            Start each Document with its heading as a Markdown line ("## 3.1 Data"). With False, sections with
            no text of their own (a heading directly followed by a subheading) are skipped.
        :param chunk:
            Size-capped chunks instead of whole sections (`SectionTree.chunks`): True for its defaults (at most
            2,000 characters, sibling sections under 200 merged), or a dict of its options (`max_chars`,
            `min_chars`, `overlap_chars`, `length`, `prefix`, `lead_in`). Each Document's text then starts with
            the chunk's heading path ("3 Method > 3.1 Data") unless `prefix` is False, and its metadata adds
            `chunk_index` and `lead_in` (and has no `start` / `end`). `lead_in` is off by default; with True, a
            chunk that starts inside a list carries the line that introduces the list, in its `lead_in` metadata
            and, with `prefix`, in its text under the heading path.
        :param store_full_path:
            Keep each source's full path in the `file_path` metadata. By default only the file name is kept.
        :param api_key:
            The model provider's API key for the paid modes, as a Secret (for example
            `Secret.from_env_var("SECTIONANY_API_KEY")`), so that it is never written to a pipeline file. With
            None (the default), the library reads its own environment variables (`SECTIONANY_API_KEY`, or
            `OPENAI_API_KEY`, or `ANTHROPIC_API_KEY` for Claude models). Free mode needs no key.
        :param section_kwargs:
            Other options for `section_anything.section`: `model`, `base_url`, `provider`, `max_usd` (the
            per-document cost cap), `prices`, `over_budget`, `max_pages`, `extract_timeout`, `progress`,
            `settings`. Anything not given falls back to the `SECTIONANY_*` environment variables.
            With `separate_footnotes=True` (experimental; the source is a Docling document saved as JSON, and
            the section-anything release must have the option), the notes are not in the section or chunk
            text; the documents' meta does not carry them (they are only in the tree's own `footnotes`).
        """
        self.mode = mode
        self.include_heading = include_heading
        self.chunk = _chunk_options(chunk)
        self.store_full_path = store_full_path
        self.api_key = api_key
        self.section_kwargs = _section_kwargs(section_kwargs)

    def to_dict(self) -> dict[str, Any]:
        """
        Serializes the component to a dictionary.

        :returns:
            Dictionary with serialized data.
        """
        chunk = self.chunk
        if isinstance(chunk, dict) and callable(chunk.get("length")):
            chunk = {**chunk, "length": serialize_callable(chunk["length"])}
        return default_to_dict(
            self,
            mode=self.mode,
            include_heading=self.include_heading,
            chunk=chunk,
            store_full_path=self.store_full_path,
            api_key=self.api_key.to_dict() if self.api_key is not None else None,
            section_kwargs=self.section_kwargs,
        )

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "SectionAnythingConverter":
        """
        Deserializes the component from a dictionary.

        :param data:
            Dictionary to deserialize from.
        :returns:
            Deserialized component.
        """
        params = dict(data.get("init_parameters", {}))
        deserialize_secrets_inplace(params, keys=["api_key"])
        chunk = params.get("chunk")
        if isinstance(chunk, dict) and isinstance(chunk.get("length"), str):
            params["chunk"] = {**chunk, "length": deserialize_callable(chunk["length"])}
        return default_from_dict(cls, {**data, "init_parameters": params})

    @component.output_types(documents=list[Document])
    def run(
        self,
        sources: list[str | Path | ByteStream],
        meta: dict[str, Any] | list[dict[str, Any]] | None = None,
    ) -> dict[str, list[Document]]:
        """
        Section each PDF and return its sections (or chunks) as Documents, in reading order.

        A source that cannot be sectioned (not a PDF, damaged, over a size cap, no text layer, a failed model
        call) is skipped with a warning, as Haystack's other converters do. A configuration error (unknown mode,
        no API key, a model with no price) is raised, since it would fail every source the same way.

        :param sources:
            PDF file paths or ByteStream objects.
        :param meta:
            Metadata to add to the Documents: one dictionary for all sources, or a list with one dictionary per
            source. A ByteStream's own metadata is kept as well. The section keys take precedence over both.
        :returns:
            A dictionary with the following key:
            - `documents`: one Document per section (or chunk) of each source, in reading order.
        """
        options = self._options()
        documents: list[Document] = []
        for source, pdf, source_meta in self._sources(sources, meta):
            try:
                tree = section_anything.section(pdf, self.mode, **options)
            except ConfigError:
                raise  # about the setup, not the document: it would fail every source the same way
            except SectionAnythingError as exc:
                _skip(source, exc)
                continue
            documents.extend(self._documents(tree, source_meta))
        return {"documents": documents}

    @component.output_types(documents=list[Document])
    async def run_async(
        self,
        sources: list[str | Path | ByteStream],
        meta: dict[str, Any] | list[dict[str, Any]] | None = None,
    ) -> dict[str, list[Document]]:
        """
        Asynchronously section each PDF: the same Documents as `run`, through `section_anything.asection`.

        :param sources:
            PDF file paths or ByteStream objects.
        :param meta:
            Metadata to add to the Documents: one dictionary for all sources, or a list with one dictionary per
            source. A ByteStream's own metadata is kept as well. The section keys take precedence over both.
        :returns:
            A dictionary with the following key:
            - `documents`: one Document per section (or chunk) of each source, in reading order.
        """
        options = self._options()
        documents: list[Document] = []
        for source, pdf, source_meta in self._sources(sources, meta):
            try:
                tree = await section_anything.asection(pdf, self.mode, **options)
            except ConfigError:
                raise
            except SectionAnythingError as exc:
                _skip(source, exc)
                continue
            documents.extend(self._documents(tree, source_meta))
        return {"documents": documents}

    def _options(self) -> dict[str, Any]:
        """Options for `section_anything.section`, with the API key resolved for this run only (never stored)."""
        options = dict(self.section_kwargs)
        key = self.api_key.resolve_value() if self.api_key is not None else None
        if key:
            options["api_key"] = key
        return options

    def _sources(
        self, sources: list[str | Path | ByteStream], meta: dict[str, Any] | list[dict[str, Any]] | None
    ) -> Iterator[tuple[Any, Any, dict[str, Any]]]:
        """Each readable source as (source, PDF for the library, metadata: the ByteStream's or the path's, then
        `meta`). A path goes to the library as it is; a ByteStream's bytes go through the same caps."""
        for source, extra in zip(sources, normalize_metadata(meta, sources_count=len(sources)), strict=True):
            if isinstance(source, ByteStream):
                pdf, base = source.data, dict(source.meta)
            elif isinstance(source, str | os.PathLike):
                pdf, base = source, {"file_path": os.fspath(source)}
            else:
                logger.warning("Could not read {source}. Skipping it. Error: {error}", source=source,
                               error=f"unsupported source type {type(source).__name__}")
                continue
            if not self.store_full_path and base.get("file_path"):
                base["file_path"] = os.path.basename(os.fspath(base["file_path"]))
            yield source, pdf, {**base, **extra}

    def _documents(self, tree: SectionTree, source_meta: dict[str, Any]) -> list[Document]:
        records = chunk_records(tree, self.chunk) if self.chunk else section_records(tree, self.include_heading)
        return [Document(content=rec.text, meta={**source_meta, **_flat(rec.metadata)}) for rec in records]


def _flat(meta: dict[str, Any]) -> dict[str, Any]:
    """Scalar metadata (str, int, float or None), which every document store accepts and which an embedder's
    `meta_fields_to_embed` reads as plain text: the heading path joined with " > ", the flags with ", ", and the
    heading's box as "x0,y0,x1,y1" (PDF points from the page's bottom-left corner) with its page in
    `heading_page`. `page_number` repeats `page_start` under the key Haystack's splitters use."""
    out = dict(meta)
    out["heading_path"] = " > ".join(out["heading_path"])
    out["flags"] = ", ".join(out["flags"])
    box = out["heading_bbox"]
    out["heading_bbox"] = ",".join(str(box[k]) for k in ("x0", "y0", "x1", "y1")) if box else None
    out["heading_page"] = box["page"] if box else None
    out["page_number"] = out["page_start"]
    return out


def _skip(source: Any, exc: SectionAnythingError) -> None:
    """Log a source that could not be sectioned. The library's messages never quote document text."""
    name = source.meta.get("file_path", "a ByteStream") if isinstance(source, ByteStream) else os.fspath(source)
    logger.warning("Could not section {source}. Skipping it. Error: {error}", source=name, error=exc)


def _chunk_options(chunk: bool | dict[str, Any]) -> bool | dict[str, Any]:
    """`chunk`, with a dict's names checked against `SectionTree.chunks`, so that a typo fails here, not after
    a PDF has been read (or paid for)."""
    if isinstance(chunk, bool):
        return chunk
    if not isinstance(chunk, dict):
        raise TypeError(f"chunk is True, False or a dict of SectionTree.chunks options, not {type(chunk).__name__}")
    unknown = sorted(set(chunk) - CHUNK_OPTIONS)
    if unknown:
        raise TypeError(f"unknown chunk option(s) {', '.join(unknown)}; "
                        f"SectionTree.chunks accepts {', '.join(sorted(CHUNK_OPTIONS))}")
    return dict(chunk)


def _section_kwargs(kwargs: dict[str, Any] | None) -> dict[str, Any]:
    """`section_kwargs`, with its names checked against `section_anything.section`'s options. The API key goes
    in `api_key` (a Secret), so that it stays out of pipeline files."""
    options = section_options(dict(kwargs or {}))
    if "api_key" in options:
        raise ValueError("pass the API key as api_key=Secret.from_env_var(...), not in section_kwargs, "
                         "so that it is never written to a pipeline file")
    return options
