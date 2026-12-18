"""A Docling document without pages read as blocks: inline groups, layers, titles, contents, no heading.

Each document is the smallest made-up JSON in the shape Docling 2.158's Markdown, HTML or Word reader writes."""

from __future__ import annotations

import pytest

import section_anything
from section_anything import evaluate, possible_misses
from section_anything.docling_input import extraction_from_docling, has_pages, hints_of
from test_docling_no_pages import Builder, outline


def runs(b: Builder, parent: str, *parts: tuple[str, str] | str) -> str:
    """An inline group under `parent` with one run per part: "text" or (label, text)."""
    group = b.group(parent, label="inline")
    for part in parts:
        label, text = part if isinstance(part, tuple) else ("text", part)
        b.text(label, text, group)
    return group


def paragraphs(tree) -> list[str]:
    return [p for body in tree.section_bodies() for p in body]


# 1. Inline groups


def test_a_markdown_heading_with_formatted_runs_is_one_heading():
    """Markdown: a heading with italic, a link or inline code is an empty heading item over an inline group."""
    b = Builder("text/markdown")
    b.title("Kite Building")
    for k, (plain, styled) in enumerate([("1 The ", "frame"), ("2 The ", "sail")], 1):
        head = b.heading("", 1)
        runs(b, head, plain, ("code" if k == 2 else "text", styled))
        b.para(f"Body of part {k}.")
    tree = section_anything.section(b.d)
    assert outline(tree) == [(1, "Kite Building", True), (1, "1 The frame", False), (1, "2 The sail", False)]
    assert tree.section_bodies()[1:] == [["Body of part 1."], ["Body of part 2."]]


def test_a_paragraph_of_runs_is_one_paragraph_and_one_sentence_in_the_chunks():
    b = Builder("application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    b.heading("Pump care", 1)
    runs(b, "#/body", "Check the ", "seal", " and the ", ("code", "pump --status"), " output each month.")
    tree = section_anything.section(b.d)
    assert paragraphs(tree) == ["Check the seal and the pump --status output each month."]
    assert "Check the seal and the pump --status output each month." in tree.chunks()[0].text


def test_a_list_item_of_runs_keeps_its_text_and_its_sub_list():
    b = Builder("text/markdown")
    b.heading("Packing", 1)
    lst = b.group()
    item = b.text("list_item", "", lst, enumerated=True, marker="1.")
    runs(b, item, "Lay the liner with ", "care", ".")
    sub = b.group(item)
    b.item("Smooth the folds.", sub)
    assert paragraphs(section_anything.section(b.d)) == ["Lay the liner with care.", "Smooth the folds."]


def test_an_inline_group_under_a_heading_with_text_is_the_heading_s_first_paragraph():
    """HTML: Docling hangs the paragraphs after a heading under it; the heading keeps its own text."""
    b = Builder("text/html")
    head = b.heading("Using the simmer ring", 1)
    runs(b, head, "Turn the ring ", "slowly", ".")
    tree = section_anything.section(b.d)
    assert outline(tree) == [(1, "Using the simmer ring", False)]
    assert tree.section_bodies() == [["Turn the ring slowly."]]


def test_pictures_empty_link_runs_and_nested_groups_add_nothing_but_their_text():
    """Markdown badges: pictures inside links and runs with no text; a nested inline group joins like a run."""
    b = Builder("text/markdown")
    group = b.group("#/body", label="inline")
    b._add("pictures", {"label": "picture", "prov": [], "captions": []}, group)
    b.text("text", "build", group)
    b.text("text", "", group)
    b.text("text", " ", group)
    inner = b.group(group, label="inline")
    b.text("text", "do", inner)
    b.text("text", "cs", inner)
    b.heading("Setup", 1)
    b.para("Install it.")
    tree = section_anything.section(b.d)
    assert tree.section_bodies()[0] == ["build docs"]  # front matter
    assert "front_matter" in tree.sections[0]["flags"]


def test_an_inline_group_outside_the_body_layer_is_left_out():
    """HTML: Docling puts the text before the first heading in its furniture layer, runs and all."""
    b = Builder("text/html")
    group = b.group("#/body", label="inline")
    b.d["groups"][-1]["content_layer"] = "furniture"
    b.text("text", "An introduction with ", group, layer="furniture")
    b.text("text", "bold", group, layer="furniture")
    b.heading("Trail food", 1)
    b.para("Oats keep well.")
    tree = section_anything.section(b.d)
    assert "introduction" not in tree.text and outline(tree) == [(1, "Trail food", False)]


# 2. Titles and levels


def test_several_titles_are_chapters_with_their_headings_under_them():
    b = Builder("text/markdown")
    for chapter in ("Setup", "Playing"):
        b.title(chapter)
        b.para(f"About {chapter.lower()}.")
        b.heading(f"{chapter} for two", 1)
        b.para("Two players only.")
        b.heading(f"{chapter} example", 2)
        b.para("An example.")
    tree = section_anything.section(b.d)
    assert outline(tree) == [(1, "Setup", False), (2, "Setup for two", False), (3, "Setup example", False),
                             (1, "Playing", False), (2, "Playing for two", False), (3, "Playing example", False)]
    assert tree.sections[2]["heading_path"] == ["Setup", "Setup for two", "Setup example"]


def test_one_title_before_the_headings_stays_the_document_title():
    b = Builder("text/markdown")
    b.title("Pump Manual")
    b.heading("1 Overview", 1)
    b.para("What the pump does.")
    b.heading("1.1 Scope", 2)
    b.para("Garden pumps only.")
    tree = section_anything.section(b.d)
    assert outline(tree) == [(1, "Pump Manual", True), (1, "1 Overview", False), (2, "1.1 Scope", False)]


def test_a_title_after_other_headings_is_a_chapter():
    b = Builder("text/markdown")
    b.heading("Preface", 1)
    b.para("Why this book.")
    b.title("Main Course")
    b.heading("Soups", 1)
    b.para("Lentil soup.")
    b.heading("Cold soups", 2)
    b.para("Tomato soup.")
    tree = section_anything.section(b.d)
    assert outline(tree) == [(2, "Preface", False), (1, "Main Course", False), (2, "Soups", False),
                             (3, "Cold soups", False)]


@pytest.mark.parametrize("bad", ["2", "two", [1], -3, 10**6, True, None])
def test_a_malformed_level_is_read_as_no_level(bad):
    b = Builder()
    b.heading("Shorelines", 1)
    b.para("Reeds grow here.")
    b.heading("Sandy banks", 2)
    b.d["texts"][-1]["level"] = bad
    b.para("Sand drains fast.")
    tree = section_anything.section(b.d)
    assert [t for _l, t, _d in outline(tree)] == ["Shorelines", "Sandy banks"]


def test_two_headings_in_a_row_stay_two_sections():
    b = Builder("text/html")
    for dish in ("Lentil soup", "Tomato soup"):
        b.heading(dish, 1)
        b.heading("Ingredients", 1)
        b.para("Water and salt.")
    assert [t for _l, t, _d in outline(section_anything.section(b.d))] == [
        "Lentil soup", "Ingredients", "Tomato soup", "Ingredients"]


# 3. Contents lists


@pytest.mark.parametrize("entries_as", ["text", "list_item"])
def test_a_contents_list_does_not_take_the_headings_after_it(entries_as):
    b = Builder()
    b.title("Bicycle Care")
    b.heading("Contents", 1)
    lst = b.group() if entries_as == "list_item" else "#/body"
    for entry in ("1 Cleaning", "1.1 Chain", "2 Tyres", "3 Brakes"):
        b.text(entries_as, entry, lst, **({"enumerated": False, "marker": "-"} if entries_as == "list_item" else {}))
    b.heading("1 Cleaning", 1)
    b.heading("1.1 Chain", 2)
    b.para("Oil the chain after wet rides.")
    b.heading("2 Tyres", 1)
    b.para("Check the pressure weekly.")
    b.heading("3 Brakes", 1)
    b.para("Replace worn pads.")
    tree = section_anything.section(b.d)
    assert [t for _l, t, _d in outline(tree)] == ["Bicycle Care", "1 Cleaning", "1.1 Chain", "2 Tyres", "3 Brakes"]
    assert tree.section_bodies()[0] == ["Contents", "1 Cleaning", "1.1 Chain", "2 Tyres", "3 Brakes"]


# 4. No heading, text before the first heading


def test_a_document_without_any_heading_is_one_untitled_section_with_a_warning():
    b = Builder("text/markdown")  # Docling reads a plain-text file with its Markdown reader: every line is text
    for line in ("Seed starting checklist", "Fill trays with compost.", "Sowing", "Press two seeds into each cell."):
        b.para(line)
    tree = section_anything.section(b.d)
    assert outline(tree) == [(0, "", False)]
    assert tree.section_bodies() == [["Seed starting checklist", "Fill trays with compost.", "Sowing",
                                      "Press two seeds into each cell."]]
    assert tree.chunks() and "Sowing" in tree.chunks()[0].text
    assert "Sowing" in tree.to_markdown(body=True)
    assert any("no heading was found" in w for w in tree.warnings)


def test_short_text_before_the_first_heading_is_front_matter_without_pages():
    b = Builder()
    b.para("A short opening line.")
    b.heading("Notes on the garden shed", 1)
    b.para("The shed roof needs new felt.")
    tree = section_anything.section(b.d)
    assert outline(tree) == [(0, "", False), (1, "Notes on the garden shed", False)]
    assert tree.section_bodies() == [["A short opening line."], ["The shed roof needs new felt."]]
    assert not any("no heading was found" in w for w in tree.warnings)


# 5. Layers and notes


def test_text_outside_the_body_layer_is_not_in_the_text_at_all_and_an_item_s_own_layer_decides():
    """An item of the body tree is read when its own layer is body, whatever the layer of the group above it; the
    furniture tree is never read."""
    b = Builder()
    b.text("title", "Page title of the file", layer="furniture")  # an HTML page's title
    b.heading("Rules of the club", 1)
    b.para("Members sign in at the desk.")
    head = b.group(label="section")
    b.d["groups"][-1]["content_layer"] = "furniture"
    b.text("text", "Guests sign the visitors' book.", head)  # its group is furniture, the item itself says body
    b.text("text", "Club handbook, draft", head, layer="furniture")  # a Word header
    b.text("text", "Hidden reviewer remark", layer="invisible")
    b.text("text", "A comment left in the margin", layer="notes")
    b.text("page_footer", "Printed for the notice board", "#/furniture", layer="furniture")
    tree = section_anything.section(b.d)
    assert outline(tree) == [(1, "Rules of the club", False)]
    for t in ("Page title of the file", "Club handbook, draft", "Hidden reviewer remark", "A comment left in the",
              "Printed for the notice board"):
        assert t not in tree.text and t not in tree.to_markdown(body=True)
        assert all(t not in c.text for c in tree.chunks())
    assert tree.section_bodies() == [["Members sign in at the desk.", "Guests sign the visitors' book."]]
    assert tree.to_dict(text=True)["sections"][-1]["text"].endswith("Guests sign the visitors' book.")


def test_a_body_paragraph_under_an_invisible_heading_is_read_and_the_heading_is_not():
    """Word: Docling hangs visible paragraphs, list items and tables under a hidden heading or Title."""
    b = Builder("application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    hidden = b.text("title", "Draft title", layer="invisible")
    b.heading("Setup", 1, hidden)
    b.para("Fill the tank with clean water.", hidden)
    old = b.text("section_header", "Old notes", hidden, layer="invisible", level=1)
    b.para("Check the seal before each use.", old)
    lst = b.group(old)
    b.item("Spare washer", lst)
    b.table([["Part", "Size"], ["Seal", "20 mm"]], old)
    tree = section_anything.section(b.d)  # a hidden Title no longer leaves the document without text
    assert outline(tree) == [(1, "Setup", False)]
    assert tree.section_bodies() == [["Fill the tank with clean water.", "Check the seal before each use.",
                                      "Spare washer", "Part Size Seal 20 mm"]]
    assert "Draft title" not in tree.text and "Old notes" not in tree.text


def test_word_notes_outside_the_body_are_left_out_and_counted():
    """Word: Docling puts footnotes and endnotes after the body in its furniture layer, without their numbers."""
    b = Builder("application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    for k, place in enumerate(("Start", "Lookout", "Return"), 1):
        b.heading(f"{k} {place}", 1)
        b.para(f"Walk to the {place.lower()}.")
    for note in ("The lot fills early.", "The lookout has a bench."):
        b.text("footnote", note, layer="furniture")
    tree = section_anything.section(b.d, separate_footnotes=True)
    assert all(not s.get("footnotes") for s in tree.sections)
    assert "bench" not in tree.text and tree.to_dict(text=True)["sections"][-1]["text"].endswith("return.")
    assert any(w.startswith("2 footnotes or endnotes") for w in tree.warnings)


def test_a_note_in_the_body_layer_is_still_placed_by_its_marker():
    b = Builder()
    b.heading("1 Scope", 1)
    b.para("The roof leaks in one corner.3")
    b.heading("2 Tools", 1)
    b.para("A ladder and a hammer.")
    b.text("footnote", "3 Only after heavy rain.")
    tree = section_anything.section(b.d, separate_footnotes=True)
    assert [(n["text"], n["page"], n["found_by"]) for n in tree.sections[0]["footnotes"]] == [
        ("3 Only after heavy rain.", None, "marker")]


# 6. Possible misses, evaluate, time


def test_possible_misses_keep_more_entries_for_a_longer_document(monkeypatch):
    b = Builder()
    b.heading("Notes", 1)
    for k in range(200):
        b.para(f"Paragraph {k} " + "of running text about the garden pond and its pump " * 10)
    ext = extraction_from_docling(b.d)
    fake = [{"page": 1, "text": f"line {k}", "f": {**dict.fromkeys(possible_misses.EVIDENCE, 0.0), "bold": 1.0}}
            for k in range(30)]
    monkeypatch.setattr(possible_misses, "features", lambda *a, **k: fake)
    monkeypatch.setattr(possible_misses, "_score", lambda f: 0.5)
    kept = possible_misses.possible_misses([], ext)
    assert len(kept) == max(3, len(ext.text) // possible_misses.CHARS_PER_PAGE // possible_misses.PAGES_PER_ENTRY) > 3


def test_evaluate_score_matches_by_title_without_pages():
    b = Builder()
    b.heading("Notes", 1)
    b.para("A line.")
    tree = section_anything.section(b.d)
    for page in (1, None):
        got = evaluate.score([{"title": "Notes", "level": 1, "page": page}], tree.sections)
        assert got["recall"] == 1.0


def test_bookmarks_are_matched_on_their_own_line_only(monkeypatch):
    """Without pages every section is on one internal page: a bookmark from Docling's level is compared with the
    section on its own line, not with every section (time that grew with the square of the headings)."""
    from section_anything import outline_check

    b = Builder()
    for k in range(200):
        b.heading(f"Rule {k}", 1 if k % 5 == 0 else 2)
        b.para(f"Move piece {k}.")
    tree = section_anything.section(b.d)
    assert len(tree.sections) == 200 and hints_of(tree.extraction).no_pages
    calls = []
    real = outline_check._similarity
    monkeypatch.setattr(outline_check, "_similarity", lambda a, c: calls.append(1) or real(a, c))
    body = [s for s in tree.resolved if "front_matter" not in s["flags"]]
    matched = outline_check.match_bookmarks(body, tree.extraction)
    assert len(matched) == 200 and len(calls) == 200  # one comparison per bookmark: its own line's section
    assert all(body[k]["title"] == bm.title for k, bm in matched.items())
    # Free's sections are Docling's own headings: the outline check drops none of them, and so compares none.
    calls.clear()
    assert outline_check.demote_unlisted_headings(body, tree.extraction, strict=False).sections == body and not calls


def test_a_table_cell_with_formatting_is_read_once_in_its_row():
    """Markdown and HTML: a cell with bold, a link or code is a group under the table that the cell refers to."""
    b = Builder("text/markdown")
    b.heading("Tool wall", 1)
    table = b.table([["Tool", "Where"], ["Pump", "hook 3"]])
    cell = b.group(table, label="unspecified")
    runs(b, cell, "hook ", "3")
    b.d["tables"][-1]["data"]["table_cells"][3]["ref"] = {"$ref": cell}
    b.para("After the table.")
    assert section_anything.section(b.d).section_bodies() == [["Tool Where Pump hook 3", "After the table."]]


# 7. Levels, labels and the heading rule: the sections are Docling's headings, no more, no fewer


WORD = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def names(tree) -> list[str]:
    return [t for lv, t, _d in outline(tree) if lv]


def test_levels_start_at_1_without_a_title():
    b = Builder("text/html")
    for text, level in (("Seeds", 2), ("Sowing", 3), ("Watering", 3), ("Harvest", 2)):
        b.heading(text, level)
        b.para(f"About {text.lower()}.")
    tree = section_anything.section(b.d)
    assert outline(tree) == [(1, "Seeds", False), (2, "Sowing", False), (2, "Watering", False), (1, "Harvest", False)]


def test_a_body_label_line_is_not_a_heading_s_label():
    b = Builder("text/markdown")
    b.heading("Basics", 1)
    lst = b.group()
    b.item("Part 2.", lst)
    b.heading("Tools", 1)
    b.para("A spade and a rake.")
    tree = section_anything.section(b.d)
    assert names(tree) == ["Basics", "Tools"]
    assert tree.section_bodies()[0] == ["Part 2."]


@pytest.mark.parametrize("source", ["md", "html", "docx"])
def test_a_chapter_label_and_its_title_as_two_headings_are_two_sections(source):
    """Two Docling headings are never joined, whatever the reader."""
    b = Builder({"md": "text/markdown", "html": "text/html", "docx": WORD}[source])
    b.title("Walking Guide")
    b.para("Three walks near the village.")
    for n, walk in enumerate(("The lake path", "The hill path"), 1):
        b.heading(f"Chapter {n}", 1)
        b.heading(walk, 1)
        b.para(f"Start at gate {n}.")
    tree = section_anything.section(b.d)
    assert names(tree) == ["Walking Guide", "Chapter 1", "The lake path", "Chapter 2", "The hill path"]


@pytest.mark.parametrize("first", ["Go", "UI", "🫖"])
def test_a_heading_of_one_or_two_characters_does_not_take_the_next_heading(first):
    """Each Docling heading is placed on its own line only."""
    b = Builder("text/markdown")
    b.title("Lamp Notes")
    b.heading(first, 1)
    b.heading("Brewing up", 1)
    b.para("Warm the pot first.")
    b.heading("Up", 2)
    b.para("Lift the lid.")
    tree = section_anything.section(b.d)
    assert names(tree) == ["Lamp Notes", first, "Brewing up", "Up"]
    assert tree.section_bodies()[-2:] == [["Warm the pot first."], ["Lift the lid."]]


@pytest.mark.parametrize("head", ["EXAMPLE", "Example:", "Table 1: Pump sizes", "\u201cOpen the valve"])
def test_no_rule_of_the_free_mode_drops_a_docling_heading(head):
    """Callout labels repeated in capitals, run-in labels, caption-like headings and a heading that
    opens a quotation are sections when Docling labels them as headings."""
    b = Builder("text/markdown")
    b.title("Pump Manual")
    for k in range(4):
        b.heading(f"Step {k + 1}", 1)
        b.para(f"Turn the dial to {k + 1}.")
        b.heading(head, 1)
        b.para("Watch the gauge.")
    tree = section_anything.section(b.d)
    assert names(tree).count(head.rstrip()) == 4 and len(names(tree)) == 9


def test_contents_entries_that_docling_labels_as_headings_are_sections_and_the_contents_heading_is_not():
    """A web page whose contents list is a run of headings; a heading "Contents" over a paragraph is a
    section like any other."""
    b = Builder("text/html")
    b.title("River Rules")
    b.heading("Contents", 1)
    for entry in ("Setup", "Turns"):
        b.heading(entry, 2)
    for k in range(32):
        b.para(f"Paragraph {k} of the introduction.")
    for entry in ("Setup", "Turns"):
        b.heading(entry, 1)
        b.para(f"How {entry.lower()} work.")
    b.heading("Contents", 1)
    b.para("The box holds a board and forty tiles.")
    tree = section_anything.section(b.d)
    assert names(tree) == ["River Rules", "Setup", "Turns", "Setup", "Turns", "Contents"]


def test_a_printed_contents_list_makes_no_section_without_pages():
    """A Markdown file without heading marks whose contents list gives page numbers."""
    b = Builder("text/markdown")
    b.para("Contents")
    for n, part in enumerate(("Weighing", "Mixing", "Baking", "Cooling"), 1):
        b.para(f"Chapter {n} {part} .......... {n * 3}")
    for n, part in enumerate(("Weighing", "Mixing", "Baking", "Cooling"), 1):
        b.para(f"Chapter {n}")
        b.para(part)
        b.para(f"Notes on {part.lower()} the dough.")
    tree = section_anything.section(b.d)
    assert outline(tree) == [(0, "", False)]
    assert any(w.startswith("no heading was found") for w in tree.warnings)


def test_a_contents_heading_is_not_moved_to_a_later_line_with_its_text():
    """A contents list's own heading is left out; it does not land on a sidebar line that repeats it."""
    b = Builder("text/html")
    b.title("Repairs")
    b.heading("Contents", 1)
    lst = b.group()
    for entry in ("Club links", "Tools"):
        b.item(entry, lst)
    b.heading("Club links", 1)
    side = b.group()
    b.item("Contents", side)
    b.item("Home", side)
    b.heading("Tools", 2)
    b.para("A spanner set.")
    tree = section_anything.section(b.d)
    assert names(tree) == ["Repairs", "Club links", "Tools"]
    assert "Contents" in tree.section_bodies()[names(tree).index("Club links")]


def test_no_line_end_hyphen_is_undone_without_pages():
    """Table rows "re-" and "placed yearly" stay two words in the paragraph of the table."""
    b = Builder("text/markdown")
    b.heading("Care", 1)
    b.table([["Part", "Note"], ["Seal", "must be re-"], ["placed yearly", "check it"]])
    tree = section_anything.section(b.d)
    body = tree.section_bodies()[0][0]
    assert "re- placed" in body and "replaced" not in body and "replaced" not in tree.to_markdown(body=True)


def cell_group(b: Builder, table: str, row: int, col: int, text: str = "") -> str:
    """A group under `table` that the cell (row, col) refers to; the cell's own text set to `text`."""
    group = b.group(table, label="unspecified")
    for cell in b.d["tables"][int(table.rsplit("/", 1)[1])]["data"]["table_cells"]:
        if (cell["start_row_offset_idx"], cell["start_col_offset_idx"]) == (row, col):
            cell["ref"] = {"$ref": group}
            cell["text"] = text
    return group


def test_a_table_cell_is_read_from_its_group_when_its_text_is_blank_or_it_holds_a_table():
    """Such a cell prints empty in its row and its group's blocks follow that row."""
    b = Builder(WORD)
    b.heading("Seed beds", 1)
    table = b.table([["Bed", "Plan"], ["North", "x"], ["South", "Beans"]])
    inner = cell_group(b, table, 1, 1, "Leeks Onions")
    b.table([["Leeks", "Onions"]], inner)
    blank = cell_group(b, table, 2, 1)
    b.para("Beans along the fence", blank)
    b.heading("Paths", 1)
    tree = section_anything.section(b.d)
    assert tree.section_bodies()[0] == ["Bed Plan North", "Leeks Onions", "South", "Beans along the fence"]
    assert tree.text.count("Leeks") == 1


def test_a_heading_inside_a_table_cell_is_a_section():
    """A layout table that holds the headings of a page."""
    b = Builder(WORD)
    table = b.table([["", ""]])
    left = cell_group(b, table, 0, 0)
    b.heading("Skills", 1, left)
    b.para("Knots and splices.", left)
    right = cell_group(b, table, 0, 1)
    b.heading("Tools", 1, right)
    b.para("A marlinspike.", right)
    tree = section_anything.section(b.d)
    assert names(tree) == ["Skills", "Tools"]
    assert tree.section_bodies() == [["Knots and splices."], ["A marlinspike."]]
    assert not any("no heading was found" in w for w in tree.warnings)


def test_a_later_word_title_is_a_section_at_level_1_and_no_chapter():
    """The chapters rule does not apply to a Word file."""
    b = Builder(WORD)
    b.title("Mill Guide")
    b.heading("Opening times", 1)
    b.para("Daily from ten.")
    b.title("Inside the Mill")
    b.heading("The wheel room", 1)
    b.heading("Gears", 2)
    b.para("Oak teeth.")
    tree = section_anything.section(b.d)
    assert outline(tree) == [(1, "Mill Guide", False), (1, "Opening times", False), (1, "Inside the Mill", False),
                             (1, "The wheel room", False), (2, "Gears", False)]
    md = Builder("text/markdown")
    md.d = {**b.d, "origin": {"mimetype": "text/markdown", "binary_hash": 1, "filename": "made-up"}}
    assert [lv for lv, _t, _d in outline(section_anything.section(md.d))] == [1, 2, 1, 2, 3]


# 8. Chunks, Markdown and warnings


def test_front_matter_and_the_document_title_keep_their_chunks_to_themselves():
    """No chunk holds the made-up words "Front matter", and a title does not take the next section."""
    b = Builder("text/markdown")
    b.para("Bring an apron.")
    b.heading("Contact", 1)
    b.para("Ask at the desk.")
    tree = section_anything.section(b.d)
    assert [(c.text, c.heading_path) for c in tree.chunks()] == [
        ("Bring an apron.", []), ("Ask at the desk.", ["Contact"])]
    t = Builder("text/markdown")
    t.title("Pump Book")
    t.heading("Chapter 2", 1)
    t.heading("Cleaning the filter", 2)
    t.para("Rinse it under the tap.")
    chunks = section_anything.section(t.d).chunks()
    assert not any("Pump Book" in c.text and "Chapter 2" in c.text for c in chunks)
    assert [c.heading_path for c in chunks if "Chapter 2" in c.text.split("\n")][0][-1] == "Chapter 2"


def test_a_body_line_that_reads_as_a_markdown_heading_is_escaped():
    """A shell comment from a code block does not become a heading of the Markdown."""
    b = Builder("text/markdown")
    b.heading("Notes", 1)
    b.text("code", "# step one\nrun it")
    tree = section_anything.section(b.d)
    md = tree.to_markdown(body=True)
    assert "\n\\# step one run it\n" in md
    assert [ln for ln in md.split("\n") if ln.startswith("#")] == ["## Notes"]


def test_the_runs_of_an_inline_group_are_read_by_their_own_layer():
    """A hidden run inside a visible group is left out; a visible run inside a hidden group is read."""
    b = Builder()
    b.heading("Filling", 1)
    group = runs(b, "#/body", "Fill the kettle with ", "cold water only.")
    b.text("text", " old draft remark", group, layer="invisible")
    b.heading("Boiling", 1)
    hidden = runs(b, "#/body", "Wait for the click ", "before you pour the water.")
    b.d["groups"][-1]["content_layer"] = "invisible"
    tree = section_anything.section(b.d)
    assert tree.section_bodies() == [["Fill the kettle with cold water only."],
                                     ["Wait for the click before you pour the water."]]
    assert "old draft remark" not in tree.text
    assert hidden


def test_warnings_count_in_the_singular_and_with_a_thousands_comma():
    """One word before the first heading; 1,200 notes, one of them stored as two runs."""
    b = Builder("text/html")
    b.text("text", "Menu", layer="furniture")
    b.heading("Trail food", 1)
    b.para("Oats keep well.")
    assert section_anything.section(b.d).warnings[1:] == [
        "1 word before the first heading is outside Docling's body layer (its HTML reader sets such text apart by "
        "default, option infer_furniture) and is left out"]
    w = Builder(WORD)
    w.heading("Walks", 1)
    w.para("Walk to the lake.")
    note = w.group("#/furniture", label="inline")
    w.d["groups"][-1]["content_layer"] = "furniture"
    w.text("footnote", "The lot ", note, layer="furniture")
    w.text("footnote", "fills early.", note, layer="furniture")
    for k in range(1199):
        w.text("footnote", f"Note {k}.", "#/furniture", layer="furniture")
    assert section_anything.section(w.d).warnings[1:] == [
        "1,200 footnotes or endnotes that Docling keeps outside the document's body, without their markers, are left "
        "out (separate_footnotes cannot place them)"]
    one = Builder(WORD)
    one.heading("Walks", 1)
    one.para("Walk to the lake.")
    one.text("footnote", "The lot fills early.", "#/furniture", layer="furniture")
    assert section_anything.section(one.d).warnings[1:] == [
        "1 footnote or endnote that Docling keeps outside the document's body, without its marker, is left out "
        "(separate_footnotes cannot place it)"]


@pytest.mark.parametrize("mimetype", ["text/html", WORD, "text/markdown", "text/asciidoc", None])
def test_words_before_the_first_heading_are_counted_only_for_a_web_page(mimetype):
    """Docling's HTML reader sets the text before the first heading apart; a Word header group, an
    AsciiDoc comment or a JSON without an origin gives no such warning."""
    b = Builder(mimetype)
    b.text("text", "Site name and menu", layer="furniture")
    b.text("text", "Home About Contact", layer="furniture")
    b.heading("Trail food", 1)
    b.para("Oats keep well.")
    tree = section_anything.section(b.d)
    words = [w for w in tree.warnings if "before the first heading" in w]
    assert words == ([
        "7 words before the first heading are outside Docling's body layer (its HTML reader sets such text apart by "
        "default, option infer_furniture) and are left out"] if mimetype == "text/html" else [])


def test_a_web_page_without_a_heading_gets_only_the_no_heading_warning():
    """A page with a footer outside the body layer and no heading."""
    b = Builder("text/html")
    b.para("Pick the beans when they snap.")
    b.text("text", "Written in the shed.", layer="furniture")
    tree = section_anything.section(b.d)
    assert outline(tree) == [(0, "", False)]
    assert tree.warnings[1:] == [
        "no heading was found in this Docling document (as in a plain-text file, a web page without heading tags, or a "
        "Word file whose headings are bold paragraphs without heading styles): all of its text is one front-matter "
        "section"]


# 9. With pages nothing changes


def with_pages(d: dict) -> dict:
    """The same document with page provenance: every text item and table on page 1, one box under the other in
    reading order (a run of an inline group is a line of its own, as a PDF's Docling items are)."""
    import copy

    d = copy.deepcopy(d)
    d["pages"] = {"1": {"size": {"width": 612.0, "height": 792.0}, "page_no": 1}}
    order: list[dict] = []
    stack = [c["$ref"] for c in reversed(d["body"]["children"])]
    while stack:
        _, kind, idx = stack.pop().split("/")
        item = d[kind][int(idx)]
        if kind in ("texts", "tables"):
            order.append(item)
        stack.extend(c["$ref"] for c in reversed(item.get("children") or []))
    for k, item in enumerate(order):
        top = 760.0 - 18.0 * k
        item["prov"] = [{"page_no": 1, "bbox": {"l": 72.0, "t": top, "r": 400.0, "b": top - 14.0,
                                                 "coord_origin": "BOTTOMLEFT"},
                         "charspan": [0, len(item.get("text") or "")]}]
    return d


def _inline_heading_doc() -> dict:
    b = Builder("text/markdown")
    b.title("Kite Building")
    head = b.heading("", 1)
    runs(b, head, "1 The ", ("code", "frame"))
    b.para("Body of part 1.")
    b.heading("2 The sail", 1)
    b.para("Body of part 2.")
    return b.d


def _titles_doc() -> dict:
    b = Builder("text/markdown")
    for chapter in ("Setup", "Playing"):
        b.title(chapter)
        b.para(f"About {chapter.lower()}.")
        b.heading(f"{chapter} for two", 1)
        b.para("Two players only.")
        b.heading(f"{chapter} example", 2)
        b.para("An example.")
    return b.d


def _contents_doc() -> dict:
    b = Builder()
    b.title("Bicycle Care")
    b.heading("Contents", 1)
    for entry in ("1 Cleaning", "1.1 Chain", "2 Tyres", "3 Brakes"):
        b.para(entry)
    b.heading("1 Cleaning", 1)
    b.heading("1.1 Chain", 2)
    b.para("Oil the chain after wet rides.")
    b.heading("2 Tyres", 1)
    b.para("Check the pressure weekly.")
    b.heading("3 Brakes", 1)
    b.para("Replace worn pads.")
    return b.d


def _label_doc() -> dict:
    b = Builder("text/markdown")
    b.heading("Basics", 1)
    lst = b.group()
    b.item("Part 2.", lst)
    b.heading("Tools", 1)
    b.para("A spade and a rake.")
    return b.d


# The outlines release 0.1.21 gives for these documents with pages: written down from its output, so that no
# change made for documents without pages reaches a document with pages.
PAGED_OUTLINES = {
    "inline heading": [(1, "", "Kite Building", 1, ["doc_title"]), (1, "2", "The sail", 1, [])],
    "titles": [(1, "", "Setup", 1, []), (1, "", "Setup for two", 1, []), (2, "", "Setup example", 1, []),
               (1, "", "Playing", 1, []), (1, "", "Playing for two", 1, []), (2, "", "Playing example", 1, [])],
    "contents": [(1, "", "Bicycle Care", 1, ["doc_title"]), (1, "2", "Tyres", 1, []), (1, "3", "Brakes", 1, [])],
    "label": [(1, "", "Basics", 1, ["doc_title"]), (2, "Part 2.", "Tools", 1, [])],
}


@pytest.mark.parametrize("name, make", [("inline heading", _inline_heading_doc), ("titles", _titles_doc),
                                        ("contents", _contents_doc), ("label", _label_doc)])
def test_with_pages_the_same_documents_come_out_as_before(name, make):
    tree = section_anything.section(with_pages(make()))
    assert has_pages(tree.extraction)
    assert [(s["level"], s["number"], s["title"], s["page_start"], list(s["flags"])) for s in tree.sections] == (
        PAGED_OUTLINES[name])
    assert not any("no heading was found" in w or "no page numbers" in w for w in tree.warnings)
