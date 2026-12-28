"""Docling's output as input: its layout labels as hints for a PDF's own lines, or its text items as
the lines themselves.

Two ways in, both from a `DoclingDocument` (the object, its JSON form as a dict, or the path of a
JSON file saved with `save_as_json`):

- Hints (`attach_hints`): the PDF is extracted as usual, so font sizes, bold, bookmarks and the
  printed table of contents still count. Each line that sits inside a Docling item takes that
  item's label: lines of a ``section_header`` or ``title`` become heading candidates whatever
  their style, lines of a ``page_header`` or ``page_footer`` become furniture, and, in strict
  (Free) mode, styled lines that Docling reads as body text, list items, captions or code are
  not headings.
- Lines (`extraction_from_docling`): the document's text items become the lines, so no PDF text
  layer is needed. A Docling document made from a PDF or from scanned pages (through Docling's
  OCR) works. Docling gives no font sizes, so a heading's size stands in for its level when
  Docling's levels differ (its heading-hierarchy stage, or markup headings), and is read from the
  height of its box otherwise.

A document whose items carry no page numbers (one that Docling made from a Word, HTML, Markdown,
AsciiDoc or plain-text file, or another format without pages) is read too, as one run of text in
Docling's reading order (`DoclingHints.no_pages`):

- Only Docling's body layer is read, item by item: an item of the body tree is read when its own
  content layer is body, whatever the layers of the items above it; the furniture tree is never
  read. What is outside it (a Word file's headers, footers, comments, hidden text, footnotes and
  endnotes; a web page's title and the text Docling's HTML reader sets apart before the first
  heading) is in no output. What Docling keeps in the body is read, page furniture included (a
  site's navigation, a footer that holds a heading).
- The document is read as blocks (`_blocks`): a paragraph or list item that Docling stores as runs
  of bold, italic, linked or code text (an ``inline`` group) is one block, and a heading whose text
  sits in such runs keeps its label. A table is read once, row by row; a cell whose own text is
  blank, or whose group holds a table, a picture or a heading, is read from its group, whose blocks
  follow the cell's row.
- In both kinds, a table of two or more rows and two or more columns keeps its cells by column in
  `DoclingHints.rows` (`_cells_by_row` says which tables do not), and the text exports print it as a Markdown
  table (`export.table_paragraph`); the lines, and so `tree.text`, keep one line of words per row.
- The sections are the headings Docling labels in the body layer, a contents list's own heading
  aside: in the free mode no rule adds, drops or joins one, and a printed contents list is text.
- Headings take their size and level from Docling's levels, the lowest level used as 1. When a
  document has more than one title, or a title after other headings, each title is a top-level
  section with the other headings one level under it, except in a Word file whose headings use two
  or more levels: there a title is a top-level section and the headings keep Docling's levels. A
  single title before every other heading stays the document's title.
- What needs pages is switched off, not guessed: the running header and footer rules (only the
  items that Docling itself labels as page headers or footers are left out of the text), and every
  page number and box of the result is None.
- `DoclingHints.notes_left_out` and `DoclingHints.intro_left_out` count the footnotes and endnotes
  outside the body layer, and the words a web page's body tree holds outside the body layer before
  its first heading; `SectionTree.warnings` gives both.

`has_pages` says which kind an extraction is. Used as hints for a PDF (`attach_hints`), such a
document gives no hints.

docling-core is not needed: everything here reads the JSON form (`export_to_dict()`).
"""

from __future__ import annotations

import json
import math
import os
import re
import unicodedata
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NamedTuple

from section_anything.errors import ConfigError
from section_anything.export import table_row, table_rule
from section_anything.extract import CONTROL, Extraction, Line, OutlineItem, Page
from section_anything.markers import canon

HEADING = frozenset({"section_header", "title"})
FURNITURE = frozenset({"page_header", "page_footer"})
NOTE = "footnote"  # page footnotes, and the notes of tables and pictures
BODY_SIZE = 10.0  # Docling gives no font sizes: body lines get this one, headings a bigger one
# Hints from Docling's output of another PDF would label lines at random. Of the PDF's lines inside
# Docling's text boxes, the share whose text is in the text of a box that holds them was 0.57 to
# 1.00 on 26 matching pairs (slides lowest) and 0.00 to 0.24 with each document's JSON swapped for
# another's (F041's documents, 2 Nov 2026).
MIN_AGREEMENT = 0.4


Row = tuple[int, tuple[str, ...]]  # a row of a table printed as a Markdown table: the table's number, its cells by column


class GridRow(NamedTuple):
    """A row of a table printed as a Markdown table: its cells by column and, in the table's first row, how many of its rows
    are header rows (`_header_rows`)."""

    cells: tuple[str, ...]
    header: int = 0


@dataclass
class DoclingHints:
    """Docling's labels for the lines of an extraction (line indexes)."""

    headers: set[int] = field(default_factory=set)
    furniture: set[int] = field(default_factory=set)
    body: set[int] = field(default_factory=set)  # any other labelled text: text, list items, captions, code
    item: dict[int, int] = field(default_factory=dict)  # heading line -> its Docling item, to keep items apart
    in_picture: set[int] = field(default_factory=set)  # text read out of a picture, captions aside (Docling's lines only)
    lines_from_docling: bool = False  # the lines (and any outline) are Docling's own, not a PDF's
    # Lines from Docling items labelled ``footnote`` -> their item, numbered in reading order (a note that runs onto
    # the next page is one item with a line on each page). Only for Docling's own lines; read only by
    # `section(..., separate_footnotes=True)`.
    notes: dict[int, int] = field(default_factory=dict)
    # The document has no page provenance (`extraction_from_docling` of a Word, HTML or Markdown conversion): its
    # lines sit on one page that is never reported, in boxes that keep only the reading order and the items apart.
    no_pages: bool = False
    mimetype: str | None = None  # Docling's `origin.mimetype` of such a document, when it gives one
    notes_left_out: int = 0  # such a document's footnotes and endnotes outside the body layer: not read
    intro_left_out: int = 0  # words a web page holds outside the body layer before its first heading: not read
    # Heading lines of such a document that are a contents list's own heading (`_contents_heads`): no section
    contents_heads: set[int] = field(default_factory=set)
    # Lines that are rows of a table the text exports print as a Markdown table (`_cells_by_row`). The cells with
    # text, joined by a space, are the line's text. The rows of a table printed as words are not here.
    rows: dict[int, Row] = field(default_factory=dict)
    # The first line of such a table -> how many of its rows, from that line on, are its header (`_header_rows`). A table
    # without a header is not here: its first row is printed over the rule line, but is a row like the others.
    table_heads: dict[int, int] = field(default_factory=dict)
    odd_tables: int = 0  # tables printed as words because a cell has no usable row or column number (`_odd`)
    tables_over_cap: int = 0  # tables printed as words to keep the text within the character cap (`cap_tables`)

    def __setstate__(self, state: dict[str, Any]) -> None:
        """An object pickled by an older release gets the fields it lacks: its tables stay words."""
        self.__dict__.update({**vars(DoclingHints()), **state})

    def add_row(self, i: int, table: int, row: GridRow) -> None:
        """Line `i` is this row of the table with this number."""
        self.rows[i] = (table, row.cells)
        if row.header:
            self.table_heads[i] = row.header

    def same_item(self, a: int, b: int) -> bool:
        """Lines `a` and `b` belong to one Docling heading, or Docling does not say otherwise."""
        return a not in self.item or b not in self.item or self.item[a] == self.item[b]


def is_docling_document(obj: Any) -> bool:
    """A `DoclingDocument`, its JSON form as a dict, or the path of a ``.json`` file (checked when read)."""
    if isinstance(obj, Mapping):
        return obj.get("schema_name") == "DoclingDocument"
    if isinstance(obj, str | os.PathLike):
        return Path(obj).suffix.lower() == ".json"
    return type(obj).__name__ == "DoclingDocument" and hasattr(obj, "export_to_dict")


def as_dict(doc: Any) -> dict:
    if isinstance(doc, str | os.PathLike):
        try:
            d = json.loads(Path(doc).read_text(encoding="utf-8"))
        except OSError as exc:
            raise ConfigError(f"cannot read the Docling JSON {os.fspath(doc)!r}: {exc.strerror or exc}") from None
        except ValueError:  # also UnicodeDecodeError
            raise ConfigError(f"{os.fspath(doc)!r} is not JSON: expected a DoclingDocument saved as JSON") from None
        if not isinstance(d, dict):
            raise ConfigError(f"{os.fspath(doc)!r} is not a DoclingDocument's JSON")
    elif isinstance(doc, Mapping):
        d = dict(doc)
    elif hasattr(doc, "export_to_dict"):
        d = doc.export_to_dict()
    else:
        raise TypeError(f"expected a DoclingDocument, its JSON as a dict or a .json path, got {type(doc).__name__}")
    if d.get("schema_name") != "DoclingDocument":
        raise ConfigError("not a DoclingDocument: its JSON has no schema_name 'DoclingDocument'")
    return d


def hints_of(ext: Extraction) -> DoclingHints | None:
    return ext._derived.get("docling")


def has_pages(ext: Any) -> bool:
    """False only for the lines of a Docling document without page provenance (`DoclingHints.no_pages`): its page
    numbers and boxes mean nothing and are never reported, and the rules that need pages are off."""
    hints = getattr(ext, "_derived", {}).get("docling")
    return hints is None or not hints.no_pages


def _resolve(d: dict, ref: str) -> dict:
    _, kind, idx = ref.split("/")
    return d[kind][int(idx)]


def _items(d: dict) -> Iterator[dict]:
    """Every item of the body tree, then of the furniture tree, depth first in reading order."""
    seen: set[str] = set()
    for root in ("body", "furniture"):
        stack = [c["$ref"] for c in reversed(d.get(root, {}).get("children", []))]
        while stack:
            ref = stack.pop()
            if ref in seen:
                continue
            seen.add(ref)
            item = _resolve(d, ref)
            yield item
            stack.extend(c["$ref"] for c in reversed(item.get("children", [])))


def _in_picture(d: dict, item: dict) -> bool:
    """Docling places the item inside a picture: its parent, or a parent further up towards the body, is a
    picture. Such text was read out of the picture itself: a chart's words, a diagram's labels, or scraps of a
    logo or a decoration. Docling also stores a picture's caption under the picture; the caller sets captions
    apart by their label."""
    seen: set[str] = set()
    try:
        while True:
            ref = (item.get("parent") or {}).get("$ref", "")
            if ref.startswith("#/pictures/"):
                return True
            if ref.count("/") != 2 or ref in seen:  # the body or the furniture tree, no parent, or a loop
                return False
            seen.add(ref)
            item = _resolve(d, ref)
    except (KeyError, IndexError, TypeError, ValueError, AttributeError):  # a parent that does not resolve
        return False


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", CONTROL.sub("", text or "")).strip()


def _box(prov: dict, page_height: float) -> tuple[float, float, float, float]:
    """(x0, y0, x1, y1) with the origin at the page's bottom left."""
    b = prov["bbox"]
    if b.get("coord_origin", "BOTTOMLEFT") == "TOPLEFT":
        return b["l"], page_height - b["b"], b["r"], page_height - b["t"]
    return b["l"], b["b"], b["r"], b["t"]


MAX_COLUMNS = 50  # a table with text in more columns than this is printed as words (`_grid`)


def _odd(item: dict) -> bool:
    """The item is a table with a cell that does not start in a whole row and column number from 0 up: the number is
    missing, null, text, a fraction or negative. Docling always writes both; a hand-edited JSON may not."""
    data = item.get("data")
    cells = data.get("table_cells") if isinstance(data, Mapping) else None
    return isinstance(cells, list | tuple) and any(
        not (type(n) is int and n >= 0) for c in cells if isinstance(c, Mapping)
        for n in (c.get("start_row_offset_idx"), c.get("start_col_offset_idx")))


def _grid(rows: list[list[tuple[dict, str]]]) -> list[tuple[str, ...]] | None:
    """The cells by column of each row of a table, or None when it has fewer than two rows with text or two columns, or
    text in more than `MAX_COLUMNS` columns. `rows`: the rows with text, each its cells as (cell, the text it has in the
    row's line), in the line's order.

    A cell stands in the first of the columns it covers and leaves the others empty; two cells that start in one column
    are joined by a space. Every column is kept up to `MAX_COLUMNS`; in a wider table (a sheet whose title is merged
    over all its columns) only those with text are. The table's own ``num_cols`` is not read: a table is as wide as its
    cells reach."""
    ends = [(c["start_col_offset_idx"], c.get("end_col_offset_idx")) for row in rows for c, _text in row]
    width = max((max(col + 1, end if type(end) is int else 0) for col, end in ends), default=0)
    if len(rows) < 2 or width < 2:
        return None
    texts = [[(c["start_col_offset_idx"], piece) for c, text in row if (piece := _clean(text))] for row in rows]
    columns = range(width) if width <= MAX_COLUMNS else sorted({col for row in texts for col, _piece in row})
    if not 2 <= len(columns) <= MAX_COLUMNS:
        return None
    at = {col: n for n, col in enumerate(columns)}
    grid = []
    for row in texts:
        cells: list[list[str]] = [[] for _col in columns]
        for col, piece in row:
            cells[at[col]].append(piece)
        grid.append(tuple(" ".join(pieces) for pieces in cells))  # joined once: a cell's text is not copied for each piece
    return grid


def _header_rows(rows: list[list[tuple[dict, str]]]) -> int:
    """How many rows at the top of a table are its header: those before the first row in which Docling marks no cell as
    ``column_header``. One marked cell is enough (Docling often marks the first cell of a header row as a row header
    only). 0 when every row is marked, as no row stands under such a header, and when each of the marked rows is a title
    (`_is_title`), which names no column."""
    marked = next((n for n, row in enumerate(rows) if not any(c.get("column_header") is True for c, _text in row)), 0)
    return 0 if all(_is_title(row) for row in rows[:marked]) else marked


def _is_title(row: list[tuple[dict, str]]) -> bool:
    """The row's only text stands in one cell over two or more columns: a title over the table or a part of it."""
    cells = [c for c, text in row if _clean(text)]
    if len(cells) != 1:
        return False
    end = cells[0].get("end_col_offset_idx")
    return type(end) is int and end - cells[0]["start_col_offset_idx"] > 1


def _cells_by_row(d: dict, item: dict, rows: list[list[tuple[dict, str]]]) -> list[GridRow] | list[None]:
    """For each of a table's rows with text (`rows`, as `_grid` takes them): its cells by column, to print the table as a
    Markdown table, or None in every row to print it as words: a table that is no grid of at least two rows and two
    columns (`_grid`), whose cells have no usable place (`_odd`), or with a cell whose text stands in blocks of its own
    (`_holds_blocks`)."""
    grid = None if _odd(item) else _grid(rows)
    if grid is None or _holds_blocks(d, item):
        return [None] * len(rows)
    return [GridRow(cells, 0 if n else _header_rows(rows)) for n, cells in enumerate(grid)]


def _table_rows(d: dict, item: dict) -> list[tuple[str, GridRow | None]]:
    """A table's rows with text, for a document with pages: each row's words, and its cells (`_cells_by_row`)."""
    cells: dict[int, list[tuple[int, str, dict]]] = {}
    for c in (item.get("data") or {}).get("table_cells", []):
        cells.setdefault(c.get("start_row_offset_idx", 0), []).append((c.get("start_col_offset_idx", 0), c.get("text", ""), c))
    lines, rows = [], []
    for _n, row in sorted(cells.items(), key=lambda kv: kv[0]):
        row.sort(key=lambda c: c[:2])
        if text := _clean(" ".join(t for _col, t, _c in row)):
            lines.append(text)
            rows.append([(c, t) for _col, t, c in row])
    return list(zip(lines, _cells_by_row(d, item, rows), strict=True))


def _pieces(d: dict) -> Iterator[tuple[dict, int, str, tuple[float, float, float, float], tuple[int, GridRow] | None]]:
    """(item, page, text, box, row) for each text item and table row, one per page an item is on; `row` only for a row
    of a table printed as a Markdown table."""
    tables = 0
    heights = {int(n): p["size"]["height"] for n, p in d.get("pages", {}).items()}
    for item in _items(d):
        provs = [p for p in item.get("prov") or [] if p.get("page_no") in heights]
        if not provs:
            continue
        if "data" in item and "table_cells" in (item.get("data") or {}):
            box = _box(provs[0], heights[provs[0]["page_no"]])
            tables += 1
            for text, cells in _table_rows(d, item):
                yield item, provs[0]["page_no"], text, box, None if cells is None else (tables, cells)
            continue
        text = item.get("text")
        if not isinstance(text, str):
            continue
        for p in provs:
            span = p.get("charspan") or [0, len(text)]
            piece = _clean(text[span[0]:span[1]] if len(provs) > 1 else text)
            if piece:
                yield item, p["page_no"], piece, _box(p, heights[p["page_no"]]), None


def _read(d: dict) -> list[tuple[dict, int, str, tuple[float, float, float, float], tuple[int, GridRow] | None]]:
    try:
        return list(_pieces(d))
    except (KeyError, IndexError, TypeError, ValueError, AttributeError) as exc:  # a hand-edited or truncated JSON
        raise ConfigError(f"malformed DoclingDocument JSON ({type(exc).__name__}: {exc})") from None


INLINE = "inline"  # Docling's group of runs (bold, italic, linked or code text) that make one paragraph or heading
MAX_LEVEL = 100  # a section_header level above this, below 1, or not a whole number is read as no level
# Docling's `origin.mimetype` of a Word file: its titles are no chapters (`_extraction_without_pages`)
WORD_MIMETYPES = frozenset({
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.template",
    "application/vnd.ms-word.document.macroenabled.12",
    "application/vnd.ms-word.template.macroenabled.12",
    "application/msword",
})
# Docling's `origin.mimetype` of a web page, whose HTML reader sets the text before the first heading apart
WEB_MIMETYPES = frozenset({"text/html", "application/xhtml+xml"})


def _level(item: dict) -> int | None:
    """Docling's level of a heading item, or None when it gives none or one that is not a whole number from 1 to
    `MAX_LEVEL` (Docling writes only such numbers; a hand-edited JSON may not)."""
    lv = item.get("level")
    return lv if isinstance(lv, int) and not isinstance(lv, bool) and 1 <= lv <= MAX_LEVEL else None


def _first_inline(d: dict, item: dict) -> dict | None:
    """The inline group that holds the text of an item whose own text is blank, as docling-core reads it: its first
    child, which for a title, a heading or a list item may be followed by more children (the section's body, a list
    item's sub-list), and for any other item must be its only child."""
    kids = item.get("children") or []
    text = item.get("text")
    if not kids or (isinstance(text, str) and text.strip()):
        return None
    if len(kids) > 1 and item.get("label") not in HEADING | {"list_item"}:
        return None
    first = _resolve(d, kids[0]["$ref"])
    return first if first.get("label") == INLINE else None


def _set_apart_parts(parts: list[str]) -> str:
    """The parts of an item inside an inline group that is not a run (one with children of its own): joined by a
    space and set apart by a space on both sides; nothing when none has text."""
    kept = [p for p in parts if p.strip()]
    return f" {' '.join(kept)} " if kept else ""


def _predates_inline_spacing(d: dict) -> bool:
    """The JSON was saved before docling-core's schema 1.11.0, whose runs do not carry the spaces between them:
    docling-core puts one space between such runs when it loads the file, and so does this reading. A JSON without a
    version is read as it is, as docling-core does."""
    m = re.match(r"^(\d+)\.(\d+)\.\d+", d.get("version") if isinstance(d.get("version"), str) else "")
    return m is not None and (int(m.group(1)), int(m.group(2))) < (1, 11)


def _join_runs(parts: list[str], spaced: bool) -> str:
    """The runs of an inline group joined: as they are, or (`spaced`, a JSON older than schema 1.11.0) with one space
    between the runs that have text."""
    return " ".join(p for p in parts if p) if spaced else "".join(parts)


def _inline_text(d: dict, group: dict, seen: set[str], read: bool = True,
                 spaced: bool = False) -> tuple[str, set[str], str, set[str]]:
    """The text of an inline group: (the runs that are read, their labels, the runs left out, their labels).

    A run is read when `read` and its own content layer is body, whatever the group's layer. The runs are joined as
    they are (each run carries its own spaces, so a word split across runs stays one word; `spaced`: with one space
    between runs, for a JSON older than schema 1.11.0), a nested inline group likewise; any other item with children
    gives its own text and its children's, joined by a space and set apart by a space on both sides; a table gives its
    rows (`_rows_and_groups`), set apart the same way; a picture or an empty run adds nothing. Labels are those of
    the runs with text. Every ref read is marked in `seen`. Walked without recursion."""
    labels: tuple[set[str], set[str]] = (set(), set())
    stack: list[tuple[dict, Iterator[dict], list[str], list[str]]] = [
        (group, iter(group.get("children") or []), [], [])]
    while True:
        node, kids, kept, left = stack[-1]
        child_ref = next(kids, None)
        if child_ref is not None:
            ref = child_ref["$ref"]
            if ref in seen:
                continue
            seen.add(ref)
            child = _resolve(d, ref)
            text = child.get("text") if child.get("label") != INLINE else None
            own = text if isinstance(text, str) else ""
            if "table_cells" in (child.get("data") or {}):
                # A table inside the group: its rows, read once (a cell's group whose text is the cell's is not read
                # again; any other group under the table is read as the table's children).
                rows, from_text = _rows_and_groups(d, child, {c["$ref"] for c in child.get("children") or []})
                seen.update(from_text)
                own = _set_apart_parts([row for row, _groups, _cells in rows])
            keep = read and _in_body(child)
            if own.strip():
                labels[0 if keep else 1].add(child.get("label") or "text")
            if not child.get("children"):
                (kept if keep else left).append(own)
                continue
            stack.append((child, iter(child["children"]), [own] if keep else [], [] if keep else [own]))
            continue
        stack.pop()
        if node.get("label") == INLINE:
            kept_text, left_text = _join_runs(kept, spaced), _join_runs(left, spaced)
        else:
            kept_text, left_text = _set_apart_parts(kept), _set_apart_parts(left)
        if not stack:
            return kept_text, labels[0], left_text, labels[1]
        stack[-1][2].append(kept_text)
        stack[-1][3].append(left_text)


def _holds_table_picture_or_heading(d: dict, ref: str, known: dict[str, bool]) -> bool:
    """The item at `ref`, or an item under it, is a table, a picture or a heading of the body layer. `known`: the answers
    so far for items of this document. This walk adds its own, so many cells that share a group do not walk it again."""
    stack, seen = [ref], set()
    parent: dict[str, str] = {}  # the item that each item was first met under
    while stack:
        r = stack.pop()
        if r in seen or known.get(r) is False:
            continue
        seen.add(r)
        it = _resolve(d, r)
        if (known.get(r) or r.startswith(("#/tables/", "#/pictures/")) or "table_cells" in (it.get("data") or {})
                or it.get("label") in ("picture", "chart") or (it.get("label") in HEADING and _in_body(it))):
            while r != ref:
                known[r] = True
                r = parent[r]
            known[ref] = True
            return True
        for c in it.get("children") or []:
            stack.append(c["$ref"])
            parent.setdefault(c["$ref"], r)
    known.update(dict.fromkeys(seen, False))
    return False


def _cell_group(d: dict, cell: Mapping[str, Any], kids: set[str], known: dict[str, bool]) -> str | None:
    """The group under the table (`kids`: the table's children) that a cell is read from, or None: the cell is read from
    its own text. A cell is read from its group when its own text is blank, or when the group holds a table, a picture
    or a heading (`known`: as `_holds_table_picture_or_heading` takes it, one for the cells of a table)."""
    ref = (cell.get("ref") or {}).get("$ref")
    if ref in kids and (not (cell.get("text") or "").strip() or _holds_table_picture_or_heading(d, ref, known)):
        return ref
    return None


def _gives_text(d: dict, refs: Iterable[str]) -> bool:
    """One of the items at `refs`, or an item under one, has text: its own, a cell's or a caption's. A picture without a
    caption and an empty group have none."""
    stack, seen = list(refs), set()
    while stack:
        r = stack.pop()
        if r in seen:
            continue
        seen.add(r)
        it = _resolve(d, r)
        cells = (it.get("data") or {}).get("table_cells") or []
        if any(_clean(t) for t in [it.get("text"), *(c.get("text") for c in cells)] if isinstance(t, str)):
            return True
        stack.extend(c["$ref"] for c in [*(it.get("children") or []), *(it.get("captions") or [])])
    return False


def _holds_blocks(d: dict, item: dict) -> bool:
    """A cell of the table is read from a group of its own that gives text (`_cell_group`, `_gives_text`): paragraphs, a
    heading, another table, or text beside a picture. Those blocks are read after the cell's row, so the table is
    printed as words (a table used for layout is one such). True as well when the JSON of such a cell cannot be read."""
    try:
        kids = {c["$ref"] for c in item.get("children") or []}
        known: dict[str, bool] = {}
        groups = {_cell_group(d, c, kids, known) for c in (item.get("data") or {}).get("table_cells", [])}
        return _gives_text(d, groups - {None})
    except (KeyError, IndexError, TypeError, ValueError, AttributeError):
        return True


def _rows_and_groups(d: dict, item: dict, kids: set[str]) -> tuple[list[tuple[str, list[str], GridRow | None]], set[str]]:
    """A table's rows for a document without pages: [(row text, the cell groups read after the row, the row's cells by
    column when the table is printed as a Markdown table, `_cells_by_row`)] in row order, and the refs of the cell groups
    whose text is the cell's own (not read again).

    A cell that refers to a group under the table (a cell with bold, a link or code) is read from its text, as the
    row prints it; when the cell's own text is blank, or its group holds a table, a picture or a heading, the row
    prints the cell empty and the group's blocks follow the row (cells of a row in
    column order; a cell that spans rows or columns is one cell, in its first row)."""
    cells: dict[int, list[tuple[int, str, str | None, dict]]] = {}
    from_text: set[str] = set()
    known: dict[str, bool] = {}
    for c in (item.get("data") or {}).get("table_cells", []):
        ref = (c.get("ref") or {}).get("$ref")
        group = _cell_group(d, c, kids, known)
        if ref in kids and group is None:
            from_text.add(ref)
        cells.setdefault(c.get("start_row_offset_idx", 0) or 0, []).append(
            (c.get("start_col_offset_idx", 0) or 0, "" if group else c.get("text") or "", group, c))
    rows = []
    for _n, row in sorted(cells.items(), key=lambda kv: kv[0]):
        row.sort(key=lambda x: x[0])
        groups: list[str] = []
        for _col, _text, group, _c in row:
            if group and group not in groups:
                groups.append(group)
        rows.append((_clean(" ".join(t for _col, t, _g, _c in row)), groups, [(c, t) for _col, t, _g, c in row]))
    by_row = iter(_cells_by_row(d, item, [row for text, _groups, row in rows if text]))
    return [(text, groups, next(by_row) if text else None) for text, groups, _row in rows], from_text


@dataclass
class Block:
    """One block of a document without pages, in reading order: a heading, a paragraph (an inline group's runs
    joined), a list item, a code block, a caption, a note, or one row of a table (the rows of a table that follow
    one another share its block number)."""

    item: dict  # the item that gives the label, level and parent: a heading or list item that holds an inline group
    k: int  # block number in reading order
    text: str  # cleaned
    label: str
    body: bool  # in Docling's body layer: in the body tree, its own content layer body
    root: str = "body"  # the tree it hangs in: Docling's body tree or its furniture tree
    cells: GridRow | None = None  # a row of a table printed as a Markdown table


# Letters that render blank: braille blank, Hangul fillers
BLANK_LETTERS = frozenset("\u2800\u3164\u115f\u1160\uffa0")


def _visible(text: str) -> bool:
    """`text` has a character that shows: not only spaces, zero-width or other format characters, control characters,
    combining marks or letters that render blank (`BLANK_LETTERS`)."""
    return any(not (unicodedata.category(c)[0] in "ZM" or unicodedata.category(c) in ("Cc", "Cf")
                    or c in BLANK_LETTERS) for c in text)


def _captions(d: dict) -> tuple[dict[str, list[str]], list[str]]:
    """({item -> the captions it lists}, those captions in order) for the items that hang in the body tree.

    docling-core's text export prints a caption that a table, a picture, code or a formula lists in ``captions`` with
    that item (before a table or picture, after code or a formula) and nowhere else, wherever Docling stores it."""
    holders: dict[str, list[str]] = {}
    for kind in ("tables", "pictures", "texts"):
        for it in d.get(kind) or []:
            caps = [c["$ref"] for c in it.get("captions") or [] if str(c.get("$ref", "")).startswith("#/texts/")]
            if caps and it.get("self_ref"):
                holders[it["self_ref"]] = caps
    if not holders:
        return {}, []
    reach: set[str] = set()
    stack = [c["$ref"] for c in d.get("body", {}).get("children", [])]
    while stack:
        ref = stack.pop()
        if ref in reach:
            continue
        reach.add(ref)
        stack.extend(c["$ref"] for c in _resolve(d, ref).get("children") or [])
    holders = {h: caps for h, caps in holders.items() if h in reach}
    return holders, list(dict.fromkeys(c for caps in holders.values() for c in caps))


def _blocks(d: dict) -> Iterator[Block]:
    """The document as blocks in Docling's reading order (body tree, then furniture tree), every block with text.

    Only an item of the body tree whose own content layer is body is in the body layer (`Block.body`), whatever the
    layers of the items above it; nothing of the furniture tree is. An inline group gives one block of the runs that
    are in the body layer by their own layer, and one more, outside the body layer, of the runs left out (labelled
    ``footnote`` when all of those are notes); in a JSON older than schema 1.11.0 the runs get one space between
    them (`_predates_inline_spacing`). A title, heading or list item whose text sits in an inline group takes that
    text; when the item itself is outside the body layer, its runs that are in it are a paragraph. A heading with no
    character that shows (`_visible`) gives no block, as an empty one. A table gives one block per row
    (`_rows_and_groups`), and a cell group read after a row gives its own blocks there. A caption that an item of
    the body tree lists is read with that item, as docling-core's text export prints it (`_captions`); one whose item
    is never read on its own (inside a group of runs) is read at the end of the body tree. Walked without
    recursion."""
    seen: set[str] = set()
    k = 0
    rows_of: tuple[int, int] | None = None  # (id of the table, its block number) while its rows follow one another
    spaced = _predates_inline_spacing(d)
    holders, held = _captions(d)
    waiting = set(held)  # captions not yet read with their item
    for root in ("body", "furniture"):
        stack: list[tuple] = [("ref", c["$ref"]) for c in reversed(d.get(root, {}).get("children", []))]
        while True:
            if not stack and root == "body":
                # captions whose item was never read as an item of its own (it sits in a group of runs)
                stack = [("cap", c) for c in reversed(held) if c in waiting and c not in seen]
            if not stack:
                break
            task = stack.pop()
            if task[0] == "row":
                _kind, table, text, body, cells = task
                if rows_of is None or rows_of[0] != id(table):
                    rows_of = (id(table), k)
                    k += 1
                yield Block(table, rows_of[1], text, table.get("label") or "table", body, root, cells)
                continue
            if task[0] == "own":
                _kind, item, found = task
                for text, kind, inside in found:
                    piece = _clean(text)
                    if piece and (kind not in HEADING or _visible(piece)):
                        rows_of = None
                        yield Block(item, k, piece, kind, inside, root)
                        k += 1
                continue
            ref = task[1]
            if task[0] == "cap":
                waiting.discard(ref)
            elif ref in waiting:
                continue  # a caption: read with the item that lists it
            if ref in seen:
                continue
            seen.add(ref)
            item = _resolve(d, ref)
            body = root == "body" and _in_body(item)
            kids = [c["$ref"] for c in item.get("children") or []]
            label = item.get("label")
            caps = [("cap", c) for c in holders.get(ref, []) if c in waiting]
            found: list[tuple[str, str, bool]] = []  # (text, label, body) of the blocks this item gives
            if label == INLINE:
                text, labels, left, left_labels = _inline_text(d, item, seen, root == "body", spaced)
                found.append((text, NOTE if labels == {NOTE} else "text", True))
                found.append((left, NOTE if left_labels == {NOTE} else "text", False))
                kids = []
            elif "data" in item and "table_cells" in (item.get("data") or {}):
                rows, from_text = _rows_and_groups(d, item, set(kids))
                seen.update(from_text)  # their text is the cell's, already in its row
                later: list[tuple] = list(caps)
                for row, groups, cells in rows:
                    if row:
                        later.append(("row", item, row, body, cells))
                    later.extend(("ref", g) for g in groups)
                read = {g for _row, groups, _cells in rows for g in groups}
                later.extend(("ref", c) for c in kids if c not in read and c not in from_text)
                stack.extend(reversed(later))
                continue
            else:
                group = _first_inline(d, item) if isinstance(item.get("text"), str) else None
                if group is not None:
                    seen.add(kids[0])
                    text, _labels, left, left_labels = _inline_text(d, group, seen, root == "body", spaced)
                    kids = kids[1:]
                    if body:
                        found.append((text, label or "text", True))
                        found.append((left, NOTE if left_labels == {NOTE} else "text", False))
                    else:  # the item is outside the body layer: its runs that are in it are a paragraph
                        found.append((text, "text", True))
                        found.append((left, label or "text", False))
                elif isinstance(item.get("text"), str):
                    found.append((item["text"], label or "text", body))
            own: list[tuple] = [("own", item, found)]
            # docling-core prints the captions of code and formulas after them, of tables and pictures before them
            order = own + caps if label in ("code", "formula") else caps + own
            stack.extend(reversed(order + [("ref", c) for c in kids]))


def _unpaged_pieces(blocks: list[Block]) -> Iterator[tuple[dict, int, str]]:
    """(item, block number, text) for each block of the body layer (`_blocks`), page provenance ignored: the reading
    of a document none of whose items has a page (`_pieces` finds nothing). The item of a block whose label or layer
    is not its item's own (a paragraph of runs, the runs of a hidden group that are visible) is a copy of the item
    with the block's label, in the body layer."""
    for b in blocks:
        if b.body:
            same = b.item.get("label") == b.label and _in_body(b.item)
            yield (b.item if same else {**b.item, "label": b.label, "content_layer": "body"}), b.k, b.text


def _read_unpaged(d: dict) -> list[Block]:
    try:
        return list(_blocks(d))
    except (KeyError, IndexError, TypeError, ValueError, AttributeError) as exc:
        raise ConfigError(f"malformed DoclingDocument JSON ({type(exc).__name__}: {exc})") from None


def _set_apart(blocks: list[Block], mimetype: str | None) -> tuple[int, int]:
    """What Docling keeps outside its body layer and this reading leaves out, for the warnings: (footnotes and
    endnotes, words before the first heading). Notes are counted per block (a note stored as several runs counts
    once). Words are counted only for a web page (``text/html`` or ``application/xhtml+xml``: Docling's HTML reader
    sets the text before the first heading apart by default, option ``infer_furniture``) that has a heading in its
    body layer: the blocks of the body tree outside the body layer before that heading, headings, page headers and
    footers and notes aside."""
    notes = words = 0
    heading = False
    for b in blocks:
        if b.body:
            heading = heading or b.label in HEADING
            continue
        if b.label == NOTE:
            notes += 1
        elif b.root == "body" and not heading and b.label not in HEADING | FURNITURE:
            words += len(b.text.split())
    return notes, (words if heading and mimetype in WEB_MIMETYPES else 0)


def _in_body(item: dict) -> bool:
    """Docling puts the item in its body layer (not furniture such as a Word header or footer, notes, hidden text or
    a background)."""
    return (item.get("content_layer") or "body") == "body"


PLACE_WIDTH = 612.0  # the width of every placeholder box of a document without pages
CONTENTS_ENTRY_MAX_WORDS = 16  # a paragraph line of a contents list: at most this many words
TITLE_END = ":.¶§#"  # what a contents title may carry at its end, spaces aside: "Contents:", "Contents.", "Contents¶"
WIDE_GAP = re.compile(r"[ \t]{2,}|\t")  # a run of spaces and tabs that is not one space
PAGE_NUMBER = re.compile(r"\d{1,4}|[ivxlc]{1,7}", re.I)  # a page-like number: 1 to 4 digits or a roman numeral
# A list item's own mark at the start: "a)", "b.", "ii)"
ITEM_MARK = re.compile(r"^\s*(?:[a-z]|[ivxlc]{1,7})[.)]\s+", re.I)


def _title_text(text: str) -> str:
    """A heading's text without spaces at its ends and without the closing marks of `TITLE_END` (plain string
    steps: the time grows with the text's length only)."""
    end = len(text)
    while end and (text[end - 1].isspace() or text[end - 1] in TITLE_END):
        end -= 1
    return text[:end].strip()


def _contents_key(text: str) -> str:
    """The key of a contents entry or a heading: its canonical text after dropping, in this order, dot leaders with
    what follows them, a closing page-like number (1 to 4 digits or a roman numeral, after a tab or two spaces), and
    a leading number or label ("2.1", "a)", "Chapter 2", "Part II:"); a text that is nothing but its number or label
    keeps it. Runs of spaces and tabs are collapsed first (a single space stays a space, any other run becomes one
    tab), so the time grows with the text's length only."""
    from section_anything.structure import ENTRY_LABEL, LEADERS

    t = WIDE_GAP.sub("\t", text)
    t = LEADERS.split(t, maxsplit=1)[0].rstrip()
    head, gap, tail = t.rpartition("\t")
    if gap and PAGE_NUMBER.fullmatch(tail):
        t = head
    m = ENTRY_LABEL.match(t) or ITEM_MARK.match(t)
    if m and t[m.end():].strip():
        t = t[m.end():]
    return canon(t)


def _contents_heads(pieces: list[tuple[dict, int, str]], heads: set[int]) -> set[int]:
    """The heading lines (`heads`, indexes into `pieces`) that are a contents list's own heading, by equality only.

    A heading H is one when (a) its text, without spaces at the ends and without a closing colon, full stop or
    permalink sign, reads as a contents title (`structure.OPEN_TITLE`: "Contents", "Table of contents", not
    "Outline" or "In this chapter"), and (b) the blocks right after H form a run of entries, at least one, and at
    least half of the entries name a later heading.

    An entry is a list item, a paragraph line of at most `CONTENTS_ENTRY_MAX_WORDS` words, or a heading whose text
    equals a later heading's and that a heading follows right after (a contents entry that Docling labelled a
    heading); a heading with any body under it is no entry. The run ends at the first block that is none of these. An entry names a later heading when its key (`_contents_key`) equals the key of a heading that
    comes after the run. Nothing is matched by containment or by single words. Linear in the number of blocks: the
    runs of entries and the last place of each heading key and text are found once, and an entry's key is taken
    only in a run that follows a contents title."""
    from section_anything.structure import OPEN_TITLE, _despaced

    titles = [h for h in sorted(heads) if OPEN_TITLE.match(_despaced(_title_text(pieces[h][2])))]
    if not titles:
        return set()
    n = len(pieces)

    def raw(j: int) -> str:
        # the item's own text keeps its tabs and double spaces when it is the block's text
        item, _k, text = pieces[j]
        own = item.get("text")
        return own if isinstance(own, str) and _clean(own) == text else text

    last_key: dict[str, int] = {}  # a heading key -> the last heading line with it
    last_text: dict[str, int] = {}  # a heading's canonical text -> the last heading line with it
    head_text: dict[int, str] = {}
    for i in sorted(heads):
        key = _contents_key(raw(i))
        if key:
            last_key[key] = i
        head_text[i] = canon(pieces[i][2])
        last_text[head_text[i]] = i

    def entry(j: int) -> bool:
        item, _k, text = pieces[j]
        if j in heads:  # a copy of a later heading with no body of its own: a heading follows it
            return last_text.get(head_text[j], -1) > j and j + 1 in heads
        label = item.get("label")
        return label == "list_item" or (label in ("text", "paragraph")
                                        and len(text.split()) <= CONTENTS_ENTRY_MAX_WORDS)

    is_entry = [entry(j) for j in range(n)]
    run_end = list(range(n))  # for an entry: the last entry of its run
    for j in range(n - 2, -1, -1):
        if is_entry[j] and is_entry[j + 1]:
            run_end[j] = run_end[j + 1]
    named: dict[int, tuple[int, list[int]]] = {}  # a run's last entry -> (its first, counts of naming entries)

    out: set[int] = set()
    for h in titles:
        if h + 1 >= n or not is_entry[h + 1]:
            continue
        e = run_end[h + 1]
        if e not in named:
            s = h + 1
            while s > 0 and is_entry[s - 1]:
                s -= 1
            counts = [0]
            for j in range(s, e + 1):
                key = _contents_key(raw(j))
                counts.append(counts[-1] + (bool(key) and last_key.get(key, -1) > e))
            named[e] = (s, counts)
        s, counts = named[e]
        if 2 * (counts[e - s + 1] - counts[h + 1 - s]) >= e - h:
            out.add(h)
    return out


def _extraction_without_pages(d: dict, pieces: list[tuple[dict, int, str]], levels: str,
                              cells: list[GridRow | None] | None = None) -> Extraction:
    """`extraction_from_docling` for a document whose items have no page (`DoclingHints.no_pages`).

    The lines are the blocks of the body layer (`_blocks`) in Docling's reading order, on one page that is never
    reported. Each block gets a placeholder box: all of one width, stacked top to bottom in reading order with one
    gap between blocks, the rows of a table that follow one another sharing their table's box (as Docling's PDF
    items do), a line's height 1.2 times its size. The boxes carry no layout; they keep the order and keep the
    blocks apart, so a paragraph is one block and a bookmark from Docling's levels anchors at its own heading.

    A heading's size comes from Docling's level when the document has more than one (as with ``levels="size"``),
    else every heading has one size; the title is set larger than every heading. With more than one level and
    ``levels="outline"``, the levels are also the document's outline: the lowest level Docling uses is 1. When the
    document has more than one title, or a title after other headings, each title is a chapter at level 1 and the
    other headings are one level under it; in a Word file the outline keeps the headings at Docling's levels (with
    one heading level the sizes still put them under the titles); a single title before every other heading stays
    the document's title. Two headings are two Docling items: never one wrapped heading. A contents list's own
    heading is found here (`_contents_heads`). `cells`: per piece, the cells of a table row printed as a Markdown
    table (`Block.cells`), else None; `DoclingHints.rows` gets them by line, the table's number its block number."""
    def heading(item: dict) -> bool:
        return item.get("label") in HEADING and _in_body(item)

    heads = [it for it, _k, _t in pieces if heading(it)]
    levels_found = {_level(it) for it in heads if it.get("label") == "section_header"} - {None}
    leveled = len(levels_found) > 1
    top = max(levels_found, default=1)
    least = min(levels_found, default=1)
    mimetype = (d.get("origin") or {}).get("mimetype")
    mimetype = mimetype if isinstance(mimetype, str) and mimetype else None
    # Titles as chapters: more than one title, or a title after other headings (Markdown's "#" and HTML's <h1> are
    # Docling titles, "##" and <h2> its level 1). Not in a Word file's outline: its Title style is no outline level.
    titles = [it for it in heads if it.get("label") == "title"]
    chapters = (bool(titles) and (len(titles) > 1 or heads[0].get("label") != "title")
                and (mimetype or "").lower() not in WORD_MIMETYPES)

    def outline_level(item: dict) -> int:
        if item.get("label") != "section_header":
            return 1
        return (_level(item) or top) - least + 1 + (1 if chapters else 0)

    def size_of(item: dict) -> float:
        if item.get("label") == "section_header" and _in_body(item):
            return BODY_SIZE + 2 * (top + 1 - (_level(item) or top)) if leveled else BODY_SIZE + 2
        return BODY_SIZE

    sizes = [size_of(it) for it, _k, _t in pieces]
    biggest = max((s for (it, _k, _t), s in zip(pieces, sizes, strict=True)
                   if it.get("label") == "section_header" and _in_body(it)), default=BODY_SIZE)
    sizes = [biggest + 2 if it.get("label") == "title" and _in_body(it) else s
             for (it, _k, _t), s in zip(pieces, sizes, strict=True)]
    gap = 2 * max(sizes)  # wider than the paragraph break of `export.reflow` after a line of any size
    boxes: dict[int, tuple[float, float]] = {}  # item number -> (distance of its top from the page's top, height)
    down = gap
    for (_it, k, _t), size in zip(pieces, sizes, strict=True):
        if k not in boxes:
            boxes[k] = (down, round(1.2 * size, 2))
            down += boxes[k][1] + gap
    height = down

    lines: list[Line] = []
    hints = DoclingHints(lines_from_docling=True, no_pages=True, mimetype=mimetype)
    note_items: dict[int, int] = {}
    outline: list[OutlineItem] = []
    cursor = 0
    for n, ((item, k, text), size) in enumerate(zip(pieces, sizes, strict=True)):
        label = item.get("label")
        below, tall = boxes[k]
        y1 = round(height - below, 2)
        i = len(lines)
        lines.append(Line(i=i, page=1, text=text, x0=0.0, y0=round(y1 - tall, 2), x1=PLACE_WIDTH, y1=y1,
                          size=size, bold=heading(item), start=cursor, end=cursor + len(text)))
        cursor += len(text) + 1
        if cells is not None and (row := cells[n]) is not None:
            hints.add_row(i, k, row)
        if not _in_body(item):
            hints.furniture.add(i)
        else:
            (hints.headers if label in HEADING else hints.furniture if label in FURNITURE else hints.body).add(i)
        if label == NOTE:
            hints.notes[i] = note_items.setdefault(k, len(note_items))
        if label != "caption" and _in_picture(d, item):
            hints.in_picture.add(i)
        if heading(item):
            hints.item[i] = k  # two headings in a row are two Docling items: never one wrapped heading
            if leveled and levels == "outline":
                outline.append(OutlineItem(level=outline_level(item), title=text, page=1, y=y1))
    hints.contents_heads = _contents_heads(pieces, hints.headers)
    pages = [Page(n=1, width=PLACE_WIDTH, height=height, origin_x=0.0, origin_y=0.0, rotation=0, has_text=True)]
    ext = Extraction(pages, lines, "\n".join(ln.text for ln in lines), outline=outline)
    ext._derived["docling"] = hints
    return ext


def _offsets(ext: Extraction, by_page: dict[int, list]) -> dict[int, tuple[float, float]]:
    """Per page, what to subtract from a line's coordinates to get Docling's. Docling measures from
    the page's crop box, the extraction from the PDF's own origin; the two differ when a PDF is
    cropped. Read from lines whose text is a whole Docling item, alone of its kind on the page;
    pages without such a line take the document's median."""
    found: dict[int, tuple[float, float]] = {}
    for n, items in by_page.items():
        texts = [c[2] for c in items]
        unique = {c[2]: c[3] for c in items if texts.count(c[2]) == 1 and len(c[2]) >= 4}
        lines = [ln for ln in ext.lines if ln.page == n]
        seen = [canon(ln.text) for ln in lines]
        dx = sorted(ln.x0 - (unique[t][0] + 2) for ln, t in zip(lines, seen, strict=True) if t in unique and seen.count(t) == 1)
        dy = sorted(ln.y0 - (unique[t][1] + 2) for ln, t in zip(lines, seen, strict=True) if t in unique and seen.count(t) == 1)
        if dx:
            found[n] = (dx[len(dx) // 2], dy[len(dy) // 2])
    if not found:
        return {}
    xs, ys = sorted(v[0] for v in found.values()), sorted(v[1] for v in found.values())
    median = (xs[len(xs) // 2], ys[len(ys) // 2])
    return {p.n: found.get(p.n, median) for p in ext.pages}


def attach_hints(ext: Extraction, doc: Any, *, veto: bool = True) -> DoclingHints:
    """Label the extraction's lines from the Docling items whose boxes hold them. A line counts as
    a heading only when its text is also in the item's text, so a box that covers more than its
    heading does not pull body lines in. `veto` keeps the body labels, which strict mode uses to
    drop styled lines Docling reads as body text. Lines outside every Docling box get no label.
    Call before the extraction's TOC or furniture is computed.

    Raises `ConfigError` when the document is not Docling's output of this PDF: too few of the
    lines inside its boxes have the item's text (`MIN_AGREEMENT`). A document with no text items
    gives no hints."""
    d = as_dict(doc)
    by_page: dict[int, list[tuple[float, str, str, tuple[float, float, float, float], int]]] = {}
    for k, (item, page, text, (x0, y0, x1, y1), _row) in enumerate(_read(d)):
        area = max(x1 - x0, 0.0) * max(y1 - y0, 0.0)
        by_page.setdefault(page, []).append((area, item.get("label", ""), canon(text), (x0 - 2, y0 - 2, x1 + 2, y1 + 2), k))
    offset = _offsets(ext, by_page)
    hints = DoclingHints()
    checked = agreed = 0  # lines with text inside a Docling box; those whose text is in such a box's
    for ln in ext.lines:
        ox, oy = offset.get(ln.page, (0.0, 0.0))
        cx, cy = (ln.x0 + ln.x1) / 2 - ox, (ln.y0 + ln.y1) / 2 - oy
        inside = sorted(c for c in by_page.get(ln.page, []) if c[3][0] <= cx <= c[3][2] and c[3][1] <= cy <= c[3][3])
        if not inside:
            continue
        own = canon(ln.text)
        if own:
            checked += 1
            agreed += any(own in c[2] for c in inside)  # table rows share their table's box
        _area, label, text, _box, k = inside[0]  # the smallest box that holds the line
        if label in HEADING:
            if own and own in text:
                hints.headers.add(ln.i)
                hints.item[ln.i] = k
        elif label in FURNITURE:
            hints.furniture.add(ln.i)
        elif veto:
            hints.body.add(ln.i)
    _check_match(ext, d, bool(by_page), checked, agreed)
    ext._derived["docling"] = hints
    return hints


def _check_match(ext: Extraction, d: dict, has_items: bool, checked: int, agreed: int) -> None:
    """Refuse hints from Docling's output of another PDF (see `MIN_AGREEMENT`)."""
    if not has_items or not ext.text.strip():
        return  # no Docling text, or no PDF text: nothing to label
    if checked and agreed / checked >= MIN_AGREEMENT:
        return
    found = (f"only {agreed / checked:.0%} of the PDF's lines inside Docling's text boxes have the same text"
             if checked else "none of the PDF's lines is inside Docling's text boxes")
    raise ConfigError(
        f"docling= does not look like Docling's output of this PDF: {found} (PDF {len(ext.pages)} pages, "
        f"Docling {len(d.get('pages', {}))}). Pass the DoclingDocument that Docling made from this same PDF."
    )


def _height_sizes(heights: list[float]) -> dict[float, float]:
    """A font size for each heading box height: heights within 10% of their neighbour are one
    size (OCR boxes of one heading style vary by a few points), the cluster's most common one."""
    out: dict[float, float] = {}
    cluster: list[float] = []
    for h in sorted(heights) + [math.inf]:
        if cluster and h > cluster[-1] * 1.1:
            size = max(set(cluster), key=lambda v: (cluster.count(v), v))
            out.update(dict.fromkeys(cluster, size))
            cluster = []
        cluster.append(h)
    return out


def _odd_tables(items: Iterable[dict]) -> int:
    """How many of the items, each counted once, are tables with cells that have no usable place (`_odd`)."""
    return sum(_odd(it) for it in {id(it): it for it in items}.values())


def cap_tables(ext: Extraction, max_chars: int) -> None:
    """Print every table of the document as words when, as Markdown tables, they would take the text over `max_chars`
    characters: a printed row adds bars and empty cells to the row's words, which alone are what the cap has counted."""
    hints = hints_of(ext)
    if hints is None or not hints.rows:
        return
    size = len(ext.text)
    tables = {}
    for i, (table, cells) in hints.rows.items():
        size += len(table_row(cells)[0]) - len(ext.lines[i].text)
        tables[table] = len(cells)
    if size + sum(len(table_rule(width)) + 1 for width in tables.values()) > max_chars:
        hints.rows, hints.tables_over_cap = {}, len(tables)


def _estimate(box: tuple[float, float, float, float]) -> float:
    return round(max(box[3] - box[1], 0.0) / 1.2 * 2) / 2  # a line box is about 1.2 x the font size


def extraction_from_docling(doc: Any, levels: str = "outline") -> Extraction:
    """An extraction whose lines are the document's text items and table rows, in Docling's
    reading order, with page headers first and page footers last on each page.

    Docling gives no font sizes. A heading's size is read from the height of its box. When
    Docling's heading levels differ (its heading-hierarchy stage, or a format with marked-up
    levels), they are used as the document's outline (`levels="outline"`), as bookmarks would
    be, or stand in for the size (`levels="size"`).

    Each line keeps its item's whole box, and a table's rows all keep the table's box. Sections are
    found without the lines whose box reaches into the page's top or bottom band
    (`structure.furniture_of`), but the text exports keep those whose box only reaches into it
    (`structure.text_furniture_of`), so a paragraph or table near the page's edge stays in the text.
    Text that Docling places inside a picture is the exception: near the page's edge it stays out of the
    text, because there it is most often a scrap of a logo or a decoration that repeats from page to page.
    A caption is not such text, though Docling stores it under its picture: it describes the picture and
    was not read out of it, so it comes back like a paragraph.

    A document none of whose items has a page (one made from Word, HTML or Markdown) is read in
    reading order without pages, its body layer only (`_blocks`, `_extraction_without_pages`,
    `DoclingHints.no_pages`)."""
    d = as_dict(doc)
    pieces = _read(d)
    if not pieces:
        blocks = _read_unpaged(d)
        unpaged = list(_unpaged_pieces(blocks))
        if unpaged:
            ext = _extraction_without_pages(d, unpaged, levels, [b.cells for b in blocks if b.body])
            hints = ext._derived["docling"]
            hints.notes_left_out, hints.intro_left_out = _set_apart(blocks, hints.mimetype)
            hints.odd_tables = _odd_tables(b.item for b in blocks if b.body)
            return ext
    found = {it.get("level") for it, *_ in pieces if it.get("label") == "section_header"}
    leveled = len(found - {None}) > 1
    top = max((lv for lv in found if lv), default=1)
    sizes = _height_sizes([_estimate(box) for it, _p, _t, box, _r in pieces if it.get("label") == "section_header"])

    def style(item: dict, box: tuple[float, float, float, float]) -> tuple[float, bool]:
        if item.get("label") == "section_header":
            if leveled and levels == "size":
                return BODY_SIZE + 2 * (top + 1 - int(item.get("level") or top)), True
            return sizes[_estimate(box)], True
        return BODY_SIZE, False

    sized = [(it, page, text, box, *style(it, box), row) for it, page, text, box, row in pieces]
    biggest = max((s for it, *_, s, _b, _r in sized if it.get("label") == "section_header"), default=BODY_SIZE)
    order = {"page_header": 0, "page_footer": 2}
    sized.sort(key=lambda r: (r[1], order.get(r[0].get("label"), 1)))  # stable: reading order within a page

    pages_meta = {int(n): p["size"] for n, p in d.get("pages", {}).items()}
    lines: list[Line] = []
    hints = DoclingHints()
    note_items: dict[int, int] = {}  # id of a footnote item -> its number in reading order
    for it, *_ in pieces:
        if it.get("label") == NOTE and id(it) not in note_items:
            note_items[id(it)] = len(note_items)
    hints.odd_tables = _odd_tables(it for it, *_ in pieces)
    cursor = 0
    for item, page, text, (x0, y0, x1, y1), size, bold, row in sized:
        label = item.get("label")
        if label == "title":
            size, bold = biggest + 2, True
        i = len(lines)
        if row is not None:
            hints.add_row(i, *row)
        lines.append(Line(i=i, page=page, text=text, x0=round(x0, 2), y0=round(y0, 2), x1=round(x1, 2), y1=round(y1, 2),
                          size=size, bold=bold, start=cursor, end=cursor + len(text)))
        cursor += len(text) + 1
        (hints.headers if label in HEADING else hints.furniture if label in FURNITURE else hints.body).add(i)
        if label == NOTE:
            hints.notes[i] = note_items[id(item)]
        if label != "caption" and _in_picture(d, item):  # a caption describes the picture, it is not text in it
            hints.in_picture.add(i)
    with_text = {ln.page for ln in lines}
    pages = [Page(n=n, width=float(s["width"]), height=float(s["height"]), origin_x=0.0, origin_y=0.0, rotation=0,
                  has_text=n in with_text) for n, s in sorted(pages_meta.items())]
    outline = []
    if leveled and levels == "outline":
        # The title is level 0 to Docling; at level 1 it stays a heading, and `mark_doc_title` sets it apart.
        outline = [OutlineItem(level=int(it.get("level") or top) if it.get("label") == "section_header" else 1,
                               title=text, page=page, y=box[3])
                   for it, page, text, box, _s, _b, _r in sized if it.get("label") in HEADING]
    ext = Extraction(pages, lines, "\n".join(ln.text for ln in lines), outline=outline)
    hints.lines_from_docling = True
    ext._derived["docling"] = hints
    return ext
