"""Public API: `section(pdf, mode)` -> `SectionTree`. `pdf` is a path, or the PDF itself as bytes
or a binary file-like object.

Modes, cheapest first:

- ``free``: no model. PDF bookmarks or the printed table of contents as the outline, then
  typography and numbering rules. Nothing leaves the machine.
- ``quick``: the rules propose candidate heading lines; a small model keeps the real ones and
  sets their levels. Sends only the candidate lines (plus a short peek at the next line).
- ``standard``: a model reads every line, with font hints, and marks where sections start and
  end. Sends the document text.
- ``local:<model>``: quick, answered by a local Ollama model. Free; nothing leaves the machine.
- ``auto``: free first, then quick only when Free is unsure of its headings (fewer than three, or
  their mean ``confidence`` below ``Settings.auto_threshold``). Most documents cost nothing.

Costs: a cloud model with no known price is refused before anything is read. Before a paid mode
runs, its estimated cost is checked against the per-document cap (`max_usd`); a run over the cap
is downgraded (standard -> quick -> free; an explicit `model` stays with the run) or refused
(``over_budget="fail"``). While it runs, the cap is checked before every call: the prompt is counted at
a little more than one token per byte of text plus an allowance for the answer format (for Claude
models on Anthropic's own API the library may ask Anthropic's free token-count endpoint for the real
size of a call that fits at that count), and the call's output is limited to what the remaining budget can pay for; a call that
cannot fit is not made.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import importlib.util
import json
import logging
import math
import os
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, NotRequired

from typing_extensions import TypedDict  # pydantic needs typing_extensions' TypedDict before Python 3.12

from section_anything.config import ANTHROPIC_EXTRA, BROWSER_PREFIX, LOCAL_PREFIX, Price, Settings
from section_anything.errors import (
    ConfigError,
    CostCapExceeded,
    PdfError,
    UnpricedModelError,
    limit_hint,
    too_many_pages,
    too_much_text,
)
from section_anything.export import escape_heading_mark, heading_boxes, heading_text, markdown_hashes, section_parts
from section_anything.extract import Extraction, page_labels
from section_anything.footnotes import Footnote
from section_anything.isolate import PdfInput, extract_pdf
from section_anything.llm import Usage
from section_anything.model_call import ModelCall, is_async
from section_anything.references import Reference

if TYPE_CHECKING:
    from docling_core.types.doc import DoclingDocument

    from section_anything.chunking import Chunk
    from section_anything.footnotes import Separated
    from section_anything.lookup import Lookup
    from section_anything.references import Review

logger = logging.getLogger(__name__)

MODES = ("free", "quick", "standard", "local", "auto")
STRATEGY = {"free": "rules", "quick": "llm_review", "standard": "llm_text", "local": "llm_review"}
DOWNGRADE = {"standard": "quick", "quick": "free", "local": None, "free": None}
SECTION_KEYS = ("number", "title", "level", "page_start", "page_end", "start", "end", "flags", "confidence")
LINK_KEYS = ("parent", "heading_path")  # derived from the levels by `SectionTree`
BOX_KEYS = ("heading_bbox", "page_start_label", "page_end_label")  # derived from the extraction by `SectionTree`
# Keys of a section and of the result that came with page labels (after 0.1.31). `NotRequired`, so that JSON
# written before them still fits `SectionTree.json_schema()`; the MCP server leaves them out.
LABEL_KEYS = frozenset({"page_start_label", "page_end_label", "page_labels", "page_labels_from"})

Progress = Callable[[float, str], None]
NOTES_NEED_DOCLING = ("separate_footnotes works on a Docling document as the input (its items labelled footnote); "
                      "with a PDF as the input it changes nothing: notes stay in the text")


class HeadingBox(TypedDict):
    """Where a section's heading is printed: its page and box in PDF points from the page's
    bottom-left corner (the union box of a heading that wraps onto several lines)."""

    page: int  # 1-based physical page
    x0: float
    y0: float
    x1: float
    y1: float


class Section(TypedDict):
    """One section of `SectionTree.sections`, in reading order."""

    number: str  # numbering as printed ("2.3", "Chapter 4") or ""
    title: str
    level: int  # 1 = top level
    page_start: int | None  # 1-based physical pages; None when the input has no pages (`SectionTree`)
    page_end: int | None
    start: int  # character range of the section's own text in `SectionTree.text`
    end: int
    flags: list[str]
    confidence: float | None  # Free only: 0-1, how much of Free's evidence backs this heading; else None
    parent: int | None  # index of the nearest enclosing section, or None
    heading_path: list[str]  # headings from the outermost enclosing section down to this one
    heading_bbox: HeadingBox | None  # None: no printed heading (front matter, a model-written title) or no geometry
    # The next two are in every result since they were added; JSON written by 0.1.31 has neither
    page_start_label: NotRequired[str | None]  # the page's label ("iv", "A-3", "12": `SectionTree.page_labels`), or None
    page_end_label: NotRequired[str | None]
    text: NotRequired[str]  # only from `to_dict(text=True)`: text[start:end]
    # Only with `separate_footnotes=True` on a Docling document: the notes whose referring text is in this section
    footnotes: NotRequired[list[Footnote]]


class AutoInfo(TypedDict):
    """Mode "auto": which mode ran and why."""

    path: str  # "free", or "quick" when Free was unsure (or what a downgrade left)
    reason: str
    confidence: float  # Free's document confidence: mean heading confidence, 0 with under three headings
    threshold: float


class PossibleMiss(TypedDict):
    """A line with heading evidence that the result does not have as a heading (`possible_misses`)."""

    page: int | None  # None: a contents entry that names no page and was not found
    text: str
    evidence: list[str]
    score: float  # 0-1, for ranking


class TreeDict(TypedDict):
    """What `SectionTree.to_dict()` returns and `to_json()` writes."""

    section_anything: str  # library version
    mode: str  # after any downgrade
    model: str | None
    pages: int  # 0 when the input has no pages (a Docling document made from Word, HTML, Markdown, ...)
    sections: list[Section]
    flagged: int
    calls: int
    input_tokens: int
    output_tokens: int
    cost_usd: float
    seconds: float
    downgraded: list[str]
    auto: NotRequired[AutoInfo]  # only from mode "auto"
    usage: dict[str, Any]
    possible_misses: list[PossibleMiss]
    warnings: list[str]  # what the run could not read, in plain words; empty when there is nothing to say
    # In every result since they were added; JSON written by 0.1.31 has neither
    page_labels: NotRequired[list[str | None]]  # per physical page: its label or None; empty when no page has one
    page_labels_from: NotRequired[str | None]  # "pdf" (the PDF's own table) or None
    references: NotRequired[list[Reference]]  # only from `to_dict(references=True)`


def link_sections(sections: list[dict]) -> None:
    """Set each section's `parent` (index of the nearest enclosing section, or None) and
    `heading_path` (headings from the outermost enclosing section down to this one, as
    "number title"). The document title (flag ``doc_title``) and front matter are outside the
    hierarchy: the title's path is the title alone, front matter's is empty, and neither is a
    parent. The LangChain and LlamaIndex loaders' `heading_path` follows the same rule."""
    open_: list[tuple[int, int]] = []  # (level, index) of the sections enclosing the next one
    for k, sec in enumerate(sections):
        flags = sec.get("flags") or []
        if "front_matter" in flags or "doc_title" in flags:
            sec["parent"] = None
            sec["heading_path"] = [heading_text(sec)] if "doc_title" in flags else []
            continue
        level = int(sec.get("level") or 1)
        open_ = [p for p in open_ if p[0] < level]
        parent = open_[-1][1] if open_ else None
        sec["parent"] = parent
        sec["heading_path"] = [*(sections[parent]["heading_path"] if parent is not None else []), heading_text(sec)]
        open_.append((level, k))


def resolve_mode(mode: str, settings: Settings, model: str | None = None) -> tuple[str, str | None]:
    """'free' | 'quick' | 'standard' | 'auto' | 'local:<ollama model>' -> (mode, model id or None).

    `model` replaces the configured model of a quick, standard or auto run, or names the local model."""
    m = (mode or "free").strip()
    if m == "local" or m.startswith("local:"):
        tag = m.partition(":")[2].strip() or (model or "").strip() or settings.local_model.strip()
        if not tag:
            raise ConfigError("local mode needs a model: mode='local:<ollama model>' or SECTIONANY_LOCAL_MODEL")
        return "local", LOCAL_PREFIX + tag
    if m == "free":
        return "free", None
    if m in ("quick", "auto"):
        return m, model or settings.quick_model
    if m == "standard":
        return "standard", model or settings.standard_model
    raise ConfigError(f"unknown mode {m!r}: use free, quick, standard, auto or local:<ollama model>")


def _require_price(mode: str, model: str | None, settings: Settings) -> Price | None:
    if model is None:
        return None
    price = settings.price_for(model)
    if price is None:
        raise UnpricedModelError(
            f"no price for model {model!r}: pass prices={{{model!r}: {{'input': ..., 'output': ...}}}} "
            "(USD per 1M tokens) or set SECTIONANY_PRICES, so the per-document cost cap can be enforced"
        )
    if mode in ("quick", "standard", "auto"):
        _require_provider(mode, model, settings)
    return price


def _require_provider(mode: str, model: str, settings: Settings) -> None:
    """A cloud model's client can be built: its key (and, for Claude, the anthropic extra) is there. Nothing is
    needed for the user's own function (`model_call`)."""
    if settings._model_call is not None:
        return
    if settings.provider_for(model) == "anthropic":
        if importlib.util.find_spec("anthropic") is None:
            raise ConfigError(ANTHROPIC_EXTRA)
        if settings.api_key_for(model) is None:
            raise ConfigError(f"{mode} mode with {model!r} needs an Anthropic API key: set ANTHROPIC_API_KEY "
                              "or SECTIONANY_API_KEY, or pass api_key=")
    elif settings.api_key_for(model) is None:
        raise ConfigError(f"{mode} mode needs an API key: set SECTIONANY_API_KEY or pass api_key=")


@dataclass
class SectionTree:
    """The sections of one document, in reading order.

    `sections` holds one dict per section (`Section`) with number, title, level (1 = top),
    page_start, page_end, start and end (character offsets into `text`), flags (for example
    ``doc_title``, ``front_matter``, ``start_marker_fuzzy``, ``from_contents``), confidence (Free
    only), parent, heading_path and heading_bbox (where the heading is printed: `HeadingBox`, or
    None). `auto` says which mode a mode "auto" run took and why.
    `possible_misses` lists, best first, the lines with heading evidence that are not headings of
    the result (`PossibleMiss`), and the contents entries the contents check could not find.
    `warnings` says, in plain words, what the run could not read: for example "no readable text on
    3 of 40 pages (pages 2, 17-18)" for blank, image-only or scanned pages among pages with text,
    or that the PDF has more bookmarks than are read; and, when no heading is found in a PDF, that
    there are no sections and the text is in `text`.
    Each is also logged as a warning (the last one when the run ends).

    `page_labels` gives each physical page's label (`page_labels[0]` is page 1's; None for a page without one; empty when
    no page has one) and `page_labels_from` where they are from: "pdf", the PDF's own label table, which a PDF viewer shows,
    or None. A page without a label never gets its physical number instead. Each section and chunk has the labels of its
    own pages.

    `separate_footnotes` is True when the tree was made with ``separate_footnotes=True`` from a
    Docling document. Then the notes (the items Docling labels ``footnote``: page footnotes and the
    notes of tables and pictures) are left out of the text that `chunks()`, `to_markdown(body=True)`
    and the exports use, so a sentence that runs over a page break reads whole, and each section
    has `footnotes`: the notes whose referring text is in that section (`Footnote`: `text`, `page`,
    `marker` and `found_by`), each note in one section only. `text`, `start`, `end` and the
    sections themselves do not change. Only Docling's labels count: a note that Docling did not
    label ``footnote`` stays in the text, and text that Docling wrongly labels ``footnote`` (body
    text, a definition, a licence line) is taken out of the text and listed as a note.

    A Docling document without pages (one that Docling made from a Word, HTML, Markdown, AsciiDoc
    or plain-text file, whose items carry no page numbers) is read from Docling's body layer only:
    what Docling keeps outside it (a Word file's headers, footers, comments, hidden text, footnotes
    and endnotes; a web page's title and the text its HTML reader sets apart before the first
    heading) is in no output; page furniture that Docling keeps in the body (a site's navigation or
    sidebar, a footer that holds a heading) is read like any other text. `warnings` gives the number
    of footnotes and endnotes, and of words before the first heading, left out this way. In `free`
    mode its sections are the headings Docling labels, a contents list's own heading aside (the
    model modes choose their own); text before the first heading is a front-matter section, however
    short, and when no heading is found (also when the only headings are contents lists' own) the
    whole text is one, which `warnings` says. It has no page numbers or
    boxes to give, and none is made up: `pages` is 0; each section's `page_start`, `page_end` and
    `heading_bbox`, each chunk's page fields, each reference's, footnote's and possible miss's
    `page` are None; the Unstructured export has no ``page_number`` or ``coordinates``, the Docling
    export no provenance; and `warnings` says so."""

    sections: list[Section]
    mode: str
    model: str | None
    pages: int
    usage: dict
    seconds: float
    downgraded: list[str] = field(default_factory=list)
    extraction: Extraction | None = field(default=None, repr=False)
    resolved: list[dict] = field(default_factory=list, repr=False)  # full pipeline output
    auto: AutoInfo | None = None
    possible_misses: list[PossibleMiss] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    separate_footnotes: bool = False
    page_labels: list[str | None] = field(default_factory=list, repr=False)
    page_labels_from: str | None = None
    _references: list[Reference] | None = field(default=None, init=False, repr=False, compare=False)
    _lookup_index: Any = field(default=None, init=False, repr=False, compare=False)
    _separated: Separated | None = field(default=None, init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self.extraction is not None and not self.page_labels and self._paged():
            self.page_labels, self.page_labels_from = page_labels(self.extraction)
        links = any(k not in s for s in self.sections for k in LINK_KEYS)
        boxes = any(k not in s for s in self.sections for k in BOX_KEYS)
        if links or boxes:
            self.sections = [dict(s) for s in self.sections]  # type: ignore[misc]
        if links:
            link_sections(self.sections)  # type: ignore[arg-type]
        if boxes:
            found = self._heading_boxes()
            for sec, box in zip(self.sections, found, strict=True):
                sec.setdefault("heading_bbox", box)
                sec.setdefault("page_start_label", self._label(sec.get("page_start")))
                sec.setdefault("page_end_label", self._label(sec.get("page_end")))
        if self.separate_footnotes:
            notes = self._notes().notes
            self.sections = [{**s, "footnotes": [dict(n) for n in found]}  # type: ignore[misc]
                             for s, found in zip(self.sections, notes, strict=True)]

    def __setstate__(self, state: dict[str, Any]) -> None:
        """A tree pickled by an older release has no page labels."""
        self.__dict__.update(state)
        self.__dict__.setdefault("page_labels", [])
        self.__dict__.setdefault("page_labels_from", None)

    def _paged(self) -> bool:
        """The input has pages: False only for a Docling document without page provenance."""
        from section_anything.docling_input import has_pages

        return self.extraction is None or has_pages(self.extraction)

    def _has_lines(self) -> bool:
        return self.extraction is not None and len(self.resolved) == len(self.sections) > 0

    def _notes(self) -> Separated:
        """The notes set apart (`separate_footnotes`), computed once."""
        from section_anything.footnotes import Separated, separate

        if self._separated is None:
            if self.separate_footnotes and self._has_lines():
                from section_anything.structure import furniture_of, text_furniture_of

                assert self.extraction is not None
                ext = self.extraction
                self._separated = separate(ext, self.resolved, furniture_of(ext), text_furniture_of(ext))
            else:
                self._separated = Separated(notes=[[] for _ in self.sections], offsets=[[] for _ in self.sections])
        return self._separated

    def _text_furniture(self) -> set[int]:
        """The lines left out of the section bodies: the running headers and footers as the text
        exports see them (`structure.text_furniture_of`), and with `separate_footnotes` every note
        line."""
        from section_anything.structure import text_furniture_of

        assert self.extraction is not None
        furniture = text_furniture_of(self.extraction)
        return furniture | self._notes().skip if self.separate_footnotes else furniture

    def _section_parts(self) -> list[tuple[list[Any], list[Any]]]:
        """Each section's heading lines and body paragraphs with their lines (`export.section_parts`):
        what `section_bodies()` gives, for the callers that also need the lines (the chunks' own pages,
        the exports' boxes). The one place where the lines of the section text are chosen."""
        if self.extraction is None or not self.resolved:
            return []
        from section_anything.structure import returned_figures

        return section_parts(self.extraction, self.resolved, self._text_furniture(), returned_figures(self.extraction))

    def _heading_boxes(self) -> list[HeadingBox | None]:
        """Each heading's printed box from the extraction; all None for a tree built by hand or a
        document without pages."""
        if self.extraction is None or len(self.resolved) != len(self.sections) or not self._paged():
            return [None] * len(self.sections)
        from section_anything.structure import furniture_of

        return heading_boxes(self.extraction, self.resolved, furniture_of(self.extraction), set())  # type: ignore[return-value]

    def _label(self, page: int | None) -> str | None:
        """The label of a physical page, or None."""
        return self.page_labels[page - 1] if page is not None and 0 < page <= len(self.page_labels) else None

    @property
    def text(self) -> str:
        """The document text the character offsets refer to."""
        return self.extraction.text if self.extraction is not None else ""

    @property
    def cost_usd(self) -> float:
        return float(self.usage.get("cost_usd") or 0.0)

    def summary(self) -> dict:
        """Mode, model, size, calls, tokens and cost of the run (and `auto`, for mode "auto"). `sections` and
        `section_count` are both the number of sections (`section_count` is the name that cannot be taken for
        the list of `to_dict()`, which leaves it out)."""
        out = {
            "mode": self.mode,
            "model": self.model,
            "pages": self.pages,
            "sections": len(self.sections),
            "section_count": len(self.sections),
            "flagged": sum(bool(s["flags"]) for s in self.sections),
            "calls": self.usage.get("calls", 0),
            "input_tokens": self.usage.get("input_tokens", 0),
            "output_tokens": self.usage.get("output_tokens", 0),
            "cost_usd": self.cost_usd,
            "seconds": self.seconds,
            "downgraded": list(self.downgraded),
        }
        if self.auto is not None:
            out["auto"] = dict(self.auto)
        return out

    def section_bodies(self) -> list[list[str]]:
        """Each section's body as paragraphs, in the order of `sections`: the text that
        `to_markdown(body=True)`, `chunks()`, the exports, the MCP server and the integrations give,
        reflowed into paragraphs, with the heading lines and the running headers and footers left out
        (`text_furniture_of`). A table of a Docling document is one paragraph, a Markdown table (words when it
        has one row or one column, and in a few other cases). For a tree made with ``separate_footnotes=True`` the notes are left
        out too (they are in each section's `footnotes`). Empty for a tree with no extraction (one
        built by hand)."""
        return [[para.text for para in paras] for _head, paras in self._section_parts()]

    def to_markdown(self, body: bool = False) -> str:
        """Headings as Markdown: the document title (flag ``doc_title``) as '#', other headings
        as '#' x (level + 1), capped at six. With `body`, each heading is followed by its section's
        text reflowed into paragraphs. Without `body`, front matter is left out. For a Docling
        document without pages, a body paragraph that Markdown would read as a heading (up to three
        spaces, one to six "#", then a space, a tab or the line's end) gets a backslash before its
        first "#". With `separate_footnotes`,
        the notes are not in the paragraphs, and not printed: they are in each section's
        `footnotes` (`to_dict()`, `to_json()`)."""
        out: list[str] = []
        if body and self.extraction is not None and self.resolved:
            bodies = self.section_bodies()
            paged = self._paged()
            for sec, paras in zip(self.resolved, bodies, strict=True):
                if "front_matter" not in sec["flags"]:
                    out.append(f"{markdown_hashes(sec)} {heading_text(sec)}")
                out.extend(paras if paged else [escape_heading_mark(p) for p in paras])
            return "\n\n".join(out) + "\n"
        for sec in self.sections:
            if "front_matter" in sec["flags"]:
                continue
            out.append(f"{markdown_hashes(sec)} {heading_text(sec)}")
        return "\n".join(out) + ("\n" if out else "")

    def to_dict(self, text: bool = False, references: bool = False) -> TreeDict:
        """The run summary, usage and sections (`TreeDict`). With `text`, each section also
        carries `text`: ``self.text[start:end]``, its own text exactly as extracted, from its
        heading up to the next heading of any level (with `separate_footnotes`, notes included:
        the extracted text does not change). With `references`, the result also carries
        `references`: what `references()` returns."""
        from section_anything import __version__

        sections = [{**s, "text": self.text[s["start"]:s["end"]]} for s in self.sections] if text else self.sections
        summary = self.summary()
        summary.pop("section_count", None)  # `sections` below is the list itself (None: a subclass's summary())
        out: TreeDict = {"section_anything": __version__, **summary, "usage": self.usage,  # type: ignore[typeddict-item]
                         "sections": sections, "possible_misses": [dict(m) for m in self.possible_misses],
                         "warnings": list(self.warnings), "page_labels": list(self.page_labels),
                         "page_labels_from": self.page_labels_from}
        if references:
            out["references"] = [dict(r) for r in self.references()]  # type: ignore[misc]
        return out

    def to_json(self, indent: int | None = 2, text: bool = False, references: bool = False) -> str:
        return json.dumps(self.to_dict(text=text, references=references), ensure_ascii=False, indent=indent)

    def references(self, review: Review | None = None) -> list[Reference]:
        """The internal cross-references in the sections' text (`section_anything.find_references`),
        in reading order: "see Section 4.2", "Sections 3, 5 and 9", "paragraphs (a) to (c)", "this
        Part", each with the section it is in (`source`), its character range in that section's
        text (`start`, `end`), the matched words (`text`), its page, a `status` and its target.

        `status` is ``resolved`` (`targets`: one section; for a range every covered section, with
        the two ends in `range_start` and `range_end`; `partial` when the exact target is deeper
        than the tree and the link is to the nearest section that exists), ``ambiguous`` (several
        sections carry the number: `candidates`, never the first match), ``unresolved`` (with a
        `reason`) or ``external`` ("Section 3.1 of [RFC7230]": another document, never linked).
        Rules only, no model. Headings, contents lists and running headers and footers are not
        read. The result is computed once and kept; `review` (see `find_references`) is not kept."""
        from section_anything.references import tree_references

        if review is not None:
            return tree_references(self, review)
        if self._references is None:
            self._references = tree_references(self)
        return self._references

    def references_from(self, index: int) -> list[Reference]:
        """The references in section `index`'s text (outgoing), in reading order."""
        return [r for r in self.references() if r["source"] == index]

    def references_to(self, index: int) -> list[Reference]:
        """The resolved references that point at section `index` (incoming): as the target, or as
        a section a range covers."""
        return [r for r in self.references() if r["status"] == "resolved" and index in r["targets"]]

    def lookup(self, instruction: str, context: str | None = None, *,
               choose: Callable[[str, list[dict[str, Any]]], int | None] | None = None, limit: int = 15,
               strict: bool = False) -> Lookup:
        """The section an instruction refers to (`section_anything.lookup_section`): "Refer to section
        2.2.4.1(b) paragraph 3", "In chapter 2: see item 4", "Check the 'Storage conditions' section".
        Returns a `Lookup` (with `section_number` and `section_title`, the found section as the lookup sees it, a
        number recovered from the heading when the tree's is empty): `sections` (the section's index; several when ambiguous, none when nothing
        fits), `step` (what answered: ``exact``, ``parent``, ``context``, ``title``, ``choice``,
        ``fallback``, ``ambiguous`` or ``none``), the cited `number`, the `remainder` deeper than the
        stored section with its character span in the section's own text, and ranked `candidates`
        (up to `limit`). `context` is text that sets the scope but is not the citation. Rules only,
        no model call; `choose(instruction, candidates)` is an optional callable, called with the few
        candidates when the rules leave several and with every section when they find none, that
        returns a section index or None. `is_named_section` in the result says whether the section
        returned is the one the citation names itself or a nearby one (the stored parent of a number that
        is not stored), and in the second case `note` says so in words ("section 4.1.2 is not in the
        tree; nearest is 4.1", or "paragraph 2 of section 2.1 is not a section in the tree; section 2.1
        holds it" when only a part below a stored section is cited); ``strict=True`` then returns no
        section, with a `note` in the same words and the nearby sections first in `candidates`.
        The lookup table is built once and kept (rebuilt when the
        number of sections changes; do not edit `sections` in place between lookups)."""
        from section_anything.lookup import SectionIndex

        key = (len(self.sections), id(self.extraction))
        if self._lookup_index is None or self._lookup_index[0] != key:
            index = SectionIndex([{**s, "text": self.text[s["start"]:s["end"]]} for s in self.sections])
            self._lookup_index = (key, index)
        return self._lookup_index[1].lookup(instruction, context, choose=choose, limit=limit, strict=strict)

    def to_unstructured_elements(self, filename: str | os.PathLike[str] | None = None) -> list[dict[str, Any]]:
        """The sections as Unstructured element dicts (its JSON format), for its `chunk_by_title`.

        In reading order: a ``Title`` per heading (``category_depth`` 0 for the document title and
        level - 1 for the others, ``parent_id`` the enclosing heading's ``element_id``), then a
        ``NarrativeText`` per body paragraph (``parent_id`` its heading). Front matter has no
        ``Title`` and no ``parent_id``. Each element has ``page_number`` and, from the
        extraction, ``coordinates`` (PDF points, top-left origin, on its first page), except for a
        Docling document without pages; ids are Unstructured's own deterministic hash. `filename`
        sets ``filename`` (and ``file_directory``). Load with
        ``unstructured.staging.base.elements_from_dicts``; no extra package is needed to export.
        With `separate_footnotes`, the notes are not in the paragraphs and are left out (they are
        in each section's `footnotes`)."""
        from section_anything.interop import unstructured_elements

        return unstructured_elements(self, filename)

    def to_docling_document(self, filename: str | os.PathLike[str] | None = None) -> DoclingDocument:
        """The sections as a Docling `DoclingDocument`, for its `HybridChunker`.

        The document title (flag ``doc_title``) is a ``TitleItem``; every other heading a
        ``SectionHeaderItem`` at its level, under its enclosing heading; body paragraphs are
        ``TextItem``s under their heading (front matter's at the top level). Items carry
        provenance (page, box, character span) from the extraction, one per page a paragraph
        is on (none for a Docling document without pages). `filename` names the document and,
        when it is the PDF's path, sets ``origin`` with Docling's file hash. Needs the docling
        extra (``docling-core``). With `separate_footnotes`, the notes are not in the paragraphs
        and are left out (they are in each section's `footnotes`)."""
        from section_anything.interop import docling_document

        return docling_document(self, filename)

    def chunks(self, max_chars: int = 2000, min_chars: int = 200, *, overlap_chars: int = 0,
               length: Callable[[str], int] = len, prefix: bool = False, expand_references: int = 0,
               reference_chars: int = 500, lead_in: bool = False,
               repeat_table_header: bool = True) -> list[Chunk]:
        """Section-aware chunks with a size cap (`section_anything.chunk_sections`), in reading
        order. Each section's text is its body as `to_markdown(body=True)` prints it (reflowed
        into paragraphs, heading lines and running headers and footers removed); a section over
        `max_chars` is split on paragraph breaks, then sentence ends (a Markdown table between its
        rows), then cut; sibling sections
        under `min_chars` are merged; a heading with no body is one chunk of its own. Every
        `Chunk` has `text`, `heading_path`, `section_index`, `chunk_index`, `page_start` and
        `page_end` (the pages of the chunk's sections), `text_page_start` and `text_page_end` (the
        pages of the chunk's own text), `start` and `end` (that text's span in `self.text`), the pages' labels, and
        `prefixed_text` ("3 Safety > 3.2 Storage\n\n..."); with `prefix`, `text` is that. Sizes are
        in units of `length` (`len`; pass a token counter to cap by tokens).
        Off by default: with `expand_references` > 0, each chunk lists in `referenced` up to that many
        of the sections its text refers to (`references()`, resolved links only), each cut at
        `reference_chars` characters. With `lead_in=True` (off by default), a chunk that starts
        inside a list carries the line that introduces the list in `lead_in` (also in
        `prefixed_text`); by default `lead_in` is "" and `prefixed_text` is path and text alone.
        On by default: with `repeat_table_header`, a chunk that starts further down in a table starts with the
        rows at the top of the table that Docling marks as column headers (all of them) and the rule line.
        Nothing is repeated for a table without such rows, for one whose marked rows hold only a title in one
        cell over several columns, or for a header longer than a third of `max_chars` less `overlap_chars`.
        Chunks stay within `max_chars`, the header included. It is no text of that place, like the repeated
        overlap that can follow it: `start`, `end`, the pages, `lead_in` and `footnotes` leave it out.
        With `separate_footnotes`, the notes are not in the text, and each chunk lists in
        `footnotes` the notes whose referring text it holds: every note of every section is on
        one chunk, the one that holds the place where its marker is (or where Docling put it)."""
        from section_anything.chunking import _text_source, _TextSource, chunk_sections

        sources: list[_TextSource | None] | None = None  # where each section's text is printed, for the chunks' own pages
        notes = None
        if self.extraction is not None and self.resolved:
            parts = self._section_parts()
            secs, sources, bodies = [], [], []
            for sec, (head_lines, paras) in zip(self.sections, parts, strict=True):
                head = "" if "front_matter" in sec["flags"] else heading_text(sec)
                body = "\n\n".join(para.text for para in paras)  # as `section_bodies` gives them
                secs.append({**sec, "text": "\n".join(p for p in (head, body) if p)})
                sources.append(_text_source(head, head_lines, paras, headers=repeat_table_header))
                bodies.append(body)
            if self.separate_footnotes:
                apart = self._notes()
                notes = []
                for sec, body, found, offsets in zip(secs, bodies, apart.notes, apart.offsets, strict=True):
                    shift = len(sec["text"]) - len(body)  # the heading line before the body
                    notes.append([(shift + off, dict(n)) for off, n in zip(offsets, found, strict=True)])
        else:
            secs = [{**s, "text": self.text[s["start"]:s["end"]]} for s in self.sections]
        out = chunk_sections(secs, max_chars=max_chars, min_chars=min_chars, overlap_chars=overlap_chars,
                             length=length, prefix=prefix, expand_references=expand_references,
                             reference_chars=reference_chars,
                             references=self.references() if expand_references else None, lead_in=lead_in,
                             _sources=sources, footnotes=notes)
        if not self._paged():  # a document without pages: no chunk has a page (`start` and `end` stay)
            for c in out:
                c.page_start = c.page_end = c.text_page_start = c.text_page_end = None
        for c in out:
            c.text_page_start_label, c.text_page_end_label = self._label(c.text_page_start), self._label(c.text_page_end)
        return out

    @staticmethod
    def json_schema() -> dict:
        """JSON Schema of `to_dict()` / `to_json()` output, for tool definitions and validation."""
        from pydantic import TypeAdapter

        return TypeAdapter(TreeDict).json_schema()


def _public(sec: dict, paged: bool = True) -> dict:
    out = {k: (list(sec[k]) if k == "flags" else sec.get(k) if k == "confidence" else sec[k]) for k in SECTION_KEYS}
    if sec.get("title_from_text") is False and "front_matter" not in out["flags"]:
        out["flags"].append("generated_title")
    if not paged:  # a Docling document without pages: its one internal page is not a page of the document
        out["page_start"] = out["page_end"] = None
    return out


NO_PAGES = ("the Docling document has no page numbers (Docling made it from a format without pages, such as Word, "
            "HTML or Markdown): the sections, chunks and exports give no pages or boxes, the running header and "
            "footer rules are off, and only Docling's body layer is read")
NO_HEADING = ("no heading was found in this Docling document (as in a plain-text file, a web page without heading tags, "
              "or a Word file whose headings are bold paragraphs without heading styles): all of its text is one "
              "front-matter section")


def _notes_left_out(n: int) -> str:
    """The warning for a Docling document without pages whose footnotes and endnotes are outside its body layer."""
    if n == 1:
        return ("1 footnote or endnote that Docling keeps outside the document's body, without its marker, is left out "
                "(separate_footnotes cannot place it)")
    return (f"{n:,} footnotes or endnotes that Docling keeps outside the document's body, without their markers, are "
            "left out (separate_footnotes cannot place them)")


def _words_left_out(n: int) -> str:
    """The warning for a web page whose text before the first heading Docling puts outside its body layer."""
    if n == 1:
        return ("1 word before the first heading is outside Docling's body layer (its HTML reader sets such text apart "
                "by default, option infer_furniture) and is left out")
    return (f"{n:,} words before the first heading are outside Docling's body layer (its HTML reader sets such text "
            "apart by default, option infer_furniture) and are left out")


def _tables_as_words(odd: int, over_cap: int, paged: bool) -> list[str]:
    """The warnings for tables of a Docling document that are given as words instead of Markdown tables for a reason
    that their text does not show: `odd` with cells that have no usable place, `over_cap` for the character cap. With
    pages (`paged`), the rules for page numbers still read the rows of such a table one by one."""
    out = []
    lost = "; any row of numbers alone is left out, as a page number is" if paged else ""
    if odd:
        out.append(f"{odd:,} table{' has' if odd == 1 else 's have'} cells without a usable row or column number in the Docling "
                   f"document: {'its' if odd == 1 else 'their'} text is given as words, not as a Markdown table{lost}")
    if over_cap:
        out.append(f"{over_cap:,} table{' is' if over_cap == 1 else 's are'} given as words: with the bars of Markdown tables the "
                   f"text would be longer than the limit max_chars{lost}")
    return out


NO_SECTIONS = ("no heading was found in this document, so it has no sections and no chunks (and the Markdown is "
               "empty); its full text is still in tree.text")


def _run_warnings(warnings: list[str], resolved: list[dict], paged: bool) -> list[str]:
    """The run's `warnings` and the ones its sections call for: for a document without pages, `_unpaged_warnings`;
    for one with pages (a PDF) in which no heading was found, so that it has no sections at all, `NO_SECTIONS`."""
    if not paged:
        return warnings + _logged(_unpaged_warnings(resolved))
    return warnings + _logged([NO_SECTIONS]) if not resolved else warnings


def _unpaged_warnings(resolved: list[dict]) -> list[str]:
    """A Docling document without pages in which no heading was found: its whole text is one front-matter section.
    A document whose only headings are contents lists' own headings (no sections) gets this warning too."""
    return [NO_HEADING] if resolved and all("front_matter" in s["flags"] for s in resolved) else []


def _logged(warnings: list[str]) -> list[str]:
    """`warnings`, logged as every other warning of a run is."""
    for warning in warnings:
        logger.warning("%s", warning)
    return warnings


def _without_pages(misses: list[PossibleMiss]) -> list[PossibleMiss]:
    return [{**m, "page": None} for m in misses]  # type: ignore[typeddict-item]


def _page_list(pages: list[int], limit: int = 12) -> str:
    """Page numbers as ranges, "2, 17-18"; after `limit` ranges the rest is counted, not listed."""
    runs: list[list[int]] = []
    for n in pages:
        if runs and n == runs[-1][1] + 1:
            runs[-1][1] = n
        else:
            runs.append([n, n])
    shown = ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in runs[:limit])
    rest = sum(b - a + 1 for a, b in runs[limit:])
    return f"{shown} and {rest} more" if rest else shown


# Letters and digits. Most tables with columns of single ones, and most chart labels, stay under it.
STACKED_MIN = 150


def _stacked_pages(ext: Extraction) -> list[int]:
    """Pages with `STACKED_MIN` or more letters and digits that stand one over the other, each a line of its own: text
    printed sideways, or set from top to bottom. Counted in runs of four or more lines of one character, each at the same
    place across as the one before it and right above or below it. Signs are part of a run but do not count: a dotted rule
    or the pieces of a tall bracket are no text."""
    counts: dict[int, int] = {}
    run = kept = 0
    for a, b in zip(ext.lines, [*ext.lines[1:], None], strict=False):
        run += 1
        kept += a.text.isalnum()  # letters and digits of any script
        if b is not None and len(a.text) == 1 == len(b.text) and a.page == b.page:
            # The character's own width: the line's box also takes in a space printed after it, as in many table cells.
            width = max(a.words[3] - a.words[2] if len(a.words) >= 4 else a.x1 - a.x0, 1.0)
            if abs(a.x0 - b.x0) < 0.3 * width and 0 < abs(a.y0 - b.y0) < 1.5 * width:
                continue
        if run >= 4:
            counts[a.page] = counts.get(a.page, 0) + kept
        run = kept = 0
    return sorted(n for n, count in counts.items() if count >= STACKED_MIN)


def _extraction_warnings(ext: Extraction) -> list[str]:
    """What the extraction could not read, for `SectionTree.warnings`. Uses only what the extraction
    already records, so it costs one pass over the pages and one over the lines. Never quotes document text."""
    from section_anything.docling_input import hints_of

    hints = hints_of(ext)
    if hints is not None and hints.no_pages:
        out = [NO_PAGES]
        if hints.notes_left_out:
            out.append(_notes_left_out(hints.notes_left_out))
        if hints.intro_left_out:
            out.append(_words_left_out(hints.intro_left_out))
        return out + _tables_as_words(hints.odd_tables, hints.tables_over_cap, paged=False)
    out = [] if hints is None else _tables_as_words(hints.odd_tables, hints.tables_over_cap, paged=True)
    empty = [p.n for p in ext.pages if not p.has_text]
    if empty and len(empty) < len(ext.pages):
        out.append(
            f"no readable text on {len(empty)} of {len(ext.pages)} pages (page{'s' if len(empty) > 1 else ''} "
            f"{_page_list(empty)}): blank pages, images or scans (which need OCR first), or text stored in a way "
            "this library does not read; nothing on those pages is in the sections")
    stacked = [] if hints is not None and hints.lines_from_docling else _stacked_pages(ext)
    if stacked:
        out.append(
            f"text on {len(stacked)} of {len(ext.pages)} pages (page{'s' if len(stacked) > 1 else ''} "
            f"{_page_list(stacked)}) comes out as single letters, one per line: it is printed sideways, or set from top "
            "to bottom; words printed that way cannot be found, and some of the letters can be missing from the section "
            "bodies and the chunks")
    if ext.outline_cut:
        read, last = len(ext.outline), max((o.page for o in ext.outline), default=0)
        out.append(
            f"the PDF has more than {read:,} bookmarks and only the first {read:,} were read (up to page {last}): "
            "the pages after that have no bookmarks to go by, so sections there can be missing")
    return out


def _held(usd: float) -> str:
    """A reused `Usage`'s earlier spend, for the cap's messages: cents, or four places below a cent."""
    return f"${usd:.2f}" if usd >= 0.01 else f"${usd:.4f}"


def _public_usage(usage: object, private: Usage | None) -> Usage | None:
    """The `Usage` a run counts into: the public `usage=` argument, else the private `_usage` (`section_many`).
    Refuses anything that is not a `Usage`, and two different ones."""
    if usage is None:
        return private
    if not isinstance(usage, Usage):
        raise ConfigError(f"usage must be a section_anything.Usage, not {type(usage).__name__}")
    if private is not None and private is not usage:
        raise ConfigError("pass usage= or _usage=, not both")
    return usage


def _settings_for(settings: Settings | None, **overrides: Any) -> Settings:
    base = settings if settings is not None else Settings()
    prices = overrides.pop("prices", None)
    if prices is not None:
        overrides["prices"] = {m: Price.model_validate(p) for m, p in dict(prices).items()}
    return base.with_overrides(**overrides)


def _with_model_call(s: Settings, call: object, mode: str, named: str | None, **own: object) -> Settings:
    """A copy of `s` whose model calls go to the user's function `call` (`section`'s `model_call`). `named`: the
    `model=` argument; `own`: the arguments that are for the built-in providers only. Refuses what would leave the
    function unused, or the cost cap without the right price."""
    if not callable(call):
        raise ConfigError(f"model_call must be a function that takes the prompt and returns text, not {type(call).__name__}")
    if is_async(call):
        raise ConfigError("model_call must be a plain function, not an async one: wrap it, for example "
                          "model_call=lambda prompt: asyncio.run(ask(prompt))")
    extra = [f"{name}=" for name, value in own.items() if value is not None]
    if extra:
        raise ConfigError(f"model_call= takes the place of the built-in providers, so {', '.join(extra)} would do nothing: "
                          "leave it out")
    if mode == "local":
        raise ConfigError("model_call= works in quick, standard and auto; local mode is answered by Ollama")
    if mode != "free":
        name = (named or "").strip()
        if not name:
            raise ConfigError("model_call= needs model= too: the name of the model your function calls, whose price "
                              "(prices=, or the built-in list) the per-document cost cap is worked out with")
        if name.startswith((LOCAL_PREFIX, BROWSER_PREFIX)):
            raise ConfigError(f"model {name!r}: names that start with {LOCAL_PREFIX!r} or {BROWSER_PREFIX!r} are for models "
                              "the library reaches itself, at no cost; with model_call= give another name and its price")
    s = s.model_copy()
    s._model_call = call
    return s


def _cost_estimated(usage: Usage) -> list[str]:
    """The warning for a run whose cost is, in part or in whole, an estimate (`model_call` without token counts)."""
    n = usage.estimated_calls
    return [f"the tokens and the cost are an estimate: model_call gave no token counts for {n} of {usage.calls} model "
            f"call{'' if usage.calls == 1 else 's'}, so they were counted from the length of the text, on the high side; "
            "reasoning that is not in the answer's text is not counted"] if n else []


async def asection(
    pdf_path: PdfInput | DoclingDocument | Mapping[str, Any],
    mode: str = "free",
    *,
    settings: Settings | None = None,
    api_key: str | None = None,
    base_url: str | None = None,
    model: str | None = None,
    provider: str | None = None,
    max_usd: float | None = None,
    prices: Mapping[str, Mapping[str, float] | Price] | None = None,
    over_budget: str | None = None,
    max_pages: int | None = None,
    max_mb: float | None = None,
    max_chars: int | None = None,
    extract_timeout: float | None = None,
    page_workers: int | None = None,
    progress: Progress | None = None,
    docling: DoclingDocument | Mapping[str, Any] | str | os.PathLike[str] | None = None,
    parallel_windows: bool = False,
    separate_footnotes: bool = False,
    usage: Usage | None = None,
    model_call: ModelCall | None = None,
    _usage: Usage | None = None,
    _extract: Callable[..., Awaitable[Any]] | None = None,
) -> SectionTree:
    """Async form of `section`.

    `_extract` (private, `section_many` with `workers`): runs the extraction step, ``await _extract(fn, *args,
    **kwargs)``, in place of ``asyncio.to_thread``, so that a batch can bound how many run at once."""
    from section_anything import docling_input, pipeline

    if not isinstance(parallel_windows, bool):
        raise ConfigError(f"parallel_windows must be True or False, not {parallel_windows!r}")
    if not isinstance(separate_footnotes, bool):
        raise ConfigError(f"separate_footnotes must be True or False, not {separate_footnotes!r}")
    _usage = _public_usage(usage, _usage)
    s = _settings_for(settings, api_key=api_key, base_url=base_url, provider=provider, max_usd_per_doc=max_usd,
                      prices=prices, over_budget=over_budget, max_pages=max_pages, max_mb=max_mb,
                      max_chars=max_chars, extract_timeout_seconds=extract_timeout, page_workers=page_workers)
    override = model  # an explicit model stays with the run through a downgrade (`_next_mode`)
    mode, model = resolve_mode(mode, s, model)
    if model_call is not None:
        s = _with_model_call(s, model_call, mode, override, api_key=api_key, base_url=base_url, provider=provider)
    _require_price(mode, model, s)  # before the PDF is read: a refused run costs nothing
    report = progress or (lambda _f, _m: None)

    t0 = time.monotonic()
    off_loop = asyncio.to_thread if _extract is None else _extract
    notes_apart = False
    if docling_input.is_docling_document(pdf_path):
        notes_apart = separate_footnotes
        if docling is not None:
            raise ConfigError("docling= gives hints for a PDF's own lines; the input is already a Docling document")
        ext = await off_loop(docling_input.extraction_from_docling, pdf_path)
        if len(ext.pages) > s.max_pages:
            raise too_many_pages(len(ext.pages), s.max_pages, later=("chars",))
        if len(ext.text) > s.max_chars:
            raise too_much_text(s.max_chars, len(ext.text), later=())
        docling_input.cap_tables(ext, s.max_chars)
        if not ext.text.strip():
            raise PdfError("the Docling document has no text")
    else:
        ext = await off_loop(
            extract_pdf, pdf_path, settings=s,
            on_page=lambda n, total: report(0.5 * n / total, f"Reading page {n} of {total}"),
        )
        if not ext.text.strip():
            raise PdfError("no text layer: the PDF needs OCR first (or pass Docling's output of it)")
        if docling is not None:
            await off_loop(docling_input.attach_hints, ext, docling)

    warnings = _extraction_warnings(ext)
    paged = docling_input.has_pages(ext)  # False: a Docling document without pages, reported without any
    n_pages = len(ext.pages) if paged else 0

    def misses(metrics: dict) -> list[PossibleMiss]:
        found = metrics.get("possible_misses", [])
        return found if paged else _without_pages(found)

    if separate_footnotes and not notes_apart:
        warnings.append(NOTES_NEED_DOCLING)
    for warning in warnings:
        logger.warning("%s", warning)
    cap = s.max_usd_per_doc
    # One tally per document: a downgrade continues the same budget. `section_many` passes its own
    # (`_usage`) so that it can count what a document spent even when the run then fails.
    usage = _usage if _usage is not None else Usage()
    # What a reused `Usage` already held: the cap counts it, so the cap's messages name it (only then).
    held = _held(usage.cost_usd) if _usage is not None and usage.cost_usd > 0 else ""
    downgraded: list[str] = []
    auto: AutoInfo | None = None
    if mode == "auto":
        _raw, resolved, metrics = await pipeline.run(
            ext, "rules", "", cap, lambda f, msg: report(0.5 + 0.1 * f, msg), usage=usage, settings=s)
        auto = _auto_choice(resolved, s.auto_threshold)
        if auto["path"] == "free":
            return SectionTree(
                sections=[_public(x, paged) for x in resolved], mode="free", model=None, pages=n_pages,
                usage=usage.summary(), seconds=round(time.monotonic() - t0, 2), extraction=ext, resolved=resolved,
                auto=auto, possible_misses=misses(metrics),
                warnings=_run_warnings(warnings, resolved, paged),
                separate_footnotes=notes_apart,
            )
        mode = "quick"
    while True:
        strategy = pipeline.BY_ID[STRATEGY[mode]]
        price = s.price_for(model) if model else None
        if model and price is not None and strategy.uses_llm:
            est = strategy.estimate(ext, model, s)
            usd = price.estimate(est.input_tokens, est.output_tokens, est.calls)
            if usage.cost_usd + usd > cap:
                note = f"{mode}: estimated ${usd:.2f}, over the ${cap:.2f} per-document cap"
                if held:
                    note += f" with the {held} the Usage passed in already held"
                if s.over_budget == "fail" or DOWNGRADE[mode] is None:
                    need = f"{math.ceil((usage.cost_usd + usd) * 100) / 100:.2f}"
                    raise CostCapExceeded(f"{note} " + limit_hint("SECTIONANY_MAX_USD_PER_DOC", need, flag="--max-usd",
                                                                   python=f"max_usd={need}"))
                downgraded.append(note)
                mode, model = _next_mode(mode, s, downgraded, override)
                continue

        def stage(f: float, msg: str) -> None:
            report(0.5 + 0.5 * f, msg)

        try:
            # Passed only when on, so that without it the call is exactly as before.
            on = {"parallel_windows": True} if parallel_windows else {}
            _raw, resolved, metrics = await pipeline.run(
                ext, strategy.id, model or "", cap, stage, usage=usage, settings=s, **on)
        except CostCapExceeded as exc:
            if held:
                exc.args = (f"{exc} The Usage passed in already held {held} of that before this run.",)
            if s.over_budget == "fail" or DOWNGRADE[mode] is None:
                raise
            downgraded.append(f"{mode}: {exc}")
            mode, model = _next_mode(mode, s, downgraded, override)
            continue
        if auto is not None:
            auto["path"] = mode
        warnings += _logged(_cost_estimated(usage))
        return SectionTree(
            sections=[_public(x, paged) for x in resolved], mode=mode, model=model, pages=n_pages,
            usage=usage.summary(), seconds=round(time.monotonic() - t0, 2), downgraded=downgraded,
            extraction=ext, resolved=resolved, auto=auto, possible_misses=misses(metrics),
            warnings=_run_warnings(warnings, resolved, paged),
            separate_footnotes=notes_apart,
        )


def _auto_choice(free: list[dict], threshold: float) -> AutoInfo:
    """Mode "auto": keep Free's sections, or escalate to Quick check when Free is unsure."""
    from section_anything.confidence import MIN_HEADINGS, document_confidence

    conf = document_confidence(free)
    heads = sum("front_matter" not in s["flags"] and "doc_title" not in s["flags"] for s in free)
    if heads < MIN_HEADINGS:
        path, reason = "quick", f"Free found {heads} heading{'s' if heads != 1 else ''} (under {MIN_HEADINGS})"
    elif conf < threshold:
        path, reason = "quick", f"Free is unsure: confidence {conf:.2f} < {threshold:.2f}"
    else:
        path, reason = "free", f"Free is sure: confidence {conf:.2f} >= {threshold:.2f}"
    return {"path": path, "reason": reason, "confidence": conf, "threshold": threshold}


def _next_mode(mode: str, s: Settings, notes: list[str], model: str | None = None) -> tuple[str, str | None]:
    """The next mode down from `mode` that can run, and its model. An explicit `model` (the `model=`
    argument or ``--model``) stays with the run: Standard on Claude Haiku 5.5 over the cap goes to Quick
    on Claude Haiku 5.5, not to Quick's configured model, which can be on a provider with no key.
    A mode whose model has no price or no key is skipped, with a note."""
    nxt = DOWNGRADE[mode]
    while nxt is not None:
        nxt_mode, nxt_model = resolve_mode(nxt, s, model)
        if nxt_model is None:
            return nxt_mode, nxt_model
        if s.price_for(nxt_model) is None:
            notes.append(f"{nxt}: skipped, no price for model {nxt_model!r}")
        else:
            try:  # the next mode's model can be on another provider, with no key configured
                _require_provider(nxt_mode, nxt_model, s)
                return nxt_mode, nxt_model
            except ConfigError as exc:
                notes.append(f"{nxt}: skipped, {exc}")
        nxt = DOWNGRADE[nxt]
    raise ConfigError("no mode left to downgrade to")  # unreachable: free is always available


def section(
    pdf_path: PdfInput | DoclingDocument | Mapping[str, Any],
    mode: str = "free",
    **opts: Any,
) -> SectionTree:
    """Find the sections of a PDF.

    `pdf_path` is a path, or the PDF itself as bytes, a bytearray, a memoryview or a binary
    file-like object such as an open file or `io.BytesIO` (read to the end once and left open).
    Bytes go through the same caps and isolated extraction as a path, from a private temporary
    file that is removed afterwards.

    `pdf_path` can also be a Docling `DoclingDocument` (the object, its JSON as a dict, or the path
    of a ``.json`` file): its text items are then the lines, so a scanned PDF works through
    Docling's OCR. `docling=` passes Docling's output of the same PDF (in any of those forms) as
    hints: its section headers become heading candidates and its page headers and footers
    furniture, while the PDF's own fonts, bookmarks and table of contents still count. Hints from
    another PDF are refused with `ConfigError`. docling-core is not needed for either. A Docling
    document without pages (made from Word, HTML, Markdown, ...) works as the input too; its result
    gives no pages or boxes (see `SectionTree`).

    `mode` is "free", "quick", "standard", "auto" (free, then quick only when Free is unsure: see
    `SectionTree.auto`) or "local:<ollama model>". Options (each overrides the
    matching ``SECTIONANY_*`` environment variable): `api_key`, `base_url`, `model` (also used by
    a downgrade from standard to quick), `provider`
    ("openai" or "anthropic"; by default ``claude-*`` models use Anthropic), `max_usd`
    (per-document cap), `prices` ({model: {"input", "output"}} USD per 1M tokens, merged with the
    built-in list), `over_budget` ("downgrade" or "fail"), the input limits `max_mb` (file size),
    `max_pages`, `max_chars` (characters of text) and `extract_timeout` (seconds), which are checked
    in that order and whose refusals say how to raise them, `progress` (callback(fraction, message))
    and `settings` (a `Settings` object).

    `usage` (a `Usage`, default None: a new one) is the running tally the run counts into: calls, tokens and cost,
    and with ``Usage(sink=...)`` every model call's record as soon as it finishes (``await sink(record)``; with
    ``SECTIONANY_STORE_PROMPTS`` the record holds the prompt text). Read it after the run, also when the run
    failed, for what was spent. The per-document cap counts what the `Usage` already holds, so pass a new one for
    each document; when a reused one makes a run pass the cap, the downgrade note or the `CostCapExceeded` message
    says how much it held. `tree.usage` is its summary either way.

    `model_call` (default None; new, and may change) is your own function for the model calls of `quick`, `standard` and
    `auto`, in place of a built-in provider: any provider, gateway or local server, or recorded answers.
    ``answer = model_call(prompt)``:

    - `prompt` is a `str`: the instructions, the answer format and the document text. It also has its parts as
      attributes: ``prompt.system``, ``prompt.user``, ``prompt.schema`` (the JSON schema of the answer, a dict) and
      ``prompt.max_output_tokens`` (`section_anything.model_call.ModelPrompt`).
    - It returns the answer's text (a `str`), or ``(text, input_tokens, output_tokens)``; a count can be None. The text
      must hold one JSON object that fits the schema; a code fence or words around it do no harm.
    - `model` is required with it: the name of the model it calls, with its price in `prices` (or in the built-in list).
      `api_key`, `base_url` and `provider` are refused beside it, and so is mode "local"; "free" never calls it.
    - It must be a plain function, not an async one. Each call runs on a thread of its own, and calls can run at the same
      time: up to two for a document, up to eight with `parallel_windows`, and that for each document `section_many`
      reads at once. `standard` sends up to about 160,000 characters of document text in a call, tags included.
    - The cost cap is checked before every call, as for a built-in provider. It holds as far as your function passes
      ``prompt.max_output_tokens`` on to the model and returns the real counts. Without counts the tokens are estimated from
      the length of the text, at a little more than one token per byte, which is far more than ordinary text takes;
      reasoning that is not in the answer's text is not seen. ``tree.usage["estimated_calls"]`` and a line in `warnings`
      say so. A call that raises counts as not billed.
    - An error it raises is retried as a provider's is (by its HTTP status, when it has one: 401 is not retried, 429
      waits; anything else is tried once more), then surfaces as `LlmCallFailed` with your exception as ``__cause__``. A
      return value of another type is not retried. A call that takes longer than ``SECTIONANY_LLM_TIMEOUT_SECONDS`` is given
      up and counted at the most it could cost; it cannot be stopped, so it goes on in its thread.

    The library has been measured with its built-in providers only, not with other models through this option.

    `page_workers` (1 to 4, default 1) reads the pages of one PDF in that many worker processes at
    once and joins the results into the same extraction one worker makes. It applies only to PDFs of
    32 pages or more and only when extraction runs in a worker process (the default); each worker may
    use up to the extraction memory limit, so raise it only with memory to spare. The workers share
    the extraction time limit. A damaged PDF whose pages pdfminer counts differently from PDFium is
    read by one worker instead. In `section_many` with `extract_workers` above 1 it is lowered so that
    at most 4 worker processes run at once (``SECTIONANY_PAGE_WORKERS`` sets it too).

    `parallel_windows` (default False: off) applies to `standard`, which reads a long document in
    windows of about 120,000 characters, one after another, each with the sections found before
    it. With True, window 1 is read alone first, then windows 2 to the last are read at the same
    time, each told the sections of window 1 (one per heading level, then the most recent), so a
    long document takes less time. It applies only to documents of three or more windows read by
    a hosted model; the windows are read in series anyway with a local or browser model, a custom
    `base_url`, and in `section_many` when `workers` above 1 reads several documents at once. While
    the windows are read together they share the per-document cap: a window waits while the cap
    could not pay for it at its full output beside the ones already running, so under a tight cap
    the windows go one at a time.
    The answers are joined in document order. If a window fails, the windows after it are stopped,
    and calls already sent may be billed. It has been measured on one model only (Claude Haiku
    5.5) and 14 long documents of 3 to 7 windows that were also used to choose the design: 37.4 s
    against 71.2 s a document on average, and section F1 0.841 against 0.829 (difference +0.012,
    95% interval -0.003 to +0.030, so no change detected); other models may differ.

    `separate_footnotes` (experimental, off by default; the option, its field names and where a
    note is placed may change) works when `pdf_path` is a Docling document: the items
    Docling labels ``footnote`` (page footnotes, and the notes of tables and pictures) are taken
    out of the text that `chunks()`, `to_markdown(body=True)` and the exports use, so a sentence
    that runs over a page break is no longer cut by the notes printed between its two halves.
    Each note that is kept is listed once: in the `footnotes` of the section whose text refers to
    it, and on the chunk that holds that text (see `SectionTree`). A note is placed by its marker
    when the same marker is found in the text on its page (or the page before) and only one
    section fits; otherwise where Docling put it, usually after the last text on its page. A note
    that the running header and footer rules drop (the page's top or bottom margin, a shape that
    repeats from page to page) is brought back, unless it looks like page furniture itself: its
    exact text is on three or more pages, it is a page number or has no letters, or it has no note
    marker and a rule other than the margin rule drops it; such a line is left out of both the
    text and the notes. Only Docling's labels count: a note that Docling did not label
    ``footnote`` stays in the text, and text that Docling wrongly labels ``footnote`` (body text, a
    definition, a licence line) is taken out of the text and listed as a note. The sections,
    `text` and the character offsets do not change. With a PDF as the input (with or without
    `docling=`) the option changes nothing and adds a line to `warnings`.
    A value other than True or False is refused with `ConfigError`.
    """
    coro = asection(pdf_path, mode, **opts)
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    # Called from inside an event loop (a notebook, an async app): run on a separate thread.
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()
