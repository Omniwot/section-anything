"""A section's page range is the pages of its own text: page headers, footers and page numbers that fall inside
its character range (the running header that opens the next page, before the next heading) do not stretch it."""

from __future__ import annotations

import section_anything
from conftest import body, write_pdf
from section_anything.outline_check import rebound
from section_anything.structure import furniture_of, last_text_page

HEADER = ("Handbook of Sectioning", 8, False)  # the same small line at the top of every page: a running header


def _spans(tree) -> dict[str, tuple[int, int]]:
    return {s["title"]: (s["page_start"], s["page_end"]) for s in tree.sections}


def test_running_header_on_the_next_page_does_not_extend_the_section(tmp_path):
    pdf = write_pdf(tmp_path / "headers.pdf", [
        [HEADER, ("1 Background", 14, True), *body(6)],
        [HEADER, ("2 Methods", 14, True), *body(6)],
        [HEADER, ("3 Results", 14, True), *body(6)],
        [HEADER, ("4 Outlook", 14, True), *body(6)],
    ])
    tree = section_anything.section(pdf, mode="free")
    assert _spans(tree) == {"Background": (1, 1), "Methods": (2, 2), "Results": (3, 3), "Outlook": (4, 4)}
    # The header lines still lie inside the earlier section's character range; only the page range leaves them out.
    ext, first = tree.extraction, tree.resolved[0]
    assert ext.lines[first["last_line"]].page == 2 and first["last_line"] in furniture_of(ext)


def test_page_number_footer_and_header_between_sections_are_left_out(tmp_path):
    titles = ["1 Background", "2 Methods", "3 Results", "4 Outlook"]
    pages = [[HEADER, (t, 14, True), *body(6), (f"Page {n}", 8, False)] for n, t in enumerate(titles, 1)]
    tree = section_anything.section(write_pdf(tmp_path / "footers.pdf", pages), mode="free")
    assert [(s["page_start"], s["page_end"]) for s in tree.sections] == [(1, 1), (2, 2), (3, 3), (4, 4)]


def test_text_that_runs_onto_the_next_page_still_counts(tmp_path):
    pdf = write_pdf(tmp_path / "runs_on.pdf", [
        [HEADER, ("1 Background", 14, True), *body(6)],
        [HEADER, *body(3), ("2 Methods", 14, True), *body(4)],
        [HEADER, *body(5)],
        [HEADER, ("3 Results", 14, True), *body(6)],
    ])
    tree = section_anything.section(pdf, mode="free")
    assert _spans(tree) == {"Background": (1, 2), "Methods": (2, 3), "Results": (4, 4)}


def test_last_text_page_stops_at_the_heading_line(tmp_path):
    """A section whose lines after the heading are all furniture ends on its heading's page."""
    pdf = write_pdf(tmp_path / "bare.pdf", [
        [HEADER, ("1 Background", 14, True), *body(6), ("2 Methods", 14, True)],
        [HEADER, ("3 Results", 14, True), *body(6)],
        [HEADER, ("4 Outlook", 14, True), *body(6)],
    ])
    tree = section_anything.section(pdf, mode="free")
    assert _spans(tree)["Methods"] == (1, 1)
    ext, methods = tree.extraction, tree.resolved[1]
    assert last_text_page(ext, methods["first_line"], methods["first_line"]) == 1


def test_sections_recomputed_after_a_removal_use_the_same_rule(tmp_path):
    pdf = write_pdf(tmp_path / "removed.pdf", [
        [HEADER, ("1 Background", 14, True), *body(6)],
        [HEADER, ("2 Methods", 14, True), *body(3), ("2.1 Data", 12, True), *body(3)],
        [HEADER, ("3 Results", 14, True), *body(6)],
        [HEADER, ("4 Outlook", 14, True), *body(6)],
    ])
    tree = section_anything.section(pdf, mode="free")
    kept = [s for s in tree.resolved if s["title"] != "Data"]
    assert len(kept) == len(tree.resolved) - 1
    again = {s["title"]: (s["page_start"], s["page_end"]) for s in rebound(kept, tree.extraction)}
    assert again == {"Background": (1, 1), "Methods": (2, 2), "Results": (3, 3), "Outlook": (4, 4)}
