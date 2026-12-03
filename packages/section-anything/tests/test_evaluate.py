"""`score_sections`: found, parent path and page span for each gold section, and the false sections."""

from __future__ import annotations

import section_anything
from section_anything.evaluate import score_sections

GOLD = [
    {"title": "1 Overview", "parent_path": [], "page_start": 1, "page_end": 1},
    {"title": "1.1 Scope", "parent_path": ["1 Overview"], "page_start": 1, "page_end": 2},
    {"title": "2 Methods", "parent_path": [], "page_start": 2, "page_end": 2},
]


def sec(number, title, path, pages, level=1, flags=()):
    return {"number": number, "title": title, "level": level, "heading_path": path, "page_start": pages[0],
            "page_end": pages[1], "flags": list(flags)}


def exact():
    return [sec("1", "Overview", ["1 Overview"], (1, 1)),
            sec("1.1", "Scope", ["1 Overview", "1.1 Scope"], (1, 2), level=2),
            sec("2", "Methods", ["2 Methods"], (2, 2))]


def test_exact_prediction_scores_every_section():
    out = score_sections(GOLD, exact())
    assert (out["gold_sections"], out["found"], out["parent_path_right"], out["page_span_right"]) == (3, 3, 3, 3)
    assert out["false_sections"] == []
    assert out["sections"][1] == {"title": "1.1 Scope", "found": True, "parent_path_right": True,
                                  "page_span_right": True,
                                  "predicted": {"parent_path": ["1 Overview"], "page_start": 1, "page_end": 2}}


def test_missing_section_counts_on_no_line():
    out = score_sections(GOLD, exact()[:1] + exact()[2:])
    assert (out["found"], out["parent_path_right"], out["page_span_right"]) == (2, 2, 2)
    assert out["sections"][1] == {"title": "1.1 Scope", "found": False, "parent_path_right": False,
                                  "page_span_right": False, "predicted": None}


def test_wrong_parent_and_wrong_last_page_are_reported_apart():
    preds = exact()
    preds[1] = sec("1.1", "Scope", ["1.1 Scope"], (1, 3))  # no parent, one page too long
    out = score_sections(GOLD, preds)
    assert (out["found"], out["parent_path_right"], out["page_span_right"]) == (3, 2, 2)
    preds[1] = sec("1.1", "Scope", ["1 Overview", "1.1 Scope"], (1, 3), level=2)
    out = score_sections(GOLD, preds)
    assert (out["found"], out["parent_path_right"], out["page_span_right"]) == (3, 3, 2)


def test_titles_compare_without_case_and_spacing_but_not_loosely():
    preds = exact()
    preds[0] = sec("1", "OVERVIEW ", ["1  overview"], (1, 1))
    preds[1] = sec("1.1", "Scope", ["1 OVERVIEW", "1.1 Scope"], (1, 2), level=2)
    assert score_sections(GOLD, preds)["parent_path_right"] == 3
    preds[2] = sec("2", "Method", ["2 Method"], (2, 2))
    out = score_sections(GOLD, preds)
    assert out["found"] == 2 and [f["title"] for f in out["false_sections"]] == ["2 Method"]


def test_repeated_title_matches_once_and_the_rest_are_false_sections():
    preds = exact() + [sec("2", "Methods", ["2 Methods", "2 Methods"], (3, 3), level=2)]
    out = score_sections(GOLD, preds)
    assert out["found"] == 3 and out["page_span_right"] == 3
    assert out["false_sections"] == [{"title": "2 Methods", "level": 2, "page_start": 3, "page_end": 3,
                                      "parent_path": ["2 Methods"]}]
    # The prediction on the gold first page is the match, wherever it comes in the list.
    out = score_sections(GOLD, [preds[-1], *exact()])
    assert out["page_span_right"] == 3 and out["false_sections"][0]["page_start"] == 3


def test_front_matter_is_not_a_false_section():
    preds = [sec("", "Front matter", [], (1, 1), flags=["front_matter"]), *exact()]
    assert score_sections(GOLD, preds)["false_sections"] == []


def test_scores_a_real_result(paper_pdf):
    tree = section_anything.section(paper_pdf, mode="free")
    gold = [
        {"title": "1 Introduction", "parent_path": [], "page_start": 1, "page_end": 1},
        {"title": "1.1 Scope", "parent_path": ["1 Introduction"], "page_start": 1, "page_end": 1},
        {"title": "2 Methods", "parent_path": [], "page_start": 2, "page_end": 2},
        {"title": "3 Results", "parent_path": [], "page_start": 2, "page_end": 2},
    ]
    out = score_sections(gold, tree.sections)
    assert (out["found"], out["parent_path_right"], out["page_span_right"]) == (4, 4, 4)
    assert [f["title"] for f in out["false_sections"]] == ["A Study of Sectioning"]  # the document title
