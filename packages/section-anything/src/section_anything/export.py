"""Text helpers for exports: heading text, heading lines and paragraph reflow.

PDF text arrives as lines. `reflow` joins them into paragraphs (breaking on vertical gaps, page
changes and short sentence-ending lines, and undoing end-of-line hyphenation). `heading_lines`
tells how many leading lines of a section print its heading, so a body export does not repeat it.
`section_parts` keeps the lines behind each heading and paragraph, for exports with page boxes.
"""

from __future__ import annotations

import re
import statistics
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field
from itertools import groupby
from typing import Any

from section_anything.titles import fold

SENTENCE_END = re.compile(r"[.!?:;)\]\"”']$")


def heading_text(sec: Mapping[str, Any]) -> str:
    """A section's number and title as one line ("2.3 Cell Cycle"), with runs of white space made one space: the
    heading as `to_markdown()`, `heading_path` and the loader packages print it. Just the title when
    there is no number. Public as `section_anything.heading_text`."""
    return " ".join(f"{sec.get('number') or ''} {sec.get('title') or ''}".split())


# A line that Markdown reads as a heading: up to three spaces, one to six "#", then a space, a tab or the line's end.
MARKDOWN_HEADING = re.compile(r"^( {0,3})(#{1,6}(?:[ \t]|$))")


def escape_heading_mark(text: str) -> str:
    """A body paragraph that would read as a Markdown heading ("# step one run it", a shell comment from a code
    block), with a backslash before its first "#"; any other text as it is. Used for a Docling document without
    pages, whose paragraphs are whole items that can start that way."""
    return MARKDOWN_HEADING.sub(r"\1\\\2", text, count=1)


def markdown_hashes(sec: Mapping[str, Any]) -> str:
    """'#' for the document title, '#' x (level + 1) for other headings, at most six."""
    if "doc_title" in (sec.get("flags") or []):
        return "#"
    return "#" * max(1, min(6, int(sec.get("level") or 1) + 1))


def markdown_heading(sec: Mapping[str, Any]) -> str:
    """A section's heading as the Markdown line `to_markdown()` prints for it: "#" and the heading for the document
    title (flag ``doc_title``), "#" x (level + 1) for any other heading, at most six ("### 2.3 Cell Cycle"). "" for
    front matter, which has no heading and gets no heading line. Public as `section_anything.markdown_heading`."""
    if "front_matter" in (sec.get("flags") or []):
        return ""
    return f"{markdown_hashes(sec)} {heading_text(sec)}"


Runs = list[tuple[int, int, int]]


@dataclass
class Paragraph:
    """A reflowed paragraph and the PDF lines it was joined from: what `lines[k]` prints starts at
    `offsets[k]` in `text`.

    A line does not always print its text as it is: a row of a table (`rows`) is printed with bars, empty
    cells and backslashes that its line does not have, and the first row with the rule line under it. So a
    place in a line's text is never its offset plus that place. `runs` says which characters of `text` are
    the line's, `span` what the line prints, and `place` where a character of the line stands."""

    text: str
    lines: list[Any] = field(default_factory=list)
    offsets: list[int] = field(default_factory=list)
    rows: list[Runs] | None = None  # a Markdown table: the `runs` of each line, one line per row
    header: int = 0  # a Markdown table: how many of its first rows are its header by the source's own marks

    def runs(self, k: int) -> Runs:
        """The characters of `text` that are characters of `lines[k]`, in order: (from, to, where the first of
        them stands in the line's text), one character for one. A line of running text is one run (without a
        hyphen that the line end drops); a table row has one for each cell with text, and one more after
        each backslash the printing adds."""
        if self.rows is not None:
            return self.rows[k]
        raw = self.lines[k].text
        lo = self.offsets[k]
        end = self.offsets[k + 1] if k + 1 < len(self.lines) else len(self.text)
        return [(lo, min(lo + len(raw.strip()), end), len(raw) - len(raw.lstrip()))]

    def span(self, k: int) -> tuple[int, int]:
        """The part of `text` that `lines[k]` prints; for a table row with its bars, for the first row with the
        rule line under it too."""
        if self.rows is None:
            return self.runs(k)[0][:2]
        return self.offsets[k], self.offsets[k + 1] - 1 if k + 1 < len(self.lines) else len(self.text)

    def place(self, k: int, n: int) -> int:
        """Where the first `n` characters of `lines[k]`'s text end in `text`. In a table row, the place of the
        last of them itself: it stays on their side when the row is cut right after them."""
        if self.rows is None:
            return min(self.offsets[k], len(self.text)) + n
        before = [run for run in self.rows[k] if run[2] < n] or self.rows[k][:1]
        lo, hi, at = before[-1]
        return lo + max(min(n - at, hi - lo) - 1, 0)


def word_forms(ext: Any) -> tuple[dict[str, int], dict[str, int]]:
    """How often each word (lower case) and each hyphenated compound printed within a line ("self-contained") occurs in the
    document's text."""

    def make(ext: Any) -> tuple[dict[str, int], dict[str, int]]:
        words: dict[str, int] = defaultdict(int)
        compounds: dict[str, int] = defaultdict(int)
        for ln in ext.lines:
            for w in re.findall(r"[^\W\d_]+", ln.text):
                words[w.lower()] += 1
            for c in re.findall(r"[^\W\d_]+-[^\W\d_]+", ln.text):
                compounds[c.lower()] += 1
        return dict(words), dict(compounds)

    return ext.derived("word_forms", make)


def line_end_hyphen(before: str, after: str, forms: tuple[dict[str, int], dict[str, int]] | None = None) -> str | None:
    """How a line that ends in a hyphen (`before`) joins the next one (`after`): "drop" (a word broken at the line's
    end, "infor-" / "mation": the hyphen goes), "keep" (a hyphen of the text, "self-" / "contained": it stays) or None
    (joined with a space, as any other line). Only a hyphen after a letter can break a word, and only before a lower-case
    letter. Which one it is, the document says (`forms`, from `word_forms`): a compound it prints within its lines at
    least as often as the joined word keeps its hyphen, before a capital too ("non-" / "English"). A hyphen after a digit
    before a lower-case letter is a compound ("32-" / "bit"); after any other character it is a dash or a symbol and
    stays, with a space."""
    a = re.search(r"([^\W\d_]+)-$", before)
    if a is None:
        return "keep" if before[-2:-1].isdigit() and after[:1].islower() else None
    b = re.match(r"[^\W\d_]+", after)
    if forms is not None and b is not None:
        words, compounds = forms
        compound = compounds.get(f"{a.group(1)}-{b.group(0)}".lower(), 0)
        if compound and compound >= words.get((a.group(1) + b.group(0)).lower(), 0):
            return "keep"
    return "drop" if after[:1].islower() else None


def table_row(cells: tuple[str, ...]) -> tuple[str, Runs]:
    """One row of a Markdown table, "| a | b |", with its `Paragraph.runs`. A bar inside a cell is written "\\|". The
    row's line in the document text is the cells with text joined by a space (`docling_input._grid`)."""
    out, runs = "|", []
    at = 0  # where the cell stands in the line
    for cell in cells:
        out += " "
        for part in filter(None, re.split(r"(?=\|)", cell)):  # "a|b": "a", then "|b" after a backslash
            out += "\\" if part.startswith("|") else ""
            runs.append((len(out), len(out) + len(part), at))
            out += part
            at += len(part)
        out += " |"
        at += 1 if cell else 0
    return out, runs


def table_rule(width: int) -> str:
    """The line under a Markdown table's first row: "| --- | --- |"."""
    return "|" + " --- |" * width


def table_paragraph(rows: list[tuple[Any, tuple[str, ...]]], header: int = 0) -> Paragraph:
    """The rows of one table, each its line and its cells by column, as one paragraph: a Markdown table, one line per
    row, with the rule line under the first. `header`: how many of the first rows are the table's header (0 as well when
    no row follows them)."""
    out = Paragraph("", rows=[], header=header if header < len(rows) else 0)
    printed: list[str] = []
    size = 0
    for ln, cells in rows:
        text, runs = table_row(cells)
        out.lines.append(ln)
        out.offsets.append(size)
        out.rows.append([(size + lo, size + hi, at) for lo, hi, at in runs])
        printed.append(text if printed else f"{text}\n{table_rule(len(cells))}")
        size += len(printed[-1]) + 1
    out.text = "\n".join(printed)
    return out


def reflow_paragraphs(lines: list[Any], hyphens: bool = True,
                      forms: tuple[dict[str, int], dict[str, int]] | None = None,
                      rows: Mapping[int, tuple[int, tuple[str, ...]]] | None = None,
                      uncounted: set[int] | frozenset[int] = frozenset(),
                      heads: Mapping[int, int] | None = None) -> list[Paragraph]:
    """`reflow`, keeping each paragraph's lines. `hyphens` False: a line-end hyphen is never undone (the lines of a
    Docling document without pages are whole items or table rows, never a word broken at a line's end). `forms`: the
    document's word counts (`word_forms`), which tell a broken word from a compound (`line_end_hyphen`).

    `rows`: lines that are rows of a table (`docling_input.DoclingHints.rows`: line index -> (table, cells)). The rows
    of one table that follow one another are one paragraph of their own, printed as a Markdown table: one line per
    row, cells between bars, and the rule line "| --- |" under the paragraph's first row. `uncounted`: rows that do not
    count for the usual line width, by which a short last line of a paragraph is known (`structure.table_rows_kept`).
    `heads`: the first line of a table that has a header -> how many of its rows are header rows (`Paragraph.header`)."""
    if not lines:
        return []
    widths = [ln.x1 - ln.x0 for ln in lines if ln.text.strip() and ln.i not in uncounted]
    full = statistics.median(widths) if widths else 0.0
    if not rows:
        return _reflow(lines, full, hyphens, forms)
    paras: list[Paragraph] = []
    for table, group in groupby(lines, key=lambda ln: rows[ln.i][0] if ln.i in rows else None):
        if table is None:
            paras += _reflow(list(group), full, hyphens, forms)
        else:
            table_lines = list(group)
            paras.append(table_paragraph([(ln, rows[ln.i][1]) for ln in table_lines], (heads or {}).get(table_lines[0].i, 0)))
    return paras


def _reflow(lines: list[Any], full: float, hyphens: bool,
            forms: tuple[dict[str, int], dict[str, int]] | None) -> list[Paragraph]:
    """The paragraphs of lines of running text; `full` is the median width of the section's lines."""
    paras: list[Paragraph] = []
    cur: Paragraph | None = None
    prev = None
    for ln in lines:
        text = ln.text.strip()
        if not text:
            continue
        if cur is not None and prev is not None:
            gap = prev.y0 - ln.y1  # PDF space: y grows upwards
            new_par = (
                ln.page != prev.page and SENTENCE_END.search(cur.text or "")
                or (ln.page == prev.page and gap > 0.9 * max(prev.size, 1.0))
                or (SENTENCE_END.search(cur.text) and (prev.x1 - prev.x0) < 0.8 * full)
            )
            if new_par:
                paras.append(cur)
                cur = Paragraph(text, [ln], [0])
            elif hyphens and cur.text.endswith("-") and (how := line_end_hyphen(cur.text, text, forms)) is not None:
                drop = how == "drop"
                cur.lines.append(ln)
                cur.offsets.append(len(cur.text) - drop)
                cur.text = cur.text[:len(cur.text) - drop] + text
            else:
                cur.lines.append(ln)
                cur.offsets.append(len(cur.text) + 1)
                cur.text = f"{cur.text} {text}"
        else:
            cur = Paragraph(text, [ln], [0])
        prev = ln
    if cur is not None and cur.text:
        paras.append(cur)
    return paras


def reflow(lines: list[Any]) -> list[str]:
    """Join PDF lines into paragraphs: break on a vertical gap, a page change, or a short line that
    ends a sentence; undo end-of-line hyphenation."""
    return [p.text for p in reflow_paragraphs(lines)]


def _key(text: str) -> str:
    return fold(text)  # ligatures spelled out: result titles spell them out, the printed lines may not


def heading_lines(seg: list[Any], head: str) -> int:
    """How many leading lines of a section print its heading (headings may wrap). A run-in heading
    (body text continues on the same line) keeps its line in the body: 0."""
    hk, acc = _key(head), ""
    for n, ln in enumerate(seg[:4], start=1):
        acc += _key(ln.text)
        if acc.startswith(hk):
            return n if len(acc) - len(hk) <= 3 else n - 1
        if not hk.startswith(acc):
            return 1 if n == 1 else n - 1  # heading text differs (cleaned by the model): drop its first line
    return 1


def section_parts(ext: Any, sections: list[dict], furniture: set[int] | None = None) -> list[tuple[list[Any], list[Paragraph]]]:
    """Per section: the lines that print its heading (none for front matter; for a run-in heading,
    the line it starts) and its body paragraphs (heading lines and running headers/footers
    removed). Sections must be the resolved dicts (with `first_line`), in document order."""
    from section_anything.docling_input import has_pages

    furniture = furniture or set()
    lines = ext.lines
    starts = [s["first_line"] for s in sections]
    out: list[tuple[list[Any], list[Paragraph]]] = []
    # A Docling document without pages: no line-end hyphen is undone (each line is a whole item or table row).
    on: dict[str, Any] = {"forms": word_forms(ext)} if has_pages(ext) else {"hyphens": False}
    hints = getattr(ext, "_derived", {}).get("docling")
    if hints is not None and hints.rows:  # a Docling document's tables, printed as Markdown tables
        from section_anything.structure import table_rows_kept

        on |= {"rows": hints.rows, "uncounted": table_rows_kept(ext), "heads": hints.table_heads}
    for k, sec in enumerate(sections):
        end = starts[k + 1] if k + 1 < len(starts) else len(lines)
        seg = [ln for ln in lines[sec["first_line"]:end] if ln.i not in furniture]
        if "front_matter" in (sec.get("flags") or []):
            out.append(([], reflow_paragraphs(seg, **on)))
            continue
        skip = heading_lines(seg, heading_text(sec))
        out.append((seg[:max(skip, 1)], reflow_paragraphs(seg[skip:], **on)))
    return out


def line_box(lines: list[Any], pages: dict[int, Any]) -> tuple[float, float, float, float] | None:
    """(left, bottom, right, top) around `lines` on the first one's page, in PDF points from the
    page's bottom-left corner (the union box of a heading that wraps)."""
    if not lines or lines[0].page not in pages:
        return None
    pg = pages[lines[0].page]
    on = [ln for ln in lines if ln.page == pg.n]
    return (round(min(ln.x0 for ln in on) - pg.origin_x, 2), round(min(ln.y0 for ln in on) - pg.origin_y, 2),
            round(max(ln.x1 for ln in on) - pg.origin_x, 2), round(max(ln.y1 for ln in on) - pg.origin_y, 2))


def heading_boxes(ext: Any, sections: list[dict], furniture: set[int] | None = None) -> list[dict[str, Any] | None]:
    """Per section, the box of its printed heading: ``{"page", "x0", "y0", "x1", "y1"}`` (PDF
    points from the page's bottom-left corner; the union of the heading's lines when it wraps), or
    None for front matter, a title a model wrote (no printed heading) or a section with no lines.
    Sections must be the resolved dicts (with `first_line`), in document order."""
    furniture = furniture or set()
    lines, pages = ext.lines, {p.n: p for p in ext.pages}
    starts = [s["first_line"] for s in sections]
    out: list[dict[str, Any] | None] = []
    for k, sec in enumerate(sections):
        if "front_matter" in (sec.get("flags") or []) or sec.get("title_from_text") is False:
            out.append(None)
            continue
        end = starts[k + 1] if k + 1 < len(starts) else len(lines)
        seg: list[Any] = []
        for i in range(sec["first_line"], end):  # `heading_lines` reads four lines at most
            if lines[i].i not in furniture:
                seg.append(lines[i])
                if len(seg) == 4:
                    break
        box = line_box(seg[:max(heading_lines(seg, heading_text(sec)), 1)], pages) if seg else None
        out.append(None if box is None else {"page": seg[0].page, "x0": box[0], "y0": box[1], "x1": box[2], "y1": box[3]})
    return out


def section_bodies(ext: Any, sections: list[dict], furniture: set[int] | None = None) -> list[list[str]]:
    """Body paragraphs per section (heading lines and running headers/footers removed). Sections
    must be the resolved dicts (with `first_line`), in document order."""
    return [[p.text for p in paras] for _head, paras in section_parts(ext, sections, furniture)]
