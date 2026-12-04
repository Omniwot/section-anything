"""Free drops a section that is a line of the first page's title block: below a larger heading on page 1, in regular
weight, without a number, in a type that heads no section after page 1 and has no paragraph under it
(`rules.title_block_lines`, applied by `pipeline.drop_title_block`)."""

from __future__ import annotations

import asyncio

from section_anything import pipeline
from section_anything.extract import Extraction, Line, OutlineItem, Page
from section_anything.strategies.rules import title_block_lines

# (page, text, size, bold, x0, y0): y0 is the bottom of the line.
Row = tuple[int, str, float, bool, float, float]
BODY = 10.0


def _ext(rows: list[Row]) -> Extraction:
    lines, pos = [], 0
    for i, (page, text, size, bold, x0, y0) in enumerate(rows):
        lines.append(Line(i=i, page=page, text=text, x0=x0, y0=y0, x1=min(520.0, x0 + 0.45 * size * len(text)),
                          y1=y0 + size, size=size, bold=bold, start=pos, end=pos + len(text)))
        pos += len(text) + 1
    pages = [Page(n=n, width=595, height=842, origin_x=0, origin_y=0, rotation=0, has_text=True)
             for n in range(1, max(r[0] for r in rows) + 1)]
    return Extraction(pages, lines, "\n".join(r[1] for r in rows))


def _words():
    """Distinct made-up words, so no line repeats (text repeated on many pages reads as page furniture)."""
    n = 0
    while True:
        k, w = n, ""
        for _ in range(3):
            k, r = divmod(k, 18)
            w += "bcdfghjklmnprstvwz"[r] + "aeiou"[(n + len(w)) % 5]
        yield w
        n += 1


WORDS = _words()


def _prose(page: int, y0: float, n: int) -> list[Row]:
    """`n` lines of running text from `y0` down, no two alike."""
    return [(page, f"The valve is tested against the limits given by its maker and logged as {next(WORDS)} {next(WORDS)}",
             BODY, False, 72, y0 - 12 * k) for k in range(n)]


def _titles(ext: Extraction) -> list[str]:
    return [f"{s['number']} {s['title']}".strip() for s in asyncio.run(pipeline.run(ext, "rules", "", 0.0))[1]]


def _rest(page_one: list[Row]) -> list[Row]:
    """Pages 2 and 3 of a report with bold 14 pt headings."""
    rows = list(page_one)
    for page, head in ((2, "2 Method of the survey"), (3, "3 Results by region")):
        rows.append((page, head, 14.0, True, 72, 760))
        rows += _prose(page, 735, 40)
    return rows


def _report(byline: list[Row], first_heading: Row = (1, "Abstract", 10.0, True, 72, 560)) -> Extraction:
    """A title, the given lines under it, then the first heading and its text."""
    page_one = [(1, "A survey of valve wear in district heating", 20.0, False, 90, 760), *byline, first_heading]
    page_one += _prose(1, first_heading[5] - 20, 8)
    page_one.append((1, "1 Introduction", 14.0, True, 72, 420))
    page_one += _prose(1, 400, 20)
    return _ext(_rest(page_one))


def test_byline_set_larger_than_the_body_opens_no_section():
    ext = _report([(1, "Mara Lindqvist and Tomas Okafor", 12.0, False, 180, 720),
                   (1, "Institute of Thermal Networks, Uppsala", 9.0, False, 190, 700),
                   (1, "14 March 2021", 9.0, False, 250, 686)])
    titles = _titles(ext)
    assert "Mara Lindqvist and Tomas Okafor" not in titles
    assert titles[:3] == ["A survey of valve wear in district heating", "Abstract", "1 Introduction"]
    assert "2 Method of the survey" in titles and "3 Results by region" in titles


def test_the_byline_stays_in_the_text_of_the_title_section():
    ext = _report([(1, "Mara Lindqvist and Tomas Okafor", 12.0, False, 180, 720)])
    sections = asyncio.run(pipeline.run(ext, "rules", "", 0.0))[1]
    assert "Mara Lindqvist and Tomas Okafor" in ext.text[sections[0]["start"]:sections[0]["end"]]
    assert title_block_lines(sections, ext) == set()  # nothing left to drop


def test_two_bylines_and_a_date_in_one_type_all_go():
    ext = _report([(1, "Mara Lindqvist", 12.0, False, 120, 720), (1, "Uppsala Thermal Institute", 9.0, False, 110, 706),
                   (1, "Tomas Okafor", 12.0, False, 380, 720), (1, "Lagos Energy Board", 9.0, False, 370, 706),
                   (1, "14 March 2021", 12.0, False, 250, 670)])
    titles = _titles(ext)
    assert not {"Mara Lindqvist", "Tomas Okafor", "14 March 2021"} & set(titles)
    assert "Abstract" in titles and "1 Introduction" in titles


def test_bold_heading_under_the_title_stays():
    """A short bold heading on page 1 whose type is used nowhere else and has little under it: a README's "Install"."""
    ext = _report([(1, "Install", 12.0, True, 72, 720), (1, "pip install valvewear", BODY, False, 72, 704)])
    assert "Install" in _titles(ext)


def test_heading_with_a_paragraph_under_it_stays():
    ext = _report([(1, "Scope of this survey", 12.0, False, 72, 720), *_prose(1, 704, 6)],
                  first_heading=(1, "Abstract", 10.0, True, 72, 610))
    assert "Scope of this survey" in _titles(ext)


def test_headings_in_one_type_stay_when_one_has_a_paragraph():
    """A one-page notice with regular-weight headings: the type heads a paragraph, so its short sections stay too."""
    rows: list[Row] = [(1, "Notice to tenants of the east block", 20.0, False, 90, 780),
                       (1, "Water supply", 13.0, False, 72, 740), *_prose(1, 722, 6),
                       (1, "Contact", 13.0, False, 72, 630), (1, "Front desk, weekdays", BODY, False, 72, 612),
                       (1, "Lift repairs", 13.0, False, 72, 580), *_prose(1, 562, 5)]
    titles = _titles(_ext(rows))
    assert {"Water supply", "Contact", "Lift repairs"} <= set(titles)


def test_heading_whose_type_comes_back_on_a_later_page_stays():
    page_one = [(1, "A survey of valve wear in district heating", 20.0, False, 90, 760),
                (1, "Summary for operators", 14.0, False, 72, 720), (1, "See the tables at the end.", BODY, False, 72, 702),
                (1, "1 Introduction", 14.0, True, 72, 660), *_prose(1, 640, 30)]
    rows = _rest(page_one)
    rows.append((3, "Notes for operators", 14.0, False, 72, 200))
    rows += _prose(3, 180, 6)
    assert "Summary for operators" in _titles(_ext(rows))


def test_numbered_and_named_first_page_headings_stay():
    ext = _report([(1, "1. Purpose", 12.0, False, 72, 720), (1, "See section 2.", BODY, False, 72, 704),
                   (1, "Summary", 12.5, False, 72, 680), (1, "Wear rises with flow.", BODY, False, 72, 664)])
    titles = _titles(ext)
    assert "1. Purpose" in titles and "Summary" in titles


def test_first_heading_and_larger_heading_stay():
    """The rule needs a larger heading above the line on page 1: the title itself and a line larger than it stay."""
    ext = _report([(1, "Technical note 12", 22.0, False, 200, 720)])
    titles = _titles(ext)
    assert titles[:2] == ["A survey of valve wear in district heating", "Technical note 12"]


def test_free_sections_drops_title_block_lines_too():
    ext = _report([(1, "Mara Lindqvist and Tomas Okafor", 12.0, False, 180, 720)])
    free = asyncio.run(pipeline.free_sections(ext))
    assert "Mara Lindqvist and Tomas Okafor" not in [s["title"] for s in free]
    assert [s["id"] for s in free] == list(range(len(free)))


def _ratings_page(outline: bool) -> Extraction:
    """A report whose first page has a box of short rows in regular weight under a larger heading, each with one
    word of text; with `outline`, the PDF's bookmarks list the rows."""
    rows = [(1, "Harbour View House", 24.0, False, 34, 760), (1, "Ratings", 16.0, False, 30, 700)]
    names = ["Is the service safe?", "Is the service effective?", "Is the service caring?", "Is the service well-led?"]
    for k, name in enumerate(names):
        rows.append((1, name, 15.0, False, 30, 660 - 30 * k))
        rows.append((1, ("Good", "Adequate", "Outstanding", "Poor")[k], 13.0, True, 400, 660 - 30 * k))
    rows.append((1, "Overall summary", 16.0, False, 30, 520))
    rows += _prose(1, 500, 30)
    ext = _ext(_rest(rows))
    if outline:
        top = {ln.text: ln.y1 + 2 for ln in ext.lines}
        ext.outline = [OutlineItem(1, "Harbour View House", 1, top["Harbour View House"]),
                       OutlineItem(2, "Ratings", 1, top["Ratings"]),
                       *[OutlineItem(3, name, 1, top[name]) for name in names],
                       OutlineItem(2, "Overall summary", 1, top["Overall summary"]),
                       OutlineItem(2, "Method of the survey", 2, top["2 Method of the survey"]),
                       OutlineItem(2, "Results by region", 3, top["3 Results by region"])]
    return ext


def test_rows_the_outline_lists_on_page_one_stay_sections():
    names = ["Is the service safe?", "Is the service effective?", "Is the service caring?", "Is the service well-led?"]
    titles = _titles(_ratings_page(outline=True))
    assert all(name in titles for name in names)
    assert "Ratings" in titles and "Overall summary" in titles


def test_the_same_rows_without_an_outline_are_title_block_lines():
    # The rule itself is unchanged: without an outline that names them, the rows are dropped as before.
    ext = _ratings_page(outline=False)
    sections = asyncio.run(pipeline.free_sections(ext))
    titles = [s["title"] for s in sections]
    assert "Is the service safe?" not in titles and "Is the service well-led?" not in titles


def test_a_byline_stays_dropped_when_the_outline_does_not_name_it():
    ext = _report([(1, "Mara Lindqvist and Tomas Okafor", 12.0, False, 180, 720)])
    top = {ln.text: ln.y1 + 2 for ln in ext.lines}
    ext.outline = [OutlineItem(1, "Abstract", 1, top["Abstract"]), OutlineItem(1, "Introduction", 1, top["1 Introduction"]),
                   OutlineItem(1, "Method of the survey", 2, top["2 Method of the survey"]),
                   OutlineItem(2, "Results by region", 3, top["3 Results by region"])]
    titles = _titles(ext)
    assert "Mara Lindqvist and Tomas Okafor" not in titles and "1 Introduction" in titles
