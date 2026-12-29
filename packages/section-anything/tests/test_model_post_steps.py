"""Quick and Standard after the model has answered: levels from the PDF's bookmarks (`bookmark_levels`, off by default) and the title
flag on a size tie (`title_on_tie`, on by default). Fake model only."""

from __future__ import annotations

import asyncio
import copy

import pytest

import section_anything
from section_anything import pipeline
from section_anything.config import Settings
from section_anything.docling_input import DoclingHints
from section_anything.extract import Extraction, Line, OutlineItem, Page
from section_anything.llm import Usage
from section_anything.strategies import llm_text
from section_anything.strategies.llm_text import ReviewItem, ReviewResult, TextResult, TextSection
from test_modes import _fake

BODY = "Plain text of this part runs on in the regular face at body size, as paragraphs do."
OFF = {"bookmark_levels": False, "title_on_tie": False}
ON = {"bookmark_levels": True, "title_on_tie": True}
# (text, size, the bookmark's level or None): one page for each group
TREE = [[("Harbour Handbook", 20, None)],
        [("1 Boats", 14, 1), ("1.1 Rowing", 12, 2)],
        [("1.2 Sailing", 12, 2), ("Knots", 11, None)],
        [("2 Weather", 14, 1), ("2.1 Wind", 12, 2)]]


def _doc(groups: list[list[tuple]], per: int = 3) -> tuple[Extraction, dict[str, int]]:
    """Bold headings, each over `per` body lines, one page for each group, and the line of each heading."""
    lines, pages, outline, at, cursor = [], [], [], {}, 0
    for p, group in enumerate(groups, 1):
        pages.append(Page(n=p, width=612, height=792, origin_x=0, origin_y=0, rotation=0, has_text=True))
        y = 730.0 - 3 * p
        for text, size, level in group:
            for k, (row, pt) in enumerate([(text, float(size))] + [(f"{BODY} {p}.{len(lines)}.{j}", 10.0) for j in range(per)]):
                if k == 0:
                    at[text] = len(lines)
                    if level is not None:
                        outline.append(OutlineItem(level=level, title=text, page=p, y=y))
                lines.append(Line(i=len(lines), page=p, text=row, x0=72, y0=y - pt, x1=72 + 0.45 * pt * len(row), y1=y,
                                  size=pt, bold=k == 0, start=cursor, end=cursor + len(row)))
                cursor += len(row) + 1
                y -= pt + 8
    return Extraction(pages, lines, "\n".join(ln.text for ln in lines), outline=outline), at


def _run(monkeypatch, ext: Extraction, answer: dict[int, int], mode: str = "standard", **settings):
    """The sections for a model that answers with these start lines and levels, and what the model was sent."""
    seen = []

    async def structured(**kw):
        seen.append((kw["step"], kw["system"], kw["user"]))
        if kw["schema"] is ReviewResult:
            return ReviewResult(items=[ReviewItem(id=i, is_heading=True, level=lv, number="", title="") for i, lv in answer.items()])
        return TextResult(sections=[TextSection(start_line=i, level=lv, title_from_text=True, title="") for i, lv in answer.items()])

    monkeypatch.setattr(llm_text, "structured", structured)
    settings = {"keep_strong": "off", "coverage_retry": False, **settings}
    strategy = {"quick": "llm_review", "standard": "llm_text"}[mode]
    _raw, sections, metrics = asyncio.run(pipeline.run(ext, strategy, "fake", 1.0, usage=Usage(), settings=Settings(**settings)))
    return sections, metrics, seen


def _levels(sections: list[dict]) -> dict[str, int]:
    return {f"{s['number']} {s['title']}".strip(): s["level"] for s in sections}


def _sec(line: int, level: int, ext: Extraction, title: str = "", number: str = "", flags: tuple[str, ...] = ()) -> dict:
    ln = ext.lines[line]
    return {"first_line": line, "level": level, "start": ln.start, "end": 0, "span_end": 0, "last_line": 0, "flags": list(flags),
            "title": title or ln.text, "number": number, "page_start": ln.page, "page_end": ln.page, "model_end": None}


@pytest.mark.parametrize("mode", ["quick", "standard"])
def test_named_headings_take_the_bookmarks_levels_and_the_others_keep_their_place(monkeypatch, mode):
    ext, at = _doc(TREE)
    answer = {at["Harbour Handbook"]: 1, at["1 Boats"]: 1, at["1.1 Rowing"]: 1, at["1.2 Sailing"]: 1, at["Knots"]: 2,
              at["2 Weather"]: 2, at["2.1 Wind"]: 2}
    sections, metrics, _ = _run(monkeypatch, ext, answer, mode, bookmark_levels=True)
    assert _levels(sections) == {"Harbour Handbook": 1, "1 Boats": 1, "1.1 Rowing": 2, "1.2 Sailing": 2, "Knots": 3,
                                 "2 Weather": 1, "2.1 Wind": 2}
    assert metrics["levels_from_bookmarks"] == 4
    spans = {s["title"].split()[-1]: s["span_end"] for s in sections}
    starts = {s["title"].split()[-1]: s["start"] for s in sections}
    assert spans["Boats"] == starts["Weather"] and spans["Sailing"] == starts["Weather"] and spans["Rowing"] == starts["Sailing"]
    # Which sections there are, and where each begins and ends, does not change.
    off, metrics, _ = _run(monkeypatch, ext, answer, mode, **OFF)
    assert [(s["title"], s["start"], s["end"], s["flags"]) for s in off] == [
        (s["title"], s["start"], s["end"], s["flags"]) for s in sections]
    assert "levels_from_bookmarks" not in metrics and _levels(off)["1.1 Rowing"] == 1


def test_headings_before_the_first_named_one_move_with_it(monkeypatch):
    # The bookmarks open with the title at level 1, so the parts are at level 2, and one part has no bookmark.
    ext, at = _doc([[("Harbour Handbook", 20, None), ("1 Boats", 14, None)], [("2 Weather", 14, 2), ("2.1 Wind", 12, 3)],
                    [("3 Tides", 14, 2)]])
    answer = {at["Harbour Handbook"]: 1, at["1 Boats"]: 1, at["2 Weather"]: 1, at["2.1 Wind"]: 2, at["3 Tides"]: 1}
    want = {"Harbour Handbook": 1, "1 Boats": 1, "2 Weather": 1, "2.1 Wind": 2, "3 Tides": 1}
    sections, _, _ = _run(monkeypatch, ext, answer, bookmark_levels=True)
    assert _levels(sections) == want  # beside the title, as every mode sets them
    assert "doc_title" in sections[0]["flags"]
    got, changed = pipeline.levels_from_bookmarks([_sec(i, lv, ext) for i, lv in list(answer.items())[1:]], ext)
    assert [s["level"] for s in got] == [2, 2, 3, 2] and changed == 4


def test_before_the_first_named_heading_the_first_ones_move_counts():
    ext, at = _doc([[("Foreword", 14, None), ("1 Boats", 14, 2)], [("1.1 Rowing", 12, 4), ("2 Weather", 14, 2)]])
    secs = [_sec(i, 1, ext) for i in at.values()]  # moves: none of its own, +1, +3, +1
    assert [s["level"] for s in pipeline.levels_from_bookmarks(secs, ext)[0]] == [2, 2, 4, 2]
    secs = [_sec(at["Foreword"], 1, ext), _sec(at["1 Boats"], 2, ext), _sec(at["1.1 Rowing"], 2, ext), _sec(at["2 Weather"], 1, ext)]
    assert [s["level"] for s in pipeline.levels_from_bookmarks(secs, ext)[0]] == [1, 2, 4, 2]  # 0, +2, +1


def test_levels_that_already_agree_give_the_same_sections_back():
    ext, at = _doc(TREE[1:])
    secs = [_sec(i, lv, ext) for i, lv in zip(at.values(), (1, 2, 2, 3, 1, 2), strict=True)]
    got, changed = pipeline.levels_from_bookmarks(secs, ext)
    assert got is secs and changed == 0


def test_no_heading_goes_above_level_1():
    ext, at = _doc(TREE)
    secs = [_sec(at["1 Boats"], 3, ext), _sec(at["1.1 Rowing"], 4, ext), _sec(at["Knots"], 1, ext)]
    got, _ = pipeline.levels_from_bookmarks(secs, ext)
    assert [s["level"] for s in got] == [1, 2, 1]


def test_the_title_and_the_front_matter_take_no_part():
    ext, at = _doc([[("Notes", 10, None), ("Harbour Handbook", 20, 1)], [("1 Boats", 14, 2), ("1.1 Rowing", 12, 3)],
                    [("Knots", 11, None)]])
    secs = [_sec(0, 1, ext, "Front matter", flags=("front_matter",)), _sec(at["Harbour Handbook"], 3, ext, flags=("doc_title",)),
            _sec(at["1 Boats"], 1, ext), _sec(at["1.1 Rowing"], 1, ext), _sec(at["Knots"], 1, ext)]
    got, changed = pipeline.levels_from_bookmarks(secs, ext)
    assert [s["level"] for s in got] == [2, 3, 2, 3, 3] and changed == 3
    assert [s["level"] for s in secs] == [1, 3, 1, 1, 1]  # the sections passed in are left as they were
    secs[1]["level"] = 1  # the front matter goes to the smallest level there is, the title's counted
    assert [s["level"] for s in pipeline.levels_from_bookmarks(secs, ext)[0]] == [1, 1, 2, 3, 3]


@pytest.mark.parametrize("above", ["2", "CHAPTER TWO"])
def test_a_number_or_label_alone_above_the_bookmarks_line_starts_the_same_heading(above):
    ext, at = _doc([[("1 Boats", 14, 1), ("1.1 Rowing", 12, 2)], [(above, 14, None), ("Weather", 14, 1)], [("Tides", 14, 1)]], per=0)
    secs = [_sec(at["1 Boats"], 1, ext), _sec(at["1.1 Rowing"], 1, ext), _sec(at[above], 1, ext, "Weather", above)]
    got, _ = pipeline.levels_from_bookmarks(secs, ext)
    assert [s["level"] for s in got] == [1, 2, 1]
    # Another title is another heading; so is the line above when the bookmark's line has a heading of its own.
    other = [*secs[:2], _sec(at[above], 1, ext, "Storms")]
    assert [s["level"] for s in pipeline.levels_from_bookmarks(other, ext)[0]] == [1, 2, 2]
    both = [*secs, _sec(at["Weather"], 1, ext)]
    assert [s["level"] for s in pipeline.levels_from_bookmarks(both, ext)[0]] == [1, 2, 2, 1]


@pytest.mark.parametrize("title", ["Weather along the northern", "Weather along the northern coast"])
def test_the_line_above_is_named_by_the_bookmarks_title_or_by_the_lines_text(title):
    # The bookmark leaves out the last word of the printed title.
    line = "Weather along the northern coast"
    ext, at = _doc([[("1 Boats", 14, 1), ("1.1 Rowing", 12, 2)], [("2", 14, None), (line, 14, 1)], [("Tides", 14, 1)]], per=0)
    ext.outline[2].title = "Weather along the northern"
    assert [a.title for a in pipeline.outline_backbone(ext)[0]][2] == ext.outline[2].title
    secs = [_sec(at["1 Boats"], 1, ext), _sec(at["1.1 Rowing"], 1, ext), _sec(at["2"], 1, ext, title, "2")]
    assert [s["level"] for s in pipeline.levels_from_bookmarks(secs, ext)[0]] == [1, 2, 1]


def test_a_label_on_the_page_before_the_bookmarks_line_is_not_named():
    ext, at = _doc([[("1 Boats", 14, 1), ("1.1 Rowing", 12, 2), ("CHAPTER TWO", 14, None)], [("Weather", 14, 1), ("Tides", 14, 1)]], per=0)
    assert at["Weather"] == at["CHAPTER TWO"] + 1
    secs = [_sec(at["1 Boats"], 1, ext), _sec(at["1.1 Rowing"], 1, ext), _sec(at["CHAPTER TWO"], 1, ext, "Weather", "CHAPTER TWO")]
    assert [s["level"] for s in pipeline.levels_from_bookmarks(secs, ext)[0]] == [1, 2, 2]


def test_a_one_level_outline_takes_the_levels_of_its_labels():
    names = ["Part 1 Boats", "Chapter 1 Rowing", "Chapter 2 Sailing", "Part 2 Weather", "Chapter 3 Wind", "Chapter 4 Rain"]
    ext, at = _doc([[(n, 14, 1)] for n in names])
    got, _ = pipeline.levels_from_bookmarks([_sec(at[n], 3, ext) for n in names], ext)
    assert [s["level"] for s in got] == [1, 2, 2, 1, 2, 2]


def test_no_effect_without_usable_bookmarks():
    groups = [[(t, size, None) for t, size, _lv in g] for g in TREE]
    ext, at = _doc(groups)
    secs = [_sec(i, 2, ext) for i in at.values()]
    assert pipeline.levels_from_bookmarks(secs, ext) == (secs, 0)
    for few in ([OutlineItem(1, "1 Boats", 2), OutlineItem(3, "1.1 Rowing", 2)],  # two only
                [OutlineItem(1, "1 Boats", 2), OutlineItem(3, "1.1 Rowing", 2), OutlineItem(3, "1.2 Sailing", 3),
                 *(OutlineItem(1, f"Another book, part {n}", 3) for n in "abc")]):  # half of them are not in the text
        ext, _ = _doc(groups)
        ext.outline = few
        got, changed = pipeline.levels_from_bookmarks(secs, ext)
        assert got is secs and changed == 0
    assert pipeline.levels_from_bookmarks([], ext) == ([], 0)


def test_a_printed_contents_page_never_sets_levels():
    contents = [("Contents", 14, None), ("1 Boats ........ 2", 10, None), ("1.1 Rowing ........ 2", 10, None),
                ("1.2 Sailing ........ 3", 10, None), ("2 Weather ........ 4", 10, None), ("2.1 Wind ........ 4", 10, None)]
    ext, at = _doc([[(t, s, None) for t, s, _lv in g] for g in TREE[1:]], per=2)
    lines = _doc([contents], per=0)[0]
    both = _join(lines, ext)
    items, source = pipeline.outline_backbone(both)
    assert source == "toc" and len(items) >= 3
    secs = [_sec(i + len(contents), 3, both) for i in at.values()]
    got, changed = pipeline.levels_from_bookmarks(secs, both)
    assert got is secs and changed == 0
    both = _join(lines, ext)  # nor when the PDF has bookmarks too, but unusable ones
    both.outline = [OutlineItem(1, "1 Boats", 2)]
    assert pipeline.outline_backbone(both)[1] == "toc" and pipeline.levels_from_bookmarks(secs, both)[0] is secs


def _join(a: Extraction, b: Extraction) -> Extraction:
    """`b`'s pages after `a`'s."""
    pages, shift = a.pages + [_page(p, len(a.pages)) for p in b.pages], len(a.text) + 1
    lines = a.lines + [_line(ln, len(a.lines), len(a.pages), shift) for ln in b.lines]
    return Extraction(pages, lines, "\n".join(ln.text for ln in lines))


def _page(p: Page, by: int) -> Page:
    q = copy.copy(p)
    q.n += by
    return q


def _line(ln: Line, i: int, page: int, start: int) -> Line:
    q = copy.copy(ln)
    q.i, q.page, q.start, q.end = ln.i + i, ln.page + page, ln.start + start, ln.end + start
    return q


def test_no_effect_on_doclings_own_lines_but_on_a_pdf_with_docling_hints():
    ext, at = _doc(TREE)
    secs = [_sec(i, 1, ext) for i in at.values()]
    ext._derived["docling"] = DoclingHints(lines_from_docling=True)
    assert pipeline.levels_from_bookmarks(secs, ext) == (secs, 0)
    ext._derived["docling"] = DoclingHints()
    assert pipeline.levels_from_bookmarks(secs, ext)[1] > 0


def test_an_end_marker_is_checked_against_the_new_span(monkeypatch):
    ext, at = _doc(TREE)
    secs = [_sec(at["1 Boats"], 1, ext), _sec(at["1.1 Rowing"], 1, ext), _sec(at["2 Weather"], 1, ext)]
    secs[0].update(model_end=secs[2]["start"], end_agrees=False)  # the model's "1 Boats" takes in 1.1
    secs[0]["flags"].append("end_mismatch")
    got, _ = pipeline.levels_from_bookmarks(secs, ext)
    assert got[0]["end_agrees"] is True and got[0]["flags"] == []


# --- The title on a size tie ---------------------------------------------------------------------------------------

PAPER = [("Notes on small boats", 14, None), ("Abstract", 12, None), ("1 Introduction", 14, None), ("2 Hulls", 14, None)]


def _paper(changes: dict[int, tuple] | None = None, rows: list[tuple] = PAPER) -> tuple[list[dict], Extraction]:
    rows = [(changes or {}).get(k, r) for k, r in enumerate(rows)]
    ext, at = _doc([rows[:3], rows[3:]], per=1)
    return [_sec(i, 1, ext, t.lstrip("12 ") if t[0].isdigit() else t, t[0] if t[0].isdigit() else "") for t, i in at.items()], ext


def _flagged(secs: list[dict], ext: Extraction) -> list[int]:
    pipeline.mark_title_on_tie(secs, ext)
    return [k for k, s in enumerate(secs) if "doc_title" in s["flags"]]


def test_a_title_as_large_as_the_headings_is_the_title_when_an_abstract_follows():
    secs, ext = _paper()
    pipeline.mark_doc_title(secs, ext)
    assert not any(s["flags"] for s in secs)  # the rule `free` uses wants a larger one
    assert _flagged(secs, ext) == [0]
    assert _flagged(secs, ext) == [0] and secs[0]["flags"] == ["doc_title"]  # flagged once


@pytest.mark.parametrize(("changes", "want"), [
    ({0: ("Notes on small boats", 13.96, None)}, [0]),  # the same size but for rounding
    ({0: ("Notes on small boats", 14.6, None)}, [0]),  # a little larger, under the 1 pt of the first rule
    ({0: ("Notes on small boats", 13.9, None)}, []),  # smaller than a heading
    ({1: ("Overview of hulls", 12, None)}, []),  # no abstract
    ({1: ("ABSTRACT.", 12, None)}, [0]),
    ({1: ("A B S T R A C T", 12, None)}, [0]),
    ({1: ("Abstract shapes of hulls", 12, None)}, []),  # a heading that only begins with the word
    ({0: ("1 Notes on small boats", 14, None)}, []),  # numbered
    ({0: ("Summary", 14, None)}, []),  # a generic name
])
def test_when_the_first_heading_is_the_title(changes, want):
    assert _flagged(*_paper(changes)) == want


def test_the_abstract_is_one_of_the_five_headings_after_the_title():
    names = [("Notes on small boats", 14, None), *((f"Line {c}", 12, None) for c in "abcd")]
    assert _flagged(*_paper(rows=[*names, ("Abstract", 12, None)])) == [0]
    assert _flagged(*_paper(rows=[*names, ("Line e", 12, None), ("Abstract", 12, None)])) == []


def test_the_title_is_on_page_1_and_not_doclings():
    secs, ext = _paper()
    for s in secs:
        s["page_start"] = 2
    assert _flagged(secs, ext) == []
    secs, ext = _paper()
    ext._derived["docling"] = DoclingHints(lines_from_docling=True)
    assert _flagged(secs, ext) == []
    ext._derived["docling"] = DoclingHints()
    assert _flagged(secs, ext) == [0]


def test_one_heading_alone_is_not_flagged():
    for rule in (pipeline.mark_doc_title, pipeline.mark_title_on_tie):
        for count in (0, 1):
            secs, ext = _paper()
            rule(secs[:count], ext)
            assert not any(s["flags"] for s in secs)


@pytest.mark.parametrize(("size", "want"), [(15, ["doc_title"]), (14.9, []), (14.5, []), (14, []), (20, ["doc_title"])])
def test_the_rule_free_uses_wants_a_first_heading_1_pt_larger(size, want):
    secs, ext = _paper({0: ("Notes on small boats", size, None)})  # the largest other heading is 14 pt
    pipeline.mark_doc_title(secs, ext)
    assert secs[0]["flags"] == want and not any(s["flags"] for s in secs[1:])


def test_front_matter_is_not_the_first_heading():
    secs, ext = _paper()
    front = dict(_sec(0, 1, ext, "Front matter"), flags=["front_matter"])
    assert _flagged([front, *secs], ext) == [1]


@pytest.mark.parametrize("mode", ["quick", "standard"])
def test_the_parts_stand_beside_a_title_flagged_on_a_tie(monkeypatch, mode):
    ext, at = _doc([PAPER[:3], PAPER[3:]])
    answer = {i: (1 if k == 0 else 2) for k, i in enumerate(at.values())}
    sections, _, _ = _run(monkeypatch, ext, answer, mode)
    assert sections[0]["flags"] == ["doc_title"] and [s["level"] for s in sections] == [1, 1, 1, 1]
    sections, _, _ = _run(monkeypatch, ext, answer, mode, title_on_tie=False)
    assert sections[0]["flags"] == [] and [s["level"] for s in sections] == [1, 2, 2, 2]


# --- Switches, requests, free ----------------------------------------------------------------------------------------

def test_the_defaults_and_a_switch_for_each(monkeypatch):
    assert Settings().bookmark_levels is False and Settings().title_on_tie is True
    monkeypatch.setenv("SECTIONANY_BOOKMARK_LEVELS", "true")
    assert (Settings().bookmark_levels, Settings().title_on_tie) == (True, True)
    monkeypatch.setenv("SECTIONANY_TITLE_ON_TIE", "0")
    assert (Settings().bookmark_levels, Settings().title_on_tie) == (True, False)


@pytest.mark.parametrize("mode", ["quick", "standard"])
def test_bookmarks_set_no_level_unless_asked(monkeypatch, mode):
    ext, at = _doc(TREE)
    answer = dict.fromkeys(at.values(), 1)
    sections, metrics, _ = _run(monkeypatch, ext, answer, mode)
    assert [s["level"] for s in sections] == [1] * 7 and "levels_from_bookmarks" not in metrics
    asked, _, _ = _run(monkeypatch, ext, answer, mode, bookmark_levels=True)
    assert [s["level"] for s in asked] == [1, 1, 2, 2, 2, 1, 2]
    monkeypatch.setenv("SECTIONANY_BOOKMARK_LEVELS", "true")
    assert _run(monkeypatch, ext, answer, mode)[0] == asked


def test_the_title_is_flagged_before_the_bookmarks_set_levels(monkeypatch):
    # The bookmarks name the title (level 1) and the parts (level 2), not the abstract. Taken for a part, the title would
    # hold the abstract at its own level, above the parts.
    ext, at = _doc([[("Notes on small boats", 14, 1), ("Abstract", 12, None), ("1 Introduction", 14, 2)], [("2 Hulls", 14, 2)]])
    sections, _, _ = _run(monkeypatch, ext, dict.fromkeys(at.values(), 1), bookmark_levels=True)
    assert sections[0]["flags"] == ["doc_title"] and [s["level"] for s in sections] == [1, 1, 1, 1]


@pytest.mark.parametrize("mode", ["quick", "standard"])
def test_the_requests_are_the_same_with_both_on_and_off(monkeypatch, mode):
    ext, at = _doc(TREE)
    answer = {i: 1 for t, i in at.items() if t != "1.1 Rowing"}  # one is left out: the put-back step works too
    on = _run(monkeypatch, _doc(TREE)[0], answer, mode, keep_strong="restore", **ON)
    off = _run(monkeypatch, ext, answer, mode, keep_strong="restore", **OFF)
    assert on[2] == off[2] and len(on[2]) == 1
    back = next(s for s in on[0] if s["title"] == "Rowing")
    assert back["level"] == 2 and "kept_strong" in back["flags"]  # a heading put back takes its bookmark's level as well


def test_free_does_not_change():
    for groups in (TREE, [PAPER[:3], PAPER[3:]]):
        run = lambda s: asyncio.run(pipeline.run(_doc(groups)[0], "rules", "", 0.0, settings=s))[1:]  # noqa: B023, E731
        (on, m_on), (off, m_off) = run(Settings(**ON)), run(Settings(**OFF))
        assert on == off and {**m_on, "seconds": 0} == {**m_off, "seconds": 0}
        assert "levels_from_bookmarks" not in m_on


def test_through_the_library(paper_pdf, monkeypatch):
    fake = _fake(monkeypatch)
    trees = [section_anything.section(paper_pdf, "standard", settings=Settings(api_key="sk-test", **s)) for s in (ON, OFF)]
    assert trees[0].sections == trees[1].sections  # no bookmarks and no abstract: nothing to do
    assert fake.requests[0]["messages"] == fake.requests[1]["messages"]
