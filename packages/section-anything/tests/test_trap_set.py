"""Free mode on the trap set in `benchmarks/section-traps`: eight generated four-page PDFs with repeated page
headers, captions set like headings and headings stranded at the bottom of a page, each with an answer key that
gives every section's parent path and page span.

`RESULTS` is what Free does today, gaps included. The three known gaps are also written as strict expected
failures: the day one is fixed, its test fails as "unexpectedly passing" (and the file's row in `RESULTS` no longer
matches). Remove the mark, update the row and the table in the set's README together. A fourth, the bold running
header, was closed this way: its test now passes.

The set shows that a trap can bite, not how often it does on real documents; it is not a reason by itself to
change Free's defaults.
"""

from __future__ import annotations

import functools
import json
from pathlib import Path

import pytest

import section_anything
from section_anything.evaluate import score_sections

SET = Path(__file__).resolve().parents[3] / "benchmarks" / "section-traps"
pytestmark = pytest.mark.skipif(not (SET / "gold.json").is_file(),
                                reason="the trap set lives in the repository, not in the source distribution")

# file: (found, parent path right, page span right, false sections), of 11 gold sections each
RESULTS = {
    "01_control": (11, 11, 11, 0),
    "02_header_plain": (11, 11, 9, 0),  # gap: the running header that opens the next page stretches the page span
    "03_header_bold": (11, 11, 9, 0),  # the bold header opens no section; two page spans stretch as in 02_header_plain
    "04_captions": (11, 11, 11, 0),
    "05_stranded": (11, 11, 11, 0),
    "06_stranded_low": (10, 10, 9, 0),  # gap: the body-size heading in the bottom 6% of the page is dropped
    "07_all_three": (11, 11, 10, 0),  # the bold header opens no section; one page span stretches as in 02_header_plain
    "08_captions_other_labels": (11, 11, 11, 2),  # gap: "Diagram 1:" and "Photo 2:" captions are sections
}


@functools.cache
def _key() -> dict:
    return json.loads((SET / "gold.json").read_text(encoding="utf-8"))


@functools.cache
def _score(name: str) -> dict:
    tree = section_anything.section(SET / "pdfs" / f"{name}.pdf", mode="free")
    assert tree.mode == "free" and tree.pages == _key()[name]["pages"]
    return score_sections(_key()[name]["gold"], tree.sections)


def _counts(name: str) -> tuple[int, int, int, int]:
    s = _score(name)
    return s["found"], s["parent_path_right"], s["page_span_right"], len(s["false_sections"])


def test_the_set_is_complete():
    assert sorted(_key()) == sorted(RESULTS)
    assert all(len(f["gold"]) == 11 for f in _key().values())
    assert sorted(p.stem for p in (SET / "pdfs").glob("*.pdf")) == sorted(RESULTS)


@pytest.mark.parametrize("name", sorted(RESULTS))
def test_results_per_file(name):
    assert _counts(name) == RESULTS[name], _score(name)


@pytest.mark.parametrize("name", ["01_control", "04_captions", "05_stranded"])
def test_files_free_gets_fully_right(name):
    """No trap, "Figure" and "Table" captions, headings stranded above a normal margin."""
    assert _counts(name) == (11, 11, 11, 0)


@pytest.mark.xfail(strict=True, reason="known gap: a section that ends at the bottom of a page takes the next page into "
                                       "its page span when that page opens with a running header before the next "
                                       "heading (page_end is the page of the last line in the section's range)")
def test_plain_running_header_does_not_stretch_page_spans():
    rows = {r["title"]: r["predicted"] for r in _score("02_header_plain")["sections"]}
    assert (rows["1.2 Safety notes"]["page_start"], rows["1.2 Safety notes"]["page_end"]) == (1, 1)
    assert (rows["2.3 Seal replacement"]["page_start"], rows["2.3 Seal replacement"]["page_end"]) == (3, 3)


@pytest.mark.parametrize("name", ["03_header_bold", "07_all_three"])
def test_bold_running_header_is_not_a_section(name):
    """A bold page header that repeats the chapter title, above the text block and smaller than the chapter heading,
    opens no section (`rules.running_heads`). Bold lines at the top of a page are otherwise kept on purpose: see
    test_broad_accuracy.py and test_running_heads.py."""
    assert _score(name)["false_sections"] == []


@pytest.mark.xfail(strict=True, reason="known gap, as in 02_header_plain: the bold header that opens the next page "
                                       "lies in the section that ended at the page break, so its page span runs a "
                                       "page too far")
def test_bold_running_header_does_not_stretch_page_spans():
    rows = {r["title"]: r["predicted"] for r in _score("03_header_bold")["sections"]}
    assert (rows["1.2 Safety notes"]["page_start"], rows["1.2 Safety notes"]["page_end"]) == (1, 1)
    assert (rows["2.3 Seal replacement"]["page_start"], rows["2.3 Seal replacement"]["page_end"]) == (3, 3)


@pytest.mark.xfail(strict=True, reason='known gap: a bold caption whose first word is outside the caption list '
                                       '("Diagram", "Photo") becomes a false section')
def test_captions_with_other_labels_are_not_sections():
    assert _score("08_captions_other_labels")["false_sections"] == []


@pytest.mark.xfail(strict=True, reason="known gap: a body-size bold heading in the bottom 6% of a page is dropped "
                                       "as page furniture")
def test_low_stranded_heading_is_found():
    rows = {r["title"]: r for r in _score("06_stranded_low")["sections"]}
    assert rows["2.2.1 Grease points"]["found"]
