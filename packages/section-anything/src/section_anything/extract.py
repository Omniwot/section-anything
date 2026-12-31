"""PDF -> lines in reading order, with geometry and typography.

Uses pdfplumber/pdfminer.six (MIT) for layout and pypdfium2 (Apache-2.0 / BSD-3-Clause) for
page counts and bookmarks, not PyMuPDF (AGPL). pdfminer's layout analysis groups characters into
text boxes and orders the boxes for reading (`boxes_flow`), which keeps two-column pages in
column order.

Every line gets a character range in one canonical document string. Sections are expressed as
ranges in that string, so a section maps back to exact lines and, through their boxes, to exact
rectangles on the rendered page.

`extract` runs in the calling process. Untrusted PDFs should go through
`section_anything.isolate.extract_pdf`, which checks the caps first and runs `extract` in a
separate process with a time limit.
"""

from __future__ import annotations

import functools
import json
import logging
import math
import re
import statistics
import threading
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field, fields, is_dataclass
from pathlib import Path
from typing import Any, TypeVar

from section_anything.errors import PdfError, too_many_pages, too_much_text

T = TypeVar("T")
logger = logging.getLogger(__name__)

# Bump when the canonical text or the saved geometry changes. Extractions saved by an older
# version should be redone; runs record the version their character offsets refer to.
EXTRACTOR_VERSION = 10  # 10: heights on pages whose box does not start at zero (the text is the same);
# 9: text in a page-sized form inside a page-sized form;
# 8: tagged PDFs record their artifact lines; 7: lines record italics;
# 6: text in page-sized forms and in fonts with an embedded CMap;
# 5: deterministic reading order for equidistant boxes; 4: LaTeX bold fonts count as bold
# Oldest version whose canonical text is identical to the current one: offsets from that version
# on still map onto the page. Raise it only when `Extraction.text` changes. 5: lines of tied boxes
# (table cells) can come in another order (25 of 200 READoc development documents). 6: PDFs that
# draw their page text in a form or set it in a font with an embedded CMap gain that text. 9: PDFs
# that draw it in a form inside a form gain that text.
TEXT_COMPATIBLE_SINCE = 9
# Oldest version whose heights are right on a page whose box does not start at height zero (`Extraction.load` warns of
# older files with such a page).
HEIGHTS_RIGHT_SINCE = 10

LAPARAMS = {
    "line_overlap": 0.5,
    "char_margin": 2.0,
    "line_margin": 0.5,
    "word_margin": 0.1,
    "boxes_flow": 0.5,
}
# Bold by name. TeX fonts say so in a code: CMBX/CMSSBX/CMBSY (Computer Modern bold),
# SFBX/SFSX/ECBX/EUBX (EC/European Modern bold), and Times bold is often NimbusRomNo9L-Medi.
BOLD_FONT = re.compile(r"bold|black|heavy|semibold|demi|(?:^|\+)(?:CMBX|CMSSBX|CMBSY|SFBX|SFSX|ECBX|EUBX)|-Medi\b", re.I)
# Italic by name: "Italic", "Oblique" and "Slant" anywhere; "Ital" and "It" as a style suffix ("ReguItal",
# "MinionPro-BoldIt", "Arial-ItalicMT"); TeX's text italic and slanted fonts (CMTI, CMBXTI, CMSL, CMSSI,
# CMITT, CMSLTT and the EC/cm-super forms). Not CMMI or CMSY: maths italic and symbols are not set as text.
ITALIC_FONT = re.compile(
    r"(?i:italic|oblique|slant|kursiv)|Ital(?![a-z])|(?<=[a-z\d-])It(?=$|[A-Z\d,_-]|MT)|(?<=[a-z\d-])Obl\b"
    r"|^(?:CMTI|CMBXTI|CMSL|CMBXSL|CMSSI|CMITT|CMSLTT|SFTI|SFSL|SFBI|SFSI|SFIT|SFST|ECTI|ECSL|ECBI|ECSI|ECIT|ECST)\d"
)
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


_PLAIN_TYPES = frozenset({str, int, float, bool, type(None)})
_FIELD_NAMES: dict[type, tuple[str, ...]] = {}


def _as_dict(obj: Any) -> dict[str, Any]:
    """`dataclasses.asdict(obj)` without its recursive copy, for the extraction's own records (`Page`, `Line`,
    `OutlineItem`): the same keys in the same order and the same values, so `Extraction.save` writes the same bytes.
    Only when every field holds a plain value (a string, number, boolean or None, or a list of these); anything else,
    and anything that is not a dataclass instance, goes through `asdict` as before."""
    names = _FIELD_NAMES.get(type(obj))
    if names is None:
        if not is_dataclass(obj) or isinstance(obj, type):
            return asdict(obj)
        names = _FIELD_NAMES.setdefault(type(obj), tuple(f.name for f in fields(obj)))
    out = {name: getattr(obj, name) for name in names}
    for value in out.values():
        kind = type(value)
        if kind not in _PLAIN_TYPES and not (kind is list and set(map(type, value)) <= _PLAIN_TYPES):
            return asdict(obj)
    return out


@dataclass
class Page:
    n: int  # 1-based
    width: float
    height: float
    # pdfminer reports coordinates relative to the mediabox's lower-left corner; PDF viewers (pdf.js) want
    # PDF user space, so keep that corner to shift boxes back (see `_box_corner`).
    origin_x: float
    origin_y: float
    rotation: int
    has_text: bool


@dataclass
class Line:
    i: int
    page: int
    text: str
    # PDF user-space box (origin bottom-left), ready for pdf.js
    # viewport.convertToViewportRectangle.
    x0: float
    y0: float
    x1: float
    y1: float
    size: float
    bold: bool
    start: int  # char range in Extraction.text
    end: int
    # Flat [start, end, x0, x1, ...] per word: char offsets within `text` and the word's
    # horizontal extent in PDF user space. Lets a highlight start or stop mid-line.
    words: list[float] = field(default_factory=list)
    # Most of the line is set in an italic font (`ITALIC_FONT`, or the font descriptor's italic flag on a
    # text font). Extractions saved before version 7 load as False.
    italic: bool = False


@dataclass
class OutlineItem:
    """A PDF bookmark: 1-based level and page, and the target's y in PDF user space when the
    bookmark gives one."""

    level: int
    title: str
    page: int
    y: float | None = None


@dataclass
class Extraction:
    pages: list[Page]
    lines: list[Line]
    text: str
    version: int = EXTRACTOR_VERSION
    outline: list[OutlineItem] = field(default_factory=list)
    # Lines a tagged PDF marks as artifacts (running heads, page numbers): line index -> the artifact's
    # /Type ("Pagination", "Layout", "Page", "Background"; "" when the mark names none). Empty for an
    # untagged PDF and for extractions saved before version 8. See `_artifact_device`.
    artifacts: dict[int, str] = field(default_factory=dict)
    # The PDF has more bookmarks than `OUTLINE_MAX`, and `outline` holds only the first that many.
    outline_cut: bool = False
    # The label the PDF's own table (/PageLabels) gives each page, in page order ("iv", "A-3", "12"; None: the page has
    # none). Empty when the PDF has no such table, and for files saved before labels were read. See `read_page_labels`.
    page_labels: list[str | None] = field(default_factory=list)
    # Values derived from this extraction (TOC, furniture, indexes), computed once and kept
    # with the object, so they are freed with it and never mixed up with another document's.
    _derived: dict[str, Any] = field(default_factory=dict, init=False, repr=False, compare=False)

    def __setstate__(self, state: dict[str, Any]) -> None:
        """An extraction pickled by an older release has no page labels."""
        self.__dict__.update(state)
        self.__dict__.setdefault("page_labels", [])

    def derived(self, key: str, make: Callable[[Extraction], T]) -> T:
        """Compute `make(self)` once per extraction. Concurrent first calls may both compute; the
        first stored value wins, so every caller sees the same object."""
        try:
            return self._derived[key]
        except KeyError:
            return self._derived.setdefault(key, make(self))

    def body_size(self) -> float:
        """The most common font size weighted by characters: the body text."""
        weights: dict[float, int] = {}
        for ln in self.lines:
            weights[ln.size] = weights.get(ln.size, 0) + len(ln.text)
        return max(weights, key=weights.get) if weights else 10.0

    def save(self, path: Path) -> None:
        raw: dict[str, Any] = {
            "version": self.version,
            "pages": [_as_dict(p) for p in self.pages],
            "lines": [_as_dict(ln) for ln in self.lines],
            "outline": [_as_dict(o) for o in self.outline],
        }
        if self.artifacts:
            raw["artifacts"] = sorted([i, kind] for i, kind in self.artifacts.items())
        if self.outline_cut:
            raw["outline_cut"] = True
        if any(self.page_labels):
            raw["page_labels"] = self.page_labels
        path.write_text(json.dumps(raw, separators=(",", ":")))

    @classmethod
    def load(cls, path: Path) -> Extraction:
        """Read what `save` wrote. A key this version does not know (a field that a newer version added to the
        file, to a page, a line or a bookmark) is ignored, so a newer file still loads; so is a misspelt optional
        key, whose field then takes its default. A missing required key, or a page, line or bookmark that is not a
        mapping, is still a `TypeError`.

        A file of a version before 10 that has a page whose box does not start at height zero holds wrong heights for that
        page. It loads as it is, with a logged warning: make it again from the PDF."""
        raw = json.loads(path.read_text())
        lines = _records(Line, raw["lines"])
        ext = cls(
            _records(Page, raw["pages"]), lines, "\n".join(ln.text for ln in lines), raw.get("version", 1),
            _records(OutlineItem, raw.get("outline", [])),
            {int(i): str(kind) for i, kind in raw.get("artifacts", [])},
            bool(raw.get("outline_cut", False)),
            [str(x) if x else None for x in raw.get("page_labels") or []],
        )
        if isinstance(ext.version, int) and ext.version < HEIGHTS_RIGHT_SINCE and (moved := sum(p.origin_y != 0 for p in ext.pages)):
            logger.warning(
                "saved extraction %s: version %d has wrong heights on pages whose box does not start at height zero (%d of %d "
                "pages here), so bookmarks can land on the wrong line and sections and their text can differ; extract the PDF "
                "again and save that", path, ext.version, moved, len(ext.pages))
        return ext


def _records(kind: type[T], items: list[dict[str, Any]]) -> list[T]:
    """`kind(**item)` for each item, as before; only when that fails and every item is a mapping, each item
    without the keys `kind` has no field for (a newer file), so a file of this version takes the same path and
    costs the same. A file whose items are not all mappings (a list, null or a string where a record belongs, or
    a mapping in place of the list) raises the same `TypeError` as before."""
    try:
        return [kind(**item) for item in items]
    except TypeError:
        if not isinstance(items, list) or not all(isinstance(item, Mapping) for item in items):
            raise
        known = {f.name for f in fields(kind)}  # type: ignore[arg-type]
        return [kind(**{k: v for k, v in item.items() if k in known}) for item in items]


# pypdfium2 (PDFium) is not thread-safe: every use in a process must hold this lock. Without it,
# extractions running in parallel threads silently lost their bookmarks.
PDFIUM_LOCK = threading.Lock()


def _open_pdfium(path: Path):
    """Open with PDFium (caller holds PDFIUM_LOCK). Raises PdfError with a message of our own."""
    import pypdfium2 as pdfium

    try:
        return pdfium.PdfDocument(str(path))
    except pdfium.PdfiumError as exc:
        if "password" in str(exc).lower():
            raise PdfError("PDF is password-protected") from None
        raise PdfError("PDF could not be opened") from None


def count_pages(path: Path) -> int:
    """Page count from the PDF's page tree, without parsing any page content."""
    with PDFIUM_LOCK:
        pdf = _open_pdfium(path)
        try:
            return len(pdf)
        finally:
            pdf.close()


def chars_needed(seen: int, pages_read: int, pages: int) -> int:
    """A `max_chars` that should fit the whole text: the characters per page so far times the
    page count, with a 10% margin, rounded up to a million."""
    return math.ceil(seen / max(pages_read, 1) * pages * 1.1 / 1e6) * 1_000_000


def count_chars(path: Path, max_pages: int, max_chars: int) -> int:
    """Characters in the text layer, counted page by page with PDFium (much cheaper than layout
    analysis). Raises PdfTooLarge as soon as a cap is passed."""
    with PDFIUM_LOCK:
        pdf = _open_pdfium(path)
        try:
            n_pages = len(pdf)
            if n_pages > max_pages:
                raise too_many_pages(n_pages, max_pages)
            total = 0
            for k in range(n_pages):
                page = pdf[k]
                try:
                    textpage = page.get_textpage()
                    try:
                        total += max(0, textpage.count_chars())
                    finally:
                        textpage.close()
                finally:
                    page.close()
                if total > max_chars:
                    raise too_much_text(max_chars, chars_needed(total, k + 1, n_pages))
            return total
        finally:
            pdf.close()


# Most bookmarks read from one PDF. A longer outline is cut there and the extraction says so
# (`Extraction.outline_cut`), so that the cut is never silent.
OUTLINE_MAX = 5000


def read_outline(path: Path, max_items: int = OUTLINE_MAX) -> list[OutlineItem]:
    """The PDF's bookmarks via pypdfium2, at most `max_items`. Empty when there are none or the
    outline can't be read."""
    return read_outline_cut(path, max_items)[0]


def read_outline_cut(path: Path, max_items: int = OUTLINE_MAX) -> tuple[list[OutlineItem], bool]:
    """`read_outline`, and whether the PDF has more bookmarks than the `max_items` returned."""
    with PDFIUM_LOCK:
        out = _read_outline(path, max_items + 1)  # one more than wanted shows that there are more
    return out[:max_items], len(out) > max_items


def _read_outline(path: Path, max_items: int) -> list[OutlineItem]:
    import pypdfium2 as pdfium

    out: list[OutlineItem] = []
    try:
        pdf = pdfium.PdfDocument(str(path))
        try:
            for b in pdf.get_toc(max_depth=8):
                dest = b.get_dest()
                if dest is None or dest.get_index() is None:
                    continue
                y = None
                try:
                    _mode, pos = dest.get_view()
                    y = float(pos[1]) if len(pos) > 1 and pos[1] is not None else None
                except Exception:  # noqa: BLE001 — position is optional
                    y = None
                title = re.sub(r"\s+", " ", b.get_title() or "").strip()
                if title:
                    out.append(OutlineItem(level=b.level + 1, title=title, page=dest.get_index() + 1, y=y))
                if len(out) >= max_items:
                    break
        finally:
            pdf.close()
    except Exception:  # noqa: BLE001 — a broken outline must not fail extraction
        return []
    return out


def _skip_pdfminer_labels(pdf) -> None:
    """Keep pdfminer from working out page labels of its own while it makes the pages of an open pdfplumber PDF (call before
    the first use of `pdf.pages`). Nothing here reads them, and a label table it cannot count (a Roman numeral for 0 or 4,000,
    a tree that holds itself) would stop the whole PDF from being read. The labels come from PDFium (`read_page_labels`)."""
    from pdfminer.pdfdocument import PDFNoPageLabels

    def none() -> Any:
        raise PDFNoPageLabels

    pdf.doc.get_page_labels = none


LABEL_MAX = 100  # characters of a page label; a longer one is a damaged or hostile table's, and is left out
LABEL_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")  # taken out of a label, line breaks and tabs too


def _first_labelled(pdf) -> int | None:
    """The first page (counted from 0) for which an open pdfplumber PDF's label table (/PageLabels) says something, or None
    when it has no such table. PDFium gives the pages before it, and every page of an empty table, their physical number."""
    from pdfminer.data_structures import NumberTree
    from pdfminer.pdftypes import resolve1

    try:
        table = resolve1(pdf.doc.catalog.get("PageLabels"))
        if not isinstance(table, dict):
            return None
        return min((k for k, v in NumberTree(table).values if k >= 0 and isinstance(resolve1(v), dict)), default=None)
    except Exception:  # noqa: BLE001 — a broken label table must not fail extraction
        return None


def read_page_labels(path: Path, pages: int, first: int | None) -> list[str | None]:
    """The label the PDF's own table gives each of its `pages` pages, as PDFium reads it; None for a page before `first`
    (`_first_labelled`) and for one whose label is empty. An empty list when `first` is None or no page has a label, when
    the table can't be read, and when PDFium counts another number of pages, so that a label could be another page's."""
    if first is None:
        return []
    import pypdfium2 as pdfium

    try:
        with PDFIUM_LOCK:
            pdf = pdfium.PdfDocument(str(path))
            try:
                if len(pdf) != pages:
                    return []
                raw = [pdf.get_page_label(k) if k >= first else "" for k in range(pages)]
            finally:
                pdf.close()
    except Exception:  # noqa: BLE001 — a broken label table must not fail extraction
        return []
    labels = [label if label and len(label) <= LABEL_MAX else None for label in (LABEL_CONTROL.sub("", x).strip() for x in raw)]
    return labels if any(labels) else []


def page_labels(ext: Any) -> tuple[list[str | None], str | None]:
    """Each page's label, the first for page 1 (None: the page has none), and where they are from: "pdf" (the PDF's own label
    table, `Extraction.page_labels`) or None with an empty list, when no page has a label."""
    pages = max((p.n for p in getattr(ext, "pages", ())), default=0)  # a Docling document can start at a later page
    own = [*getattr(ext, "page_labels", [])[:pages]]
    if any(own):
        return own + [None] * (pages - len(own)), "pdf"
    return [], None


def _line_text_and_words(tl, dx: float) -> tuple[str, list[float]]:
    """The line's cleaned text (whitespace collapsed, control chars dropped) and its words' char
    ranges and x-extents. Built from the line's own glyphs so each output character keeps the box
    of the glyph it came from."""
    from pdfminer.layout import LTChar

    raw: list[tuple[str, tuple[float, float] | None]] = []
    for obj in tl:
        box = (obj.x0 + dx, obj.x1 + dx) if isinstance(obj, LTChar) else None
        for ch in obj.get_text():
            raw.append((ch, box))
    chars: list[tuple[str, tuple[float, float] | None]] = []
    for ch, box in raw:
        if CONTROL.match(ch):
            continue
        if ch.isspace():
            if chars and chars[-1][0] != " ":
                chars.append((" ", None))
            continue
        chars.append((ch, box))
    while chars and chars[-1][0] == " ":
        chars.pop()
    text = "".join(ch for ch, _ in chars)

    words: list[float] = []
    i = 0
    while i < len(chars):
        if chars[i][0] == " ":
            i += 1
            continue
        j = i
        while j < len(chars) and chars[j][0] != " ":
            j += 1
        xs = [b for _, b in chars[i:j] if b]
        if xs:
            words += [i, j, round(min(b[0] for b in xs), 2), round(max(b[1] for b in xs), 2)]
        i = j
    return text, words


def _stable_group_textboxes(self, laparams, boxes):
    """pdfminer's `LTLayoutContainer.group_textboxes` with ties broken by creation order.

    pdfminer merges the closest pair of boxes first and breaks equal distances by `id()`, a memory
    address that differs from process to process, so a page with equidistant boxes (table cells)
    could come out in a different reading order on every run. Here each box is numbered by its
    position in `boxes` and each group by when it was made; everything else is unchanged.

    Adapted from pdfminer.six 20260107, pdfminer/layout.py (MIT licence, Copyright (c) 2004-2016
    Yusuke Shinyama)."""
    import heapq

    from pdfminer.layout import LTTextBoxVertical, LTTextGroupLRTB, LTTextGroupTBRL
    from pdfminer.utils import Plane

    plane = Plane(self.bbox)
    seq: dict[int, int] = {id(b): k for k, b in enumerate(boxes)}

    def dist(obj1, obj2) -> float:
        x0, y0 = min(obj1.x0, obj2.x0), min(obj1.y0, obj2.y0)
        x1, y1 = max(obj1.x1, obj2.x1), max(obj1.y1, obj2.y1)
        return (x1 - x0) * (y1 - y0) - obj1.width * obj1.height - obj2.width * obj2.height

    def isany(obj1, obj2) -> set:
        x0, y0 = min(obj1.x0, obj2.x0), min(obj1.y0, obj2.y0)
        x1, y1 = max(obj1.x1, obj2.x1), max(obj1.y1, obj2.y1)
        return set(plane.find((x0, y0, x1, y1))).difference((obj1, obj2))

    dists = [(False, dist(b1, b2), i, j, b1, b2)
             for i, b1 in enumerate(boxes) for j, b2 in enumerate(boxes) if j > i]
    heapq.heapify(dists)
    plane.extend(boxes)
    done: set[int] = set()
    while dists:
        skip_isany, d, s1, s2, obj1, obj2 = heapq.heappop(dists)
        if s1 in done or s2 in done:
            continue
        if not skip_isany and isany(obj1, obj2):
            heapq.heappush(dists, (True, d, s1, s2, obj1, obj2))
            continue
        vertical = (LTTextBoxVertical, LTTextGroupTBRL)
        group = (LTTextGroupTBRL if isinstance(obj1, vertical) or isinstance(obj2, vertical)
                 else LTTextGroupLRTB)([obj1, obj2])
        plane.remove(obj1)
        plane.remove(obj2)
        done.update((s1, s2))
        sg = seq[id(group)] = len(seq)
        for other in plane:
            heapq.heappush(dists, (False, dist(group, other), sg, seq[id(other)], group, other))
        plane.add(group)
    return list(plane)


def _analyze(layout, laparams) -> None:
    """pdfminer's layout analysis of one page, with `_stable_group_textboxes` for this page only
    (pdfminer itself is not patched)."""
    layout.group_textboxes = _stable_group_textboxes.__get__(layout)
    layout.analyze(laparams)


# How many forms deep `_lift_page_forms` looks. Stamping and re-wrapping tools add a level each time a
# page passes through them; a form drawn inside itself by a damaged file must not be followed for ever.
MAX_FORM_DEPTH = 8


def _lift_page_forms(layout) -> None:
    """Put the contents of a form that covers most of the page onto the page itself, also when that
    form is inside another such form.

    Some publishers draw each page's text inside a form XObject (one publisher's documents from 2011-2016
    do). pdfminer returns a form as an LTFigure, and layout analysis skips text inside figures,
    so those pages came out empty. A lifted form's own contents are checked the same way, because
    tools that stamp or re-wrap pages put a page-sized form inside a page-sized form (a stamp added
    over a page that was already imported as a form), and lifting one level left the text one
    figure down. Smaller figures (charts, logos) stay figures at every depth, so their labels still
    don't become lines, and so does anything more than `MAX_FORM_DEPTH` forms down. One pass over
    the page's objects, in drawing order."""
    from pdfminer.layout import LTFigure

    x0, y0, x1, y1 = layout.bbox
    area = (x1 - x0) * (y1 - y0)
    if area <= 0:
        return

    def covers_page(obj) -> bool:
        w = min(obj.x1, x1) - max(obj.x0, x0)
        h = min(obj.y1, y1) - max(obj.y0, y0)
        return w > 0 and h > 0 and w * h >= 0.5 * area

    objs = []
    stack = [iter(layout._objs)]  # a stack, not recursion: Python's own depth limit is never in play
    while stack:
        obj = next(stack[-1], None)
        if obj is None:
            stack.pop()
        elif isinstance(obj, LTFigure) and len(stack) <= MAX_FORM_DEPTH and covers_page(obj):
            stack.append(iter(obj._objs))
        else:
            objs.append(obj)
    layout._objs = objs


def _read_embedded_cmaps(rsrcmgr) -> None:
    """Make this resource manager read CID fonts whose encoding is a CMap embedded in the PDF.

    pdfminer looks such a CMap up by name among its predefined ones and, not finding it, decodes
    every string in the font to nothing. Official Journal of the EU PDFs set their body text in a
    font like that. Only fonts that would otherwise decode to nothing are changed, and only for
    this document's resource manager."""
    from io import BytesIO

    from pdfminer.cmapdb import CMap, CMapParser, FileCMap
    from pdfminer.pdffont import PDFCIDFont
    from pdfminer.pdftypes import PDFStream, resolve1

    class EmbeddedCMap(FileCMap):
        # CMapParser hands cidrange and cidchar entries over as (cid, code bytes), the way it
        # fills a ToUnicode map; in an encoding CMap they map that code to that CID.
        def add_cid2unichr(self, cid, code) -> None:
            if isinstance(cid, int) and isinstance(code, bytes) and code:
                self.add_code2cid(code.decode("latin1"), cid)

    get_font = rsrcmgr.get_font

    def get_font_reading_cmaps(objid, spec):
        font = get_font(objid, spec)
        if isinstance(font, PDFCIDFont) and type(font.cmap) is CMap and not font.cmap.code2cid:
            encoding = resolve1(spec.get("Encoding")) if hasattr(spec, "get") else None
            if isinstance(encoding, PDFStream):
                cmap = EmbeddedCMap()
                try:
                    CMapParser(cmap, BytesIO(encoding.get_data())).run()
                except Exception:  # noqa: BLE001 — a broken CMap leaves the font as pdfminer made it
                    return font
                if cmap.code2cid:
                    font.cmap = cmap
        return font

    rsrcmgr.get_font = get_font_reading_cmaps


def _italic_by_descriptor(rsrcmgr, found: set[str] | None = None) -> set[str]:
    """Names of the fonts this resource manager loads whose descriptor marks them italic: the Italic
    flag (or a slant) on a font flagged Nonsymbolic. Catches italic faces whose names say nothing
    ("AdvTT21fb76a9"); maths and symbol fonts (CMMI, CMSY) carry a slant but are flagged Symbolic.
    The set fills as fonts are loaded (into `found` when given)."""
    if found is None:
        found = set()
    get_font = rsrcmgr.get_font

    def get_font_noting_italics(objid, spec):
        font = get_font(objid, spec)
        flags = getattr(font, "flags", 0) or 0
        angle = getattr(font, "italic_angle", 0) or 0
        if isinstance(flags, int) and flags & 32 and not flags & 4 and (flags & 64 or abs(angle) > 0.5):
            found.add(font.fontname)
        return font

    rsrcmgr.get_font = get_font_noting_italics
    return found


# The font-name tests are kept per name: a page sets thousands of characters in a few fonts. The descriptor's italic
# set fills as fonts load, so it is read each time, not kept.
FONT_NAME_CACHE = 4096


@functools.lru_cache(maxsize=FONT_NAME_CACHE)
def _bold_name(fontname: str) -> bool:
    return bool(BOLD_FONT.search(fontname))


@functools.lru_cache(maxsize=FONT_NAME_CACHE)
def _italic_name(fontname: str) -> bool:
    return bool(ITALIC_FONT.search(fontname.split("+")[-1]))


def _is_bold(fontname: str) -> bool:
    """`BOLD_FONT` in the font's name. A name that is not a string (a damaged font descriptor) is tested uncached."""
    return _bold_name(fontname) if type(fontname) is str else bool(BOLD_FONT.search(fontname))


def _is_italic(fontname: str, by_descriptor: set[str]) -> bool:
    return fontname in by_descriptor or (
        _italic_name(fontname) if type(fontname) is str else bool(ITALIC_FONT.search(fontname.split("+")[-1])))


def _tagged(pdf) -> bool:
    """The PDF says it is tagged: its catalog has /MarkInfo with /Marked true, or a structure tree
    (/StructTreeRoot). Artifact marks are read only then (`_artifact_device`)."""
    from pdfminer.pdftypes import resolve1

    try:
        catalog = pdf.doc.catalog
        info = resolve1(catalog.get("MarkInfo"))
        return (isinstance(info, dict) and resolve1(info.get("Marked")) is True) or catalog.get("StructTreeRoot") is not None
    except Exception:  # noqa: BLE001 — a broken catalog reads as untagged
        return False


def _artifact_kind(props: Any) -> str:
    """An artifact's /Type from its property list ("Pagination", "Layout", "Page", "Background"), or ""
    when it has none or names its properties by resource name."""
    from pdfminer.pdftypes import resolve1
    from pdfminer.psparser import PSLiteral, literal_name

    try:
        props = resolve1(props)
        kind = resolve1(props.get("Type")) if isinstance(props, dict) else None
        return str(literal_name(kind)) if isinstance(kind, PSLiteral) else ""
    except Exception:  # noqa: BLE001 — a malformed property list is an artifact of no stated type
        return ""


@functools.cache
def _artifact_device() -> Any:
    """pdfplumber's page device, also noting on each character, as `artifact`, the /Type of the
    innermost artifact sequence it is drawn in ("/Artifact BMC" or "/Artifact <<...>> BDC" up to its
    EMC, with any sequences nested in it), or None outside every artifact. pdfplumber keeps only the
    innermost tag and loses it at a nested sequence's end, so the open sequences are kept on a stack."""
    from pdfminer.psparser import literal_name
    from pdfplumber.page import PDFPageAggregatorWithMarkedContent

    class ArtifactDevice(PDFPageAggregatorWithMarkedContent):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            self.open: list[str | None] = []  # per open sequence: the artifact its content is in, or None

        def begin_tag(self, tag: Any, props: Any = None) -> None:
            super().begin_tag(tag, props)
            outer = self.open[-1] if self.open else None
            self.open.append(_artifact_kind(props) if literal_name(tag) == "Artifact" else outer)

        def end_tag(self) -> None:
            super().end_tag()
            if self.open:
                self.open.pop()

        def tag_cur_item(self) -> None:
            super().tag_cur_item()
            if self.cur_item._objs:
                self.cur_item._objs[-1].artifact = self.open[-1] if self.open else None

    return ArtifactDevice


def _marked_layout(page) -> Any:
    """`page.layout`, made as pdfplumber makes it but with `_artifact_device`."""
    from pdfminer.pdfinterp import PDFPageInterpreter
    from pdfplumber.utils.exceptions import PdfminerException

    device = _artifact_device()(page.pdf.rsrcmgr, pageno=page.page_number, laparams=page.pdf.laparams)
    try:
        PDFPageInterpreter(page.pdf.rsrcmgr, device).process_page(page.page_obj)
    except Exception as e:  # noqa: BLE001 — as pdfplumber's own `Page.layout`
        raise PdfminerException(e) from e
    page._layout = device.get_result()
    return page._layout


def _line_artifact(chars: list) -> str | None:
    """The artifact /Type a line is drawn in: the type most of its visible characters carry, when every
    one of them is inside an artifact; None when any is outside. (Of 42,724 lines with artifact text in
    the test sets, 4 were only partly marked, none of them by a pagination artifact; F236.)"""
    kinds = [getattr(c, "artifact", None) for c in chars if not c.get_text().isspace()]
    if not kinds or None in kinds:
        return None
    return max(sorted(set(kinds)), key=kinds.count)


def extract(
    path: Path,
    on_page: Callable[[int, int], None] | None = None,
    *,
    max_pages: int | None = None,
    max_chars: int | None = None,
) -> Extraction:
    """Extract lines from `path` in this process. With caps, the page count and the text size are
    checked with PDFium before layout analysis starts, and the character cap again while lines
    are collected."""
    import pdfplumber
    from pdfminer.layout import LAParams

    path = Path(path)
    if max_pages is not None or max_chars is not None:
        count_chars(path, max_pages or 10**9, max_chars or 10**12)
    pages: list[Page] = []
    lines: list[Line] = []
    artifacts: dict[int, str] = {}
    cursor = 0
    laparams = LAParams(**LAPARAMS)
    # pdfplumber gets no LAParams, so its pages come back unanalysed and `_analyze` runs the layout
    # analysis with a deterministic tie-break.
    with pdfplumber.open(path) as pdf:
        _skip_pdfminer_labels(pdf)
        _read_embedded_cmaps(pdf.rsrcmgr)
        italic_fonts = _italic_by_descriptor(pdf.rsrcmgr)
        tagged = _tagged(pdf)
        labelled = _first_labelled(pdf)
        total = len(pdf.pages)
        if max_pages is not None and total > max_pages:
            raise too_many_pages(total, max_pages)
        for n, page in enumerate(pdf.pages, 1):
            mb = _box_corner(page)
            before = len(lines)
            for tl, text, words, chars in _page_text_lines(page, mb, tagged, laparams):
                italic = bool(chars) and sum(_is_italic(c.fontname, italic_fonts) for c in chars) * 2 > len(chars)
                kind = _line_artifact(chars) if tagged else None
                if kind is not None:
                    artifacts[len(lines)] = kind
                lines.append(_line(tl, text, words, chars, len(lines), n, mb, cursor, italic))
                cursor += len(text) + 1  # lines are joined with "\n"
            if max_chars is not None and cursor > max_chars:
                raise too_much_text(max_chars, chars_needed(cursor, n, total))
            pages.append(_page(page, n, mb, len(lines) > before))
            page.close()  # drop pdfplumber's per-page caches; matters at 500 pages
            if on_page:
                on_page(n, total)
    outline, outline_cut = read_outline_cut(path, OUTLINE_MAX)
    return Extraction(pages, lines, "\n".join(ln.text for ln in lines), outline=outline, artifacts=artifacts,
                      outline_cut=outline_cut, page_labels=read_page_labels(path, total, labelled))


def _box_corner(page) -> tuple[float, float]:
    """The lower-left corner of a pdfplumber page's mediabox in PDF user space, what to add to pdfminer's coordinates.
    On a page turned by 90 or 270 degrees those are the turned page's, so the corner is turned too. The height is read
    from pdfminer: pdfplumber measures its `mediabox` from the top, so its second number is minus the corner's height."""
    x0, y0, x1, y1 = page.page_obj.mediabox
    height = min(x0, x1) if page.rotation in (90, 270) else min(y0, y1)
    return page.mediabox[0], height + 0.0  # + 0.0: a height written as "-0.0" is stored as 0.0


def _page_text_lines(page, mb, tagged: bool, laparams):
    """One pdfplumber page's text lines in reading order, after layout analysis: (pdfminer text line, cleaned text,
    words, the line's characters). Lines whose cleaned text is empty are left out."""
    from pdfminer.layout import LTChar, LTTextBox, LTTextLine

    layout = _marked_layout(page) if tagged else page.layout
    _lift_page_forms(layout)
    _analyze(layout, laparams)
    for box in layout:
        if not isinstance(box, LTTextBox):
            continue
        for tl in box:
            if not isinstance(tl, LTTextLine):
                continue
            text, words = _line_text_and_words(tl, mb[0])
            if not text:
                continue
            yield tl, text, words, [c for c in tl if isinstance(c, LTChar)]


def _line(tl, text: str, words: list[float], chars: list, i: int, n: int, mb, start: int, italic: bool) -> Line:
    size = round(statistics.median(c.size for c in chars), 1) if chars else 0.0
    bold = bool(chars) and sum(_is_bold(c.fontname) for c in chars) * 2 > len(chars)
    return Line(
        i=i, page=n, text=text,
        x0=round(tl.x0 + mb[0], 2), y0=round(tl.y0 + mb[1], 2),
        x1=round(tl.x1 + mb[0], 2), y1=round(tl.y1 + mb[1], 2),
        size=size, bold=bold, start=start, end=start + len(text), words=words,
        italic=italic,
    )


def _page(page, n: int, mb, has_text: bool) -> Page:
    return Page(
        n=n, width=float(page.width), height=float(page.height),
        origin_x=float(mb[0]), origin_y=float(mb[1]),
        rotation=int(page.rotation or 0), has_text=has_text,
    )


# Pages in parallel (`Settings.page_workers`). A document is split only when it has at least
# PARALLEL_MIN_PAGES pages; it is cut into runs of consecutive pages (at least PARALLEL_MIN_RUN pages,
# about four runs per worker) and the runs are dealt out to the workers in turn, so that each worker
# gets pages from the whole document.
PARALLEL_MIN_PAGES = 32
PARALLEL_MIN_RUN = 8


def page_parts(total: int, workers: int) -> list[list[int]]:
    """The 1-based page numbers each worker reads, for a document of `total` pages. One part (all pages)
    when `workers` is 1 or the document is short."""
    if workers <= 1 or total < PARALLEL_MIN_PAGES:
        return [list(range(1, total + 1))]
    run = max(PARALLEL_MIN_RUN, math.ceil(total / (workers * 4)))
    runs = [list(range(a, min(a + run, total + 1))) for a in range(1, total + 1, run)]
    parts: list[list[int]] = [[] for _ in range(min(workers, len(runs)))]
    for k, pages in enumerate(runs):
        parts[k % len(parts)].extend(pages)
    return parts


def _font_key(name: Any) -> str:
    """A font name as a string that survives JSON: the name itself, or its repr marked as such when it is not a string
    (a damaged font descriptor)."""
    return name if type(name) is str else "\x00" + repr(name)


class _PageAdds(set):
    """The set of italic font names (`_italic_by_descriptor`), also noting which names were added while the current
    page was read. A name is added each time a page that uses the font loads it, so the names a page adds do not
    depend on which pages were read before it in the same process."""

    def __init__(self) -> None:
        super().__init__()
        self.page: set[str] = set()

    def add(self, name: Any) -> None:
        self.page.add(_font_key(name))
        super().add(name)


def extract_part(
    path: Path,
    part: list[int],
    on_page: Callable[[int, int], None] | None = None,
    *,
    max_pages: int | None = None,
    max_chars: int | None = None,
    first: bool = False,
    total: int | None = None,
) -> tuple[dict[str, Any], BaseException | None, int]:
    """Read the pages `part` (1-based, ascending) of `path` for `join_parts`. The first part (`first`) also runs the
    PDFium character count of the whole document before anything else (as `extract` does) and reads the bookmarks
    and the page labels after its pages.

    `total` is the page count the split was made from (PDFium's). pdfminer can count a damaged PDF's pages
    differently; then the parts would not add up to the pages one worker reads, so the part stops before its first
    page with ``data["mismatch"]`` set and no error, and the caller reads the PDF with one worker instead. Every part
    sees pages of its own missing; the first part also counts pdfminer's pages, which shows extra ones.

    Returns (data, error, page): `data` holds the records of the pages read, JSON-ready; `error` is the exception
    that stopped the part, or None, and `page` the page it stopped on (0: before any page). The part also stops,
    with no error, once its own text passes `max_chars` (the joined text passes it then too), noting that page.
    A line's italic test here sees only the italic fonts of this part's pages; `pending` keeps, for each line,
    the counts of the font names it could not count as italic, so that `join_parts` can test them against every
    page before the line's page, as one process reading all pages does."""
    import pdfplumber
    from pdfminer.layout import LAParams

    path = Path(path)
    data: dict[str, Any] = {"part": list(part), "pages": [], "lines": [], "page_lines": [], "artifacts": [],
                            "italic_adds": [], "pending": [], "stopped": 0}
    page_no = 0
    try:
        if first and (max_pages is not None or max_chars is not None):
            count_chars(path, max_pages or 10**9, max_chars or 10**12)
        laparams = LAParams(**LAPARAMS)
        with pdfplumber.open(path, pages=part) as pdf:
            _skip_pdfminer_labels(pdf)
            _read_embedded_cmaps(pdf.rsrcmgr)
            italic_fonts = _italic_by_descriptor(pdf.rsrcmgr, _PageAdds())
            tagged = _tagged(pdf)
            labelled = _first_labelled(pdf) if first else None
            if [p.page_number for p in pdf.pages] != list(part) or (
                    first and total is not None and _pdfminer_page_count(pdf) != total):
                data["mismatch"] = True
                return data, None, 0
            in_part = len(part)  # for `on_page`: pages of this part
            cursor = 0
            lines: list[dict[str, Any]] = data["lines"]
            for page in pdf.pages:
                page_no = n = page.page_number
                mb = _box_corner(page)
                before = len(lines)
                italic_fonts.page = set()
                for tl, text, words, chars in _page_text_lines(page, mb, tagged, laparams):
                    n_italic = 0
                    pending: dict[str, int] = {}
                    for c in chars:
                        if _is_italic(c.fontname, italic_fonts):
                            n_italic += 1
                        else:
                            key = _font_key(c.fontname)
                            pending[key] = pending.get(key, 0) + 1
                    italic = bool(chars) and n_italic * 2 > len(chars)
                    if pending and chars and not italic:
                        data["pending"].append([len(lines), len(chars), n_italic, sorted(pending.items())])
                    kind = _line_artifact(chars) if tagged else None
                    if kind is not None:
                        data["artifacts"].append([len(lines), kind])
                    lines.append(_as_dict(_line(tl, text, words, chars, len(lines), n, mb, cursor, italic)))
                    cursor += len(text) + 1
                data["italic_adds"].append(sorted(italic_fonts.page))
                data["page_lines"].append(len(lines) - before)
                data["pages"].append(_as_dict(_page(page, n, mb, len(lines) > before)))
                page.close()
                if on_page:
                    on_page(n, in_part)
                if max_chars is not None and cursor > max_chars:
                    data["stopped"] = n
                    return data, None, n
            page_no = 0
        if first:
            outline, outline_cut = read_outline_cut(path, OUTLINE_MAX)
            data["outline"] = [_as_dict(o) for o in outline]
            data["outline_cut"] = outline_cut
            data["page_labels"] = read_page_labels(path, total, labelled) if total is not None else []
    except Exception as exc:  # noqa: BLE001 — handed to the caller with the page it happened on
        return data, exc, page_no
    return data, None, 0


def _pdfminer_page_count(pdf) -> int:
    """How many pages pdfminer finds in an open pdfplumber PDF (all of them, also when it was opened for some)."""
    from pdfminer.pdfpage import PDFPage

    return sum(1 for _ in PDFPage.create_pages(pdf.doc))


class PartError(Exception):
    """`join_parts` found the error one process reading all pages would have stopped on first: `error` is the
    error record of the part that hit it (``{"kind", "message"}``)."""

    def __init__(self, error: dict[str, Any]) -> None:
        super().__init__(error.get("message", ""))
        self.error = error


def join_parts(parts: list[dict[str, Any]], total: int, max_chars: int | None = None) -> Extraction:
    """Join the parts `extract_part` read into the extraction `extract` makes from all pages in one process: the same
    lines in the same order, the same character ranges, italics and artifact marks, and the same first error.

    Each part may carry ``error`` (``{"kind", "message", "page"}``, page 0 = before any page). The pages are replayed
    in order: the text cap is checked after each page, and the first page a part stopped on with an error raises
    `PartError` with that part's error record (errors before any page come first, the first part's before the
    others'). Raises PdfTooLarge for the text cap with the message `extract` gives."""
    early = [p["error"] for p in parts if p.get("error") and not p["error"].get("page")]
    if early:
        raise PartError(early[0])
    by_page: dict[int, tuple[int, int]] = {}  # page -> (part, index of the page in that part)
    for k, p in enumerate(parts):
        for j, pg in enumerate(p["pages"]):
            by_page[pg["n"]] = (k, j)
    error_at = {p["error"]["page"]: p["error"] for p in parts if p.get("error")}
    starts = []  # per part: index of each page's first line
    for p in parts:
        acc, s = 0, []
        for c in p["page_lines"]:
            s.append(acc)
            acc += c
        starts.append(s)
    pending = [{row[0]: row for row in p["pending"]} for p in parts]
    arts = [dict(p["artifacts"]) for p in parts]
    seen: set[str] = set()
    pages: list[Page] = []
    lines: list[Line] = []
    artifacts: dict[int, str] = {}
    cursor = 0
    for n in range(1, total + 1):
        if n in error_at:
            raise PartError(error_at[n])
        if n not in by_page:
            raise PartError({"kind": "internal", "message": "page missing from the parts"})
        k, j = by_page[n]
        part = parts[k]
        seen.update(part["italic_adds"][j])
        first = starts[k][j]
        for x in range(first, first + part["page_lines"][j]):
            rec = dict(part["lines"][x])
            row = pending[k].get(x)
            if row is not None:
                _, n_chars, n_italic, names = row
                n_italic += sum(cnt for name, cnt in names if name in seen)
                rec["italic"] = n_italic * 2 > n_chars
            kind = arts[k].get(x)
            if kind is not None:
                artifacts[len(lines)] = kind
            rec["i"] = len(lines)
            rec["start"] = cursor
            rec["end"] = cursor + len(rec["text"])
            lines.append(Line(**rec))
            cursor += len(rec["text"]) + 1
        if max_chars is not None and cursor > max_chars:
            raise too_much_text(max_chars, chars_needed(cursor, n, total))
        pages.append(Page(**part["pages"][j]))
    head = parts[0]
    outline = [OutlineItem(**o) for o in head.get("outline", [])]
    return Extraction(pages, lines, "\n".join(ln.text for ln in lines), outline=outline, artifacts=artifacts,
                      outline_cut=bool(head.get("outline_cut", False)), page_labels=head.get("page_labels") or [])
