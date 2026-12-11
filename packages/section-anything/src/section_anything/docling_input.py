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

A document whose items carry no page numbers (one that Docling made from a Word, HTML, Markdown or
plain-text file, or another format without pages) is read too, as one run of text in Docling's
reading order (`DoclingHints.no_pages`). Its headings take their size from Docling's levels; what
needs pages is switched off, not guessed: the running header and footer rules (only the items that
Docling itself labels as page headers or footers, or puts outside the body layer, are left out of
the text), and every page number and box of the result is None. `has_pages` says which kind an
extraction is. Used as hints for a PDF (`attach_hints`), such a document gives no hints.

docling-core is not needed: everything here reads the JSON form (`export_to_dict()`).
"""

from __future__ import annotations

import json
import math
import os
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from section_anything.errors import ConfigError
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


def _table_rows(item: dict) -> list[str]:
    cells: dict[int, list[tuple[int, str]]] = {}
    for c in (item.get("data") or {}).get("table_cells", []):
        cells.setdefault(c.get("start_row_offset_idx", 0), []).append((c.get("start_col_offset_idx", 0), c.get("text", "")))
    return [_clean(" ".join(t for _, t in sorted(row))) for _, row in sorted(cells.items())]


def _pieces(d: dict) -> Iterator[tuple[dict, int, str, tuple[float, float, float, float]]]:
    """(item, page, text, box) for each text item and table row, one per page an item is on."""
    heights = {int(n): p["size"]["height"] for n, p in d.get("pages", {}).items()}
    for item in _items(d):
        provs = [p for p in item.get("prov") or [] if p.get("page_no") in heights]
        if not provs:
            continue
        if "data" in item and "table_cells" in (item.get("data") or {}):
            box = _box(provs[0], heights[provs[0]["page_no"]])
            for row in _table_rows(item):
                if row:
                    yield item, provs[0]["page_no"], row, box
            continue
        text = item.get("text")
        if not isinstance(text, str):
            continue
        for p in provs:
            span = p.get("charspan") or [0, len(text)]
            piece = _clean(text[span[0]:span[1]] if len(provs) > 1 else text)
            if piece:
                yield item, p["page_no"], piece, _box(p, heights[p["page_no"]])


def _read(d: dict) -> list[tuple[dict, int, str, tuple[float, float, float, float]]]:
    try:
        return list(_pieces(d))
    except (KeyError, IndexError, TypeError, ValueError, AttributeError) as exc:  # a hand-edited or truncated JSON
        raise ConfigError(f"malformed DoclingDocument JSON ({type(exc).__name__}: {exc})") from None


def _unpaged_pieces(d: dict) -> Iterator[tuple[dict, int, str]]:
    """(item, item number, text) for each text item and table row in reading order, page provenance ignored: the
    reading of a document none of whose items has a page (`_pieces` finds nothing)."""
    for k, item in enumerate(_items(d)):
        if "data" in item and "table_cells" in (item.get("data") or {}):
            for row in _table_rows(item):
                if row:
                    yield item, k, row
            continue
        text = item.get("text")
        if isinstance(text, str):
            piece = _clean(text)
            if piece:
                yield item, k, piece


def _read_unpaged(d: dict) -> list[tuple[dict, int, str]]:
    try:
        return list(_unpaged_pieces(d))
    except (KeyError, IndexError, TypeError, ValueError, AttributeError) as exc:
        raise ConfigError(f"malformed DoclingDocument JSON ({type(exc).__name__}: {exc})") from None


def _in_body(item: dict) -> bool:
    """Docling puts the item in its body layer (not furniture such as a Word header or footer, notes, hidden text or
    a background)."""
    return (item.get("content_layer") or "body") == "body"


PLACE_WIDTH = 612.0  # the width of every placeholder box of a document without pages


def _extraction_without_pages(d: dict, pieces: list[tuple[dict, int, str]], levels: str) -> Extraction:
    """`extraction_from_docling` for a document whose items have no page (`DoclingHints.no_pages`).

    The lines are the items and table rows in Docling's reading order, on one page that is never reported. Each item
    gets a placeholder box: all of one width, stacked top to bottom in reading order with one gap between items, a
    table's rows sharing their table's box (as Docling's PDF items do), a line's height 1.2 times its size. The
    boxes carry no layout; they keep the order and keep the items apart, so a paragraph is one item and a bookmark
    from Docling's levels anchors at its own item.

    A heading's size comes from Docling's level when the document has more than one (as with ``levels="size"``),
    else every heading has one size; the title is set larger than every heading. With more than one level and
    ``levels="outline"``, the levels are also the document's outline. An item outside the body layer is furniture."""
    def heading(item: dict) -> bool:
        return item.get("label") in HEADING and _in_body(item)

    found = {it.get("level") for it, _k, _t in pieces if it.get("label") == "section_header" and _in_body(it)}
    leveled = len(found - {None}) > 1
    top = max((lv for lv in found if lv), default=1)

    def size_of(item: dict) -> float:
        if item.get("label") == "section_header" and _in_body(item):
            return BODY_SIZE + 2 * (top + 1 - int(item.get("level") or top)) if leveled else BODY_SIZE + 2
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
    hints = DoclingHints(lines_from_docling=True, no_pages=True)
    mimetype = (d.get("origin") or {}).get("mimetype")
    hints.mimetype = mimetype if isinstance(mimetype, str) and mimetype else None
    note_items: dict[int, int] = {}
    outline: list[OutlineItem] = []
    cursor = 0
    for (item, k, text), size in zip(pieces, sizes, strict=True):
        label = item.get("label")
        below, tall = boxes[k]
        y1 = round(height - below, 2)
        i = len(lines)
        lines.append(Line(i=i, page=1, text=text, x0=0.0, y0=round(y1 - tall, 2), x1=PLACE_WIDTH, y1=y1,
                          size=size, bold=heading(item), start=cursor, end=cursor + len(text)))
        cursor += len(text) + 1
        if not _in_body(item):
            hints.furniture.add(i)
        else:
            (hints.headers if label in HEADING else hints.furniture if label in FURNITURE else hints.body).add(i)
        if label == NOTE:
            hints.notes[i] = note_items.setdefault(k, len(note_items))
        if label != "caption" and _in_picture(d, item):
            hints.in_picture.add(i)
        if leveled and levels == "outline" and heading(item):
            outline.append(OutlineItem(level=int(item.get("level") or top) if label == "section_header" else 1,
                                       title=text, page=1, y=y1))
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
    for k, (item, page, text, (x0, y0, x1, y1)) in enumerate(_read(d)):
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
    reading order without pages (`_extraction_without_pages`, `DoclingHints.no_pages`)."""
    d = as_dict(doc)
    pieces = _read(d)
    if not pieces:
        unpaged = _read_unpaged(d)
        if unpaged:
            return _extraction_without_pages(d, unpaged, levels)
    found = {it.get("level") for it, *_ in pieces if it.get("label") == "section_header"}
    leveled = len(found - {None}) > 1
    top = max((lv for lv in found if lv), default=1)
    sizes = _height_sizes([_estimate(box) for it, _p, _t, box in pieces if it.get("label") == "section_header"])

    def style(item: dict, box: tuple[float, float, float, float]) -> tuple[float, bool]:
        if item.get("label") == "section_header":
            if leveled and levels == "size":
                return BODY_SIZE + 2 * (top + 1 - int(item.get("level") or top)), True
            return sizes[_estimate(box)], True
        return BODY_SIZE, False

    sized = [(it, page, text, box, *style(it, box)) for it, page, text, box in pieces]
    biggest = max((s for it, *_, s, _b in sized if it.get("label") == "section_header"), default=BODY_SIZE)
    order = {"page_header": 0, "page_footer": 2}
    sized.sort(key=lambda r: (r[1], order.get(r[0].get("label"), 1)))  # stable: reading order within a page

    pages_meta = {int(n): p["size"] for n, p in d.get("pages", {}).items()}
    lines: list[Line] = []
    hints = DoclingHints()
    note_items: dict[int, int] = {}  # id of a footnote item -> its number in reading order
    for it, *_ in pieces:
        if it.get("label") == NOTE and id(it) not in note_items:
            note_items[id(it)] = len(note_items)
    cursor = 0
    for item, page, text, (x0, y0, x1, y1), size, bold in sized:
        label = item.get("label")
        if label == "title":
            size, bold = biggest + 2, True
        i = len(lines)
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
                   for it, page, text, box, _s, _b in sized if it.get("label") in HEADING]
    ext = Extraction(pages, lines, "\n".join(ln.text for ln in lines), outline=outline)
    hints.lines_from_docling = True
    ext._derived["docling"] = hints
    return ext
