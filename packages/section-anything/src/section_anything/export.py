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


@dataclass
class Paragraph:
    """A reflowed paragraph and the PDF lines it was joined from: `lines[k]`'s text starts at
    `offsets[k]` in `text`."""

    text: str
    lines: list[Any] = field(default_factory=list)
    offsets: list[int] = field(default_factory=list)


# A long command option printed within a line ("--keep-going"), and the word after a "--" set apart by a space
# ("-- then"), as `word_forms` counts them (in the case printed: "--Output" is not "--output"); the end of a line
# that breaks a long option ("--keep-", or "--" alone) and the name that goes on in the next line ("going=yes" gives
# "going").
_LONG_OPTION = re.compile(r"(?<![\w-])--[^\W_]\w*(?:-\w+)*")
_SPACED_DASHES = re.compile(r"(?<![\w-])-- ([^\W_]\w*(?:-\w+)*)")
_LONG_OPTION_END = re.compile(r"(?<![\w-])(--(?:[^\W_]\w*-)*)$")
_OPTION_NAME = re.compile(r"[^\W_]\w*(?:-\w+)*")


def word_forms(ext: Any) -> tuple[dict[str, int], dict[str, int]]:
    """How often each word (lower case) and each hyphenated compound printed within a line ("self-contained") occurs in the
    document's text. The compounds also count each long command option printed within a line ("--keep-going") and each
    word set apart after "--" ("-- then"), keyed exactly as printed (case kept: an option name is case-sensitive, and a
    capital after a line-end "--" is often the first word of a sentence, not the option's name)."""

    def make(ext: Any) -> tuple[dict[str, int], dict[str, int]]:
        words: dict[str, int] = defaultdict(int)
        compounds: dict[str, int] = defaultdict(int)
        for ln in ext.lines:
            for w in re.findall(r"[^\W\d_]+", ln.text):
                words[w.lower()] += 1
            for c in re.findall(r"[^\W\d_]+-[^\W\d_]+", ln.text):
                compounds[c.lower()] += 1
            if "--" in ln.text:
                for c in _LONG_OPTION.findall(ln.text):
                    compounds[c] += 1
                for c in _SPACED_DASHES.findall(ln.text):
                    compounds[f"-- {c}"] += 1
        return dict(words), dict(compounds)

    return ext.derived("word_forms", make)


def line_end_hyphen(before: str, after: str, forms: tuple[dict[str, int], dict[str, int]] | None = None) -> str | None:
    """How a line that ends in a hyphen (`before`) joins the next one (`after`): "drop" (a word broken at the line's
    end, "infor-" / "mation": the hyphen goes), "keep" (a hyphen of the text, "self-" / "contained": it stays) or None
    (joined with a space, as any other line). Only a hyphen after a letter can break a word, and only before a lower-case
    letter. Which one it is, the document says (`forms`, from `word_forms`): a compound it prints within its lines at
    least as often as the joined word keeps its hyphen, before a capital too ("non-" / "English"). A hyphen after a digit
    before a lower-case letter is a compound ("32-" / "bit"); after any other character it is a dash or a symbol and
    stays, with a space. Two exceptions. A long command option broken at the line's end ("--keep-" / "going", "--" /
    "keep-going") is joined as the document prints that option within its lines: whole ("--keep-going") when it prints
    that more often than the other form ("--keepgoing", or "-- keep-going" after a "--" alone), each counted in the case
    the next line prints the name. And a glyph the PDF gives no character for, which comes out as "(cid:N)", counts as
    a letter when it stands inside a word ("e(cid:3)-" / "cient": the hyphen goes)."""
    if forms is not None and (o := _LONG_OPTION_END.search(before)) and (n := _OPTION_NAME.match(after)):
        opt, name = o.group(1), n.group(0)
        whole = forms[1].get(opt + name, 0)
        other = forms[1].get(f"-- {name}" if opt == "--" else opt[:-1] + name, 0)
        if whole > other:
            return "keep"
        if other > whole and opt != "--":
            return "drop"
    a = re.search(r"([^\W\d_]+)-$", before)
    if a is None:
        if re.search(r"[^\W\d_](?:\(cid:\d+\))+-$", before):
            return "drop" if after[:1].islower() else None
        return "keep" if before[-2:-1].isdigit() and after[:1].islower() else None
    b = re.match(r"[^\W\d_]+", after)
    if forms is not None and b is not None:
        words, compounds = forms
        compound = compounds.get(f"{a.group(1)}-{b.group(0)}".lower(), 0)
        if compound and compound >= words.get((a.group(1) + b.group(0)).lower(), 0):
            return "keep"
    return "drop" if after[:1].islower() else None


def reflow_paragraphs(lines: list[Any], hyphens: bool = True,
                      forms: tuple[dict[str, int], dict[str, int]] | None = None) -> list[Paragraph]:
    """`reflow`, keeping each paragraph's lines. `hyphens` False: a line-end hyphen is never undone (the lines of a
    Docling document without pages are whole items or table rows, never a word broken at a line's end). `forms`: the
    document's word counts (`word_forms`), which tell a broken word from a compound (`line_end_hyphen`)."""
    if not lines:
        return []
    widths = [ln.x1 - ln.x0 for ln in lines if ln.text.strip()]
    full = statistics.median(widths) if widths else 0.0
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
