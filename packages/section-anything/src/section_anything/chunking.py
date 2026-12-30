"""Section-aware chunks with a size cap.

`chunk_sections` turns sections into chunks for retrieval: a section longer than `max_chars` is
split on paragraph breaks, then on sentence ends (a Markdown table between its rows), then cut,
packing greedily up to the cap; short
sibling sections are merged up to `min_chars`; a heading with no body still gives one chunk (its
heading), so a headings-only document yields chunks rather than nothing. Every chunk knows its
heading path, its section and its pages, and a chunk that starts inside a list also knows the line
that introduces the list (`Chunk.lead_in`, opt-in). Chunks from `SectionTree.chunks` also know the
pages and the character span of their own text (`Chunk.text_page_start`, `text_page_end`, `start`,
`end`), and those further down in a long table whose header the document marks start with that header.
Pure Python, deterministic, no model.

    >>> for chunk in tree.chunks(max_chars=1500):
    ...     print(chunk.heading_path, len(chunk.text))

Lengths are measured by `length`, `len` by default; pass a token counter to cap by tokens.
"""

from __future__ import annotations

import bisect
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, NamedTuple

from typing_extensions import TypedDict

from section_anything.export import heading_text
from section_anything.titles import fold

if TYPE_CHECKING:
    from section_anything.export import Paragraph
    from section_anything.references import Reference

PARAGRAPH_BREAK = re.compile(r"\n[ \t]*\n+")
# A paragraph that is a Markdown table (as the text exports print a Docling document's tables): rows between bars,
# one per line, the second a rule line ("| --- | --- |"). Over the size cap, it is cut between rows (`_table_units`).
MARKDOWN_TABLE = re.compile(r"\A\|[^\n]*\|\n\|(?: ?:?-{3,}:? ?\|)+(?:\n\|[^\n]*\|)*\Z")
# In a table row, a character of a cell's text: no space and no bar, or a bar with the backslash that says it is text
CELL_TEXT = re.compile(r"\\\||[^\s|]")
# A bar that is text with all the backslashes before it: two for each that is text itself, and the bar's own
TEXT_BAR = re.compile(r"(?<!\\)\\+\|")
# In a table row, the end of a sentence (as `SENTENCE_BREAK` finds it), with the bar after it when it ends its cell
ROW_SENTENCE_END = re.compile(r"[.!?](?:\s*\||(?=\s))")
SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+(?=\S)")
Length = Callable[[str], int]

# With `lead_in=True`, a chunk that starts inside a list carries the line that introduces it (`Chunk.lead_in`), such as
# "Apply the following changes to Method 2:" before "(i) ... (ii) ...".
_PAREN = r"\((?:[ivxlcdm]{1,6}|[A-Za-z]{1,2}|\d{1,3})\)"  # (i) (a) (A) (1) (aa)
_CLOSE = r"(?:[ivxlcdm]{1,6}|[A-Za-z]|\d{1,3})\.?\)"  # i) a) 1) 1.)
_DOT = r"(?:\d{1,3}|[A-Za-z]|[ivxlcdm]{1,6})\.(?=\s+[^\W\d_])"  # 1. a. i. before a word
_BULLET = ("[•◦▪▫‣·●○■□➢➤►▶✓✔"
           "*–—-]")  # bullets and dashes
_STEP = r"(?:Step|STEP)\s+\d{1,3}\b"
ITEM_START = re.compile(rf"\s*(?P<marker>{_PAREN}|{_CLOSE}|{_DOT}|{_BULLET}|{_STEP})\s+\S")
# A lower-case lettered or roman marker alone on its line, its words on the next ("(b)" / "Increased supply
# ..."); not a number or a capital, which alone on a line are as often an equation label or a symbol "(X)"
_BARE = r"\((?:[ivxlcdm]{1,6}|[a-z]{1,2})\)|(?:[ivxlcdm]{1,6}|[a-z])\.?\)"
BARE_ITEM = re.compile(rf"\s*(?P<marker>{_BARE})\s*$")
LEAD_END = re.compile(r"(?:[:—–]|\b(?:as follows|the following))\s*$", re.IGNORECASE)
# ":" or a dash followed on the same line by the list's first item ("Method 2: (i) ...", "types: 1. ...",
# "occurs: • ..."), or by a bare "(a)" whose words were printed on the next line; a space before every
# marker but "(i)", so that a glyph code such as "(cid:1)" is not read as "(cid:" plus an item "1)"
INLINE_LEAD = re.compile(rf"[:—–](?=\s*{_PAREN}\s+\S|\s+(?:{_CLOSE}|{_DOT}|{_BULLET})\s+\S|\s+(?:{_BARE})\s*$)")
TRAILING_ITEM = re.compile(rf"[:—–]\s+(?P<marker>{_BARE})\s*$")  # "... as to— (a)" at the end of a line
_COMPOUND = re.compile(rf"(?:{_PAREN}){{2}}")  # "(5)(i) ..." starts an item, even without a space after it
# A marker inside a line that starts an item's words, not a cross-reference ("(a) and (b)", "(a) above", "(a) applies")
_XREF = r"and|or|to|through|of|above|below|applies|apply|shall|is|are|was|were|does|do|has|have|had|may|must|will|also|then|only"
INNER_MARKER = re.compile(rf"(?:(?<=\s)|(?<=\)))({_PAREN}|{_CLOSE})(?=\s+(?!(?:{_XREF})\b)[^\W\d_])")
INNER_BULLET = re.compile(rf"(?<=\s)({_BULLET})(?=\s+\S)")  # a bullet inside a line: items reflowed into one line
# A sentence end inside a lead-in line: not after a word of up to three letters unless a capital follows
# ("Fig. 3", "Sec. 2", "et al. (2009)", "c. 8" and "e.g. the" do not end a sentence; "do it. In addition" does)
LEAD_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z\u00c0-\u00de])"
                               r"|(?<!\b[^\W\d_]\.)(?<!\b[^\W\d_]{2}\.)(?<!\b[^\W\d_]{3}\.)(?<=[.!?])\s+(?=\S)")
LETTER = re.compile(r"[^\W\d_]")
LEAD_IN_MAX = 300  # characters of a carried lead-in
LEAD_IN_SCAN = 600  # paragraphs (or lines) looked at, back from a chunk's start
_LETTER_BEFORE = {"i": "h", "v": "u", "x": "w", "I": "H", "V": "U", "X": "W"}  # "(i)" after "(h)" is a letter


class ReferencedSection(TypedDict):
    """A section that a chunk's text refers to (`Chunk.referenced`)."""

    section_index: int
    heading_path: list[str]
    text: str  # the section's body (its heading when it has none), cut at `reference_chars`
    truncated: bool


@dataclass
class Chunk:
    """One chunk of a section (or of a few short sibling sections merged).

    `text` is the chunk's own text, without the heading path, after what it repeats from before it (the
    header of a table cut into several chunks, the overlap); `heading_path` lists the headings
    from the outermost enclosing section down to the chunk's section (for merged sections, down
    to their shared parent; the sections' own headings are then in `text`). `section_index` is the
    chunk's section in the input list (the first one when merged) and `chunk_index` its position
    among that section's chunks. `page_start` / `page_end` are the pages the chunk's sections
    cover, or None when the sections carry no pages. `referenced` is empty unless the chunks were
    made with `expand_references`: then it holds the sections the chunk's text refers to.
    `lead_in` is empty unless the chunks were made with `lead_in=True` (off by default) and the
    chunk's own text (after a repeated table header and overlap) starts with an item
    of a list, or inside one (a later sentence or paragraph of the item, or its words printed after
    a marker that stands alone on the line before), whose introducing line is in an earlier chunk
    of the same section (not of a merged neighbour): then it holds that line (its last sentence, at
    most 300 characters), for example "Apply the following changes to Method 2:" for a chunk that
    starts at "(ii) Record the result ...", so that the chunk's items can be read on their own.

    `text_page_start` / `text_page_end` are the first and last page of the chunk's own text (its
    `text` without the heading path that `prefix` adds, the repeated table header, the repeated overlap and the
    lead-in), and
    `start` / `end` its character span in `SectionTree.text`, from its first character to its last
    (the span also holds the line breaks and the running headers and footers that the chunk's text
    leaves out; the bars and the rule line of a Markdown table are in `text` only). A heading the chunk's text holds (a merged section's, or the heading of a section
    with no body) counts as printed on its heading lines. They come from `SectionTree.chunks`; they are
    None for chunks of sections passed to `chunk_sections` as plain dicts, whose text carries no
    positions. A chunk none of whose text is on a line of its own (the heading of a section that
    starts on the same line as the next one) gets its sections' pages and no span (`start` / `end`
    None). `page_start` / `page_end` do not change: for a piece of a long section they can be several
    pages wider than `text_page_start` / `text_page_end`.

    `page_start_label`, `page_end_label`, `text_page_start_label` and `text_page_end_label` are the labels of those
    four pages (`SectionTree.page_labels`: "iv", "A-3", "12"), None where the page has none.

    `footnotes` is empty unless the chunks come from a tree made with ``separate_footnotes=True``
    (or were made with `footnotes`): then it lists the notes whose referring text the chunk holds,
    as in the section's `footnotes`; the notes are not in `text`."""

    text: str
    heading_path: list[str] = field(default_factory=list)
    section_index: int = 0
    chunk_index: int = 0
    page_start: int | None = None
    page_end: int | None = None
    referenced: list[ReferencedSection] = field(default_factory=list)
    lead_in: str = ""
    text_page_start: int | None = None
    text_page_end: int | None = None
    start: int | None = None
    end: int | None = None
    footnotes: list[dict[str, Any]] = field(default_factory=list)
    page_start_label: str | None = None
    page_end_label: str | None = None
    text_page_start_label: str | None = None
    text_page_end_label: str | None = None

    @property
    def prefixed_text(self) -> str:
        """`text` with the heading path on top: "3 Safety > 3.2 Storage\\n\\n..."; the text alone
        when the path is empty, and the path alone for a heading with no body (its text is the
        heading, which is not repeated). A `lead_in` goes on its own line just before the text:
        "2 Changes\\n\\n2.) Apply the following changes to Method 2:\\n(ii) Record ..."."""
        body = f"{self.lead_in}\n{self.text}" if self.lead_in else self.text
        if not self.heading_path:
            return body
        path = " > ".join(self.heading_path)
        return path if self.text == self.heading_path[-1] else f"{path}\n\n{body}"


def chunk_sections(sections: list[dict[str, Any]], *, max_chars: int = 2000, min_chars: int = 200,
                   overlap_chars: int = 0, length: Length = len, prefix: bool = False,
                   expand_references: int = 0, reference_chars: int = 500,
                   references: Sequence[Reference] | None = None, lead_in: bool = False,
                   _sources: Sequence[_TextSource | None] | None = None,
                   footnotes: Sequence[Sequence[tuple[int, dict[str, Any]]]] | None = None) -> list[Chunk]:
    """Section-aware chunks with a size cap, in reading order.

    `sections` are section dicts (as in `SectionTree.sections` or `to_dict(text=True)`) with
    `text`: the section's own text, from its heading (a leading heading line is left out of the
    chunks and kept in `heading_path`) up to the next heading. `level` and `flags` give the
    hierarchy when `parent` and `heading_path` are missing.

    A section longer than `max_chars` is split on paragraph breaks (blank lines), a paragraph
    longer than that on sentence ends, and a sentence longer than that cut at a space (or
    anywhere, as a last resort), packing greedily up to `max_chars`. A Markdown table (a header row, a
    rule line and rows, each a line between bars, as a tree from a Docling document prints its tables; a
    paragraph of its own, or under one line of text) is split between its rows instead: the header row, the
    rule line and the first row stay together when they fit in one chunk, a row that does not fit in one is
    split on sentence ends, a sentence that does not at the end of a cell or at a space (or anywhere). The
    header row is not repeated in the later chunks: the text does not say whether a table's first row is a header
    (`SectionTree.chunks` knows it for a Docling document, and repeats it). Consecutive sections shorter
    than `min_chars` are merged with the following sections under the same parent until the merged
    text reaches `min_chars` (never across a different parent; the document title and front
    matter stay on their own). A section with no text of its own gives one chunk whose text is its
    heading. `overlap_chars` > 0 repeats that much of the previous chunk's tail (from a word
    boundary; in a Markdown table, from the start of a row, unless the row itself is cut) at the
    start of the next chunk of the same section; chunks stay within `max_chars`, so what fits in one chunk
    is then `max_chars` less `overlap_chars`: a paragraph, a table or a row longer than that is split.

    `max_chars`, `min_chars` and `overlap_chars` are in units of `length`, `len` by default. Pass a
    token counter to cap by tokens, for example tiktoken's:
    ``length=lambda s: len(encoding.encode(s))``. With `prefix`, each chunk's `text` starts with
    its heading path (what `Chunk.prefixed_text` gives), so the embedded text names its place.

    Off by default: with `expand_references` > 0, each chunk also lists in `referenced` up to that
    many of the sections its text refers to ("see Section 4.2": resolved links only, see
    `find_references`), each with its heading path and the first `reference_chars` characters of
    its body. The chunk's own `text` does not change. `references` passes references that were
    already found (`tree.references()`); otherwise they are found in `sections`.

    Off by default: with `lead_in=True`, a chunk that is not the first of its section and starts
    with a list item, or inside one, gets, in `lead_in`, the line that introduces that list when
    that line is in an earlier chunk ("Apply the following changes to Method 2:" for a chunk
    starting at "(ii) Record the result ..."), and `prefixed_text` shows it under the heading path;
    see `Chunk.lead_in`. The lead-in is not counted in `max_chars`, and the chunk's own `text` does
    not change (with `prefix`, `text` is `prefixed_text`, lead-in included). With `overlap_chars`,
    the chunk's own first paragraph decides, after the repeated tail, so the lead-in can stand above
    a repeated piece of the previous item. The rows of a Markdown table are not read as list items; a
    list inside a cell is, and a chunk that starts at one of its items gets a line of the same row only. With the default `lead_in=False`, `lead_in` is "" on every chunk and `prefixed_text`
    is the heading path and the text alone.

    The sections' `text` carries no positions, so `text_page_start`, `text_page_end`, `start` and
    `end` are None on these chunks; `SectionTree.chunks` sets them from the PDF's lines.
    `page_start_label` and `page_end_label` are taken from the sections.

    `footnotes`, one list per section of (offset in the section's `text`, note) pairs, puts each
    note on the chunk that holds that place of its section's text (`Chunk.footnotes`); a note of a
    section that gives no chunk (empty front matter) goes on the next chunk. `SectionTree.chunks()`
    passes it for a tree made with ``separate_footnotes=True``.

    The result is the same for the same input and options."""
    if max_chars < 1:
        raise ValueError("max_chars must be at least 1")
    if min_chars < 0 or overlap_chars < 0:
        raise ValueError("min_chars and overlap_chars must be 0 or more")
    if overlap_chars >= max_chars:
        raise ValueError("overlap_chars must be smaller than max_chars")
    if expand_references < 0 or reference_chars < 1:
        raise ValueError("expand_references must be 0 or more and reference_chars at least 1")
    if _sources is not None and len(_sources) != len(sections):
        raise ValueError("_sources must give one entry per section")
    if footnotes is not None and len(footnotes) != len(sections):
        raise ValueError("footnotes needs one list per section")
    secs = [dict(s) for s in sections]
    if any("parent" not in s or "heading_path" not in s for s in secs):
        from section_anything.api import link_sections

        link_sections(secs)
    spans = [_body_span(s) for s in secs]
    bodies = [str(s.get("text") or "")[a:b] for s, (a, b) in zip(secs, spans, strict=True)]
    links: Sequence[Reference] = ()
    if expand_references:
        if references is None:
            from section_anything.references import find_references

            references = find_references(secs)
        links = references
    placed = None if _sources is None else [_Placed(src, a) for src, (a, _b) in zip(_sources, spans, strict=True)]
    return _chunk(secs, bodies, max_chars=max_chars, min_chars=min_chars, overlap_chars=overlap_chars,
                  length=length, prefix=prefix, links=links, expand=expand_references, reference_chars=reference_chars,
                  lead_in=lead_in, placed=placed, notes=footnotes)


def _body(sec: dict[str, Any]) -> str:
    """The section's text without its heading line(s): a leading line (or two, for a wrapped
    heading) that prints the heading is dropped."""
    a, b = _body_span(sec)
    return str(sec.get("text") or "")[a:b]


def _body_span(sec: dict[str, Any]) -> tuple[int, int]:
    """Where `_body` lies in the section's `text`: the text stripped, without the leading line (or
    two, for a wrapped heading) that prints the heading."""
    raw = str(sec.get("text") or "")
    lo, hi = _strip_span(raw, 0, len(raw))
    head = _key(heading_text(sec))
    if not head or "front_matter" in (sec.get("flags") or []):
        return lo, hi
    lines = raw[lo:hi].split("\n")
    acc = ""
    for n, line in enumerate(lines[:3], start=1):
        acc += _key(line)
        if acc.startswith(head):
            cut = n if len(acc) - len(head) <= 3 else n - 1
            at = sum(len(x) + 1 for x in lines[:cut])  # where line `cut` starts
            return _strip_span(raw, min(lo + at, hi), hi)
        if not head.startswith(acc):
            break
    return lo, hi


def _strip_span(text: str, a: int, b: int) -> tuple[int, int]:
    """Where `text[a:b].strip()` lies in `text` (an empty span at `a` when nothing is left)."""
    part = text[a:b]
    lo, hi = a + len(part) - len(part.lstrip()), a + len(part.rstrip())
    return (lo, hi) if lo < hi else (a, a)


class _Run(NamedTuple):
    """Characters `lo` to `hi` of a text, printed on `page`: from `start` in the document text, one
    character for one, never past `stop`; or, when `whole`, standing for all of `start` to `stop` (a
    heading written from its lines). `cell`: text of a cell of a table."""

    lo: int
    hi: int
    page: int
    start: int
    stop: int
    whole: bool = False
    cell: bool = False


@dataclass
class _TextSource:
    """Where a section's `text` (as passed to `chunk_sections`) comes from in the document: `runs`, in
    text order, for the characters printed in the PDF's lines, and `heading`, the lines that print
    the section's heading (for the heading as the chunker writes it), or None. `headers`: where a Markdown
    table with a header starts in `text` -> where its header, rule line included, ends; empty when headers are
    not to be repeated. Built by `_text_source`; `SectionTree.chunks` passes one per section."""

    runs: list[_Run]
    heading: _Run | None = None
    headers: dict[int, int] = field(default_factory=dict)


def _text_source(head: str, head_lines: Sequence[Any], paras: Sequence[Paragraph], headers: bool = False) -> _TextSource:
    """The `_TextSource` of a section text written as ``"\\n".join([head, "\\n\\n".join(paragraph texts)])``
    (either part left out when empty), from the lines that print its heading and its paragraphs'
    lines (`export.section_parts`). `headers`: with the places of the tables' headers (`Paragraph.header`)."""
    heading = None
    table_headers: dict[int, int] = {}
    if head_lines:
        first, last = head_lines[0], head_lines[-1]
        heading = _Run(0, len(head), first.page, first.start, max(first.start, last.end), True)
    runs: list[_Run] = []
    pos = 0
    if head:
        if heading is not None:
            runs.append(heading)
        pos = len(head) + 1 if paras else len(head)
    for n, para in enumerate(paras):
        if n:
            pos += 2  # paragraphs are joined by a blank line
        for k, ln in enumerate(para.lines):
            for lo, hi, at in para.runs(k):
                runs.append(_Run(pos + lo, pos + hi, ln.page, ln.start + at, ln.start + at + hi - lo,
                                 cell=para.rows is not None))
        if headers and para.header:
            table_headers[pos] = pos + para.span(para.header - 1)[1]
        pos += len(para.text)
    return _TextSource(runs, heading, table_headers)


class _Placed(NamedTuple):
    """A section's `_TextSource` (or None), and where its `_body` starts in its text."""

    source: _TextSource | None
    body_at: int


def _group_runs(secs: list[dict[str, Any]], bodies: list[str], group: list[int],
                placed: list[_Placed]) -> tuple[list[_Run], dict[int, int]]:
    """The runs of a group's chunk text (`_chunk`): the body runs of each section, moved to where its
    body stands in that text, and a whole run for each heading the text holds; and the tables' headers
    (`_TextSource.headers`), moved likewise."""
    out: list[_Run] = []
    headers: dict[int, int] = {}

    def body(i: int, at: int) -> None:
        src = placed[i].source
        if src is None:
            return
        shift, end = at - placed[i].body_at, at + len(bodies[i])
        headers.update({a + shift: b + shift for a, b in src.headers.items()})
        for r in src.runs:
            lo, hi = max(r.lo + shift, at), min(r.hi + shift, end)
            if lo < hi:
                skip = lo - (r.lo + shift)  # characters cut off at the front
                out.append(r._replace(lo=lo, hi=hi, start=r.start if r.whole else r.start + skip))

    def head(i: int, at: int, size: int) -> None:
        src = placed[i].source
        if src is not None and src.heading is not None:
            out.append(src.heading._replace(lo=at, hi=at + size))

    if len(group) == 1:
        k = group[0]
        if bodies[k]:
            body(k, 0)
        else:
            head(k, 0, len(_heading(secs[k])))
        return out, headers
    pos = 0
    for i in group:  # as `_merged_text` joins them
        for part, is_head in ((heading_text(secs[i]), True), (bodies[i], False)):
            if not part:
                continue
            if is_head:
                head(i, pos, len(part))
            else:
                body(i, pos)
            pos += len(part) + 2
    return out, headers


def _place(runs: list[_Run], his: list[int], lo: int, hi: int) -> tuple[int | None, int | None, int | None, int | None]:
    """First and last page and the character span in the document of characters `lo` to `hi` of a
    chunk text whose runs are `runs` (`his`: their ends); all None when none of them is placed."""
    pages: list[int] = []
    first = last = None
    for k in range(bisect.bisect_right(his, lo), len(runs)):
        r = runs[k]
        if r.lo >= hi:
            break
        a, b = max(lo, r.lo), min(hi, r.hi)
        if a >= b:
            continue
        s, e = (r.start, r.stop) if r.whole else (r.start + a - r.lo, min(r.start + b - r.lo, r.stop))
        pages.append(r.page)
        first = s if first is None else min(first, s)
        last = e if last is None else max(last, e)
    if not pages:
        return None, None, None, None
    return min(pages), max(pages), first, last


def _cell_text(text: str, runs: list[_Run], his: list[int], lo: int, hi: int) -> str:
    """The text of the table cells between `lo` and `hi` of a chunk text (`runs` and `his` as in `_place`), joined by
    spaces: the rows as the document text has them, without bars."""
    out: list[str] = []
    for k in range(bisect.bisect_right(his, lo), len(runs)):
        r = runs[k]
        if r.lo >= hi:
            break
        if r.cell:
            out.append(text[max(r.lo, lo):min(r.hi, hi)])
    return " ".join(out)


def _key(text: str) -> str:
    return fold(text)  # ligatures spelled out: result titles spell them out, the printed lines may not


def _chunk(secs: list[dict[str, Any]], bodies: list[str], *, max_chars: int, min_chars: int,
           overlap_chars: int, length: Length, prefix: bool, links: Sequence[Reference] = (), expand: int = 0,
           reference_chars: int = 500, lead_in: bool = False, placed: list[_Placed] | None = None,
           notes: Sequence[Sequence[tuple[int, dict[str, Any]]]] | None = None) -> list[Chunk]:
    """Merge, then split: see `chunk_sections`. With `placed` (each section's `_TextSource` and where
    its body starts), each chunk also gets the pages and the span of its own text. With `notes`, each
    note goes on the chunk that holds its place."""
    out: list[Chunk] = []
    labels = {s.get(k): s.get(f"{k}_label") for s in secs for k in ("page_start", "page_end")}
    groups = _groups(secs, bodies, max_chars, min_chars, length)
    for group in groups:
        k = group[0]
        if len(group) == 1:
            path = list(secs[k].get("heading_path") or [])
            text = bodies[k] or _heading(secs[k])
        else:
            parent = secs[k].get("parent")
            path = list(secs[parent].get("heading_path") or []) if parent is not None else []
            text = _merged_text(secs, bodies, group)
        pages = [p for i in group for p in (secs[i].get("page_start"), secs[i].get("page_end")) if p is not None]
        page_start, page_end = (min(pages), max(pages)) if pages else (None, None)
        runs, headers = _group_runs(secs, bodies, group, placed) if placed is not None else ([], {})
        his = [r.hi for r in runs]
        pieces = _pack(text, max_chars, overlap_chars, length, headers)
        bounds = _merged_bounds(secs, bodies, group) if len(group) > 1 else [0]
        mine = [r for r in links if r["source"] in group] if expand else []
        group_at = len(out)  # the group's first chunk
        for n, (piece, at, shown, stop, header, in_row) in enumerate(pieces):
            tail = piece[_header_size(header):shown]  # the repeated end of the chunk before
            chunk = Chunk(piece, path, k, n, page_start, page_end, page_start_label=labels.get(page_start),
                          page_end_label=labels.get(page_end))
            if placed is not None:
                first, last, chunk.start, chunk.end = _place(runs, his, at, stop)
                if first is None:  # none of its text is on a line (a heading whose section has no line of its own)
                    first, last = page_start, page_end
                chunk.text_page_start, chunk.text_page_end = first, last
            if lead_in and n:
                lo = max(b for b in bounds if b <= at)
                if in_row and ITEM_START.match(text, at):  # a list inside a cell: its own row alone can introduce it
                    lo = max(lo, text.rfind("\n", 0, at) + 1)
                chunk.lead_in = _lead_in(text, at, lo, tail)
            if mine:
                words = None
                if len(pieces) > 1:  # a reference can stand in two cells of a table ("see Section" | "3")
                    before = pieces[n - 1].stop if tail else at  # the repeated tail ends there
                    size = next((k for k in range(len(tail), 0, -1) if text.endswith(tail[:k], 0, before)), 0)
                    words = [piece, _cell_text(text, runs, his, before - size, stop)]
                    if header is not None:
                        words.append(_cell_text(text, runs, his, *header))
                chunk.referenced = _referenced(secs, bodies, mine, group, words, expand, reference_chars)
            if prefix:
                chunk.text = chunk.prefixed_text
            out.append(chunk)
        if notes is not None:
            starts = [p.at for p in pieces]
            for pos, note in _note_places(secs, bodies, group, notes):
                out[group_at + max(bisect.bisect_right(starts, pos) - 1, 0)].footnotes.append(note)
    if notes is not None and out:
        _place_left(out, groups, notes)
    return out


def _place_left(out: list[Chunk], groups: list[list[int]], notes: Sequence[Sequence[tuple[int, dict[str, Any]]]]) -> None:
    """The notes of sections that give no chunk (empty front matter): on the first chunk of the next
    section that has one, before that chunk's own notes, or else on the last chunk."""
    grouped = {i for group in groups for i in group}
    first = {}  # a group's first section -> its first chunk
    for n, chunk in enumerate(out):
        first.setdefault(chunk.section_index, n)
    moved: dict[tuple[int, bool], list[dict[str, Any]]] = {}  # (chunk, before its own notes) -> notes
    for i in range(len(notes)):
        if i in grouped or not notes[i]:
            continue
        later = sorted(g for g in first if g > i)
        key = (first[later[0]], True) if later else (len(out) - 1, False)
        moved.setdefault(key, []).extend(dict(note) for _off, note in notes[i])
    for (n, ahead), left in moved.items():
        if ahead:
            out[n].footnotes[:0] = left
        else:
            out[n].footnotes.extend(left)


def _note_places(secs: list[dict[str, Any]], bodies: list[str], group: list[int],
                 notes: Sequence[Sequence[tuple[int, dict[str, Any]]]]) -> list[tuple[int, dict[str, Any]]]:
    """Each note of the group's sections with its place in the group's text (`_chunk`): its offset in its
    section's `text`, moved to where that section's body starts in the chunk text (its heading, when the
    section has no body)."""
    out: list[tuple[int, dict[str, Any]]] = []
    pos = 0  # where the section's own part starts in the group's text
    for i in group:
        head = heading_text(secs[i])
        raw = str(secs[i].get("text") or "")
        base = len(raw.rstrip()) - len(bodies[i])  # where the body starts in the section's text
        if len(group) == 1:
            start = 0
        else:
            start = pos + (len(head) + 2 if head and bodies[i] else 0)
        for off, note in notes[i]:
            out.append((start + min(max(off - base, 0), len(bodies[i])), dict(note)))
        parts = [p for p in (head, bodies[i]) if p]
        pos += sum(len(p) + 2 for p in parts)
    return out


def _referenced(secs: list[dict[str, Any]], bodies: list[str], links: Sequence[Reference], group: list[int],
                words: list[str] | None, limit: int, max_chars: int) -> list[ReferencedSection]:
    """The sections that a chunk refers to: the targets of its sections' resolved references, for
    one piece of a split section only those whose words are in one of its texts (`words`)."""
    from section_anything.references import referenced_sections

    if words is not None:
        flat = [" ".join(w.split()) for w in words]
        links = [r for r in links if any(r["text"] in w for w in flat)]
    out: list[ReferencedSection] = []
    for target, _by in referenced_sections(links, group, limit):
        text = bodies[target] or _heading(secs[target])
        out.append({"section_index": target, "heading_path": list(secs[target].get("heading_path") or []),
                    "text": text[:max_chars], "truncated": len(text) > max_chars})
    return out


def _heading(sec: dict[str, Any]) -> str:
    return "" if "front_matter" in (sec.get("flags") or []) else heading_text(sec)


def _groups(secs: list[dict[str, Any]], bodies: list[str], max_chars: int, min_chars: int, length: Length) -> list[list[int]]:
    """Runs of section indexes that chunk together: a section on its own, or a short section with
    the following siblings (same parent) until `min_chars` is reached. A short section with no
    following sibling joins the previous run of the same parent when the result is within
    `max_chars`. The document title and front matter stay on their own; empty front matter is left
    out."""
    groups: list[list[int]] = []
    k = 0
    while k < len(secs):
        own = {"front_matter", "doc_title"} & set(secs[k].get("flags") or [])  # outside the hierarchy
        if own:
            if bodies[k] or _heading(secs[k]):
                groups.append([k])
            k += 1
            continue
        group = [k]
        j = k + 1
        while length(_merged_text(secs, bodies, group)) < min_chars and j < len(secs) and _sibling(secs, k, j):
            group.append(j)
            j += 1
        prev = groups[-1] if groups else None
        if (len(group) == 1 and length(bodies[k]) < min_chars and prev is not None and _sibling(secs, prev[0], k)
                and length(_merged_text(secs, bodies, [*prev, k])) <= max_chars):
            prev.append(k)
        else:
            groups.append(group)
        k = group[-1] + 1
    return groups


def _sibling(secs: list[dict[str, Any]], a: int, b: int) -> bool:
    if "page_start" in secs[a] and secs[a]["page_start"] is None and {"front_matter", "doc_title"} & set(
            secs[a].get("flags") or []):
        return False  # a Docling document without pages: its front matter and title keep their chunks to themselves
    flags = set(secs[b].get("flags") or [])
    return secs[a].get("parent") == secs[b].get("parent") and not ({"front_matter", "doc_title"} & flags)


def _merged_text(secs: list[dict[str, Any]], bodies: list[str], group: list[int]) -> str:
    parts = []
    for i in group:
        head = heading_text(secs[i])
        parts.extend(p for p in (head, bodies[i]) if p)
    return "\n\n".join(parts)


def _merged_bounds(secs: list[dict[str, Any]], bodies: list[str], group: list[int]) -> list[int]:
    """Where each section's own part (its heading, then its body) starts in `_merged_text`."""
    bounds: list[int] = []
    pos = 0
    for i in group:
        parts = [p for p in (heading_text(secs[i]), bodies[i]) if p]
        if parts:
            bounds.append(pos)
            pos += sum(len(p) + 2 for p in parts)  # joined by a blank line
    return bounds or [0]


class _Piece(NamedTuple):
    """A chunk's text as `_pack` makes it. Its own first unit starts at `at` in the packed text and its last ends at `stop`
    (every unit is a verbatim part of that text, found in order). The first `shown` characters repeat earlier text: the
    header of the table its own text starts in (`header`: where that stands in the packed text), on lines of its own, then
    the tail of the piece before. `in_row`: its own text starts with a part of a table row that is cut."""

    text: str
    at: int
    shown: int
    stop: int
    header: tuple[int, int] | None = None
    in_row: bool = False


def _header_size(header: tuple[int, int] | None) -> int:
    """How many characters a repeated header takes at the start of a piece, with the line break after it."""
    return 0 if header is None else header[1] - header[0] + 1


def _pack(text: str, max_chars: int, overlap: int, length: Length, headers: Mapping[int, int] | None = None) -> list[_Piece]:
    """Pack `text` into pieces of at most `max_chars`: paragraphs, then sentences (rows in a Markdown
    table), then cuts, in order, each piece taking as many units as fit. With `overlap`, each piece after
    the first starts with the previous piece's tail.

    `headers`: where a table with a header starts in `text` -> where that header ends. A piece whose own text starts further
    down in such a table starts with the header, unless the tail holds it. Not so when the header is longer than a third of
    `max_chars` less `overlap`. When no piece starts further down in such a table, the pieces are those without `headers`,
    and else those before the first table in which one does."""
    if length(text) <= max_chars:
        return [_Piece(text, 0, 0, len(text))]
    budget = max_chars - overlap
    pieces = _fill(text, _units(text, budget, length, {}), max_chars, overlap, length)
    short = {a: b for a, b in (headers or {}).items() if 3 * length(text[a:b]) <= budget}
    starts = [p.at for p in pieces]
    for a, b in short.items():  # in the text's order
        end = text.find("\n\n", b)
        if bisect.bisect_right(starts, a) < bisect.bisect_left(starts, end if end >= 0 else len(text)):  # the first table that is cut
            units = _units(text, budget, length, {start: to for start, to in short.items() if start >= a})
            return _fill(text, units, max_chars, overlap, length)
    return pieces


def _fill(text: str, units: list[_Unit], max_chars: int, overlap: int, length: Length) -> list[_Piece]:
    """The units of `text` packed, in order, as `_pack` says."""
    pieces: list[_Piece] = []
    cur, first, shown, stop = "", 0, 0, 0
    header: tuple[int, int] | None = None
    in_row = False
    held: list[tuple[int, _Unit]] = []  # the units in `cur`, each with where it starts there
    for u in units:
        unit, sep, at = u.text, u.sep, u.at
        if not cur:
            cur, first, shown = unit, at, 0
        elif length(f"{cur}{sep}{unit}") <= max_chars:
            cur = f"{cur}{sep}{unit}"
        else:
            pieces.append(_Piece(cur, first, shown, stop, header, in_row))
            tail, held = _tail(cur, overlap - length(sep), length, held) if overlap else ("", [])
            cur, first, shown = (f"{tail}{sep}{unit}", at, len(tail) + len(sep)) if tail else (unit, at, 0)
            header = u.header if u.header is not None and (held[0][1].at if tail else at) > u.header[0] else None
            in_row = u.table and u.starts is None
            if header is not None:
                size = _header_size(header)
                cur, shown = f"{text[slice(*header)]}\n{cur}", shown + size
                held = [(k + size, h) for k, h in held]
        held.append((len(cur) - len(unit), u))
        stop = at + len(unit)  # the end of the last unit in `cur`
    if cur:
        pieces.append(_Piece(cur, first, shown, stop, header, in_row))
    return pieces


def _lead_in(text: str, at: int, lo: int, shown: str) -> str:
    """The line that introduces the list in which `text[at:]` starts with an item, or inside one (a
    later sentence or paragraph of the item, or its words printed after a marker that stands alone
    on the line before): the nearest lead-in on the lines before, past list items only, no further
    back than `lo` (where the chunk's own section starts, in merged text) and `LEAD_IN_SCAN`
    paragraphs, whose list has items of the same kind as the chunk's item (so "(7)" does not take
    the line that introduced "(6)"'s own "(a)", "(b)"). A line between items that is neither an
    item nor a lead-in ends the search unless it continues the item before it: it starts with a
    lowercase letter or a symbol (a sentence fragment, an equation, a quoted insertion, "and"), or
    follows a marker that stands alone on its line. Empty when `text[at:]` starts with neither an
    item nor an item's later part, when an item of another kind starts the list inside its own text
    with no lead-in ("(d) Effect. (1) ..."), when the lead-in holds an item of its own list (text
    run together), or when `shown` (the repeated tail at the chunk's start) holds it. A lead-in
    that opens an item of the chunk's item's kind belongs to that sibling's own sub-list and is
    passed over; one at the end of such an item ("... Disadvantages include:") is not."""
    if at <= lo:
        return ""
    start = at
    for _ in range(2 * LEAD_IN_SCAN):  # paragraphs are separated by a blank line: two newlines each
        start = text.rfind("\n", lo, start)
        if start < 0:
            start = lo
            break
    first = ITEM_START.match(text, at)
    if first is None:
        at = _item_before(text, at, start)
        first = ITEM_START.match(text, at) if at > lo else None
        if first is None:
            return ""
    infos: list[_Line] = []
    last: dict[str, str | None] = {}  # per marker shape: the last item's marker, None after a lead-in
    for line in text[start:at].split("\n"):
        line = line.strip()
        if not line:
            continue
        item = ITEM_START.match(line) or BARE_ITEM.match(line)
        lead, inline, opens = _lead_of(line)
        kind = None
        if item is not None:
            marker = item.group("marker").strip()
            kind = _kind(marker, last.get(_shape(marker)))
        for m in INNER_MARKER.finditer(line, item.end("marker") if item is not None else 0):
            last[_shape(m.group(1))] = m.group(1).strip("().")  # later items on the same line ("...; (g) ...; (h) ...")
        if item is not None:
            last[_shape(marker)] = None if lead else marker.strip("().")
        infos.append(_Line(line, kind, lead, inline, item.end("marker") if item is not None else 0, opens))
    marker = first.group("marker").strip()
    own = _kind(marker, last.get(_shape(marker)))
    after = own  # the kind of the item on the line just after the one looked at
    item_next = True  # whether the line just after the one looked at is an item (not an item's continuation)
    for n in range(len(infos) - 1, -1, -1):
        line, kind, lead, inline, end, opens = infos[n]
        # the lead-in opens a sibling item: its own sub-list; not when the cut "sentence" is a run of
        # bullets reflowed into one line, whose lead-in sits at the end of the last of them
        sibling = kind == own and opens and not (lead.startswith("…") and _run_of(lead, own))
        glued = kind is not None and not sibling and not inline  # the lead-in ends an item of another kind or a sibling
        if lead and (inline or after) == own and not sibling and not _swallows(lead, own) and (item_next or not glued):
            return "" if _shown(lead, shown) else lead  # a glued lead-in followed by a code or example block introduces that
        if kind is None:
            if not lead and _continues(line, infos[n - 1].line if n else "") and _attached(infos, n):
                item_next = False
                continue
            return ""
        item_next = True
        if kind != own and any(_kind(m.group(1)) == own for m in INNER_MARKER.finditer(line, end)):
            return ""  # this item starts the list inside its own text, with no lead-in
        after = kind
    return ""


def _item_before(text: str, at: int, start: int) -> int:
    """Where the item starts in which `text[at:]` begins without a marker of its own: the start of
    the paragraph that holds `at` when that paragraph is an item and `at` is inside it; else the
    bare marker on the line before (alone on its line, or at the end of its lead-in: "... as to—
    (a)"), whose words start at `at`. -1 when `text[at:]` does not start inside an item, or the
    paragraph's start lies before `start`."""
    before = text[start:at]
    body = before.rstrip()
    if not body:
        return -1
    if before[len(body):].count("\n") < 2:  # inside a paragraph: back to its start
        if "\n" in body:
            head = start + body.rfind("\n") + 1  # a hard-wrapped line of the paragraph that is an item of its own
            if ITEM_START.match(text, head) and text[head:at].strip():
                return head
        breaks = list(PARAGRAPH_BREAK.finditer(before))
        if not breaks:
            return -1
        head = start + breaks[-1].end()
        if ITEM_START.match(text, head):
            return head
        body = text[start:head].rstrip()
    line = body.rsplit("\n", 1)[-1].strip()
    bare = BARE_ITEM.fullmatch(line) or TRAILING_ITEM.search(line)
    if bare is None:
        return -1
    return text.rfind(line, start, start + len(body)) + bare.start("marker")


def _continues(line: str, before: str) -> bool:
    """Whether a line that is neither an item nor a lead-in continues the item before it: it starts
    with a lowercase letter or a symbol (a sentence fragment, an equation, a quoted insertion,
    "and"), or `before` (the previous line) is a marker standing alone."""
    if BARE_ITEM.fullmatch(before) is not None:
        return True
    return not (line[0].isupper() or line[0].isdigit() or _COMPOUND.match(line))



def _attached(infos: list[_Line], n: int) -> bool:
    """Whether the run of continuation lines that ends at `infos[n]` hangs off an item: the first
    line before the run is an item or ends with one ("... as to— (a)"), not a bare lead-in (an
    example block or a quoted table after "insert—" belongs to that line, not to the list) and not
    the window's edge."""
    m = n - 1
    while m >= 0 and infos[m].kind is None and not infos[m].lead and _continues(infos[m].line, infos[m - 1].line if m else ""):
        m -= 1
    return m >= 0 and (infos[m].kind is not None or infos[m].inline is not None)


def _shown(lead: str, shown: str) -> bool:
    """Whether `shown` (the overlap tail repeated at the chunk's start) already holds the lead-in, or
    ends with the end of it (the tail may begin inside the lead-in)."""
    tail = shown.rstrip()
    if not tail:
        return False
    k = min(len(lead), len(tail), 24)
    return lead in tail or (k >= 8 and tail.endswith(lead[-k:]))


class _Line(NamedTuple):
    """One line of the look-back window: the item kind it starts with (None when it is not an item),
    its lead-in and the kind of the item that follows that lead-in on the same line, where the
    marker ends, and whether the lead-in opens the line (so belongs to the item it starts)."""

    line: str
    kind: str | None
    lead: str
    inline: str | None
    end: int
    opens: bool


def _lead_of(line: str) -> tuple[str, str | None, bool]:
    """The lead-in of one line or paragraph, and the kind of the item that follows it on the same
    line (None when the list starts on the next line): its last sentence when that ends with ":",
    an em or en dash, "as follows" or "the following"; else the sentence before an inline first
    item ("... Method 2: (i) ...", "types: 1. ...", "occurs: • ...", or a bare "(a)" at the end of the
    line). At most `LEAD_IN_MAX` characters (the start cut, marked "…"); ("", None) when there is
    none. The third value says whether the lead-in opens the line (its last sentence is the whole
    line), so that a lead-in that is a sibling item's own words can be told from one at its end."""
    inline = None
    if LEAD_END.search(line):
        head = line.rstrip()
    else:
        found = list(INLINE_LEAD.finditer(line))
        if not found:
            return "", None, False
        head = line[:found[-1].end()]
        item = ITEM_START.match(line, found[-1].end()) or BARE_ITEM.match(line, found[-1].end())
        inline = _kind(item.group("marker")) if item is not None else None
    sentence = LEAD_SENTENCE_END.split(head)[-1].strip()
    if len(LETTER.findall(sentence)) < 2:
        return "", None, False
    opens = sentence == head.strip()
    if len(sentence) > LEAD_IN_MAX:
        cut = sentence[-(LEAD_IN_MAX - 1):]
        space = cut.find(" ")
        sentence = "…" + (cut[space + 1:] if 0 <= space < 40 else cut)
    return sentence, inline, opens


def _run_of(lead: str, kind: str) -> bool:
    """Whether `lead` (a cut lead-in) holds further bullets of `kind`: several items reflowed into
    one line, so the lead-in at its end belongs to the last of them, not to the first."""
    return any(_kind(m.group(1)) == kind for m in INNER_BULLET.finditer(lead))


def _swallows(lead: str, kind: str) -> bool:
    """Whether `lead` holds, after its start, an item of the kind of the list it would introduce
    (a marker followed by an item's words, not by "and", "or", "to", "through" or "of" as in a
    cross-reference): text of the list run into its lead-in, such as two columns read as one."""
    return any(_kind(m.group(1)) == kind for m in INNER_MARKER.finditer(lead, 1))


def _shape(marker: str) -> str:
    return "(" if marker.startswith("(") else ")" if marker.endswith(")") else "."


def _kind(marker: str, before: str | None = None) -> str:
    """A list marker's kind, so that siblings match: "(ii)" and "(iv)" are one kind, "(b)" another,
    "1.)" a third; a bullet is its own glyph. A lone "i", "v" or "x" is a roman numeral unless the
    item before it (`before`, the last marker of the same shape) is the letter before it: "(i)"
    after "(h)" is a letter."""
    m = marker.strip()
    if m[:4].lower() == "step":
        return "step"
    core = m.strip("().")
    if not core or not core[0].isalnum():
        return m[:1]
    shape = _shape(m)
    if core.isdigit():
        return shape + "1"
    if before is not None and _LETTER_BEFORE.get(core) == before:
        return shape + ("a" if core.islower() else "A")
    if re.fullmatch(r"[ivxlcdm]+", core) and (len(core) > 1 or core in "ivx"):
        return shape + "i"
    if re.fullmatch(r"[IVXLCDM]+", core) and (len(core) > 1 or core in "IVX"):
        return shape + "I"
    return shape + ("a" if core.islower() else "A")


class _Unit(NamedTuple):
    """A part of a text that `_pack` keeps in one piece: it starts at `at` in the text, and `sep` joins it to the unit
    before it in the same piece. `table`: it is a part of a table, or ends with a table. `starts`: for whole rows, the places in
    it where a repeated tail may start: where a row starts, never the rule line (None: at any word, as in running text).
    `header`: from where to where in the text the header of its table stands, when later pieces of the table repeat it."""

    text: str
    sep: str
    at: int
    starts: tuple[int, ...] | None = None
    table: bool = False
    header: tuple[int, int] | None = None


def _units(text: str, budget: int, length: Length, headers: Mapping[int, int]) -> list[_Unit]:
    """The text as units within `budget`: paragraphs (joined by a blank line); a paragraph over the
    budget as sentences, a sentence over the budget cut (joined by a space); a Markdown table
    (`MARKDOWN_TABLE`) over the budget as rows (`_table_units`), also under a first line of text (a heading
    without a letter or digit, "* * *", stays in its section's text, on the line above the table; when the two
    fit the budget together they are one unit, with the rows' starts). `headers`: as in `_pack`."""
    units: list[_Unit] = []
    end = 0
    for para in PARAGRAPH_BREAK.split(text):
        para = para.strip()
        if not para:
            continue
        at = text.find(para, end)
        end = at + len(para)
        whole = length(para) <= budget
        line = 0 if MARKDOWN_TABLE.match(para) else para.find("\n") + 1
        header = headers.get(at + line, at + line) - (at + line)
        rows = _table_units(para[line:], at + line, budget, length, header) if MARKDOWN_TABLE.match(para[line:]) else []
        if rows and whole and line:
            words = (m.end() for m in re.finditer(r"\s+", para[:line]))
            units.append(_Unit(para, "\n\n", at, (0, *words, *(line + k for k in rows[0].starts or ())), True))
            continue
        if rows:
            para = para[:line].rstrip()  # what stands above the table, if anything
        parts = [para] if whole else [part for sent in SENTENCE_BREAK.split(para) for part in _cut(sent, budget, length)]
        for n, part in enumerate(filter(None, parts)):
            at = text.find(part, at)
            units.append(_Unit(part, " " if n else "\n\n", at))
            at += len(part)
        if rows and para:
            rows[0] = rows[0]._replace(sep="\n")
        units.extend(rows)
    return units


def _table_units(table: str, at: int, budget: int, length: Length, header: int = 0) -> list[_Unit]:
    """A Markdown table, which starts at `at` of the text, as units within `budget`: the whole table when it fits, else
    its rows.

    The header row, the rule line under it and the first row after them are one unit, so no piece ends between them.
    When that row does not fit with the other two, it is a unit of its own. A row over the budget is its sentences
    (`_row_parts`); of a first row, the first sentence stays with the header row and the rule line when it fits there, and when it
    is over the budget itself, the part of it that fits. When not even the header row and the rule line fit together, the header
    row is a row like the others and the rule line, which holds no text, is left out: no piece has a rule line without its header
    row. No units when no row of a table that long has text.

    `header`: how many characters of the table are a header that later pieces repeat, the rule line included (0: none). A row
    is then within the budget only together with it; and the header, all its rows, takes the header row's place in the first unit."""
    rows = [m.span() for m in re.finditer(r"[^\n]+", table)]
    if length(table) <= budget:
        return [_Unit(table, "\n\n", at, (0, *(a for a, _b in rows[2:])), True)]
    head = header or rows[1][1]
    data = [row for row in rows[2:] if row[0] > head]

    def under(row: str) -> int:
        """The length of a row, or a part of one, in a piece of its own."""
        return length(f"{table[:header]}\n{row}") if header else length(row)

    parts: list[tuple[int, int, tuple[int, ...] | None]] = []  # (from, to, `starts`)
    if length(table[:head]) > budget:
        data = [rows[0], *data]
    elif data and length(table[:data[0][1]]) <= budget:
        a, b = data.pop(0)
        parts.append((0, b, (0, a)))
    elif data and under(table[data[0][0]:data[0][1]]) > budget:
        a, b = data.pop(0)
        n = _sentence_end(table, a, b)
        if length(table[:n]) > budget:
            n = head if under(table[a:n]) <= budget else _row_cut(table, 0, a, n, budget, length, _text_bars(table, a, b))
        if n <= a:  # no room for text of the row
            n = head
        words = (m.end() for m in re.finditer(r"\s", table[:n]) if m.end() >= a)
        parts = [(0, n, (0, *words)), *_row_parts(table, max(a, n), b, budget, under, inside=n > a)]
    else:
        parts.append((0, head, (0,)))
    for a, b in data:
        parts += [(a, b, (0,))] if under(table[a:b]) <= budget else _row_parts(table, a, b, budget, under)
    units: list[_Unit] = []
    for n, (a, b, starts) in enumerate(parts):
        sep = table[parts[n - 1][1]:a] if n else "\n\n"  # between two parts of a row, what stands between them there
        units.append(_Unit(table[a:b], "\n" if n and "\n" in sep else sep, at + a, starts, True, (at, at + header) if header else None))
    return units


def _sentence_end(table: str, a: int, b: int) -> int:
    """Where the first sentence that ends in `table[a:b]`, a table row or the rest of one, ends, with the bar that closes its
    cell: the cells before it that have no full stop belong to it. The row's end when none does."""
    end = ROW_SENTENCE_END.search(table, a, b)
    return b if end is None else end.end()


def _row_parts(table: str, a: int, b: int, budget: int, length: Length, inside: bool = False) -> list[tuple[int, int, None]]:
    """The row `table[a:b]`, over the budget (or, `inside`, the rest of one), as parts within it: (from, to, None). A part is
    a sentence, as in running text, or a piece of one that is over the budget itself (`_row_cut`). Every part has text:
    empty cells between two parts are in neither, and at the row's end only when they fit."""
    parts: list[tuple[int, int, None]] = []
    bars = _text_bars(table, a, b)
    end = a  # of the sentence that the next text stands in
    while (text := CELL_TEXT.search(table, a, b)) is not None:
        bar = table.rfind("|", a, text.start())  # the bar that opens the cell of that text; -1 inside the cell
        if parts or inside:
            a = bar if bar >= 0 else text.start()
        end = end if end > text.start() else _sentence_end(table, text.start(), b)
        if CELL_TEXT.search(table, end, b) is None and length(table[a:b]) <= budget:
            n = b
        elif end < b and length(table[a:end]) <= budget:
            n = end
        else:
            n = _row_cut(table, a, a, end, budget, length, bars)
        if n > a:
            parts.append((a, n, None))
            a = n
        elif max(bar, text.start()) > a:  # no text within the budget: on to that bar, then to the text itself
            a = bar if bar > a else text.start()
        else:  # a budget too small for a backslash and its bar (or the backslash it stands for): the text alone
            parts.append((a + 1, a + 2, None))
            a += 2
    return parts


def _text_bars(table: str, a: int, b: int) -> list[tuple[int, int]]:
    """Where the bars that are text (`TEXT_BAR`) stand in the row that `table[a:b]` is, or is the rest of."""
    return [m.span() for m in TEXT_BAR.finditer(table, table.rfind("\n", 0, a) + 1, b)]


def _row_cut(table: str, start: int, a: int, b: int, budget: int, length: Length, bars: list[tuple[int, int]]) -> int:
    """Where to end a part that starts at `start` (`a`, or the header row above it) and takes in the piece `table[a:b]` of a row
    as far as the budget goes: after the last cell that ends in the second half of what fits of that piece, else after the last
    text before the place `_cut_place` gives, with the bar that closes its cell; `start` when there is none. Never between a
    backslash and the bar, or the backslash before a bar, that it says is text (`bars`: the row's, `_text_bars`)."""
    n = start + _cut_place(table[start:b], budget, length)
    lo, hi = bars[k - 1] if (k := bisect.bisect_left(bars, (n,))) else (n, n)
    n -= (hi - n) % 2 if n < hi else 0  # inside such a bar: it is made of pairs, counted from its end
    cell = table.rfind(" |", a + 1 + (n - a) // 2, n)
    n = cell + 2 if cell >= 0 else n
    end = max((m.end() for m in CELL_TEXT.finditer(table, start, n)), default=start)
    return end + 2 if start < end <= n - 2 and table[end:end + 2] == " |" else end


def _cut(text: str, budget: int, length: Length) -> list[str]:
    """Cut `text` into parts within `budget` (`_cut_place`)."""
    out: list[str] = []
    rest = text
    while length(rest) > budget:
        n = _cut_place(rest, budget, length)
        out.append(rest[:n].strip())
        rest = rest[n:].strip()
    if rest:
        out.append(rest)
    return out


def _cut_place(text: str, budget: int, length: Length) -> int:
    """Where to cut a text over the budget: at the last space before the limit when one lies in
    the second half of the part, else at the limit."""
    n = _fit(text, budget, length)
    space = text.rfind(" ", 0, n + 1)
    return space if space > n // 2 else n


def _fit(text: str, budget: int, length: Length) -> int:
    """The most leading characters of `text` whose `length` is within `budget` (binary search:
    `length` is taken to grow with the text)."""
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if length(text[:mid]) <= budget:
            lo = mid
        else:
            hi = mid - 1
    return max(lo, 1)


def _tail(text: str, overlap: int, length: Length, held: list[tuple[int, _Unit]]) -> tuple[str, list[tuple[int, _Unit]]]:
    """The last `overlap` units of `text`, from the first word boundary inside them, or, where that is inside
    a whole row of a table, from the next place where a tail may start (`_Unit.starts`). `held`: the units that
    `text` is made of, each with where it starts; those of the tail come back with it."""
    lo, hi = 0, len(text)
    while lo < hi:  # the shortest suffix start whose suffix is within `overlap`
        mid = (lo + hi) // 2
        if length(text[mid:]) <= overlap:
            hi = mid
        else:
            lo = mid + 1
    tail = text[lo:]
    if lo > 0 and tail and not text[lo - 1].isspace():
        cut = re.search(r"\s", tail)
        tail = tail[cut.end():] if cut else ""
    tail = tail.strip()
    at = len(text) - len(tail)
    for start, u in held:
        places = (max(at, start),) if u.starts is None else (start + k for k in u.starts)
        place = next((k for k in places if at <= k < start + len(u.text)), None)
        if place is not None:
            at = place
            break
    else:
        return "", []
    if held[-1][1].table and CELL_TEXT.search(text, at) is None:
        return "", []  # nothing but the bars of empty cells
    rest = []
    for start, u in held:
        if (off := at - start) <= 0:
            rest.append((-off, u))
        elif off < len(u.text):
            starts = None if u.starts is None else tuple(k - off for k in u.starts if k >= off)
            rest.append((0, u._replace(text=u.text[off:], at=u.at + off, starts=starts)))
    return text[at:], rest
