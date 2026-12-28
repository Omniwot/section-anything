"""Chunks of a section with a Markdown table, and the places they come from.

A printed table row has characters its line in the document text does not have: bars, the spaces beside them, empty cells, a
backslash before a bar in a cell and before each backslash that stands right before one, and the rule line under the first row.
So every place in the document text that a chunk, a note or an export gives has to be read off the row's cells, not counted
along the printed row. The checks here do not use the library's own map: they know the cells and find them in the text.
Docling JSON built by hand; no Docling run."""

from __future__ import annotations

import random
import re

import pytest

import section_anything
from section_anything import chunk_sections

from test_docling_no_pages import Builder
from test_docling_tables import NAMES, Paged

STATIONS = [["Station", "Town", "Reading"]] + [[f"Station {k}", f"Town of {k}", f"{k * 7} units"] for k in range(1, 40)]
NOON = "The readings were taken at noon. "


def markdown(rows: list[list[str]]) -> list[str]:
    """The lines of a printed table: header row, rule line, rows."""
    lines = ["| " + " | ".join(re.sub(r"\\*\|", lambda m: "".join(f"\\{c}" for c in m[0]), cell) for cell in row) + " |" for row in rows]
    return [lines[0], "|" + " --- |" * len(rows[0]), *lines[1:]]


def section_of(*parts: str | list[list[str]]) -> section_anything.SectionTree:
    """A document without pages: one heading, then paragraphs (text) and tables (rows)."""
    b = Builder()
    b.heading("Readings", 1)
    for part in parts:
        b.para(part) if isinstance(part, str) else b.table(part)
    return section_anything.section(b.d)


def words(text: str) -> list[str]:
    return re.findall(r"\w+", text)


def tokens(text: str) -> int:
    return len(re.findall(r"\w+|[^\w\s]", text))


# -- Between rows, never inside one ------------------------------------------------------------------


def test_a_long_table_is_cut_between_rows_and_every_row_is_in_one_chunk():
    chunks = section_of(STATIONS).chunks(max_chars=400, min_chars=50)
    header, rule, *rows = markdown(STATIONS)
    assert len(chunks) > 3 and all(len(c.text) <= 400 for c in chunks)
    assert "\n".join(c.text for c in chunks) == "\n".join([header, rule, *rows])
    assert chunks[0].text.startswith(f"{header}\n{rule}\n{rows[0]}\n")
    assert not any(header in c.text for c in chunks[1:])  # the header row is not repeated


def test_a_table_that_fits_the_limit_stays_in_one_chunk():
    small = STATIONS[:9]
    table = "\n".join(markdown(small))
    for size in range(0, 1200, 50):
        chunks = section_of(*([(NOON * 60)[:size].strip()] if size else []), small, NOON * 20).chunks(max_chars=600, min_chars=0)
        assert sum(table in c.text for c in chunks) == 1


@pytest.mark.parametrize("cap", [500, 1000, 2000])
def test_the_header_row_its_rule_line_and_the_first_row_are_not_parted(cap):
    """Whatever room the text before the table leaves: with none for the first row, the table starts in the next chunk."""
    header, rule, first, *_rest = markdown(STATIONS)
    for size in range(cap - 120, cap, 3):
        chunks = section_of((NOON * 80)[:size].rstrip(), STATIONS * 3).chunks(max_chars=cap)
        at = next(n for n, c in enumerate(chunks) if header in c.text)
        assert f"{header}\n{rule}\n{first}" in chunks[at].text
        assert not any(c.text.startswith(rule) or c.text.endswith((header, rule)) for c in chunks)
        assert all(len(c.text) <= cap for c in chunks)


@pytest.mark.parametrize("more", [0, 1, 7])
def test_the_first_three_lines_are_one_piece_when_they_take_all_the_room_of_a_chunk(more):
    """115 characters with the line ends: at a limit of just that, the header row and the rule line still wait for the first row,
    and do not end the chunk before, which has room for the two."""
    first = "| Station | Town | Reading |\n| --- | --- | --- |\n| Station 1 | Town of the first long bridge | 7 units and a half |"
    assert len(first) == 115
    table = [["Station", "Town", "Reading"], ["Station 1", "Town of the first long bridge", "7 units and a half"], *STATIONS[2:]]
    chunks = section_of(NOON, table).chunks(max_chars=115 + more, min_chars=0)
    assert [c.text for c in chunks[:2]] == [NOON.strip(), first]
    assert chunks[2].text.startswith("| Station 2 | Town of 2 | 14 units |\n| Station 3 |")


def test_the_header_row_and_the_rule_line_stay_with_the_start_of_a_first_row_over_the_cap():
    rows = [["No", "Remark"], ["1", " ".join(f"word{k}" for k in range(90))], ["2", "none"]]
    header, rule, *_rest = markdown(rows)
    chunks = section_of(rows).chunks(max_chars=200, min_chars=0)
    assert chunks[0].text.startswith(f"{header}\n{rule}\n| 1 | word0 word1 ")
    assert [w for c in chunks for w in words(c.text)] == words(" ".join(" ".join(row) for row in rows))
    assert chunks[-1].text.endswith("|\n| 2 | none |")


def test_a_header_row_too_long_for_a_chunk_leaves_the_rule_line_out():
    """Twenty columns under a cap of 90 characters: header row and rule line cannot stand in one chunk, so no chunk has a rule
    line, and none is without text."""
    rows = [[f"Head {c}" for c in range(20)], [f"v{c}" for c in range(20)]]
    chunks = section_of(rows).chunks(max_chars=90, min_chars=0)
    assert all(len(c.text) <= 90 and words(c.text) and "---" not in c.text for c in chunks)
    assert [w for c in chunks for w in words(c.text)] == words(" ".join(" ".join(row) for row in rows))


def test_empty_cells_alone_never_make_a_chunk():
    """Nor do they fill one: a row over the cap is cut at its empty cells, which are left out there."""
    rows = [["Name"] + [f"D{k}" for k in range(1, 41)] + ["Note"], ["Ann"] + [""] * 40 + ["Ann waters the beds in the evening."]]
    chunks = section_of(rows).chunks(max_chars=70, min_chars=0)
    assert [c.text for c in chunks][-1] == "| Ann waters the beds in the evening. |"
    assert chunks[-2].text.endswith(" | Note |\n| Ann |")
    assert [w for c in chunks for w in words(c.text)] == words(" ".join(" ".join(row) for row in rows))


def test_a_cut_does_not_part_a_backslash_from_the_bar_it_stands_before():
    rows = [["Sign", "Use"], ["1", "a|b" * 60]]
    for cap in range(20, 60):
        chunks = section_of(rows).chunks(max_chars=cap, min_chars=0)
        assert not any(c.text.endswith("\\") or c.text.startswith("|b") for c in chunks)
        assert "".join(re.sub(r"\s|(?<!\\)\||---|\\", "", c.text) for c in chunks) == "SignUse1" + "a|b" * 60


def test_a_cut_keeps_a_backslash_with_the_one_that_says_it_is_text():
    """The cell is a backslash and a bar, 40 times; printed, each of the two has a backslash before it. A cut may fall between
    the two pairs, not inside one."""
    rows = [["No", "Sign"], ["1", "\\|" * 40]]
    for cap in range(30, 80):
        tree = section_of(rows)
        chunks = tree.chunks(max_chars=cap, min_chars=0)
        signs = [re.sub(r"^\| No \| Sign \|\n\| --- \| --- \|\n|^\| 1 \| ?|^\| | \|$", "", c.text) for c in chunks]
        assert all(len(c.text) <= cap for c in chunks) and len(chunks) > 2
        assert all(re.fullmatch(r"(?:\\\\|\\\|)*", sign) for sign in signs[1:])
        assert "".join(re.sub(r"[^\\|]", "", sign) for sign in signs[1:]).endswith("\\\\\\|" * 20)
        assert "".join(tree.text[c.start:c.end] for c in chunks[1:]).endswith("\\|" * 20)


def jobs(rows: int, sentences: int) -> list[list[str]]:
    """A table of running text: rows of several sentences, with a short cell at each end."""
    text = [[" ".join(f"Bed {r} is dug{'' if n % 3 else ' and raked twice'} by hand on day {n}{c}." for n in range(sentences)) for c in "ab"] for r in range(rows)]
    return [["Bed", "Done", "Left", "Who"], *([f"No {r}", *cells, "Ann"] for r, cells in enumerate(text))]


@pytest.mark.parametrize("overlap", [0, 120])
@pytest.mark.parametrize("cap", [300, 900])
def test_a_row_over_the_limit_is_cut_at_the_end_of_a_sentence(cap, overlap):
    """As running text is: every chunk ends at the end of a sentence or of a row, and takes as many sentences as fit."""
    rows = jobs(6, 12)
    tree = section_of(rows)
    chunks = tree.chunks(max_chars=cap, min_chars=0, overlap_chars=overlap)
    assert all(len(c.text) <= cap for c in chunks) and all(len(row) > cap for row in markdown(rows)[2:])
    assert all(re.search(r"\.(?: \|)?$| Ann \|$", c.text) for c in chunks)
    assert not any(c.text.endswith(("11a.", "11b.")) for c in chunks)  # the last sentence of a cell keeps the bar that closes the cell
    assert "".join("".join(tree.text[c.start:c.end].split()) for c in chunks) == "".join(tree.text.split("\n", 1)[1].split())
    if not overlap:
        longest = max(len(m) for row in markdown(rows)[2:] for m in re.split(r"(?<=[.])\s+", row))
        assert all(len(c.text) > cap - longest - 8 for c in chunks[:-1])


def test_a_long_row_keeps_the_empty_cells_between_and_after_its_sentences_where_it_is_not_cut():
    rows = [["Bed", "Done", "", "Left", "", ""], ["No 1", "Dug by hand. " * 9 + "Raked.", "", "Water it. " * 9 + "Weed it.", "", ""], ["No 2", "Dug.", "", "Water it.", "", ""]]
    printed = "\n".join(markdown(rows))
    chunks = section_of(rows).chunks(max_chars=150, min_chars=0)
    assert len(chunks) > 2 and all(c.text in printed for c in chunks)
    assert "| No 2 | Dug. |  | Water it. |  |  |" in chunks[-1].text and "Weed it. |  |  |\n| No 2" in chunks[-1].text


def test_a_sentence_that_fits_without_the_bar_after_it():
    """At one limit the sentence fits a chunk and the bar that closes its cell does not: the bar never makes a part of its own."""
    rows = [["No", "Done", "Left"], *([str(k), f"Dug by hand and raked {'twice ' * (k % 4)}on day {k}.", f"Water it in the evening, {'two ' * (k % 3)}cans."] for k in range(1, 9))]
    tree = section_of(rows)
    for cap in range(24, 80):
        for overlap in (0, 6):
            chunks = tree.chunks(max_chars=cap, min_chars=0, overlap_chars=overlap)
            assert all(re.search(r"\w", c.text) and c.start < c.end and len(c.text) <= cap for c in chunks)
            assert [w for c in chunks for w in words(tree.text[c.start:c.end])] == words(" ".join(" ".join(row) for row in rows))


def test_the_first_sentence_of_a_first_row_over_the_limit_stays_whole():
    """With the header row when it fits there; and else in the next chunk, not cut to keep the header row company."""
    header, rule, first, *_rest = markdown(jobs(1, 12))
    sentence = first[:first.index(".") + 1]
    for cap in range(80, 200, 5):
        chunks = [c.text for c in section_of(jobs(1, 12)).chunks(max_chars=cap, min_chars=0)]
        together = f"{header}\n{rule}\n{sentence}"
        assert chunks[0].startswith(together) if len(together) <= cap else (chunks[0] == f"{header}\n{rule}" and chunks[1].startswith(sentence))
    for size in range(100, 300, 7):  # whatever room the text before the table leaves
        chunks = [c.text for c in section_of((NOON * 10)[:size].strip(), jobs(1, 12)).chunks(max_chars=300, min_chars=0)]
        assert sum(together in c for c in chunks) == 1


@pytest.mark.parametrize("cap", [60, 100, 170])
def test_a_long_row_without_a_full_stop_is_cut_at_the_end_of_a_cell(cap):
    """At the last one in the second half of the chunk; inside a cell only when none ends there."""
    cells = [f"tool {n} of {n * 7}" for n in range(40)]
    chunks = section_of([[f"H{n}" for n in range(40)], cells]).chunks(max_chars=cap, min_chars=0)
    assert len(chunks) > 5 and all(c.text.endswith(" |") for c in chunks)
    assert [w for c in chunks for w in words(c.text) if not w.startswith("H")] == [w for cell in cells for w in cell.split()]
    long = section_of([["No", "Remark"], ["1", " ".join(f"word{n}" for n in range(200))]]).chunks(max_chars=cap, min_chars=0)
    assert not any(c.text.endswith("|") for c in long[:-1]) and all(len(c.text) > cap - 12 for c in long[:-1])


@pytest.mark.parametrize("head", ["* * *", "§", "?"])
def test_a_table_under_a_heading_without_a_letter_or_digit_is_cut_between_rows(head):
    """Such a heading stays in the section's text, on the line above the table, as in any document."""
    b = Builder()
    b.heading(head, 1)
    b.table(STATIONS)
    b.heading("Last", 1)
    b.para("The end.")
    chunks = [c for c in section_anything.section(b.d).chunks(max_chars=300, min_chars=0) if c.section_index == 0]
    assert len(chunks) > 3 and "\n".join(c.text for c in chunks) == "\n".join([head, *markdown(STATIONS)])


def test_chunk_sections_finds_a_table_under_a_first_line_of_text():
    table = markdown(STATIONS)
    text = "\n".join([NOON.strip(), *table])
    chunks = chunk_sections([{"title": "Readings", "level": 1, "text": f"Readings\n{text}"}], max_chars=300, min_chars=0)
    assert "\n".join(c.text for c in chunks) == text
    small = chunk_sections([{"title": "Readings", "level": 1, "text": f"Readings\n{NOON.strip()}\n" + "\n".join(table[:5])}], max_chars=300, min_chars=0)
    assert [c.text for c in small] == ["\n".join([NOON.strip(), *table[:5]])]


def test_a_line_of_text_stays_with_the_table_under_it_when_both_fit_the_limit():
    table = markdown(STATIONS)[:6]
    block = "\n".join([NOON.strip(), *table])
    for size in range(0, 400, 7):
        text = "\n\n".join(filter(None, [("Rye. " * 90)[:size].strip(), block, "The end is near. " * 20]))
        for overlap in (0, 60):
            chunks = chunk_sections([{"title": "Readings", "level": 1, "text": f"Readings\n{text}"}], max_chars=400, min_chars=0, overlap_chars=overlap)
            assert sum(block in c.text for c in chunks) == 1
            assert all(c.text.startswith(block) or f"\n\n{block}" in c.text for c in chunks if block in c.text)


def test_chunk_sections_cuts_a_markdown_table_in_its_input_the_same_way():
    table = "\n".join(markdown(STATIONS))
    chunks = chunk_sections([{"number": "", "title": "Readings", "level": 1, "text": f"Readings\n{NOON}\n\n{table}"}], max_chars=400, min_chars=0)
    tree = section_of(NOON.strip(), STATIONS).chunks(max_chars=400, min_chars=0)
    assert [c.text for c in chunks] == [c.text for c in tree]


def test_a_paragraph_with_line_breaks_that_is_no_table_is_still_cut_at_sentences():
    """Lines of a poem, and lines between bars without a rule line under the first."""
    for line in ("Line {} of a poem. It has two sentences.", "| Line {} | of a list. |"):
        text = "\n".join(line.format(k) for k in range(40))
        pieces = chunk_sections([{"title": "Poem", "level": 1, "text": text}], max_chars=300, min_chars=10)
        sentences = re.split(r"(?<=[.!?])\s+", text)
        packed, size = [[]], 0
        for sentence in sentences:  # greedy, joined by a space
            if packed[-1] and size + 1 + len(sentence) > 300:
                packed.append([])
            packed[-1].append(sentence)
            size = len(" ".join(packed[-1]))
        assert [c.text for c in pieces] == [" ".join(p) for p in packed] and len(pieces) >= 4


# -- Overlap ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("overlap", [30, 60, 150])
def test_a_repeated_tail_starts_at_the_start_of_a_row(overlap):
    printed = markdown(STATIONS)
    chunks = section_of(NOON.strip(), STATIONS, NOON.strip()).chunks(max_chars=400, overlap_chars=overlap, min_chars=0)
    lines = [line for c in chunks for line in c.text.split("\n") if line]
    assert set(lines) == {NOON.strip(), *printed}
    assert all(len(c.text) <= 400 and not c.text.startswith(printed[1]) for c in chunks)
    repeated = len(lines) - len(printed) - 2
    assert repeated == 0 if overlap == 30 else repeated >= len(chunks) - 2  # a row has about 35 characters
    for before, after in zip(chunks, chunks[1:], strict=False):
        assert before.end <= after.start  # the span leaves the repeated rows out


@pytest.mark.parametrize("head", ["* * *", "Shelf"])
def test_a_repeated_tail_starts_at_the_start_of_a_row_also_under_a_heading_without_a_letter(head):
    """The heading and the table fit the limit together; the text after them is cut."""
    b = Builder()
    b.heading(head, 1)
    b.table(STATIONS[:6])
    b.para("word " * 300)
    tree, lines, tails = section_anything.section(b.d), markdown(STATIONS[:6]), 0
    for cap in range(300, 420, 10):
        for overlap in (40, 60, 80, 100):
            for before, after in zip(chunks := tree.chunks(max_chars=cap, min_chars=0, overlap_chars=overlap), chunks[1:], strict=False):
                first = after.text.split("\n")[0]
                if "|" in after.text and first in before.text:  # it repeats a part of the table
                    tails += 1
                    assert first in (lines[0], *lines[2:]), first
                assert len(after.text) <= cap
    assert tails > 20


def test_a_repeated_tail_may_start_inside_the_line_above_a_table_or_at_the_table():
    block = "\n".join(["The jars stand by the door.", "| Jar | Place |", "| --- | --- |", "| Blue | Left |"])
    text = f"{block}\n\n{'x' * 500}"
    seen = set()
    for overlap in range(10, len(block) + 2):
        chunks = chunk_sections([{"title": "Jars", "level": 1, "text": f"Jars\n{text}"}], max_chars=len(block) + overlap + 2, min_chars=0, overlap_chars=overlap)
        tail = chunks[1].text.split("\n\n")[0] if "|" in chunks[1].text else ""
        assert chunks[0].text == block and block.endswith(tail)
        seen |= {len(block) - len(tail)} - {len(block)}
    row, table = block.index("| Blue"), block.index("| Jar")
    assert seen == {row, table, *(m.end() for m in re.finditer(" ", block[:table]))}


def test_a_repeated_tail_inside_a_row_over_the_cap_starts_at_a_word():
    rows = [["No", "Remark"], ["1", " ".join(f"word{k}" for k in range(200))]]
    chunks = section_of(rows).chunks(max_chars=300, overlap_chars=50, min_chars=0)
    for before, after in zip(chunks, chunks[1:], strict=False):
        own = after.text.index(section_of(rows).text[after.start:after.end].split()[0])
        assert own > 0 and before.text.endswith(after.text[:own].strip()) and after.text.startswith("word")


def test_with_overlap_the_limit_is_what_the_overlap_leaves():
    """The room a chunk has for its own text is `max_chars` less `overlap_chars`: a row, a table, or the header row with its rule line
    and the first row are kept whole when they fit in that."""
    row = ["2", "word " * 330 + "end"]
    size = len(markdown([row])[0])
    for overlap, whole in ((0, True), (2000 - size, True), (500, False)):  # the row has more than 1,600 characters
        chunks = section_of(NOON * 20, [["No", "Remark"], ["1", "short"], row, ["3", "end"]]).chunks(max_chars=2000, overlap_chars=overlap, min_chars=0)
        assert any(markdown([row])[0] in c.text for c in chunks) == whole
    rows = [["Name of the jar", "Place on the shelf"], ["Jar one", "Left"], *([f"Jar {k}", "Right"] for k in range(20))]
    three = "\n".join(markdown(rows)[:3])
    for overlap, whole in ((0, True), (100 - len(three), True), (40, False)):  # the three have 73
        chunks = section_of("The jars stand on the shelf by the door. They are counted at noon and once more at night.", rows).chunks(
            max_chars=100, overlap_chars=overlap, min_chars=0)
        assert any(three in c.text for c in chunks) == whole


def test_a_repeated_tail_is_never_the_bars_of_empty_cells_alone():
    """The long row ends in empty cells, which are all that would fit in the overlap."""
    rows = [["Tool", "Remark", "", "", ""], ["Rake", "one two three four five six seven eight nine ten eleven", "", "", ""], *([f"Spade {k}", "", "", "", "x"] for k in range(6))]
    for cap in range(50, 90):
        chunks = section_of(rows).chunks(max_chars=cap, overlap_chars=12, min_chars=0)
        assert not any(re.match(r"[|\s]+(?:\n|$)", c.text) for c in chunks)
    for line in ("", "The tools.\n"):  # a table in the input of chunk_sections can end in a row without text, also under a line of text
        text = f"{line}| Tool | Use |\n| --- | --- |\n| Rake | beds |\n|  |  |\n\n{'word ' * 100}"
        chunks = chunk_sections([{"title": "Tools", "level": 1, "text": f"Tools\n{text}"}], max_chars=110, min_chars=0, overlap_chars=12)
        assert len(chunks) > 3 and chunks[0].text.endswith("|  |  |") and chunks[1].text.startswith("word")


def test_a_repeated_tail_of_running_text_may_be_bars():
    text = f"{'word ' * 18}| | |\n\n{'x' * 200}"
    chunks = chunk_sections([{"title": "Tools", "level": 1, "text": f"Tools\n{text}"}], max_chars=108, min_chars=0, overlap_chars=8)
    assert chunks[0].text.endswith("word | | |") and chunks[1].text.startswith("| | |\n\nx")


# -- Lead-ins ------------------------------------------------------------------------------------------------


LONG = "wash the bowl and dry it with a clean cloth before the next loaf goes in."


def test_the_rows_of_a_table_are_no_list_items_and_a_list_inside_a_cell_is_one():
    """In the last table nothing in the last row introduces the list there: the line of another row is not taken."""
    def lead_ins(rows, starts):
        chunks = section_of("Do the jobs as follows:", rows).chunks(max_chars=130, min_chars=0, lead_in=True)
        return [c.lead_in for c in chunks if c.text.startswith(starts)]

    assert lead_ins([["Step", "Remark"], ["(a)", LONG], ["(b)", LONG], ["(c)", LONG]], "| (b) |") == [""]
    assert lead_ins([["No", "Remark"], ["7", f"Do this in order: (a) {LONG} (b) {LONG}"]], "(b)") == ["| 7 | Do this in order:"]
    assert lead_ins([["Room", "Remark"], ["Oven", f"Do this at night: (a) {LONG}"], ["Yard", f"In the morning (a) {LONG} (b) {LONG}"]], "(b)") == [""]


def test_a_table_that_is_the_content_of_a_list_item_keeps_the_line_that_introduces_the_list():
    """The item's marker stands alone on its line. A chunk that starts in the table, at its first row or at a later one, is inside the item."""
    tree, starts = section_of("Count the readings before noon:", "(a)", STATIONS[:12], "(b)", NOON), set()
    for cap in range(80, 200, 10):
        inside = [c for c in tree.chunks(max_chars=cap, min_chars=0, lead_in=True) if c.text.startswith("|")]
        assert len(inside) > 1 and all(c.lead_in == "Count the readings before noon:" for c in inside)
        starts |= {c.text.split("\n")[0] for c in inside}
    assert markdown(STATIONS)[0] in starts and len(starts) > 5


def test_list_items_beside_a_table_keep_their_lead_in():
    """One item is the line above a table that fits the limit with it; the others stand after a table that is cut."""
    table = "| Jar | Place |\n| --- | --- |\n| Blue | Left |"
    text = f"Do this at night:\n\n(a) {LONG}\n\n(b) Fill the jars.\n{table}"
    chunks = chunk_sections([{"title": "Jobs", "level": 1, "text": f"Jobs\n{text}"}], max_chars=100, min_chars=0, lead_in=True)
    assert [c.lead_in for c in chunks if c.text.startswith("(b)")] == ["Do this at night:"]
    chunks = section_of(STATIONS, "Do this at night:", f"(a) {LONG}", f"(b) {LONG}").chunks(max_chars=100, min_chars=0, lead_in=True)
    assert [c.lead_in for c in chunks if c.text.startswith("(b)")] == ["Do this at night:"]
    assert not any(c.lead_in for c in chunks if c.text.startswith("|"))


# -- Places in the document text ---------------------------------------------------------------------------


def test_sentences_that_repeat_have_their_own_places():
    tree = section_of("Rye. " * 3 + "The loaves rise. " * 30)
    chunks = tree.chunks(max_chars=100, min_chars=0)
    assert len(chunks) > 4 and all(tree.text[c.start:c.end] == c.text for c in chunks)
    assert all(after.start == before.end + 1 for before, after in zip(chunks, chunks[1:], strict=False))


def test_a_row_of_dashes_is_not_taken_for_the_rule_line_that_was_left_out():
    """The header row and the rule line do not fit in a chunk together, so the rule line is in none; the row under it prints like one."""
    rows = [["Sign on the long shelf", "Use of the sign"], ["---", "---"], ["a", "b"]]
    tree = section_of(rows)
    for cap in range(16, 40):
        chunks = tree.chunks(max_chars=cap, min_chars=0)
        assert all(c.start is not None and c.start < c.end for c in chunks)
        assert "".join("".join(tree.text[c.start:c.end].split()) for c in chunks) == "".join("".join(row) for row in rows).replace(" ", "")


def test_a_paragraph_that_is_a_bar_has_its_place_after_a_table_whose_last_bar_was_left_out():
    tree = section_of([["Name", "Use"], ["rake", "the long beds"]], "|", "Some words.")
    for cap in range(3, 12):
        chunks = tree.chunks(max_chars=cap, min_chars=0)
        assert all(c.start is not None for c in chunks)
        assert "".join("".join(tree.text[c.start:c.end].split()) for c in chunks) == "NameUserakethelongbeds|Somewords."


def test_a_piece_cut_inside_a_long_row_has_the_span_of_its_own_words():
    remark = " ".join(f"word{k}" for k in range(400))
    head = ["No", "Room", "Wall", "Floor", "Door", "Lamp", "Key", "Remarks"]
    for rows in ([head, ["1", "Hall", "white", "oak", "red", "yes", "", remark], ["2", "Attic", "blue", "pine", "red", "no", "", "none"]],
                 [head, ["1", "Hall", "white", "oak", "red", "yes", "", remark]]):
        tree = section_of(rows)
        chunks = tree.chunks()
        assert len(chunks) == 2
        for c in chunks:
            assert c.start < c.end and words(tree.text[c.start:c.end]) == words(c.text)


def test_a_note_goes_on_the_chunk_that_holds_its_marker_in_a_long_row():
    for lead in range(20, 90):
        filler = ("one two three four five six " * 8)[:lead].rstrip()
        b = Paged()
        b.on(1, 0.10, 0.13).heading("Tools", 1)
        b.on(1, 0.15, 0.20).para("The tools hang on the wall in the order in which they are used in the shed.")
        b.on(1, 0.30, 0.45).table([["No", "A", "B", "C", "D", "E", "F", "Remark"],
                                   ["1", "x", "x", "x", "x", "x", "x", f"{filler} the small rake7 is kept apart from all the other tools"]])
        b.on(1, 0.80, 0.83).text("footnote", "7 Bought second hand in spring.")
        tree = section_anything.section(b.d, separate_footnotes=True)
        on = [c for c in tree.chunks(max_chars=100, min_chars=0) if c.footnotes]
        assert len(on) == 1 and "rake7" in on[0].text and on[0].footnotes[0]["found_by"] == "marker"


def test_a_note_goes_on_the_chunk_whose_last_character_is_its_marker():
    """A cell without a space is cut anywhere, here also right after the marker, with nothing between the two chunks."""
    after = 0
    for lead in range(10, 60):
        b = Paged()
        b.on(1, 0.10, 0.13).heading("Tools", 1)
        b.on(1, 0.30, 0.45).table([["No", "Remark"], ["1", f"{'k' * lead}rake7|{'m' * 70}"]])
        b.on(1, 0.80, 0.83).text("footnote", "7 Bought second hand in spring.")
        tree = section_anything.section(b.d, separate_footnotes=True)
        at = tree.text.index("rake7") + 4
        chunks = tree.chunks(max_chars=50, min_chars=0)
        on = [c for c in chunks if c.footnotes]
        assert len(on) == 1 and on[0].start <= at < on[0].end and on[0].footnotes[0]["found_by"] == "marker"
        after += on[0].end == at + 1
    assert after > 0


def test_a_note_finds_its_marker_in_a_header_row_that_repeats_on_every_page():
    """The rules for page heads leave that row out when sections are found; the text has it, so a note can refer to it."""
    b = Paged(3)
    b.on(1, 0.10, 0.13).heading("Loaves", 1)
    for page in (1, 2, 3):
        b.on(page, 0.20, 0.60).table([["Loaf1", "Weight"], *([f"{NAMES[k % 5]} loaf of page {'one two three'.split()[page - 1]}", f"{'light heavy'.split()[k % 2]} for its size"] for k in range(12))])
        b.on(page, 0.80, 0.82).text("footnote", f"1 Weighed with the crust on page {'one two three'.split()[page - 1]}.")
    tree = section_anything.section(b.d, separate_footnotes=True)
    chunks = tree.chunks(max_chars=300, min_chars=0)
    on = [c for c in chunks if c.footnotes]
    assert [f["found_by"] for c in on for f in c.footnotes] == ["marker"] * 3
    markers = [m.end() - 1 for m in re.finditer("Loaf1", tree.text)]
    assert len(markers) == 3 and all(c.start <= at < c.end for c, at in zip(on, markers, strict=True)) and len(chunks) > 5


@pytest.mark.parametrize("row", [["1990", "7"], ["Rye", "7"], ["Page 7", "of 9"]], ids=" ".join)
def test_a_number_in_a_row_that_came_back_is_no_marker(row):
    """Such a row stands at one height on three pages in a row, or is numbers alone. The 7 in it is a value: the note goes where
    Docling put it, after the table."""
    b = Paged(3)
    b.on(1, 0.10, 0.13).heading("Counts", 1)
    for page in (1, 2, 3):
        b.on(page, 0.20, 0.60).table([["Loaf", "Jars"], row, *([f"{NAMES[k % 5]} {'one two three'.split()[page - 1]}", "a dozen"] for k in range(30))])
    b.on(3, 0.80, 0.82).text("footnote", "7 Bought second hand in spring.")
    tree = section_anything.section(b.d, separate_footnotes=True)
    chunks = tree.chunks(max_chars=200, min_chars=0)
    assert f"| {' | '.join(row)} |" in chunks[0].text
    assert [bool(c.footnotes) for c in chunks] == [False] * (len(chunks) - 1) + [True] and chunks[-1].footnotes[0]["found_by"] == "position"


@pytest.mark.parametrize(("ref", "header", "cell"), [
    (". 2", "CO2", "Day {} of page {}"), (" 2", "CO2", "Day {} of page {}"), ("2", "CO2", "Day {} of page {}"), (". 10", "PM10", "Day {} of page {}"),
    (". 2", "Gas", "CO2 on day {} of {}"), (". 2", "Gas", "Day {} of page {}")],
    ids=["after a full stop", "after a word", "at a word", "two digits", "in a row of the table", "no such word"])
def test_a_note_goes_to_the_sentence_with_its_marker_and_not_to_a_word_with_that_digit_in_a_row_that_came_back(ref, header, cell):
    """The rows repeat from page to page, so the rules for page heads leave them out and the text keeps them."""
    number = "".join(c for c in ref if c.isdigit())
    b = Paged(5)
    for page in range(1, 6):
        b.on(page, 0.10, 0.13).heading(f"{NAMES[page - 1]} mill", 1)
        b.on(page, 0.20, 0.40).table([["Time", header, "Dust"], *([cell.format(k, 7 * page), "low", "none"] for k in (1, 3, 4))])
        b.on(page, 0.50, 0.60).para(f"In the {NAMES[page - 1]} mill the readings by the door were low{ref if page == 4 else ''} And the gate stayed shut until noon on most days.")
    b.on(4, 0.80, 0.82).text("footnote", f"{number} Read at noon.")
    tree = section_anything.section(b.d, separate_footnotes=True)
    at = tree.text.index(f"were low{ref}") + len(f"were low{ref}") - 1
    on = [c for c in tree.chunks(max_chars=110, min_chars=0) if c.footnotes]
    assert [f["found_by"] for c in on for f in c.footnotes] == ["marker"] and on[0].start <= at < on[0].end


def test_a_marker_in_a_table_that_stands_on_one_page_only_still_wins_over_a_number_in_a_sentence():
    """No rule for page heads leaves its header row out, so the row counts like any other line."""
    b = Paged()
    b.on(1, 0.10, 0.13).heading("Loaves", 1)
    b.on(1, 0.20, 0.40).table([["Loaf1", "Weight"], ["Rye", "light"], ["Oat", "heavy"]])
    b.on(1, 0.50, 0.60).para("The loaves rise for 1 hour in the cellar and are then set on the shelf by the door.")
    b.on(1, 0.80, 0.82).text("footnote", "1 Weighed with the crust.")
    chunks = section_anything.section(b.d, separate_footnotes=True).chunks(max_chars=90, min_chars=0)
    assert [c.text.startswith("| Loaf1 |") for c in chunks if c.footnotes] == [True]


def test_a_note_without_a_marker_goes_on_the_chunk_with_the_last_row_of_the_table_before_it():
    """Also when that row is numbers alone, which the rules for page numbers would leave out."""
    b = Paged()
    b.on(1, 0.10, 0.13).heading("Counts", 1)
    b.on(1, 0.20, 0.70).table([["Year", "Jars"], *([str(1900 + k), str(k * 3)] for k in range(60))])
    b.on(1, 0.72, 0.74).text("footnote", "Counted at the end of each year.")
    tree = section_anything.section(b.d, separate_footnotes=True)
    chunks = tree.chunks(max_chars=200, min_chars=0)
    assert len(chunks) > 4 and [bool(c.footnotes) for c in chunks] == [False] * (len(chunks) - 1) + [True]
    assert "| 1959 | 177 |" in chunks[-1].text


@pytest.mark.parametrize("overlap", [0, 60])
def test_a_reference_that_stands_in_two_cells_is_listed_with_its_chunk(overlap):
    b = Builder()
    b.heading("1 Where to look", 1)
    b.para("This page says where each job is described. " * 6)
    b.table([["Job", "Where", "Number", "Who"], ["Watering", "see Section", "3", "Ann"], ["Digging", "see Section 2", "", "Ben"]])
    b.para("Ask at the shed when a job is not on the list. " * 6)
    b.heading("2 Digging", 1)
    b.para("Dig one spade deep and turn the soil over once. Leave it for a week before anything is planted in it.")
    b.heading("3 Watering", 1)
    b.para("Water in the evening, two cans for each bed, and more in a dry week. Fill the cans before you leave.")
    tree = section_anything.section(b.d)
    assert [r["text"] for r in tree.references()] == ["Section 3", "Section 2"]
    for c in tree.chunks(max_chars=300, expand_references=5, overlap_chars=overlap):
        expected = [path for row, path in (("| Watering | see Section | 3 |", ["3 Watering"]), ("| Digging | see Section 2 |", ["2 Digging"])) if row in c.text]
        assert [r["heading_path"] for r in c.referenced] == expected


def test_the_last_word_above_a_table_and_the_number_in_its_first_cell_are_no_reference_of_the_chunk():
    """Read as one line, "for each section" and the first cell "3" look like one; only cells are read together."""
    b = Builder()
    b.heading("1 Where to look", 1)
    b.para("Ask at the shed when a job is not on the list. " * 6)
    b.para("The cans that were used last week, for each section")
    b.table([["3", "12 cans"], ["2", "4 cans"]])
    b.para("Ask at the shed when a job is not on the list. " * 6)
    b.heading("2 Digging", 1)
    b.para("Dig one spade deep and turn the soil over once. Leave it for a week before anything is planted in it.")
    b.heading("3 Watering", 1)
    b.para("Water in the evening, two cans for each bed, and more in a dry week. Fill the cans before you leave.")
    chunks = section_anything.section(b.d).chunks(max_chars=300, expand_references=5)
    assert [c.referenced for c in chunks if c.text.endswith("for each section\n\n| 3 | 12 cans |\n| --- | --- |\n| 2 | 4 cans |")] == [[]]


def test_a_reference_in_two_cells_is_listed_where_its_row_is_only_repeated():
    """The row is the last of one chunk and the repeated tail of the next: both hold the reference."""
    b = Builder()
    b.heading("1 Where to look", 1)
    b.table([["Job", "Where", "No"], *([f"Job {k}", "ask Ann", "-"] for k in range(12)), ["Water", "see Section", "2"], *([f"Task {k}", "ask Ben", "-"] for k in range(12))])
    b.heading("2 Watering", 1)
    b.para("Water in the evening, two cans for each bed, and more in a dry week. Fill the cans before you leave.")
    tree = section_anything.section(b.d)
    row, repeated = "| Water | see Section | 2 |", 0
    for cap in range(120, 200, 5):
        for c in tree.chunks(max_chars=cap, overlap_chars=60, min_chars=0, expand_references=3):
            assert [r["heading_path"] for r in c.referenced] == ([["2 Watering"]] if row in c.text else [])
            repeated += row in c.text and "Water see Section 2" not in tree.text[c.start:c.end]
    assert repeated > 3


ODD = ["a|b", "a\\|b", "c:\\dir\\", "|", "||", "\\", "`x|y`", "two\nlines", "  spaced  ", "12", "2024", "-", "re-", "x" * 40, "a\x00b"]


def random_document(rnd: random.Random) -> tuple[Builder, list[str], list[list[str]]]:
    """A document of paragraphs and tables with or without pages, the lines of its text, and each table's printed lines."""
    b = Paged(40) if rnd.random() < 0.5 else Builder()
    page, top, n = 1, 0.15, 0
    lines, printed = ["Part one"], []

    def place(height: float) -> None:
        nonlocal page, top
        if isinstance(b, Paged):
            if top + height > 0.85:
                page, top = page + 1, 0.15
            b.on(page, top, top + height)
            top += height + 0.04

    place(0.03)
    b.heading("Part one", 1)
    for _ in range(rnd.randint(1, 5)):
        if rnd.random() < 0.4:
            text = " ".join(f"p{len(lines)}w{k}" for k in range(rnd.randint(3, 80))) + "."
            place(0.08)
            b.para(text)
            lines.append(text)
            continue
        rows = []
        for _row in range(rnd.randint(2, 14)):
            row = []
            for _cell in range(rnd.choice([2, 3, 5, 9]) if not rows else len(rows[0])):
                n += 1
                x = rnd.random()
                row.append("" if x < 0.3 else rnd.choice(ODD) if x < 0.4 else " ".join(f"c{n}x{k}" for k in range(60 if x > 0.98 else rnd.randint(1, 3))))
            row[0] = row[0] or f"r{n}"
            rows.append(row)
        place(0.2)
        b.table(rows)
        clean = [[" ".join(cell.replace("\x00", "").split()) for cell in row] for row in rows]
        lines += [" ".join(cell for cell in row if cell) for row in clean]
        printed.append(markdown(clean))
    return b, lines, printed


def text_of(chunk: str, rules: set[str]) -> str:
    """The characters of a chunk's text without white space and without what the printing of a table adds."""
    kept = "\n".join(line for line in chunk.split("\n") if line not in rules)
    return re.sub(r"\s", "", re.sub(r"\\([\\|])|\|", lambda m: m[1] or "", kept))


@pytest.mark.parametrize("seed", range(120))
def test_every_chunk_is_its_span_of_the_document_text(seed):
    """For random tables, with rows longer than the cap: a chunk's own text is the document text of its span, white space and
    the printing of the table aside; the spans go forward and miss nothing; rows that fit the limit are whole; no chunk is over the
    cap; and the header row keeps its rule line."""
    rnd = random.Random(seed)
    b, lines, printed = random_document(rnd)
    tree = section_anything.section(b.d)
    assert tree.text == "\n".join(lines)
    bodies = tree.section_bodies()[0] if tree.sections else []
    assert [p.split("\n") for p in bodies if p.startswith("|") and "\n" in p] == (printed if bodies else [])
    whole = "".join(tree.text.split("\n", 1)[1].split())
    rules = {table[1] for table in printed}
    for length, cap in ((len, rnd.randint(25, 150)), (len, rnd.randint(150, 900)), (tokens, rnd.randint(12, 200))):
        for overlap in (0, cap // 5):
            at, end, before = 0, 0, ""
            chunks = tree.chunks(max_chars=cap, min_chars=0, overlap_chars=overlap, length=length)
            for c in chunks:
                assert length(c.text) <= cap
                text, own = text_of(c.text, rules), "".join(tree.text[c.start:c.end].split())
                assert end <= c.start < c.end and own and text.endswith(own) and (overlap or text == own)
                assert tree.text[c.start] == own[0] and tree.text[c.end - 1] == own[-1]
                assert whole.startswith(own, at) and before.endswith(text[:len(text) - len(own)])
                at, end, before = at + len(own), c.end, text
                shown = c.text.split("\n")
                assert shown[0] not in rules
                for table in printed:
                    for row in table[:1] + table[2:]:  # a row that fits the limit is there whole or not at all
                        if length(row) <= cap - overlap:
                            own_words = [w for w in words(row) if w[0] in "cr" and "x" in w]
                            assert not own_words or (row in shown) == (own_words[0] in words(c.text))
                    if table[0] in shown and length(f"{table[0]}\n{table[1]}") <= cap - overlap:
                        assert shown[shown.index(table[0]) + 1] == table[1]
            assert at == len(whole) or not tree.sections
