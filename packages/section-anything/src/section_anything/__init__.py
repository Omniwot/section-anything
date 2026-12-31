"""Section Anything: find the sections of a PDF, with a cost/accuracy dial.

    >>> import section_anything
    >>> tree = section_anything.section("paper.pdf", mode="free")
    >>> print(tree.to_markdown())

What stays the same in every 1.x release, and what may change: docs/STABILITY.md in the repository.
Names load lazily, so importing the package is cheap.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

__version__ = "1.0.0"

_EXPORTS = {
    "section": "section_anything.api",
    "asection": "section_anything.api",
    "SectionTree": "section_anything.api",
    "AutoInfo": "section_anything.api",
    "Section": "section_anything.api",
    "HeadingBox": "section_anything.api",
    "Footnote": "section_anything.footnotes",
    "PossibleMiss": "section_anything.api",
    "TreeDict": "section_anything.api",
    "resolve_mode": "section_anything.api",
    "Reference": "section_anything.references",
    "find_references": "section_anything.references",
    "Lookup": "section_anything.lookup",
    "lookup_section": "section_anything.lookup",
    "SectionIndex": "section_anything.lookup",
    "section_numbers": "section_anything.lookup",
    "chunk_sections": "section_anything.chunking",
    "Chunk": "section_anything.chunking",
    "ReferencedSection": "section_anything.chunking",
    "section_many": "section_anything.batch",
    "asection_many": "section_anything.batch",
    "DocumentResult": "section_anything.batch",
    "write_guidance": "section_anything.guidance",
    "awrite_guidance": "section_anything.guidance",
    "Settings": "section_anything.config",
    "Price": "section_anything.config",
    "DEFAULT_PRICES": "section_anything.config",
    "extract_pdf": "section_anything.isolate",
    "check_pdf": "section_anything.isolate",
    "PdfInput": "section_anything.isolate",
    "Extraction": "section_anything.extract",
    "SectionAnythingError": "section_anything.errors",
    "ConfigError": "section_anything.errors",
    "UnpricedModelError": "section_anything.errors",
    "CostCapExceeded": "section_anything.errors",
    "LlmCallFailed": "section_anything.errors",
    "PdfError": "section_anything.errors",
    "PdfTooLarge": "section_anything.errors",
    "ExtractionTimeout": "section_anything.errors",
    "ExtractionFailed": "section_anything.errors",
    "Usage": "section_anything.llm",
    "heading_text": "section_anything.export",
    "markdown_heading": "section_anything.export",
}

__all__ = [
    "AutoInfo",
    "Chunk",
    "DEFAULT_PRICES",
    "ConfigError",
    "CostCapExceeded",
    "DocumentResult",
    "Extraction",
    "ExtractionFailed",
    "ExtractionTimeout",
    "Footnote",
    "HeadingBox",
    "LlmCallFailed",
    "Lookup",
    "PdfError",
    "PdfInput",
    "PdfTooLarge",
    "PossibleMiss",
    "Price",
    "Reference",
    "ReferencedSection",
    "Section",
    "SectionIndex",
    "SectionAnythingError",
    "SectionTree",
    "Settings",
    "TreeDict",
    "UnpricedModelError",
    "Usage",
    "__version__",
    "asection",
    "asection_many",
    "awrite_guidance",
    "check_pdf",
    "chunk_sections",
    "extract_pdf",
    "find_references",
    "heading_text",
    "lookup_section",
    "markdown_heading",
    "section_numbers",
    "resolve_mode",
    "section",
    "section_many",
    "write_guidance",
]

if TYPE_CHECKING:
    from section_anything.api import (
        AutoInfo,
        HeadingBox,
        PossibleMiss,
        Section,
        SectionTree,
        TreeDict,
        asection,
        resolve_mode,
        section,
    )
    from section_anything.batch import DocumentResult, asection_many, section_many
    from section_anything.chunking import Chunk, ReferencedSection, chunk_sections
    from section_anything.config import DEFAULT_PRICES, Price, Settings
    from section_anything.errors import (
        ConfigError,
        CostCapExceeded,
        ExtractionFailed,
        ExtractionTimeout,
        LlmCallFailed,
        PdfError,
        PdfTooLarge,
        SectionAnythingError,
        UnpricedModelError,
    )
    from section_anything.export import heading_text, markdown_heading
    from section_anything.extract import Extraction
    from section_anything.footnotes import Footnote
    from section_anything.guidance import awrite_guidance, write_guidance
    from section_anything.isolate import PdfInput, check_pdf, extract_pdf
    from section_anything.llm import Usage
    from section_anything.references import Reference, find_references


def __getattr__(name: str) -> Any:
    module = _EXPORTS.get(name)
    if module is None:
        raise AttributeError(f"module 'section_anything' has no attribute {name!r}")
    value = getattr(import_module(module), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(__all__)
