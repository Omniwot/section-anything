"""Section Anything result -> one record (text and metadata) per section.

Shared by the LangChain, LlamaIndex and Haystack integrations; the three copies are kept identical.

A section's text is the library's own body export (what ``section-anything --body`` prints): the
lines from its heading to the next section's heading, with running headers and footers removed,
the heading lines left out and the rest reflowed into paragraphs.
"""

from __future__ import annotations

import inspect
from dataclasses import dataclass
from typing import Any

import section_anything
from section_anything.export import heading_text, markdown_hashes, section_bodies
from section_anything.structure import furniture_of


def _bodies(tree: Any) -> list[list[str]]:
    """Each section's body paragraphs, from the same place as `tree.to_markdown(body=True)` and
    `tree.chunks()`: `SectionTree.section_bodies()`. Releases of section-anything before it had that
    method read the bodies with `furniture_of`, which is what they used themselves. For a tree made
    with ``separate_footnotes=True`` the notes are not in these paragraphs; the records do not carry
    them."""
    own = getattr(tree, "section_bodies", None)
    if callable(own):
        return own()
    return section_bodies(tree.extraction, tree.resolved, furniture_of(tree.extraction)) if tree.resolved else []


def section_options(opts: dict[str, Any]) -> dict[str, Any]:
    """Check pass-through options against `section_anything.section`'s own keyword options
    (api_key, base_url, model, max_usd, prices, over_budget, max_pages, extract_timeout, progress,
    settings), so a typo fails when the loader is built, not after a PDF is read. `usage` is refused:
    the loader calls `section` once per file, and one `Usage` would carry each file's cost into the
    next file's per-document cap."""
    if opts.get("usage") is not None:
        raise TypeError("usage= counts one run: the loader sections each file with its own Usage (see each "
                        "record's document_cost_usd); for call records, call section_anything.section() on each "
                        "file with its own Usage")
    params = inspect.signature(section_anything.asection).parameters.values()
    allowed = {p.name for p in params if p.kind is p.KEYWORD_ONLY}
    unknown = sorted(set(opts) - allowed)
    if unknown:
        raise TypeError(f"unknown option(s) {', '.join(unknown)}; section-anything accepts {', '.join(sorted(allowed))}")
    return dict(opts)


@dataclass
class SectionRecord:
    text: str
    metadata: dict[str, Any]
    parent: int | None  # position (in the returned list) of the nearest enclosing section, if any


def section_records(tree: Any, include_heading: bool = True) -> list[SectionRecord]:
    """One record per section of a `SectionTree`, in reading order.

    `heading_path` lists the headings from the outermost enclosing section down to this one
    (["3 Method", "3.1 Data"]); the document title and front matter are not part of it.
    `heading_bbox` is where the heading is printed (page and box in PDF points from the page's
    bottom-left corner), or None when nothing is printed (front matter, a model-written title). With
    `include_heading`, the text starts with the heading as a Markdown line ("## 3.1 Data"), so
    joining all texts gives `tree.to_markdown(body=True)`. Without it, sections with no text of
    their own (a heading directly followed by a subheading) are skipped."""
    sections = tree.sections
    bodies = _bodies(tree)
    if len(bodies) != len(sections):  # pragma: no cover - the library returns both lists together
        raise ValueError("the section tree holds no extraction; call section_anything.section(...)")
    doc_title = next((heading_text(s) for s in sections if "doc_title" in s["flags"]), None)

    records: list[SectionRecord] = []
    path: list[tuple[int, str]] = []  # enclosing headings (level, heading)
    kept: list[tuple[int, int]] = []  # enclosing headings that have a record (level, position)
    for k, (sec, paras) in enumerate(zip(sections, bodies, strict=True)):
        flags = list(sec["flags"])
        heading = heading_text(sec)
        level = int(sec["level"] or 1)
        nested = "front_matter" not in flags and "doc_title" not in flags
        if nested:
            path = [p for p in path if p[0] < level]
            kept = [p for p in kept if p[0] < level]
            path.append((level, heading))
            heading_path = [h for _lv, h in path]
        else:
            heading_path = [heading] if "doc_title" in flags else []

        parts = list(paras)
        if include_heading and "front_matter" not in flags:
            parts.insert(0, f"{markdown_hashes(sec)} {heading}")
        text = "\n\n".join(parts)
        if not text.strip():
            continue
        parent = kept[-1][1] if nested and kept else None
        records.append(SectionRecord(text=text, parent=parent, metadata={
            "section_index": k,
            "title": sec["title"],
            "number": sec["number"],
            "level": sec["level"],
            "heading_path": heading_path,
            "page_start": sec["page_start"],
            "page_end": sec["page_end"],
            "heading_bbox": sec.get("heading_bbox"),  # {"page", "x0", "y0", "x1", "y1"} in PDF points, or None
            "start": sec["start"],
            "end": sec["end"],
            "flags": flags,
            "document_title": doc_title,
            "mode": tree.mode,
            "model": tree.model,
            "document_cost_usd": tree.cost_usd,
        }))
        if nested:
            kept.append((level, len(records) - 1))
    return records


def chunk_records(tree: Any, chunk: bool | dict[str, Any]) -> list[SectionRecord]:
    """One record per size-capped chunk (`SectionTree.chunks`): `chunk=True` takes its defaults
    (at most 2,000 characters, sibling sections under 200 merged) and a dict sets its options
    (`max_chars`, `min_chars`, `overlap_chars`, `length`, `prefix`, `lead_in`). Each chunk's text
    starts with its heading path ("3 Method > 3.1 Data") unless `prefix` is False; `section_index`,
    `title`, `number`, `level`, `heading_bbox` and `flags` are its section's (the first one, for merged
    short sections). `lead_in` (default False; needs section-anything 0.1.13 or newer) makes a chunk
    that starts inside a list carry the line that introduces the list in its `lead_in` metadata ("" on
    every other chunk, and on every chunk when off), and with `prefix` also in its text, under the
    heading path (not counted in `max_chars`). It is passed to `SectionTree.chunks` only when True, so
    the default works with older section-anything releases, which have no such option."""
    options = {"prefix": True, **(chunk if isinstance(chunk, dict) else {})}
    if not options.get("lead_in"):
        options.pop("lead_in", None)  # passed only when on: releases before 0.1.13 have no such option
    sections = tree.sections
    doc_title = next((heading_text(s) for s in sections if "doc_title" in s["flags"]), None)
    records: list[SectionRecord] = []
    for c in tree.chunks(**options):
        sec = sections[c.section_index]
        records.append(SectionRecord(text=c.text, parent=None, metadata={
            "section_index": c.section_index,
            "chunk_index": c.chunk_index,
            "lead_in": getattr(c, "lead_in", ""),  # Chunk.lead_in exists from section-anything 0.1.13; "" unless lead_in=True
            "title": sec["title"],
            "number": sec["number"],
            "level": sec["level"],
            "heading_path": list(c.heading_path),
            "page_start": c.page_start,
            "page_end": c.page_end,
            "heading_bbox": sec.get("heading_bbox"),  # its section's heading box (the first one, for merged sections)
            "flags": list(sec["flags"]),
            "document_title": doc_title,
            "mode": tree.mode,
            "model": tree.model,
            "document_cost_usd": tree.cost_usd,
        }))
    return records
