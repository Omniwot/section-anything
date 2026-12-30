"""Text helpers for exports: heading text, heading lines and paragraph reflow.

PDF text arrives as lines. `reflow` joins them into paragraphs (breaking on vertical gaps, page
changes and short sentence-ending lines, and undoing end-of-line hyphenation). `heading_lines`
tells how many leading lines of a section print its heading, so a body export does not repeat it.
`section_parts` keeps the lines behind each heading and paragraph, for exports with page boxes.
"""

from __future__ import annotations

import bisect
import math
import re
import statistics
from collections import defaultdict
from collections.abc import Iterator, Mapping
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


# A long command option's name as far as it goes ("keep-going", "max_wait_ms", "log.level").
_NAME = r"[^\W_]\w*(?:[-.]\w+)*"
# The rest of a name that a line's end broke. Not one that goes on with a hyphen and is broken again ("wait-" / "ms").
_NAME_REST = re.compile(rf"{_NAME}(?![\w-]|\.\w)")
# The name where it is the whole of its token. What follows shows when it is not: the name goes on ("--no-" stands for a
# group of options, "--keep-" is broken at the line's end), or it is part of a path, an address ("file/a", "host:80",
# "user@host") or a line of code ("--count;", "count(x)").
_WHOLE_NAME = rf"{_NAME}(?![\w;(@-]|[.:]\w|/(?!-))"
_OPTION_NAME = re.compile(_WHOLE_NAME)
# An option printed within a line, and a "--" set apart by a space with the word after it ("-- then"), as `word_forms`
# counts them, in the case printed: "--Output" is not "--output". "<!--name" opens a comment, "+--name" draws a tree. A
# name with a hyphen in it is an option's, whatever mark but a further hyphen follows it ("--keep-going; or").
_LONG_OPTION = re.compile(rf"(?<![\w!+-])--({_WHOLE_NAME}|(?=[\w.]+-\w){_NAME}(?![\w-]))")
_DASHES_APART = re.compile(rf"(?<![\w-])-- (?=\S)({_WHOLE_NAME})?")
# The end of a line that breaks a long option: inside its name ("--keep-") or right after its dashes ("--").
_BROKEN_NAME = re.compile(r"(?<![\w!+-])(--(?:[^\W_][\w.]*-)+)$")
_DASHES_END = re.compile(r"(?<![\w!+-])--$")
# A "--" at a line's end is read as a broken option only when the document prints that option whole at least this many
# times as often as it can be expected to print the name after a "--" that stands for itself (a dash between words, the
# end of a command's options). A space too many is a smaller error than dashes stuck to a word.
_OPTION_ODDS = 20
# Dashes that a text may hold beside those it sets apart within its lines, one for every 200 words and up to this many: at a
# line's end, or typed without the space after them ("it rained --and then"), which reads as an option.
_STRAY_DASHES = 5
# A gap before the "--" is a table's, and the dashes a cell of their own, when it is wider than this many font sizes, or wider
# than one font size and than this many times the line's usual gap.
_CELL_GAP = 1.5
# The text's right margin: this share of the lines ends at or before it (a few lines of code can run past it).
_RIGHT_MARGIN_SHARE = 0.95
# A line narrower than this share of the document's usual line is taken for a short one, ended on purpose and not for want
# of room.
_SHORT_LINE = 0.5
_LETTERS = re.compile(r"[^\W\d_]+")
_COMPOUND = re.compile(rf"{_LETTERS.pattern}-{_LETTERS.pattern}")
# A word with the codes "(cid:N)" of glyphs the PDF gives no character for (ligatures, mostly)
_GLYPH_WORD = re.compile(r"(?:[^\W\d_]|\(cid:\d+\))+")
_GLYPH_PIECES = re.compile(rf"{_GLYPH_WORD.pattern}|.")


def word_forms(ext: Any) -> tuple[dict[str, int], dict[str, int]]:
    """How often each word (lower case) and each hyphenated compound printed within a line ("self-contained") occurs in the
    document's text. A word or compound with a "(cid:N)" in it (a glyph the PDF gives no character for) also counts
    whole ("o(cid:11)-peak"). The compounds have two more kinds of key, both in the case printed, as an option's name is
    case-sensitive: each long command option printed within a line ("--keep-going"), and each word after a "--" set
    apart ("-- then"), with the number of all such dashes under "-- "."""

    def make(ext: Any) -> tuple[dict[str, int], dict[str, int]]:
        words: dict[str, int] = defaultdict(int)
        compounds: dict[str, int] = defaultdict(int)
        for ln in ext.lines:
            for w in _LETTERS.findall(ln.text):
                words[w.lower()] += 1
            for c in _COMPOUND.findall(ln.text):
                compounds[c.lower()] += 1
            if "--" in ln.text:
                for c in _LONG_OPTION.findall(ln.text):
                    compounds[f"--{c}"] += 1
                for c in _DASHES_APART.findall(ln.text):
                    compounds["-- "] += 1
                    if c:
                        compounds[f"-- {c}"] += 1
            if "(cid:" in ln.text:
                _count_glyph_words(ln.text.lower(), words, compounds)
        return dict(words), dict(compounds)

    return ext.derived("word_forms", make)


def _count_glyph_words(text: str, words: dict[str, int], compounds: dict[str, int]) -> None:
    """Add the words of a line that have a "(cid:N)" in them, and the compounds with such a word on either side."""
    for token in text.split():
        if "(cid:" not in token:
            continue
        pieces = _GLYPH_PIECES.findall(token)  # words, and every other character on its own
        for k, piece in enumerate(pieces):
            if "(cid:" in piece:
                words[piece] += 1
            if piece == "-" and 0 < k < len(pieces) - 1:
                left, right = pieces[k - 1], pieces[k + 1]
                if "(cid:" in left + right and _GLYPH_WORD.match(left) and _GLYPH_WORD.match(right):
                    compounds[f"{left}-{right}"] += 1


def line_end_hyphen(before: str, after: str, forms: tuple[dict[str, int], dict[str, int]] | None = None,
                    wrapped: bool = False) -> str | None:
    """How a line that ends in a hyphen (`before`) joins the next one (`after`): "drop" (a word broken at the line's
    end, "infor-" / "mation": the hyphen goes), "keep" (a hyphen of the text, "self-" / "contained": it stays) or None
    (joined with a space, as any other line). Only a hyphen after a letter can break a word, and only before a lower-case
    letter. Which one it is, the document says (`forms`, from `word_forms`): a compound it prints within its lines at
    least as often as the joined word keeps its hyphen, before a capital too ("non-" / "English"). A hyphen after a digit
    before a lower-case letter is a compound ("32-" / "bit"); after any other character it is a dash or a symbol and
    stays, with a space.

    Two kinds of line end have rules of their own.

    A glyph the PDF gives no character for (a ligature, mostly) comes out as "(cid:N)". One that stands after a letter
    and right before the hyphen counts as a letter: the hyphen goes ("e(cid:3)-" / "cient"), or stays when the document
    prints the compound whole ("o(cid:4)-" / "peak"). One that stands alone before the hyphen is a symbol: the hyphen
    stays, and the space goes only when the document prints that compound whole. Not handled, so hyphen and space stay:
    a word broken right before such a glyph ("of-" / "(cid:3)cer"), and one whose first letters are the glyph
    ("(cid:3)-" / "nally").

    A long command option broken inside its name ("--keep-" / "going") is joined whole ("--keep-going") or without the
    hyphen ("--keepgoing"), whichever the document prints more often within its lines, and as any other word when it
    prints neither or both alike; what follows the name on the next line ("going; or") does not matter, but for a further
    hyphen: a name broken twice ("--max-" / "wait-" / "ms") is not looked up at its first break. One broken right
    after its dashes ("--" / "keep-going") is joined only when the line was ended there because the name did not fit
    (`wrapped`: the lines' places on the page show it, `_did_not_fit`), the next line starts with a whole name (not
    "file.txt" or "going;") and the document prints that option whole, far more often than chance would put its name
    after a dash (`_is_option`). In every other case the "--" may be a dash, an empty table cell, a comment mark or the
    end of a command's options, and keeps its space."""
    if forms is not None and "--" in before:
        if wrapped and _DASHES_END.search(before) and (name := _OPTION_NAME.match(after)) and _is_option(name.group(0), forms):
            return "keep"
        if (o := _BROKEN_NAME.search(before)) and (rest := _NAME_REST.match(after)):
            whole = forms[1].get(o.group(1) + rest.group(0), 0)
            other = forms[1].get(o.group(1)[:-1] + rest.group(0), 0)
            if whole != other:
                return "keep" if whole > other else "drop"
    glyph = re.search(r"\(cid:\d+\)-$", before) is not None
    a = re.search(r"([^\W\d_]+)-$", before)
    if a is None and not glyph:
        return "keep" if before[-2:-1].isdigit() and after[:1].islower() else None
    left = _GLYPH_WORD.findall(before)[-1] if a is None else a.group(1)
    b = (_GLYPH_WORD if glyph else _LETTERS).match(after)
    if forms is not None and b is not None:
        words, compounds = forms
        compound = compounds.get(f"{left}-{b.group(0)}".lower(), 0)
        if compound and compound >= words.get((left + b.group(0)).lower(), 0):
            return "keep"
    if glyph and not re.search(r"[^\W\d_](?:\(cid:\d+\))+$", left):
        return None  # a symbol
    return "drop" if after[:1].islower() else None


def _is_option(name: str, forms: tuple[dict[str, int], dict[str, int]]) -> bool:
    """The word `name` after a "--" at a line's end is that option's name, not a word after a dash: the document prints
    "--name" within its lines, at least `_OPTION_ODDS` times as often as it can be expected to print the name after a
    "--" that stands for itself. That is how often it does so ("-- name"), plus how often chance alone would: the number of
    its dashes (those it sets apart, and a few that do not show, `_STRAY_DASHES`) times the name's share of its words
    (that of the name's rarest word, or pair of words with a hyphen). So one print is not enough for a word that the text
    uses often, as "and": it can be a dash typed without the space after it. With no dash set apart, often is more than
    about ten times in a text of up to 1,000 words, and more than about once in a hundred words in a longer one."""
    words, compounds = forms
    whole, parts = compounds.get(f"--{name}", 0), _LETTERS.findall(name.lower())
    if not whole or not parts:
        return False
    uses = min([words.get(w, 0) for w in parts] + [compounds.get(c, 0) for c in _COMPOUND.findall(name.lower())])
    total = max(sum(words.values()), 1)
    dashes = compounds.get("-- ", 0) + min(total / 200, _STRAY_DASHES)
    return whole >= _OPTION_ODDS * (compounds.get(f"-- {name}", 0) + dashes * uses / total)


def _did_not_fit(ext: Any, ln: Any, nx: Any) -> bool:
    """The printed line `ln`, which ends in "--", was ended there because the first word of the next line `nx` did not
    fit after it, as in a long option broken after its dashes. The places of the words on the page show it:

    - `nx` is printed under `ln`: on the same page, lower, and across some of its width (not in another cell of a
      table's row, not at the top of the next column);
    - the dashes follow a word of the line, by a word's space: they are not all that the line holds (a comment mark, a
      mark before a list's item, an empty cell) and are no cell of the same row, which stands apart from the text
      (`_CELL_GAP`) or in a column (two or more other lines of the page start right where the dashes stand);
    - `ln` is no short line (`_SHORT_LINE`: a row of settings, a line of a slide);
    - from the end of `ln` to the right edge of the text there is less room than the first piece of `nx` needs, up to
      its first hyphen. A table's row or a line of code mostly ends with room to spare. The right edge is the furthest
      that a line above or below on the page reaches, up to the margin. A line that is the longest of its page says
      nothing about that edge: `ln` must end at the margin, or two or more other lines of the page about as far to the
      right (not counting those that end in "--" too, as the rows of a table can one after another). Nor does the margin
      of a document of one page, or of the only page of its width, when `ln` itself sets it: two or more other lines of the
      pages of that width must end about there too, counted the same way.

    A line across both columns of a page is taken for the edge of the left one, so no option is joined there. False when
    the lines do not have the places of their words: a Docling item or table row, which has the box of the whole item or
    table."""
    if len(ln.words) < 8 or len(nx.words) < 4 or not re.search(r"[^\W_]", ln.text.strip()[:-2]):
        return False
    size, left, right = max(ln.size, 1.0), ln.words[2], ln.words[-1]
    if ln.page != nx.page or ln.y0 - nx.y0 <= 0.5 * size or nx.words[2] >= right or nx.words[-1] <= left:
        return False
    *others, gap = [b - a for a, b in zip(ln.words[3::4], ln.words[6::4], strict=False)]  # between the words of `ln`
    if gap > _CELL_GAP * size or gap > max(size, _CELL_GAP * statistics.median(others or [0])):
        return False
    spans, margin, usual, ends = _text_edges(ext)[ln.page]
    if right - left < _SHORT_LINE * usual or sum(abs(start - ln.words[-2]) <= 1 for start, _end, _dashes in spans) > 1:
        return False
    first, last, x0, x1 = nx.words[:4]
    need = len(re.match(r"[^\s-]*-?", nx.text.strip()).group(0)) * (x1 - x0) / (last - first)
    across = [(end, dashes) for start, end, dashes in spans
              if start < right and end > left and (end <= margin + 1 or right > margin + 1)]
    at_margin = bisect.bisect_right(ends, margin + 1) - bisect.bisect_right(ends, right - need)  # other lines that end about there
    shown = (margin - need < right <= margin + 1 and at_margin > 1
             or sum(end > right - need and not dashes for end, dashes in across) > 1)
    return shown and all(end - right < need for end, _dashes in across)


def _text_edges(ext: Any) -> dict[int, tuple[list[tuple[float, float, bool]], float, float, list[float]]]:
    """Per page: for each line, where its first word starts, where its last word ends and whether it ends in "--"; the right
    margin, which `_RIGHT_MARGIN_SHARE` of the lines on the document's pages of that width end at or before; the usual
    width of those lines: their median, but no less than half of the text's width from margin to margin, as a document
    can hold mostly short lines, and no less than the median of all the document's lines, as one page of its own width can
    hold only short ones; and where those of them that do not end in "--" end, in order."""

    def make(ext: Any) -> dict[int, tuple[list[tuple[float, float, bool]], float, float, list[float]]]:
        width = {p.n: round(p.width) for p in ext.pages}
        spans: dict[int, list[tuple[float, float, bool]]] = defaultdict(list)
        for ln in ext.lines:
            if ln.words:
                spans[ln.page].append((ln.words[2], ln.words[-1], ln.text.rstrip().endswith("--")))
        alike: dict[int, list[tuple[float, float, bool]]] = defaultdict(list)  # the lines of all pages of one width
        for n, on in spans.items():
            alike[width.get(n, 0)] += on
        edges = {}
        whole = statistics.median([end - start for on in spans.values() for start, end, _d in on])
        for w, on in alike.items():
            k = math.ceil(_RIGHT_MARGIN_SHARE * (len(on) - 1))
            left, margin = sorted(start for start, _e, _d in on)[-1 - k], sorted(end for _s, end, _d in on)[k]
            usual = max(statistics.median(end - start for start, end, _d in on), (margin - left) / 2, whole)
            edges[w] = margin, usual, sorted(end for _s, end, dashes in on if not dashes)
        return {n: (on, *edges[width.get(n, 0)]) for n, on in spans.items()}

    return ext.derived("text_edges", make)


def table_row(cells: tuple[str, ...]) -> tuple[str, Runs]:
    """One row of a Markdown table, "| a | b |", with its `Paragraph.runs`. A bar inside a cell is written "\\|", and a
    backslash right before one "\\\\": Markdown would else read the two as one mark and drop the cell's own backslash. The
    row's line in the document text is the cells with text joined by a space (`docling_input._grid`)."""
    out, runs = "|", []
    at = 0  # where the cell stands in the line
    for cell in cells:
        out += " "
        for escaped, part in _bar_parts(cell):
            out += "\\" if escaped else ""
            runs.append((len(out), len(out) + len(part), at))
            out += part
            at += len(part)
        out += " |"
        at += 1 if cell else 0
    return out, runs


def _bar_parts(cell: str) -> Iterator[tuple[bool, str]]:
    """A cell's text in parts, each with whether it is printed after a backslash: "a|b" is "a", then "|b" after one; of
    "a\\|b" the backslash is a part of its own, after one too."""
    *before_bars, last = re.split(r"(?=\|)", cell)
    for part in before_bars:
        text = part.rstrip("\\")
        if text:
            yield text[0] == "|", text
        for mark in part[len(text):]:
            yield True, mark
    if last:
        yield last[0] == "|", last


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
                      forms: tuple[dict[str, int], dict[str, int]] | None = None, ext: Any = None,
                      rows: Mapping[int, tuple[int, tuple[str, ...]]] | None = None,
                      uncounted: set[int] | frozenset[int] = frozenset(),
                      heads: Mapping[int, int] | None = None) -> list[Paragraph]:
    """`reflow`, keeping each paragraph's lines. `hyphens` False: a line-end hyphen is never undone (the lines of a
    Docling document without pages are whole items or table rows, never a word broken at a line's end). `forms`: the
    document's word counts (`word_forms`), which tell a broken word from a compound (`line_end_hyphen`). `ext`: the
    extraction the lines are from; the places of its lines on the page show whether a line that ends in "--" was broken
    inside an option (`_did_not_fit`). Without it, no such line is joined to the next one.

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
        return _reflow(lines, full, hyphens, forms, ext)
    paras: list[Paragraph] = []
    for table, group in groupby(lines, key=lambda ln: rows[ln.i][0] if ln.i in rows else None):
        if table is None:
            paras += _reflow(list(group), full, hyphens, forms, ext)
        else:
            table_lines = list(group)
            paras.append(table_paragraph([(ln, rows[ln.i][1]) for ln in table_lines], (heads or {}).get(table_lines[0].i, 0)))
    return paras


def _reflow(lines: list[Any], full: float, hyphens: bool,
            forms: tuple[dict[str, int], dict[str, int]] | None, ext: Any) -> list[Paragraph]:
    """The paragraphs of lines of running text; `full` is the median width of the section's lines."""
    paras: list[Paragraph] = []
    pieces: list[list[str]] = []  # each paragraph's text, put together once at the end: a long one is not copied for every line
    size, last, prev = 0, "", None  # of the paragraph so far: the length of its text, its last word, its last line
    for ln in lines:
        text = ln.text.strip()
        if not text:
            continue
        new_par, how = True, None
        if prev is not None:
            gap = prev.y0 - ln.y1  # PDF space: y grows upwards
            ended = SENTENCE_END.search(last[-1:])
            new_par = (
                ln.page != prev.page and ended
                or (ln.page == prev.page and gap > 0.9 * max(prev.size, 1.0))
                or (ended and (prev.x1 - prev.x0) < 0.8 * full)
            )
            if not new_par and hyphens and last.endswith("-"):  # the last word decides
                wrapped = ext is not None and last.endswith("--") and _did_not_fit(ext, prev, ln)
                how = line_end_hyphen(last, text, forms, wrapped)
        if new_par:
            paras.append(Paragraph(""))
            pieces.append([])
            size, last = 0, ""
        elif how == "drop":
            pieces[-1][-1] = pieces[-1][-1][:-1]
            size, last = size - 1, last[:-1]
        elif how is None:
            pieces[-1].append(" ")
            size, last = size + 1, ""
        paras[-1].lines.append(ln)
        paras[-1].offsets.append(size)
        pieces[-1].append(text)
        size += len(text)
        last = text[text.rfind(" ") + 1:] if " " in text else last + text
        prev = ln
    for para, parts in zip(paras, pieces, strict=True):
        para.text = "".join(parts)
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


def _returned(ext: Any, furniture: set[int] | None) -> set[int]:
    """The lines of figures that a text without the lines `furniture` has and the text of 0.1.28 had not
    (`structure.returned_figures`): no heading line is among them. For a caller that does not say which they are, and
    only when `furniture` holds all that the text leaves out (`structure.text_furniture_of`); else none."""
    if furniture is None or getattr(ext, "_derived", None) is None:
        return set()
    from section_anything.structure import returned_figures, text_furniture_of

    return returned_figures(ext) if text_furniture_of(ext).issubset(furniture) else set()


def section_parts(ext: Any, sections: list[dict], furniture: set[int] | None = None,
                  figures: set[int] | None = None) -> list[tuple[list[Any], list[Paragraph]]]:
    """Per section: the lines that print its heading (none for front matter; for a run-in heading,
    the line it starts) and its body paragraphs (heading lines and running headers/footers
    removed). Sections must be the resolved dicts (with `first_line`), in document order.
    `figures`: lines of the text that the sections were found without (`structure.returned_figures`). None of
    them is a heading line: the heading is found among the other lines, and one that stands before its last line
    is in the body. When it is not given, they are looked up (`_returned`)."""
    from section_anything.docling_input import has_pages

    figures = _returned(ext, furniture) if figures is None else figures
    furniture = furniture or set()
    lines = ext.lines
    starts = [s["first_line"] for s in sections]
    out: list[tuple[list[Any], list[Paragraph]]] = []
    # A Docling document without pages: no line-end hyphen is undone (each line is a whole item or table row).
    on: dict[str, Any] = {"forms": word_forms(ext), "ext": ext} if has_pages(ext) else {"hyphens": False}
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
        named = [ln for ln in seg if ln.i not in figures] if figures else seg
        skip = heading_lines(named, heading_text(sec))
        head = {ln.i for ln in named[:skip]}
        out.append((named[:max(skip, 1)], reflow_paragraphs([ln for ln in seg if ln.i not in head], **on)))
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


def heading_boxes(ext: Any, sections: list[dict], furniture: set[int] | None = None,
                  figures: set[int] | None = None) -> list[dict[str, Any] | None]:
    """Per section, the box of its printed heading: ``{"page", "x0", "y0", "x1", "y1"}`` (PDF
    points from the page's bottom-left corner; the union of the heading's lines when it wraps), or
    None for front matter, a title a model wrote (no printed heading) or a section with no lines.
    Sections must be the resolved dicts (with `first_line`), in document order. `figures`: as in `section_parts`."""
    figures = _returned(ext, furniture) if figures is None else figures
    furniture = (furniture or set()) | figures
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


def section_bodies(ext: Any, sections: list[dict], furniture: set[int] | None = None,
                   figures: set[int] | None = None) -> list[list[str]]:
    """Body paragraphs per section (heading lines and running headers/footers removed). Sections
    must be the resolved dicts (with `first_line`), in document order. `figures`: as in `section_parts`."""
    return [[p.text for p in paras] for _head, paras in section_parts(ext, sections, furniture, figures)]
