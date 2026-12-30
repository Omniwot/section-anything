"""Run a strategy, then resolve and validate what it proposed.

Strategies propose sections with markers and line hints. This module turns
proposals into exact character ranges and checks them, so every strategy is
held to the same contract:

- A section's start is located by finding its start marker in the text (near
  the strategy's line hint). A marker that can't be found is flagged, never
  silently trusted; the hint is used only as a fallback and is flagged too.
- Marker hits inside a table of contents are rejected when the marker also
  occurs in the body, and a proposal that only resolves into the TOC is
  dropped: TOC lines are never section starts.
- Each start offset belongs to one section. Proposals with the fewest
  candidate positions choose first, so a repeated heading ("10.1 Cell
  Division" in an outline, the body and a summary) can't steal another
  section's spot.
- Text before the first heading becomes an explicit "Front matter" section.
- Sections are ordered and non-overlapping. A section's own text runs to the
  next section of any level ("segment"); its full span, including
  subsections, runs to the next section at the same or a higher level.
- End markers, where given, are checked against the computed boundaries.
- Titles the strategy says are printed must actually appear at the section start.
"""

from __future__ import annotations

import bisect
import re
import time
from collections.abc import Callable

from section_anything import keep
from section_anything.confidence import annotate
from section_anything.contents_check import check_contents
from section_anything.config import Settings
from section_anything.extract import Extraction
from section_anything.llm import Usage
from section_anything.markers import Locator, canon
from section_anything.outline_check import LETTER_SPACED, demote_unlisted_headings, rebound
from section_anything.possible_misses import possible_misses
from section_anything.strategies.base import Context, RawSection, Strategy
from section_anything.strategies.llm_text import LlmReviewStrategy, LlmTextStrategy
from section_anything.strategies.rules import (ABSTRACT_ALONE, RulesStrategy, _flat_outline_levels, head_sources,
                                               reopened_levels, running_heads, title_block_lines)
from section_anything.structure import Anchored, Toc, outline_backbone, toc_of
from section_anything.titles import tidy_title

FRONT_MATTER_MIN_CHARS = 300

# Ordered cheapest → most thorough: free, quick, standard.
STRATEGIES: list[Strategy] = [RulesStrategy(), LlmReviewStrategy(), LlmTextStrategy()]
BY_ID = {s.id: s for s in STRATEGIES}
MODE_OF = {"rules": "free", "llm_review": "quick", "llm_text": "standard"}  # setting names


def _line_starts(ext: Extraction) -> list[int]:
    return [ln.start for ln in ext.lines]


def _line_at(ext: Extraction, pos: int) -> int:
    derived = getattr(ext, "derived", None)
    starts = derived("line_starts", _line_starts) if derived is not None else _line_starts(ext)
    return max(0, bisect.bisect_right(starts, pos) - 1)


def _snap(ext: Extraction, start: int) -> int:
    """Snap to the start of the line when only a short prefix (a number the
    marker omitted, a bullet) sits before the match."""
    li = _line_at(ext, start)
    return ext.lines[li].start if start - ext.lines[li].start <= 6 else start


def _unpaged_heads(ext: Extraction) -> set[int] | None:
    """The lines Docling labels as headings in a Docling document without pages; None for every other input."""
    hints = getattr(ext, "_derived", {}).get("docling")
    return hints.headers if hints is not None and hints.no_pages else None


def _candidates(r: RawSection, ext: Extraction, loc: Locator, toc: Toc) -> list[tuple[int, list[str]]]:
    """Possible start offsets for one proposal, best first, with their flags. In a Docling document without pages a
    proposal that starts on a line Docling labels as a heading is placed on that line, and only there."""
    lines = ext.lines
    hint_line = r.start_line if r.start_line is not None and 0 <= r.start_line < len(lines) else None
    hint = lines[hint_line].start if hint_line is not None else None
    heads = _unpaged_heads(ext)
    if heads is not None and hint_line is not None and hint_line in heads:
        return [(hint, [])]
    out: list[tuple[int, list[str]]] = []
    if r.start_marker:
        window = None
        if hint_line is not None:
            window = (lines[max(0, hint_line - 3)].start, lines[min(len(lines) - 1, hint_line + 8)].end)
        hits = loc.find_all(r.start_marker, *window) if window else []
        hits = hits or loc.find_all(r.start_marker)
        body = [h for h in hits if not toc.contains(h.start)]
        hits = body or hits
        ref = hint if hint is not None else (hits[0].start if hits else 0)
        hits.sort(key=lambda h: abs(h.start - ref))
        out = [(_snap(ext, h.start), []) for h in hits]
        if not out:
            fuzzy = (loc.find(r.start_marker, near=hint, lo=window[0], hi=window[1]) if window else None) or loc.find(
                r.start_marker, near=hint
            )
            if fuzzy:
                out = [(_snap(ext, fuzzy.start), ["start_marker_fuzzy"] if fuzzy.method == "fuzzy" else [])]
    if not out and hint is not None:
        out = [(_snap(ext, hint), ["start_marker_not_found"])]
    return out


def _assign(raw: list[RawSection], ext: Extraction, loc: Locator, toc: Toc) -> tuple[list, dict]:
    """Give each proposal one start offset no other proposal holds. A claimed offset blocks the offsets within 3
    characters of it; in a Docling document without pages only those on its own line (a heading of one or two
    characters must not block the heading on the next line). A proposal on a contents line is dropped, except, in a
    Docling document without pages, one on a line Docling labels as a heading: whether that heading is a contents
    list's own is decided from what is under it (`docling_input._contents_heads`), not from the contents lines."""
    cands = [_candidates(r, ext, loc, toc) for r in raw]
    heads = _unpaged_heads(ext)
    unpaged = heads is not None
    dropped = {"toc": 0, "duplicate": 0, "unanchored": 0}
    claimed: list[int] = []
    # Offsets within 3 of a claimed one, while every claimed offset is an int: then "more than 3 from every claimed
    # offset" is one lookup instead of a scan of all of them (thousands of sections made that quadratic).
    blocked: set[int] = set()
    ints = True

    def unclaimed(s: int) -> bool:
        if ints and type(s) is int:
            return s not in blocked
        if unpaged:
            return all(abs(s - c) > 3 or _line_at(ext, s) != _line_at(ext, c) for c in claimed)
        return all(abs(s - c) > 3 for c in claimed)

    placed = []
    for i in sorted(range(len(raw)), key=lambda k: (len(cands[k]) or 10**9, k)):
        if not cands[i]:
            dropped["unanchored"] += 1  # nothing to anchor on: drop rather than guess
            continue
        on_head = unpaged and raw[i].start_line in heads
        free = cands[i] if on_head else [(s, f) for s, f in cands[i] if not toc.contains(s)]
        if not free:
            dropped["toc"] += 1
            continue
        pick = next(((s, f) for s, f in free if unclaimed(s)), None)
        if pick is None:
            dropped["duplicate"] += 1
            continue
        claimed.append(pick[0])
        if type(pick[0]) is int and unpaged:
            own = ext.lines[_line_at(ext, pick[0])]  # without pages: the offsets near it on its own line only
            blocked.update(range(max(pick[0] - 3, own.start), min(pick[0] + 3, own.end) + 1))
        elif type(pick[0]) is int:
            blocked.update(range(pick[0] - 3, pick[0] + 4))
        else:
            ints = False
        placed.append((pick[0], raw[i], list(pick[1]) + list(raw[i].flags)))
    placed.sort(key=lambda t: t[0])
    return placed, dropped


def resolve(raw: list[RawSection], ext: Extraction, loc: Locator, toc: Toc | None = None) -> tuple[list[dict], dict]:
    """Place the proposals in the text. Each section keeps the title as read from the line, and the title the result
    shows under the internal key "shown_title": call `show_titles` before handing the sections out."""
    text, lines = ext.text, ext.lines
    toc = toc if toc is not None else toc_of(ext)
    deduped, dropped = _assign(raw, ext, loc, toc)

    from section_anything.docling_input import has_pages

    if has_pages(ext):
        if deduped and deduped[0][0] >= FRONT_MATTER_MIN_CHARS and text[: deduped[0][0]].strip():
            top = min(r.level for _, r, _ in deduped)
            front = RawSection(title="Front matter", level=top, title_from_text=False, start_line=0)
            deduped.insert(0, (0, front, ["front_matter"]))
    elif text[: deduped[0][0] if deduped else len(text)].strip():
        # A Docling document without pages: its text is Docling's body layer only, so any text before the first
        # heading is the document's own and is front matter, however short; with no heading at all, the whole text.
        top = min((r.level for _, r, _ in deduped), default=1)
        front = RawSection(title="Front matter", level=top, title_from_text=False, start_line=0)
        deduped.insert(0, (0, front, ["front_matter"]))

    out = []
    n = len(text)
    for k, (start, r, flags) in enumerate(deduped):
        seg_end = deduped[k + 1][0] if k + 1 < len(deduped) else n
        span_end = next((s for s, rr, _ in deduped[k + 1:] if rr.level <= r.level), n)
        seg_end_trim = seg_end - 1 if seg_end > start and text[seg_end - 1] == "\n" else seg_end

        end_found = end_agrees = model_end = None
        if r.end_marker.strip():
            hit = loc.find(r.end_marker, near=seg_end, lo=start, hi=min(n, span_end + 2000))
            end_found = hit is not None
            if hit:
                model_end = hit.end
                # Models end a section after its last body paragraph; the
                # computed boundary also takes trailing captions, credits and
                # callout boxes up to the next heading. A short gap is that
                # trailing material, not disagreement. Running past the
                # boundary into the next section is.
                target = min((seg_end_trim, span_end), key=lambda t: abs(t - hit.end))
                gap = target - hit.end
                end_agrees = -50 <= gap <= max(1500, int(0.1 * (span_end - start)))
            if not end_found:
                flags.append("end_marker_not_found")
            elif not end_agrees:
                flags.append("end_mismatch")

        title_ok = None
        if r.title_from_text and r.title:
            window = canon(text[start:start + 400 + len(r.title)])
            title_ok = canon(r.title)[:60] in window
            if not title_ok:
                flags.append("title_not_in_text")

        first_line, last_line = _line_at(ext, start), _line_at(ext, max(start, seg_end_trim - 1))
        out.append(
            {
                "id": k,
                "number": r.number,
                "title": r.title,
                "title_from_text": r.title_from_text,
                "level": r.level,
                "start": start,
                "end": seg_end_trim,
                "span_end": span_end,
                "first_line": first_line,
                "last_line": last_line,
                "page_start": lines[first_line].page if lines else 1,
                "page_end": lines[last_line].page if lines else 1,
                "start_marker": r.start_marker,
                "end_marker": r.end_marker,
                "end_marker_found": end_found,
                "model_end": model_end,
                "end_agrees": end_agrees,
                "title_verified": title_ok,
                "flags": flags,
                "shown_title": r.shown_title,  # internal: replaces `title` in `show_titles`, the last step of every exit
            }
        )
    return out, {"dropped": dropped, "toc_lines": len(toc.lines)}


def finish(raw: list[RawSection], ext: Extraction, loc: Locator) -> list[dict]:
    """Resolve proposals into sections (no metrics); used for replays."""
    sections = resolve(raw, ext, loc)[0]
    show_titles(sections)
    return sections


def _rate(xs: list[bool | None]) -> float | None:
    vals = [x for x in xs if x is not None]
    return round(sum(vals) / len(vals), 3) if vals else None


def metrics(sections: list[dict], ext: Extraction, usage: Usage, seconds: float, extra: dict | None = None) -> dict:
    n = len(ext.text) or 1
    covered = n - sections[0]["start"] if sections else 0
    return {
        **(extra or {}),
        "sections": len(sections),
        "max_depth": max((s["level"] for s in sections), default=0),
        "coverage": round(covered / n, 4),
        "start_marker_exact": _rate(["start_marker_not_found" not in s["flags"] and "start_marker_fuzzy" not in s["flags"] for s in sections]),
        "start_marker_found": _rate(["start_marker_not_found" not in s["flags"] for s in sections]),
        "end_marker_found": _rate([s["end_marker_found"] for s in sections]),
        "end_agreement": _rate([s["end_agrees"] for s in sections]),
        "title_verified": _rate([s["title_verified"] for s in sections]),
        "flagged": sum(bool(s["flags"]) for s in sections),
        "seconds": round(seconds, 1),
        **usage.summary(),
    }


async def run(
    ext: Extraction,
    strategy_id: str,
    model: str,
    cost_cap_usd: float,
    progress: Callable[[float, str], None] | None = None,
    usage: Usage | None = None,
    settings: Settings | None = None,
    parallel_windows: bool = False,
) -> tuple[list[RawSection], list[dict], dict]:
    """Returns the strategy's raw proposals (kept for replay), the resolved
    sections and the run metrics. `cost_cap_usd` bounds this run's model spend. `parallel_windows`: see
    `section` (Standard only)."""
    strategy = BY_ID[strategy_id]
    usage = usage or Usage()
    t0 = time.monotonic()
    ctx = Context(model=model, usage=usage, cost_cap_usd=cost_cap_usd,
                  progress=progress or (lambda _f, _m: None), settings=settings, parallel_windows=parallel_windows)
    raw = await strategy.run(ext, ctx)
    s = settings or Settings()
    loc, contents = Locator(ext.text), strategy.contents(ext)
    sections, extra = resolve(raw, ext, loc, contents)
    unresolved = []
    dropped: list[dict] = []  # the one-page running heads Free drops: no possible miss is listed on their lines
    if MODE_OF.get(strategy_id) in s.contents_check:
        check = check_contents(sections, ext)
        if check.added:
            raw = raw + check.added
            sections, extra = resolve(raw, ext, loc, contents)
        extra["contents_check"] = check.summary()
        unresolved = check.unresolved
    mark_doc_title(sections, ext)
    how = s.keep_strong
    if strategy.uses_llm and how != "off":
        # Strong Free headings the model left out are put back, or asked about once (`keep`).
        added = await keep.put_back(await free_sections(ext, settings, internal=True), sections, ext, ctx, how, strategy.effort)
        if added:
            raw = raw + added
            checked = {k: extra[k] for k in ("contents_check",) if k in extra}
            sections, extra = resolve(raw, ext, loc, contents)
            extra.update(checked)
            mark_doc_title(sections, ext)
            back = {r.start_line for r in added}
            for sec in sections:
                if sec["first_line"] in back:
                    sec["flags"].append(keep.FLAG)
    if strategy.uses_llm:
        if s.title_on_tie:
            mark_title_on_tie(sections, ext)
        if s.bookmark_levels:
            sections, extra["levels_from_bookmarks"] = levels_from_bookmarks(sections, ext)
        extra["levels_lifted"] = title_beside_top_level(sections)
    if MODE_OF.get(strategy_id) in s.demote_unlisted_headings:
        # Free's extra sections come from typography rules: the strict checks would measure their
        # noise, not the outline (see outline_check).
        check = demote_unlisted_headings(sections, ext, strict=strategy.uses_llm)
        sections = check.sections
        extra["outline_check"] = check.summary()
    if not strategy.uses_llm:
        sections = drop_title_block(drop_running_heads(sections, ext, dropped), ext)
        annotate(sections, ext)  # Free's own evidence for each heading; mode "auto" decides on it
    extra["possible_misses"] = possible_misses(sections, ext, unresolved, model=strategy.uses_llm, skip=dropped)
    show_titles(sections)
    return raw, sections, metrics(sections, ext, usage, time.monotonic() - t0, extra)


def drop_running_heads(sections: list[dict], ext: Extraction, dropped: list[dict] | None = None) -> list[dict]:
    """Free's sections without the running heads that repeat a heading (`rules.running_heads`, and
    `rules.head_sources` for a head printed on a single page); their lines stay in the text of the section they
    stand in. Last of Free's steps, after the outline check: every other section, its level included, is as it was
    with them, except where a dropped single-page head shows that sections between the heading it copies and the
    head are set too high (`rules.reopened_levels`): those are put inside the copied section, so the sections the
    head held go to it. Text that a dropped first section leaves before the first heading becomes the front matter,
    as text before the first heading always does. `dropped` takes the single-page heads that `running_heads` does
    not drop itself, for `possible_misses`."""
    repeated, sources = running_heads(sections, ext), head_sources(sections, ext)
    single = set(sources)
    if dropped is not None:
        dropped.extend(sections[k] for k in sorted(single - repeated))
    drop = repeated | single
    if not drop:
        return sections
    levels = reopened_levels(sections, ext, sources, drop)
    kept = [dict(s, level=levels[k]) if k in levels else s for k, s in enumerate(sections) if k not in drop]
    if 0 in drop and kept[0]["start"] >= FRONT_MATTER_MIN_CHARS and ext.text[: kept[0]["start"]].strip():
        kept.insert(0, dict(sections[0], number="", title="Front matter", title_from_text=False,
                            level=min(s["level"] for s in sections), start=0, first_line=0,
                            page_start=ext.lines[0].page, start_marker="", end_marker="", end_marker_found=None,
                            model_end=None, end_agrees=None, title_verified=None, flags=["front_matter"],
                            shown_title=None))
    return rebound(kept, ext)


def drop_title_block(sections: list[dict], ext: Extraction) -> list[dict]:
    """Free's sections without the lines of the first page's title block (`rules.title_block_lines`: a byline, a date
    or a subtitle under the document's title); their lines stay in the text of the section before them. After the
    outline check and the running heads, so every other section, its level included, is as it was with them. The
    first section is never one of them: each stands below a larger heading."""
    drop = title_block_lines(sections, ext)
    if not drop:
        return sections
    return rebound([s for k, s in enumerate(sections) if k not in drop], ext)


def show_titles(sections: list[dict]) -> None:
    """The titles as the result writes them, the same in every mode (`titles`): the title as shown
    (`RawSection.shown_title`: a run-in heading cut, a wrapped title completed) with its ligatures spelled out.
    Numbers stay as printed.

    Why last, and not in `resolve`: the checks between `resolve` and the result (the outline check, `keep_strong`,
    Free's confidence and so mode "auto", `mark_doc_title`, possible misses) were set and measured on the title as
    read from the line; given the shown title they drop or demote other sections. So `resolve` keeps both, under
    an internal key, and every function that hands resolved sections out (`run`, `finish`, `free_sections` unless
    asked for the internal form) ends here, which removes that key."""
    for sec in sections:
        shown = sec.pop("shown_title", None)
        if shown and sec.get("title_from_text", True) and "front_matter" not in sec["flags"]:
            sec["title"] = shown
        sec["title"] = tidy_title(sec["title"])


async def free_sections(ext: Extraction, settings: Settings | None = None, *, internal: bool = False) -> list[dict]:
    """Free's resolved headings, as mode "free" returns them, without its confidence. `internal`: titles as read
    from the line, with the shown title under its internal key (`keep_strong` compares them with the model's)."""
    strategy = BY_ID["rules"]
    ctx = Context(model="", usage=Usage(), cost_cap_usd=0.0, settings=settings)
    sections, _ = resolve(await strategy.run(ext, ctx), ext, Locator(ext.text), strategy.contents(ext))
    mark_doc_title(sections, ext)
    if "free" in (settings or Settings()).demote_unlisted_headings:
        sections = demote_unlisted_headings(sections, ext, strict=False).sections
    sections = drop_title_block(drop_running_heads(sections, ext), ext)
    if not internal:
        show_titles(sections)
    return sections


GENERIC_FIRST = re.compile(
    r"^(abstract|summary|introduction|contents|table of contents|preface|foreword|overview|acknowledg|references|keywords|index)\b",
    re.I,
)


def mark_doc_title(sections: list[dict], ext: Extraction) -> None:
    """Flag the document's own title (`doc_title`): the first heading, on page 1, unnumbered,
    not a generic name, and set at least 1 pt larger than every other heading. Exports nest
    the other headings under it. Papers have such a title; READMEs and manuals often have
    several top-level headings of the title's size, so nothing is flagged there."""
    body = [s for s in sections if "front_matter" not in s["flags"]]
    if _larger_first_heading(body, ext, 1.0):
        body[0]["flags"].append("doc_title")


def _larger_first_heading(body: list[dict], ext: Extraction, by: float) -> bool:
    """The first of the headings `body` (front matter left out) is on page 1, unnumbered, not a generic name, and set
    at least `by` pt larger than every other."""
    if len(body) < 2:
        return False
    first = body[0]
    size = lambda s: ext.lines[s["first_line"]].size if 0 <= s["first_line"] < len(ext.lines) else 0.0  # noqa: E731
    return (first["page_start"] == 1 and not (first["number"] or "").strip()
            and not GENERIC_FIRST.match(first["title"].strip())
            and size(first) >= max(size(s) for s in body[1:]) + by)


TIE_TOLERANCE = 0.05  # pt: two sizes no further apart are one size
ABSTRACT_WITHIN = 5  # headings after the first among which an abstract shows that the first is the title


def _docling_lines(ext: Extraction) -> bool:
    """The lines are Docling's own, not a PDF's: their sizes are made up, and their outline is Docling's levels."""
    hints = getattr(ext, "_derived", {}).get("docling")
    return hints is not None and hints.lines_from_docling


def _is_abstract(sec: dict) -> bool:
    title = sec["title"].strip()
    return bool(ABSTRACT_ALONE.match(re.sub(r"\s+", "", title) if LETTER_SPACED.match(title) else title))


def mark_title_on_tie(sections: list[dict], ext: Extraction) -> None:
    """Quick and Standard: flag the first heading as the document's title (`doc_title`) also when it is only as large as
    the largest other heading, if an Abstract is among the next `ABSTRACT_WITHIN` headings. Some papers set their title
    in the size of the section headings, where `mark_doc_title` flags nothing; the abstract soon after it is the sign
    used instead of the size. The other conditions are `mark_doc_title`'s. Not for Docling's own lines."""
    body = [s for s in sections if "front_matter" not in s["flags"]]
    if (not _docling_lines(ext) and not any("doc_title" in s["flags"] for s in body)
            and any(_is_abstract(s) for s in body[1:1 + ABSTRACT_WITHIN])
            and _larger_first_heading(body, ext, -TIE_TOLERANCE)):
        body[0]["flags"].append("doc_title")


def _named_by_bookmark(heads: list[dict], items: list[Anchored], ext: Extraction) -> dict[int, int]:
    """The level of each heading that a bookmark names, by the heading's id(): the heading starts on the bookmark's line,
    or on the line above it, on the same page, when no heading starts on the bookmark's line and its title is the
    bookmark's or that line's (a number or label over the title: "2" or "CHAPTER 2")."""
    at = {a.line: a for a in items}
    starts = {s["first_line"] for s in heads}
    out = {}
    for s in heads:
        k = s["first_line"]
        a = at.get(k)
        if a is None and k + 1 not in starts and (b := at.get(k + 1)) is not None:
            title = ext.lines[k + 1]
            if title.page == ext.lines[k].page and canon(s["title"]) in (canon(b.title), canon(title.text)):
                a = b
        if a is not None:
            out[id(s)] = a.level
    return out


def levels_from_bookmarks(sections: list[dict], ext: Extraction) -> tuple[list[dict], int]:
    """Quick and Standard, only with the setting `bookmark_levels` (off by default): where the PDF has usable bookmarks
    (`outline_backbone`), a heading that a bookmark names (`_named_by_bookmark`) takes the bookmark's level, as `free`
    reads it. A heading that no bookmark names moves by as many levels as the nearest named heading before it, or as
    the first named one when it stands before all of them, but never above level 1. The document's title and the front
    matter stand outside the hierarchy and take no part.

    Known to go wrong: a chapter whose label and title the answer lists as two headings (the title moves up beside its
    label), an unnamed heading after a deeper named one (it takes that one's move), and an outline with one level
    whose entries' labels and numbers do not show the levels (every named heading goes to level 1).

    Bookmarks only: a printed contents page is not used. Nor are Docling's own lines, whose outline is Docling's
    levels. Returns the sections, with their spans, and how many headings changed level."""
    heads = [s for s in sections if not {"front_matter", "doc_title"} & set(s["flags"])]
    if not heads or not ext.outline or _docling_lines(ext):
        return sections, 0
    items, source = outline_backbone(ext)
    if source != "bookmarks":
        return sections, 0
    _flat_outline_levels(items, ext.lines)
    named = _named_by_bookmark(heads, items, ext)
    moves = [named[id(s)] - s["level"] if id(s) in named else None for s in heads]
    move = next((m for m in moves if m is not None), 0)
    levels = {}
    for s, own in zip(heads, moves, strict=True):
        move = own if own is not None else move
        levels[id(s)] = max(1, s["level"] + move)
    changed = sum(levels[id(s)] != s["level"] for s in heads)
    if not changed:
        return sections, 0
    out = [dict(s, level=levels.get(id(s), s["level"])) for s in sections]
    top = min(s["level"] for s in out if "front_matter" not in s["flags"])
    for s in out:
        if "front_matter" in s["flags"]:
            s["level"] = top
    return rebound(out, ext), changed


def title_beside_top_level(sections: list[dict]) -> int:
    """Quick and Standard: when a model set every heading below the document's own title (`doc_title`
    at level 1, so an Act's Parts at level 2), lift them by the same amount so the top division is level
    1 beside the title, as Free sets them and as the exports read them (the title stands outside the
    hierarchy: `link_sections`, `to_markdown`). Their relative depths do not change. Returns how many
    levels they moved (0: nothing changed)."""
    title = next((s for s in sections if "doc_title" in s["flags"]), None)
    rest = [s for s in sections if s is not title and "front_matter" not in s["flags"]]
    if title is None or not rest:
        return 0
    top = min(s["level"] for s in rest)
    if top <= max(1, title["level"]):
        return 0
    lift = top - 1
    for s in rest:
        s["level"] -= lift
    title["level"] = 1
    end = max((s.get("span_end", 0) for s in sections), default=0)  # the text's length, where spans are kept
    for k, s in enumerate(sections):
        if "span_end" in s:
            s["span_end"] = next((t["start"] for t in sections[k + 1:] if t["level"] <= s["level"]), end)
    return lift


def estimates(ext: Extraction, prices: dict, cap_usd: float) -> list[dict]:
    """Per strategy and model: expected calls, tokens and cost, and whether the
    estimate is over `cap_usd`. `prices` maps model -> {"input", "output"} USD
    per 1M tokens (dicts or `Price` objects). Each model's cost uses its own
    provider's token counts (Claude: more tokens, plus thinking); the row's token
    counts are OpenAI's."""
    out = []
    for s in STRATEGIES:
        e = s.estimate(ext)
        row = {
            "strategy": s.id, "calls": e.calls, "input_tokens": e.input_tokens, "output_tokens": e.output_tokens,
            "cost_usd": {}, "blocked": {},
        }
        for model, p in prices.items():
            pin, pout = (p["input"], p["output"]) if isinstance(p, dict) else (p.input, p.output)
            em = s.estimate(ext, model) if s.uses_llm else e
            cost = round((em.input_tokens * pin + em.output_tokens * pout) / 1e6, 4) if s.uses_llm else 0.0
            row["cost_usd"][model] = cost
            row["blocked"][model] = cost > cap_usd
        out.append(row)
    return out
