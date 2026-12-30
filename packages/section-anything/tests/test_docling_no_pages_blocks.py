"""A Docling document without pages read as blocks: inline groups, layers, titles, contents, no heading.

Each document is the smallest made-up JSON in the shape Docling 2.158's Markdown, HTML or Word reader writes."""

from __future__ import annotations

import hashlib
import json
import logging

import pytest

import section_anything
from section_anything import evaluate, possible_misses
from section_anything.docling_input import extraction_from_docling, has_pages, hints_of

from conftest import without_labels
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


# A contents list's own heading: decided by what is under the heading, never by its title alone


def _orchard(head: str, entries: list[str], entries_as: str = "list_item") -> Builder:
    """A title, a line of text, a heading `head` over `entries`, then the sections Planting, Pruning, Feeding."""
    b = Builder("text/markdown")
    b.title("Orchard Notes")
    b.para("Notes kept through one year.")
    b.heading(head, 1)
    lst = b.group() if entries_as == "list_item" else "#/body"
    for entry in entries:
        if entries_as == "list_item":
            b.item(entry, lst)
        else:
            b.para(entry, lst)
    for part in ("Planting", "Pruning", "Feeding"):
        b.heading(part, 1)
        b.para(f"Notes on {part.lower()} the young trees.")
    return b


@pytest.mark.parametrize("head, entries, entries_as", [
    ("Contents", ["Planting"], "list_item"),  # one entry
    ("Contents", ["Planting:", "Pruning:", "Feeding:"], "list_item"),  # entries that end in a colon
    ("Contents", ["Planting", "Pruning the young trees in their first three winters so that the branches grow out "
                  "wide, strong and open to the light", "Feeding"], "list_item"),  # an entry over 16 words
    ("Contents", ["1 Planting", "2 Pruning", "3 Feeding"], "list_item"),  # numbered entries
    ("Table of Contents", ["Planting ........ 2", "Pruning ........ 5", "Feeding ........ 9"], "text"),
    ("Contents¶", ["Planting", "Pruning", "Feeding"], "list_item"),  # a web heading's permalink sign
    ("Contents:", ["Planting", "Pruning"], "text"),
])
def test_a_heading_over_a_list_that_names_the_document_s_headings_is_a_contents_list_s_own(head, entries, entries_as):
    tree = section_anything.section(_orchard(head, entries, entries_as).d)
    assert names(tree) == ["Orchard Notes", "Planting", "Pruning", "Feeding"]
    assert tree.section_bodies()[0] == ["Notes kept through one year.", head, *entries]


def test_contents_entries_with_leaders_name_headings_that_have_a_label_line():
    """'Chapter 1 Planting ..... 2' names the heading 'Planting' that Docling gives under a heading 'Chapter 1'."""
    b = Builder("text/markdown")
    b.title("Orchard Notes")
    b.heading("Contents", 1)
    for n, part in enumerate(("Planting", "Pruning"), 1):
        b.para(f"Chapter {n} {part} ..... {n * 4}")
    for n, part in enumerate(("Planting", "Pruning"), 1):
        b.heading(f"Chapter {n}", 1)
        b.heading(part, 1)
        b.para(f"Notes on {part.lower()}.")
    tree = section_anything.section(b.d)
    assert names(tree) == ["Orchard Notes", "Chapter 1", "Planting", "Chapter 2", "Pruning"]
    assert tree.section_bodies()[0] == ["Contents", "Chapter 1 Planting ..... 4", "Chapter 2 Pruning ..... 8"]


def test_contents_entries_that_are_docling_headings_stay_sections():
    """A web page whose contents list is a run of headings without bodies: they stay sections, the contents heading
    is no section."""
    b = Builder("text/html")
    b.title("Orchard Notes")
    b.heading("Contents", 1)
    for part in ("Planting", "Pruning"):
        b.heading(part, 2)
    for part in ("Planting", "Pruning"):
        b.heading(part, 1)
        b.para(f"Notes on {part.lower()}.")
    tree = section_anything.section(b.d)
    assert names(tree) == ["Orchard Notes", "Planting", "Pruning", "Planting", "Pruning"]
    assert tree.section_bodies()[0] == ["Contents"]


def _sprouts(entries: list[str], entries_as: str) -> Builder:
    b = Builder("text/markdown")
    b.title("Sprouting Jar")
    b.heading("Contents", 1)
    lst = b.group() if entries_as == "list_item" else "#/body"
    for entry in entries:
        if entries_as == "list_item":
            b.item(entry, lst)
        else:
            b.para(entry, lst)
    for n, part in enumerate(("Rinsing", "Soaking"), 1):
        b.heading(part, 1)
        b.para(f"Step {n} of the jar.")
    return b


@pytest.mark.parametrize("entries, entries_as, contents", [
    (["Chapter 1 Rinsing", "Chapter 2 Soaking"], "list_item", True),  # a label before the heading's words
    (["a) Rinsing", "b) Soaking"], "list_item", True),
    (["Part I: Rinsing", "Part II: Soaking"], "text", True),
    (["Rinsing ..... 1", "Soaking ..... 2"], "text", True),  # leaders and a page number
    (["Rinsing ..... ix", "Soaking ..... xii"], "text", True),  # leaders and a roman page number
    (["Rinsing\t4", "Soaking\t9"], "text", True),  # a page number after a tab
    (["Rinsing  4", "Soaking  9"], "text", True),  # or after two spaces
    (["Rinsing", "Soaking"], "text", True),  # plain lines equal to the headings
    (["Rinsing the jars", "Soaking the seeds"], "list_item", False),  # items that only hold a heading's word
    (["Rinsing the jars ..... 1", "Soaking the seeds ..... 2"], "text", False),
    (["Rinsing 4", "Soaking 9"], "text", False),  # one space: the number is part of the line
    (["Rinsing the jars", "Soaking the seeds"], "text", False),
])
def test_an_entry_names_a_heading_only_by_equal_words(entries, entries_as, contents):
    """An entry names a heading when its words, without leaders and what follows them, a closing page number after a
    tab or two spaces, and a leading number or label, are the heading's words; nothing is matched by containment."""
    tree = section_anything.section(_sprouts(entries, entries_as).d)
    assert names(tree) == ["Sprouting Jar", *([] if contents else ["Contents"]), "Rinsing", "Soaking"]


def _jar(head: str, lines: list[str], entries_as: str = "text") -> Builder:
    b = Builder("text/markdown")
    b.title("Salt Tin")
    b.heading(head, 1)
    lst = b.group() if entries_as == "list_item" else "#/body"
    for line in lines:
        b.text(entries_as, line, lst, **({"enumerated": False, "marker": "-"} if entries_as == "list_item" else {}))
    for part in ("Salt", "Mint"):
        b.heading(part, 1)
        b.para(f"Keep the {part.lower()} dry.")
    return b


@pytest.mark.parametrize("lines, entries_as", [
    (["The tin holds salt for the kitchen in pots of size 9"], "text"),  # prose that ends in a number
    (["The tin holds salt... and a small spoon"], "text"),  # prose with "..."
    (["two cups of salt", "one cup of dried mint", "a spoon"], "list_item"),  # items that only hold a heading's word
    (["a bag of salt that keeps the herbs in the tin dry through the wet months of the year",
      "a pack of mint seed for the window box by the back door of the kitchen"], "list_item"),
])
def test_a_contents_heading_over_lines_that_only_mention_headings_is_a_section(lines, entries_as):
    tree = section_anything.section(_jar("Contents", lines, entries_as).d)
    assert names(tree) == ["Salt Tin", "Contents", "Salt", "Mint"]


def test_an_entry_equal_only_to_the_document_title_names_no_later_heading():
    b = Builder("text/markdown")
    b.title("Herb Pots")
    b.heading("Contents", 1)
    lst = b.group()
    b.item("Herb pots", lst)
    b.para("Pots for a sunny sill, with saucers and a bag of compost to fill them.")
    b.heading("Watering", 1)
    b.para("Water from below.")
    tree = section_anything.section(b.d)
    assert names(tree) == ["Herb Pots", "Contents", "Watering"]


def test_contents_with_a_full_stop_is_a_contents_title():
    tree = section_anything.section(_jar("Contents.", ["Salt", "Mint"]).d)
    assert names(tree) == ["Salt Tin", "Salt", "Mint"]


def _link_items(b: Builder, parent: str, texts: list[str]) -> None:
    for text in texts:
        item = b.text("list_item", "", parent, enumerated=False, marker="-")
        runs(b, item, ("text", text))
        b.d["texts"][-1]["hyperlink"] = "#" + text.lower().replace(" ", "-")


@pytest.mark.parametrize("mimetype", ["text/markdown", "text/html"])
def test_a_readme_contents_list_over_parts_that_open_with_a_sub_heading_is_left_out(mimetype):
    """A short list of links, then the first part opens straight with a sub-heading."""
    b = Builder(mimetype)
    b.title("Seed Sprouter")
    b.heading("Table of Contents", 1)
    _link_items(b, b.group(), ["Setting up", "Daily care"])
    b.heading("Setting up", 1)
    b.heading("From the box", 2)
    b.para("Lift the trays out.")
    b.heading("Daily care", 1)
    b.para("Rinse twice a day.")
    tree = section_anything.section(b.d)
    assert names(tree) == ["Seed Sprouter", "Setting up", "From the box", "Daily care"]
    assert tree.section_bodies()[0] == ["Table of Contents", "Setting up", "Daily care"]


def test_a_nested_contents_list_over_parts_that_open_with_sub_headings_is_left_out():
    b = Builder("text/markdown")
    b.title("Bee Notes")
    b.heading("Contents", 1)
    top = b.group()
    one = b.item("Part one", top)
    sub = b.group(one)
    b.item("Hives", sub)
    two = b.item("Part two", top)
    sub2 = b.group(two)
    b.item("Honey", sub2)
    b.heading("Part one", 1)
    b.heading("Hives", 2)
    b.heading("Choosing a hive", 3)
    b.para("Pick a hive with a deep box.")
    b.heading("Part two", 1)
    b.heading("Honey", 2)
    b.para("Take the honey in late summer.")
    tree = section_anything.section(b.d)
    assert names(tree) == ["Bee Notes", "Part one", "Hives", "Choosing a hive", "Part two", "Honey"]


def _seconds(d: dict) -> float:
    import time

    best = 99.0
    for _ in range(2):
        t0 = time.perf_counter()
        section_anything.section(d)
        best = min(best, time.perf_counter() - t0)
    return best


def _kit(head: str, item: str, mimetype: str = "text/markdown") -> dict:
    b = Builder(mimetype)
    b.title("Kit")
    b.heading(head, 1)
    b.item(item, b.group())
    b.heading("Salt", 1)
    b.para("Keep it dry.")
    return b.d


@pytest.mark.parametrize("odd, plain", [
    (lambda: _kit("Salt " + "." * 20_000 + " and pepper", "Salt"), lambda: _kit("Salt " + "a" * 20_000 + " and pepper",
                                                                                "Salt")),
    (lambda: _kit("Contents", "Salt" + " " * 40_000 + "y"), lambda: _kit("Contents", "Salt" + "a" * 40_000 + "y")),
    (lambda: _kit("Contents", "Salt" + "\t " * 10_000 + "y", WORD), lambda: _kit("Contents", "Salt" + "ab" * 10_000 + "y",
                                                                                 WORD)),
], ids=["heading with 20,000 dots", "list item with 40,000 spaces", "10,000 tab-and-space pairs"])
def test_long_runs_of_dots_spaces_or_tabs_take_no_longer_than_letters(odd, plain):
    """The time of the no-pages reader grows with the length of the text, whatever the characters."""
    assert _seconds(odd()) <= 2 * _seconds(plain()) + 0.1


def test_the_contents_rule_takes_time_in_line_with_the_blocks_on_a_long_contents_list():
    """4,000 list items of 100 words under "Contents" and a heading of 200 words: at most 10 times the time of the
    same document under an ordinary heading. The contents rule costs a steady 3 to 4 times on a list this dense;
    comparing each word window, as an earlier draft did, cost over 100 times. A ratio, so that the speed of the
    machine does not decide the test."""
    import time

    def doc(head: str) -> dict:
        b = Builder("text/markdown")
        b.title("Long kit")
        b.heading(head, 1)
        lst = b.group()
        words = " ".join(f"seed{k}" for k in range(100))
        for k in range(4000):
            b.item(f"{words} packet {k}", lst)
        b.heading(" ".join(f"word{k}" for k in range(200)), 1)
        b.para("End of the list.")
        return b.d

    times = {}
    for head in ("Packing", "Contents", "Packing", "Contents"):
        d = doc(head)
        t0 = time.perf_counter()
        extraction_from_docling(d)
        times[head] = min(times.get(head, 99.0), time.perf_counter() - t0)
    assert times["Contents"] <= 10 * times["Packing"]


def test_a_contents_heading_over_short_prose_that_mentions_a_later_heading_is_a_section():
    """Two short paragraphs, one of which uses the next heading's word in passing: a section, not a contents list."""
    b = Builder("text/markdown")
    b.title("Seed box")
    b.heading("Contents", 1)
    b.para("The box holds twelve paper packets, a wooden dibber and a card of sowing dates.")
    b.para("Each packet is sealed with wax to keep out damp.")
    b.heading("Sowing", 1)
    b.para("Sow the tiny seeds on the surface and press them in.")
    tree = section_anything.section(b.d)
    assert names(tree) == ["Seed box", "Contents", "Sowing"]
    assert tree.section_bodies()[1] == ["The box holds twelve paper packets, a wooden dibber and a card of sowing dates.",
                                        "Each packet is sealed with wax to keep out damp."]


@pytest.mark.parametrize("body", ["A stove, two pans and a wind shield.",
                                  "The box holds a stove, two pans that nest inside each other, a folding wind "
                                  "shield, a spare gas canister and a short guide to lighting the burner safely."])
def test_a_contents_section_whose_sub_heading_comes_again_later_is_a_section(body):
    """"Overview" under "Contents" has a body, so it is no contents entry, though a later part has an "Overview" too."""
    b = Builder("text/markdown")
    b.title("Camp Stove")
    b.heading("Contents", 1)
    b.heading("Overview", 2)
    b.para(body)
    b.heading("Lighting", 1)
    b.heading("Overview", 2)
    b.para("Open the valve a quarter turn.")
    b.heading("Cleaning", 1)
    b.para("Wipe the burner when cold.")
    tree = section_anything.section(b.d)
    assert names(tree) == ["Camp Stove", "Contents", "Overview", "Lighting", "Overview", "Cleaning"]
    assert [s["heading_path"] for s in tree.sections[1:]] == [
        ["Contents"], ["Contents", "Overview"], ["Lighting"], ["Lighting", "Overview"], ["Cleaning"]]
    assert tree.section_bodies()[2] == [body]


def _keep_prose() -> Builder:
    b = Builder("text/markdown")
    b.title("Orchard Notes")
    b.heading("Contents", 1)
    b.para("This box holds the notes of one whole year in the orchard, from the first Planting to the last Feeding "
           "of the season.")
    for part in ("Planting", "Pruning", "Feeding"):
        b.heading(part, 1)
        b.para(f"Notes on {part.lower()} the young trees.")
    return b


def _keep_subsections() -> Builder:
    b = Builder("text/markdown")
    b.title("Workshop")
    b.heading("Contents", 1)
    for part in ("Tools", "Paint"):
        b.heading(part, 2)
        b.para(f"Where the {part.lower()} is kept.")
    return b


def _keep_box_list() -> Builder:
    return _orchard("Contents", ["twelve paper packets", "a wooden dibber", "a card of sowing dates"])


def _keep_document_title() -> Builder:
    b = Builder("text/markdown")
    b.title("Contents")
    for part in ("Tools", "Paint"):
        b.heading(part, 1)
        b.para(f"Where the {part.lower()} is kept.")
    return b


@pytest.mark.parametrize("make, expected", [
    (_keep_prose, ["Orchard Notes", "Contents", "Planting", "Pruning", "Feeding"]),
    (_keep_subsections, ["Workshop", "Contents", "Tools", "Paint"]),
    (_keep_box_list, ["Orchard Notes", "Contents", "Planting", "Pruning", "Feeding"]),
    (_keep_document_title, ["Contents", "Tools", "Paint"]),
    (lambda: _orchard("Outline", ["Planting", "Pruning", "Feeding"]),
     ["Orchard Notes", "Outline", "Planting", "Pruning", "Feeding"]),
    (lambda: _orchard("In this chapter", ["Planting", "Pruning"]),
     ["Orchard Notes", "In this chapter", "Planting", "Pruning", "Feeding"]),
])
def test_a_heading_named_contents_is_a_section_unless_a_contents_list_of_this_document_is_under_it(make, expected):
    """With prose under it, with sub-sections that have bodies, with a list that names no heading of the document,
    as the document's own title; "Outline" and "In this chapter" are ordinary headings, also over a short list."""
    tree = section_anything.section(make().d)
    assert names(tree) == expected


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
    tree = section_anything.section(b.d)  # a hidden Title does not leave the document without text
    assert outline(tree) == [(1, "Setup", False)]
    assert tree.section_bodies() == [["Fill the tank with clean water.", "Check the seal before each use.",
                                      "Spare washer", "| Part | Size |\n| --- | --- |\n| Seal | 20 mm |"]]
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


@pytest.mark.parametrize("paragraphs_n, chars, kept_n", [(40, 20_915, 3), (200, 104_695, 9)])
def test_possible_misses_keep_more_entries_for_a_longer_document(monkeypatch, paragraphs_n, chars, kept_n):
    """Without pages the length stands in for the pages: 20,915 characters keep the least (3) of 30 possible misses,
    104,695 characters (about 45 pages of text) keep 9."""
    b = Builder()
    b.heading("Notes", 1)
    for k in range(paragraphs_n):
        b.para(f"Paragraph {k} " + "of running text about the garden pond and its pump " * 10)
    ext = extraction_from_docling(b.d)
    assert len(ext.text) == chars
    fake = [{"page": 1, "text": f"line {k}", "f": {**dict.fromkeys(possible_misses.EVIDENCE, 0.0), "bold": 1.0}}
            for k in range(30)]
    monkeypatch.setattr(possible_misses, "features", lambda *a, **k: fake)
    monkeypatch.setattr(possible_misses, "_score", lambda f: 0.5)
    assert len(possible_misses.possible_misses([], ext)) == kept_n


def test_evaluate_score_matches_by_title_without_pages():
    b = Builder()
    b.heading("Notes", 1)
    b.para("A line.")
    tree = section_anything.section(b.d)
    for page in (1, None):
        got = evaluate.score([{"title": "Notes", "level": 1, "page": page}], tree.sections)
        assert got["recall"] == 1.0


def test_the_outline_check_drops_none_of_free_s_sections_without_pages():
    """Free's sections of a document without pages are Docling's own headings, and so is the outline: the outline
    check keeps every one of them, also one whose title no bookmark can match."""
    from section_anything import outline_check

    b = Builder()
    for k in range(20):
        b.heading("🫖" if k == 7 else f"Rule {k}", 1 if k % 5 == 0 else 2)
        b.para(f"Move piece {k}.")
    tree = section_anything.section(b.d)
    assert len(tree.sections) == 20 and hints_of(tree.extraction).no_pages
    body = [s for s in tree.resolved if "front_matter" not in s["flags"]]
    check = outline_check.demote_unlisted_headings(body, tree.extraction, strict=False)
    assert check.sections == body and not check.demoted and check.reason == "no pages"


def test_a_table_cell_with_formatting_is_read_once_in_its_row():
    """Markdown and HTML: a cell with bold, a link or code is a group under the table that the cell refers to."""
    b = Builder("text/markdown")
    b.heading("Tool wall", 1)
    table = b.table([["Tool", "Where"], ["Pump", "hook 3"]])
    cell = b.group(table, label="unspecified")
    runs(b, cell, "hook ", "3")
    b.d["tables"][-1]["data"]["table_cells"][3]["ref"] = {"$ref": cell}
    b.para("After the table.")
    assert section_anything.section(b.d).section_bodies() == [["| Tool | Where |\n| --- | --- |\n| Pump | hook 3 |",
                                                                "After the table."]]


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
    """A web page whose contents list is a run of headings: "Setup" is a copy of a later heading with a heading right
    after it, so it is an entry; "Turns" has the intro under it, so it ends the run (1 of 1 names a later heading).
    The copies stay sections; a heading "Contents" over a paragraph is a section like any other."""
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
    """Table rows "re-" and "placed yearly" stay two cells in the paragraph of the table."""
    b = Builder("text/markdown")
    b.heading("Care", 1)
    b.table([["Part", "Note"], ["Seal", "must be re-"], ["placed yearly", "check it"]])
    tree = section_anything.section(b.d)
    body = tree.section_bodies()[0][0]
    assert "| Seal | must be re- |\n| placed yearly | check it |" in body
    assert "replaced" not in body and "replaced" not in tree.to_markdown(body=True)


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
    assert b._node(hidden)["content_layer"] == "invisible"  # the second group really is hidden: its runs are read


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


@pytest.mark.parametrize("mimetype", ["text/html", "application/xhtml+xml", WORD, "text/markdown", "text/asciidoc",
                                      None])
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
        "default, option infer_furniture) and are left out"] if mimetype in ("text/html", "application/xhtml+xml")
        else [])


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


# Older JSON, layers of runs, tables in runs, captions, headings that show nothing


def _pump(version: str, head: tuple, *parts) -> dict:
    b = Builder("text/markdown")
    b.d["version"] = version
    runs(b, b.heading("", 1), *head)
    runs(b, "#/body", *parts)
    return b.d


def test_runs_of_a_json_older_than_schema_1_11_get_a_space_between_them():
    """Before docling-core's schema 1.11.0 runs did not carry the spaces between them, and docling-core puts one
    space between them when it loads such a file; from 1.11.0 the runs are joined as they are."""
    old = section_anything.section(_pump("1.10.0", ("1 Pump", ("code", "care")), "Check the", "seal", "and the",
                                         ("code", "pump --status"), "output each month."))
    assert names(old) == ["1 Pump care"]
    assert paragraphs(old) == ["Check the seal and the pump --status output each month."]
    new = section_anything.section(_pump("1.13.0", ("1 Pump ", ("code", "care")), "Pre", "heat the ", ("code", "oven"),
                                         "."))
    assert names(new) == ["1 Pump care"]
    assert paragraphs(new) == ["Preheat the oven."]  # a word split across runs stays one word


def test_visible_runs_under_a_hidden_heading_are_read_as_a_paragraph():
    """Each run is read by its own layer, also when the heading that holds the runs is hidden."""
    b = Builder()
    b.heading("Kettle", 1)
    b.para("Fill it to the line.")
    head = b.text("section_header", "", layer="invisible", level=1)
    runs(b, head, "Descale the ", "kettle monthly.")
    tree = section_anything.section(b.d)
    assert names(tree) == ["Kettle"]
    assert tree.section_bodies() == [["Fill it to the line.", "Descale the kettle monthly."]]


def test_a_table_inside_a_group_of_runs_keeps_its_cells():
    b = Builder()
    b.heading("Shelf", 1)
    group = runs(b, "#/body", "The jars ")
    b.table([["Jar", "Holds"], ["Blue", "rice"]], group)
    b.text("text", " stand in a row.", group)
    tree = section_anything.section(b.d)
    assert paragraphs(tree) == ["The jars Jar Holds Blue rice stand in a row."]
    assert tree.text.count("Blue rice") == 1


def test_a_caption_that_a_table_lists_is_read_with_its_table_once():
    """JATS: Docling keeps a table's caption as a child of the body after the article and refers to it from the
    table; Word and HTML keep it under the table. docling-core's text export prints it with the table, before it."""
    b = Builder("application/xml")
    b.title("Growing cress")
    method = b.heading("Method", 1)
    b.para("Keep the paper wet.", method)
    b.table([["Day", "Height"], ["5", "2 cm"]], method)
    results = b.heading("Results", 1)
    b.para("The cress reached four centimetres.", results)
    tools = b.table([["Tool", "Where"], ["Spray", "shelf"]], results)
    b.d["tables"][0]["captions"] = [{"$ref": b.text("caption", "Table 1. Heights")}]
    b.d["tables"][1]["captions"] = [{"$ref": b.text("caption", "Table 2. Tools", tools)}]
    tree = section_anything.section(b.d)
    assert tree.section_bodies()[1:] == [["Keep the paper wet.", "Table 1. Heights",
                                          "| Day | Height |\n| --- | --- |\n| 5 | 2 cm |"],
                                         ["The cress reached four centimetres.", "Table 2. Tools",
                                          "| Tool | Where |\n| --- | --- |\n| Spray | shelf |"]]
    assert tree.text.count("Table 1. Heights") == 1 and tree.text.count("Table 2. Tools") == 1


@pytest.mark.parametrize("head", ["\u200b", "\u0301", " \u200d ", "\u2060\u200b", "\u2800", "\u3164",
                                  "\u115f\u1160", "\uffa0"])
def test_a_heading_with_no_character_that_shows_is_no_section(head):
    b = Builder("text/markdown")
    b.heading("Herbs", 1)
    b.para("Basil likes sun.")
    b.heading(head, 2)
    b.para("Mint spreads.")
    tree = section_anything.section(b.d)
    assert names(tree) == ["Herbs"]
    assert tree.section_bodies() == [["Basil likes sun.", "Mint spreads."]]


def test_the_warnings_of_a_document_without_pages_are_logged_once(caplog):
    """Every warning in `tree.warnings` is logged, once: no pages, no heading, notes and words left out."""
    word = Builder(WORD)
    word.para("Sow thinly in rows.")
    word.text("footnote", "Rows a hand apart.", "#/furniture", layer="furniture")
    web = Builder("text/html")
    web.text("text", "Menu and links", layer="furniture")
    web.heading("Trail food", 1)
    web.para("Oats keep well.")
    for d, kinds in ((word.d, ("no page numbers", "footnote or endnote", "no heading was found")),
                     (web.d, ("no page numbers", "words before the first heading"))):
        caplog.clear()
        with caplog.at_level(logging.WARNING):
            tree = section_anything.section(d)
        logged = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
        assert len(tree.warnings) == len(kinds) and all(any(k in w for w in tree.warnings) for k in kinds)
        assert all(logged.count(w) == 1 for w in tree.warnings) and len(logged) == len(tree.warnings)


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


def full_output(tree) -> str:
    """sha256 of every output of a tree: sections with their text, pages, possible misses, warnings, both Markdowns,
    the bodies, the chunks at two sizes and the Unstructured elements (the library's version left out, and the page labels,
    which 0.1.21 had not)."""
    d = tree.to_dict(text=True)
    out = {k: d[k] for k in ("pages", "sections", "possible_misses", "warnings")}
    out["sections"] = [without_labels(s) for s in d["sections"]]
    out.update(markdown=tree.to_markdown(), markdown_body=tree.to_markdown(body=True), bodies=tree.section_bodies(),
               chunks=[without_labels(vars(c)) for c in tree.chunks()],
               small_chunks=[without_labels(vars(c)) for c in tree.chunks(max_chars=200)],
               unstructured=tree.to_unstructured_elements())
    return hashlib.sha256(json.dumps(out, sort_keys=True, default=str).encode()).hexdigest()


# `full_output` of release 0.1.21 for the same documents with pages.
PAGED_OUTPUTS = {
    "inline heading": "76d8afc21d5ed306b35f06bcca529ed96d87facd8f94d06e1502055971f8973c",
    "titles": "4a5b95e5cb56b8eaf42aff6fb9a746e5dc263b7a59f7960e19ec234dadcc0e3e",
    "contents": "a86a7883ad56a7cc10d592d5cc93b1f20a4822b584d58f2af4f0ef5a33bcddf6",
    "label": "c1c3634a0cad2777e6b8a1475d3417c8f859d8b0c730ade98d67c85c84a1efa2",
}


@pytest.mark.parametrize("name, make", [("inline heading", _inline_heading_doc), ("titles", _titles_doc),
                                        ("contents", _contents_doc), ("label", _label_doc)])
def test_with_pages_the_same_documents_come_out_as_before(name, make):
    tree = section_anything.section(with_pages(make()))
    assert has_pages(tree.extraction)
    assert [(s["level"], s["number"], s["title"], s["page_start"], list(s["flags"])) for s in tree.sections] == (
        PAGED_OUTLINES[name])
    assert not any("no heading was found" in w or "no page numbers" in w for w in tree.warnings)
    assert full_output(tree) == PAGED_OUTPUTS[name]
