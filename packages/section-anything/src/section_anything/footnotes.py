"""Notes set apart (`section(doc, separate_footnotes=True)`, a Docling document as the input).

Docling labels page footnotes, and the notes of tables and pictures, ``footnote``. Read as body text,
such a note sits between the last line of its page and the first line of the next, so a sentence
that runs over the page break is cut in two; and a note close to the page edge is dropped with the
running headers and footers. With the option on, the text that chunks, Markdown bodies and the
exports use leaves every note out, and each note is kept once, in one section's `footnotes` and on
one chunk.

Each note goes to the section, and to the chunk, whose text refers to it. A note's text usually
starts with its marker (a number, bare or in brackets, a symbol, a letter), and the place that
refers to it carries the same marker, usually on the same page. When the marker is found there, and
only one place fits, the note goes where the marker is (`found_by` ``"marker"``). Otherwise it goes
where Docling put it: after the last line of text before it, usually the last on its page
(``"position"``). A note that runs onto the next page goes with its first part. The running text
keeps its markers.

A note that the furniture rules drop (the page's top or bottom margin, a shape that repeats from
page to page) is brought back, unless it is page furniture itself: a line whose exact text is on
three or more pages, a page number or a line with no letters, or a line without a note marker that
a rule other than the margin rule drops.

The option goes by Docling's labels alone. A note that Docling did not label ``footnote`` stays in
the text. Text that Docling wrongly labels ``footnote`` (body text, a definition, a licence line) is
taken out of the text all the same and listed as a note.

A Docling document without pages (one made from Word, HTML or Markdown) is one run of text: a
note's marker is looked for in the whole of it, and each note's `page` is None. Notes that Docling
keeps outside its body layer (a Word file's footnotes and endnotes, without their markers) are not
read, so they are not listed; `SectionTree.warnings` gives their number.
"""

from __future__ import annotations

import bisect
import re
from dataclasses import dataclass, field
from typing import Any

from typing_extensions import TypedDict

from section_anything.export import SENTENCE_END, Paragraph, section_parts


class Footnote(TypedDict):
    """A note set apart from the text (`separate_footnotes=True`)."""

    text: str  # the note's text exactly as extracted (one page's part of a note that runs onto the next)
    page: int | None  # 1-based page it is printed on; None for a Docling document without pages
    marker: str  # its marker as printed at its start ("12", "( 3 )", "*"), or "" when it has none
    found_by: str  # "marker": put where its marker is in the text; "position": where Docling put the note


_SYMBOLS = "*∗†‡§¶#"
_SUPERSCRIPT = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")
NOTE_MARKER = re.compile(
    r"\s*(?:"
    rf"(?P<paren>\(\s*(?P<pc>\d{{1,3}}|[a-zA-Z]|[{_SYMBOLS}]{{1,3}})\s*\))"
    rf"|(?P<square>\[\s*(?P<sc>\d{{1,3}}|[a-zA-Z]|[{_SYMBOLS}]{{1,3}})\s*\])"
    r"|(?P<sup>[⁰¹²³⁴⁵⁶⁷⁸⁹]{1,3})"
    rf"|(?P<sym>[{_SYMBOLS}]{{1,3}})"
    r"|(?P<num>\d{1,3})(?:[.)](?=\s))?(?=\s|[^\W\d_])"
    r"|(?P<letter>[a-z])[.)]?(?=\s)"
    r")"
)
PAGE_NUMBER = re.compile(r"[#\s\-–—|.]*(page\s*#)?[#\s]*")  # the furniture rule's page-number shape, digits masked
REPEAT_PAGES = 3  # exact text on this many pages is page furniture (a repeated licence or running line)


@dataclass
class Marker:
    kind: str  # "paren", "square", "sym", "num" or "letter"
    core: str  # what is inside the brackets, the symbols, or the number
    printed: str  # as printed at the note's start


def note_marker(text: str) -> Marker | None:
    """The marker a note's text starts with, or None."""
    m = NOTE_MARKER.match(text)
    if m is None:
        return None
    printed = m.group(0).strip()
    if m.group("paren"):
        return Marker("paren", _sym(m.group("pc")), printed)
    if m.group("square"):
        return Marker("square", _sym(m.group("sc")), printed)
    if m.group("sup"):
        return Marker("num", str(int(m.group("sup").translate(_SUPERSCRIPT))), printed)
    if m.group("sym"):
        return Marker("sym", _sym(m.group("sym")), printed)
    if m.group("num"):
        return Marker("num", str(int(m.group("num"))), printed)
    return Marker("letter", m.group("letter"), printed)


def _sym(core: str) -> str:
    return core.replace("∗", "*")


def references(marker: Marker, text: str) -> list[tuple[int, int]]:
    """Places in a line of text that carry `marker`, as (position just after the marker, strength): 2 for a
    marker set as one (glued to the word before it, or in the note's own brackets), 1 for a number after the
    end of a sentence or clause, 0 for a number after a word. A marker at the very start of the line is a list
    or heading number, not a reference."""
    out: list[tuple[int, int]] = []
    if marker.kind in ("paren", "square"):
        o, c = ("(", ")") if marker.kind == "paren" else ("[", "]")
        core = re.escape(marker.core).replace(r"\*", r"[*∗]")
        for m in re.finditer(rf"{re.escape(o)}\s*{core}\s*{re.escape(c)}", text):
            if text[:m.start()].strip():
                out.append((m.end(), 2))
        return out
    if marker.kind == "sym":
        # Every symbol of the marker in turn ("**", "†‡", "*†"), each "*" also as "∗".
        sym = "".join(re.escape(ch).replace(r"\*", r"[*∗]") for ch in marker.core)
        for m in re.finditer(rf"(?<![*∗{re.escape(_SYMBOLS)}]){sym}(?![*∗{re.escape(_SYMBOLS)}])", text):
            if text[:m.start()].strip():
                out.append((m.end(), 2))
        return out
    if marker.kind == "letter":
        for m in re.finditer(rf"(?<=[\d)%]){marker.core}(?![^\W\d_])", text):
            out.append((m.end(), 2))
        return out
    sup = marker.core.translate(str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹"))
    for m in re.finditer(rf"(?<![⁰¹²³⁴⁵⁶⁷⁸⁹]){sup}(?![⁰¹²³⁴⁵⁶⁷⁸⁹])", text):
        out.append((m.end(), 2))
    for m in re.finditer(rf"(?<!\d){marker.core}(?!\d)", text):
        a, b = m.start(), m.end()
        before, after = text[:a], text[b:]
        if not before.strip():
            continue  # a list or heading number
        prev, nxt = before[-1], after[:1]
        if prev in ".," and len(before) > 1 and before[-2].isdigit() and (prev == "." or len(marker.core) == 3):
            continue  # a decimal or a thousands group: 1.5, 2,500
        if prev in "-–/$£€" or (nxt in "-–/" and after[1:2].isdigit()):
            continue  # a range, a date, a ratio or an amount: 60-65, 12/8, £5
        if nxt in ".," and after[1:2].isdigit():
            continue  # 1.5, 1,000 (a run of markers "6,7" has one digit after the comma)
        if nxt == "%" or (nxt and nxt.isalnum()):
            continue
        if not prev.isspace():
            if prev.isalpha() and re.search(r"(?:^|[^\w])[A-Z]$", before):
                continue  # a one-letter name with a number: B2, C4
            if prev.isalpha() or prev in ")]\"'”’.,;:":
                out.append((b, 2))  # glued: "shed5", "beds12", "Smith1,2"
            continue
        word = before.rstrip()
        if not word:
            continue
        last = word[-1]
        if last in ".,;:)]\"'”’!?":
            out.append((b, 1))  # after the end of a sentence or clause: "... the plan. 14"
        elif last.isalpha():
            out.append((b, 0))  # after a word: "... planted 3 in"
        elif last.isdigit() and not re.match(r"\s+[-–]?[\d£$€]", after):
            out.append((b, 0))  # after a figure, not inside a row of figures: "... 4,200 27"
    return out


@dataclass
class Separated:
    """The notes of a tree: the note lines to leave out of the text, and per section its notes with
    where each is referred to (an offset in the section's body: its paragraphs joined by a blank line)."""

    skip: set[int] = field(default_factory=set)
    notes: list[list[Footnote]] = field(default_factory=list)
    offsets: list[list[int]] = field(default_factory=list)
    parts: list[tuple[list[Any], list[Paragraph]]] = field(default_factory=list)


def separate(ext: Any, resolved: list[dict], furniture: set[int], text_furniture: set[int] | None = None) -> Separated:
    """Set the Docling notes of `ext` apart from the text of the `resolved` sections (see the module).

    `furniture` is the set the sections were found without (`structure.furniture_of`): it says which
    notes the furniture rules drop, and a note's marker is looked for in the lines it keeps. In a table row that
    it drops and the text keeps, only a marker set as one counts ("*", "(3)", "Loaf1"), any other number is a value, and only
    when no other line of the page has the marker.
    `text_furniture` is the set the text leaves out (`structure.text_furniture_of`, a part of
    `furniture`; the same set when not given): the offsets are places in that text, the section
    bodies without `text_furniture` and without the note lines."""
    from section_anything.docling_input import hints_of

    hints = hints_of(ext)
    note_item = dict(hints.notes) if hints is not None and hints.lines_from_docling else {}
    paged = hints is None or not hints.no_pages  # without pages a marker is looked for in the whole text
    skip = set(note_item)
    parts = section_parts(ext, resolved, furniture | skip)  # the lines a note can be placed by
    same = text_furniture is None or text_furniture == furniture
    text_parts = parts if same else section_parts(ext, resolved, text_furniture | skip)  # the text itself
    out = Separated(skip=skip, notes=[[] for _ in resolved], offsets=[[] for _ in resolved], parts=text_parts)
    if not note_item or not resolved:
        return out
    lines = ext.lines
    starts = [s["first_line"] for s in resolved]

    def section_of(i: int) -> int:
        return max(bisect.bisect_right(starts, i) - 1, 0)

    def places(of: list[tuple[list[Any], list[Paragraph]]]) -> dict[int, tuple[int, int, Paragraph, int]]:
        # kept line -> (section, where its paragraph starts in the section's body, the paragraph, the line's number in it)
        found: dict[int, tuple[int, int, Paragraph, int]] = {}
        for k, (_head, paras) in enumerate(of):
            pos = 0
            for para in paras:
                for n, ln in enumerate(para.lines):
                    found.setdefault(ln.i, (k, pos, para, n))
                pos += len(para.text) + 2
        return found

    def after(place: tuple[int, int, Paragraph, int], n: int) -> tuple[int, int]:
        """(section, offset in its body) of the end of the first `n` characters of a line at `place`."""
        k, pos, para, number = place
        return k, pos + para.place(number, n)

    placing = places(parts)
    in_text = placing if same else places(text_parts)
    where = {i: in_text.get(i, place) for i, place in placing.items()}  # the placing lines, at their place in the text
    rows = {i: in_text[i] for i in (hints.rows if hints is not None else ()) if i in in_text and i not in placing}
    where |= rows  # table rows that the furniture rules drop and the text keeps
    heads: dict[int, int] = {}  # heading line -> its section
    for k, (head, _paras) in enumerate(parts):
        for ln in head:
            heads.setdefault(ln.i, k)
    ends = {i: after(place, len(lines[i].text.strip())) for i, place in where.items()}
    page_lines: dict[int, list[int]] = {}
    for ln in lines:
        if ln.i in where or ln.i in heads:
            page_lines.setdefault(ln.page, []).append(ln.i)

    def at(line: int, pos: int) -> tuple[int, int]:
        if line in heads:
            return heads[line], 0
        return after(where[line], pos)

    def by_position(i: int) -> tuple[int, int]:
        k = section_of(i)
        for j in range(i - 1, starts[k] - 1, -1):
            if j in ends and ends[j][0] == k:
                return ends[j]
        return k, 0

    def by_marker(marker: Marker, page: int) -> tuple[int, int] | None:
        for p in (page, page - 1):
            # in a row that came back only when no other line of the page has the marker: "CO2" there is no note 2
            found = [(-1 if ln in rows else s, ln, pos) for ln in page_lines.get(p, [])
                     for pos, s in references(marker, lines[ln].text) if s == 2 or ln not in rows]
            if not found:
                continue
            best = max(s for s, _ln, _pos in found)
            top = [(ln, pos) for s, ln, pos in found if s == best]
            places = [at(ln, pos) for ln, pos in top]
            if len({k for k, _ in places}) == 1:
                return places[0]
            return None  # places in different sections: not clear
        return None

    repeated = _repeated_text(ext)
    other_rules = _non_margin_furniture(ext, set(note_item) & furniture)
    first: dict[int, tuple[tuple[int, int], str]] = {}  # note item -> where its first part went, and how
    first_on_page: dict[int, int] = {}
    for i in sorted(note_item):
        first_on_page.setdefault(lines[i].page, i)
    prev_note: int | None = None
    for i in sorted(note_item):
        ln = lines[i]
        marker = note_marker(ln.text)
        if i in furniture and _page_furniture(ln.text, marker, repeated, i in other_rules):
            prev_note = i
            continue
        item = note_item[i]
        if item in first:
            place, how = first[item]
        else:
            place, how = None, "position"
            if marker is not None:
                place = by_marker(marker, ln.page)
                how = "marker" if place is not None else how
            elif (prev_note is not None and lines[prev_note].page < ln.page and note_item[prev_note] in first
                  and first_on_page[ln.page] == i and not SENTENCE_END.search(lines[prev_note].text.rstrip())):
                place, how = first[note_item[prev_note]]  # the rest of the note on the page before
            if place is None:
                place = by_position(i)
            first[item] = (place, how)
        k, off = place
        out.notes[k].append({"text": ln.text, "page": ln.page if paged else None, "marker": marker.printed if marker else "", "found_by": how})
        out.offsets[k].append(off)
        prev_note = i
    for k in range(len(resolved)):  # in the order of the places they are referred to
        order = sorted(range(len(out.notes[k])), key=lambda n: out.offsets[k][n])
        out.notes[k] = [out.notes[k][n] for n in order]
        out.offsets[k] = [out.offsets[k][n] for n in order]
    return out


def _norm(text: str) -> str:
    return " ".join(text.lower().split())


def _repeated_text(ext: Any) -> set[str]:
    """Texts printed on `REPEAT_PAGES` or more pages, exactly (case and spacing aside)."""
    pages: dict[str, set[int]] = {}
    for ln in ext.lines:
        pages.setdefault(_norm(ln.text), set()).add(ln.page)
    return {t for t, p in pages.items() if len(p) >= REPEAT_PAGES}


def _non_margin_furniture(ext: Any, lines: set[int]) -> set[int]:
    """Of `lines`, those that the furniture rules other than the margin rule drop: a shape repeated (digits
    masked) at about the same height on many pages, the same text on three pages in a row, the page-number
    shape, or a running head in the margin zone (`structure._furniture`). None for a Docling document without
    pages, where those rules are off."""
    from section_anything.docling_input import has_pages

    if not lines or not has_pages(ext):
        return set()
    from section_anything.structure import _zone_heads, height_bands

    seen: dict[tuple[str, int], set[int]] = {}
    exact: dict[tuple[str, int], set[int]] = {}
    heights = {p.n: (p.origin_y, p.height) for p in ext.pages}
    for ln in ext.lines:
        for band in height_bands(ln.y0, heights[ln.page][0]):
            seen.setdefault((re.sub(r"\d+", "#", ln.text.lower()), band), set()).add(ln.page)
            exact.setdefault((ln.text.strip().lower(), band), set()).add(ln.page)
    threshold = max(3, int(len(ext.pages) * 0.3))
    out = set()
    for i in lines:
        ln = ext.lines[i]
        bands = height_bands(ln.y0, heights[ln.page][0])
        masked = re.sub(r"\d+", "#", ln.text.lower())
        rows = [exact[(ln.text.strip().lower(), band)] for band in bands]
        if (any(len(seen[(masked, band)]) >= threshold for band in bands) or PAGE_NUMBER.fullmatch(masked)
                or any(len(row) >= 3 and any(p + 1 in row and p + 2 in row for p in row) for row in rows)):
            out.add(i)
    return out | (lines & _zone_heads(ext, ext.body_size(), heights))


def _page_furniture(text: str, marker: Marker | None, repeated: set[str], other_rule: bool) -> bool:
    """A note line that the furniture rules drop is page furniture itself (left out), not a note (kept)."""
    masked = re.sub(r"\d+", "#", text.lower())
    if not any(c.isalpha() for c in text) or PAGE_NUMBER.fullmatch(masked) or _norm(text) in repeated:
        return True
    return marker is None and other_rule
