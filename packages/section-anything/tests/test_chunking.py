"""Section-aware chunks with a size cap: `chunk_sections` and `SectionTree.chunks`."""

from __future__ import annotations

import section_anything
from section_anything.chunking import Chunk, chunk_sections

SENTENCE = "Keep the material cool and dry at all times."  # 44 characters


def sec(number: str, title: str, level: int, body: str = "", pages: tuple[int, int] = (1, 1), flags: list[str] | None = None) -> dict:
    head = f"{number} {title}".strip()
    return {"number": number, "title": title, "level": level, "flags": flags or [], "page_start": pages[0],
            "page_end": pages[1], "text": f"{head}\n{body}" if body else head}


def paragraphs(n: int, sentences: int = 3) -> str:
    return "\n\n".join(" ".join(f"{SENTENCE[:-1]} ({k}.{j})." for j in range(sentences)) for k in range(n))


def test_long_section_splits_at_paragraphs():
    body = paragraphs(6)  # six paragraphs of about 150 characters
    chunks = chunk_sections([sec("1", "Intro", 1, body)], max_chars=320, min_chars=0)
    assert len(chunks) == 3
    assert [c.chunk_index for c in chunks] == [0, 1, 2]
    assert all(len(c.text) <= 320 for c in chunks)
    paras = body.split("\n\n")
    assert chunks[0].text == "\n\n".join(paras[:2]) and chunks[2].text == "\n\n".join(paras[4:])  # whole paragraphs
    assert all((c.section_index, c.heading_path) == (0, ["1 Intro"]) for c in chunks)


def test_sentence_fallback_for_a_long_paragraph():
    body = " ".join(f"{SENTENCE[:-1]} number {k}." for k in range(10))  # one paragraph, no blank line
    chunks = chunk_sections([sec("1", "Intro", 1, body)], max_chars=120, min_chars=0)
    assert len(chunks) > 1 and all(len(c.text) <= 120 for c in chunks)
    assert all(c.text.endswith(".") for c in chunks)  # cut between sentences
    assert " ".join(c.text for c in chunks) == body


def test_hard_cut_for_a_long_sentence():
    body = "x" * 250 + " " + "y" * 30  # one 250-character word: no sentence or space to cut at
    chunks = chunk_sections([sec("1", "Intro", 1, body)], max_chars=100, min_chars=0)
    assert [len(c.text) for c in chunks] == [100, 100, 81]  # the last cut keeps the space-separated tail
    assert "".join(c.text for c in chunks).replace(" ", "") == body.replace(" ", "")


def test_short_siblings_merge_under_the_same_parent_only():
    sections = [
        sec("1", "Safety", 1, "An overview paragraph that is long enough to stand on its own as a chunk here."),
        sec("1.1", "Scope", 2, "Short."),
        sec("1.2", "Storage", 2, "Also short."),
        sec("1.3", "Handling", 2, "Still short."),
        sec("2", "Disposal", 1, "Short too."),  # a different parent: never merged into 1.x
    ]
    chunks = chunk_sections(sections, max_chars=2000, min_chars=30)
    assert [(c.section_index, c.heading_path) for c in chunks] == [(0, ["1 Safety"]), (1, ["1 Safety"]), (4, ["2 Disposal"])]
    merged = chunks[1]
    assert merged.text == "1.1 Scope\n\nShort.\n\n1.2 Storage\n\nAlso short.\n\n1.3 Handling\n\nStill short."
    assert merged.prefixed_text.startswith("1 Safety\n\n1.1 Scope")
    assert chunks[2].text == "Short too."


def test_merge_stops_once_min_chars_is_reached():
    sections = [sec("1", "A", 1, "a" * 10), sec("2", "B", 1, "b" * 10), sec("3", "C", 1, "c" * 10), sec("4", "D", 1, "d" * 10)]
    chunks = chunk_sections(sections, max_chars=2000, min_chars=25)
    assert [c.section_index for c in chunks] == [0, 2]  # 1 + 2 reach 25 together, then 3 + 4
    chunks = chunk_sections(sections[:3], max_chars=2000, min_chars=25)
    assert [c.section_index for c in chunks] == [0] and chunks[0].text.endswith("3 C\n\ncccccccccc")  # a last short one joins
    chunks = chunk_sections(sections[:3], max_chars=35, min_chars=25)
    assert [c.section_index for c in chunks] == [0, 2]  # unless that would pass max_chars


def test_heading_only_section_is_a_chunk():
    sections = [sec("1", "Introduction", 1), sec("1.1", "Scope", 2), sec("2", "Methods", 1)]
    chunks = chunk_sections(sections, max_chars=2000, min_chars=200)
    assert [c.text for c in chunks] == ["1 Introduction", "1.1 Scope", "2 Methods"]  # a child is not a sibling: no merge
    assert chunks[1].heading_path == ["1 Introduction", "1.1 Scope"]
    assert chunks[1].prefixed_text == "1 Introduction > 1.1 Scope"  # the heading is not repeated under its path
    assert chunk_sections([sec("1", "A", 1), sec("2", "B", 1)], min_chars=200)[0].text == "1 A\n\n2 B"


def test_overlap_repeats_the_previous_tail():
    body = paragraphs(4)
    chunks = chunk_sections([sec("1", "Intro", 1, body)], max_chars=200, min_chars=0, overlap_chars=60)
    assert len(chunks) >= 3 and all(len(c.text) <= 200 for c in chunks)
    for prev, nxt in zip(chunks, chunks[1:], strict=False):
        shared = max(n for n in range(61) if prev.text.endswith(nxt.text[:n]))  # the previous chunk's tail
        assert 0 < shared <= 60 and nxt.text[shared].isspace()
        assert prev.text[-shared - 1].isspace()  # the tail starts at a word boundary
    assert chunk_sections([sec("1", "Intro", 1, body)], max_chars=200, min_chars=0, overlap_chars=0)[1].text.startswith("Keep")


def test_custom_length_function():
    words = len  # a stand-in token counter: words
    body = paragraphs(6, sentences=2)
    chunks = chunk_sections([sec("1", "Intro", 1, body)], max_chars=40, min_chars=0, length=lambda s: len(s.split()))
    assert len(chunks) == 3 and all(len(c.text.split()) <= 40 for c in chunks)  # 120 words, 40 per chunk
    assert words(chunks[0].text) > 40  # the cap is in words, not characters


def test_heading_path_follows_nesting_and_pages():
    sections = [
        sec("", "Report", 1, "By someone.", flags=["doc_title"]),
        sec("3", "Safety", 1, paragraphs(2), pages=(2, 3)),
        sec("3.2", "Storage", 2, paragraphs(2), pages=(3, 4)),
        sec("3.2.1", "Cold", 3, paragraphs(1), pages=(4, 4)),
        sec("4", "Disposal", 1, paragraphs(1), pages=(5, 5)),
    ]
    chunks = chunk_sections(sections, min_chars=0)
    assert [c.heading_path for c in chunks] == [["Report"], ["3 Safety"], ["3 Safety", "3.2 Storage"],
                                                ["3 Safety", "3.2 Storage", "3.2.1 Cold"], ["4 Disposal"]]
    assert [(c.page_start, c.page_end) for c in chunks] == [(1, 1), (2, 3), (3, 4), (4, 4), (5, 5)]
    assert chunks[3].prefixed_text == f"3 Safety > 3.2 Storage > 3.2.1 Cold\n\n{paragraphs(1)}"
    assert chunk_sections(sections, min_chars=0, prefix=True)[3].text == chunks[3].prefixed_text
    assert chunks[0].text == "By someone."  # the title line is not repeated in the text


def test_front_matter_and_missing_pages():
    sections = [{"number": "", "title": "", "level": 1, "flags": ["front_matter"], "text": "Draft, do not cite."},
                {"number": "1", "title": "Intro", "level": 1, "flags": [], "text": "1 Intro\nHello."}]
    chunks = chunk_sections(sections, min_chars=0)
    assert [(c.text, c.heading_path, c.page_start, c.page_end) for c in chunks] == [
        ("Draft, do not cite.", [], None, None), ("Hello.", ["1 Intro"], None, None)]
    assert chunk_sections([{**sections[0], "text": ""}, sections[1]], min_chars=200)[0].text == "Hello."  # empty front matter: nothing


def test_deterministic():
    sections = [sec("1", "A", 1, paragraphs(5)), sec("1.1", "B", 2, "Short."), sec("1.2", "C", 2, "Also short."), sec("2", "D", 1)]
    runs = [chunk_sections(sections, max_chars=250, min_chars=40, overlap_chars=30) for _ in range(3)]
    assert runs[0] == runs[1] == runs[2]
    assert all(isinstance(c, Chunk) for c in runs[0])


def test_tree_chunks_use_reflowed_bodies(paper_pdf):
    tree = section_anything.section(paper_pdf, mode="free")
    chunks = tree.chunks(max_chars=2000, min_chars=0)
    by_path = {" > ".join(c.heading_path): c for c in chunks}
    scope = by_path["1 Introduction > 1.1 Scope"]
    assert scope.section_index == tree.sections.index(next(s for s in tree.sections if s["title"] == "Scope"))
    assert scope.text.startswith("Sectioning splits") and "1.1 Scope" not in scope.text and "\n" not in scope.text.split("\n\n")[0]
    assert (scope.page_start, scope.page_end) == (1, 1)
    small = tree.chunks(max_chars=200, min_chars=0)
    assert len(small) > len(chunks) and all(len(c.text) <= 200 for c in small)
    assert tree.chunks(max_chars=200, min_chars=0) == small


# --- Lead-in carry: a chunk that starts inside a list carries the line that introduces the list ---

CHANGES = ["1.) Apply the following changes to Method 1: (i) Change Tool 1 to Tool 2.",
           "(ii) Upgrade Tool 2 to the latest version.",
           "2.) Apply the following changes to Method 2: (i) Remove the manual check in step 4.",
           "(ii) Record the result of step 5 in the log."]


def one_per_chunk(body: str, **options) -> list[Chunk]:
    """Chunks of one section, small enough that each paragraph is a chunk of its own."""
    return chunk_sections([sec("2", "Changes", 1, body)], max_chars=90, min_chars=0, **options)


def test_lead_in_carried_into_a_chunk_that_starts_inside_a_list():
    chunks = one_per_chunk("\n\n".join(CHANGES))
    assert [c.text for c in chunks] == CHANGES
    assert [c.lead_in for c in chunks] == ["", "1.) Apply the following changes to Method 1:", "",
                                           "2.) Apply the following changes to Method 2:"]
    assert chunks[3].prefixed_text == ("2 Changes\n\n2.) Apply the following changes to Method 2:\n"
                                       "(ii) Record the result of step 5 in the log.")
    assert chunks[0].prefixed_text == f"2 Changes\n\n{CHANGES[0]}"  # no lead-in: unchanged


def test_lead_in_off_and_text_unchanged():
    on, off = one_per_chunk("\n\n".join(CHANGES)), one_per_chunk("\n\n".join(CHANGES), lead_in=False)
    assert [c.text for c in on] == [c.text for c in off]
    assert all(c.lead_in == "" for c in off)
    assert off[3].prefixed_text == f"2 Changes\n\n{CHANGES[3]}"


def test_lead_in_from_a_paragraph_ending_in_a_colon():
    body = ("The board ships with several parts. It integrates the following projects:\n\n"
            "• RTOS: FreeRTOS under the MIT license\n\n• UI: LVGL under the MIT license\n\n"
            "• Storage: LittleFS under the BSD license")
    chunks = chunk_sections([sec("3", "Software", 1, body)], max_chars=80, min_chars=0)
    assert [c.text.split(":")[0] for c in chunks] == [
        "The board ships with several parts. It integrates the following projects", "• RTOS", "• Storage"]
    assert [c.lead_in for c in chunks] == ["", *["It integrates the following projects:"] * 2]  # its last sentence only


def test_lead_in_ending_in_a_dash():
    body = "The report is to be sent—\n\n(a) to the project lead, and\n\n(b) to every reviewer named in the plan."
    chunks = chunk_sections([sec("4", "Reporting", 1, body)], max_chars=45, min_chars=0)
    assert [c.lead_in for c in chunks][1:] == ["The report is to be sent—"] * 2


def test_nearest_lead_in_and_sibling_sub_lists_are_skipped():
    body = "\n\n".join(["Install the tools:", "(a) the compiler, with these parts:", "(i) the front end",
                       "(ii) the back end", "(b) the debugger"])
    chunks = chunk_sections([sec("5", "Setup", 1, body)], max_chars=40, min_chars=0)
    assert [(c.text, c.lead_in) for c in chunks] == [
        ("Install the tools:", ""),
        ("(a) the compiler, with these parts:", "Install the tools:"),
        ("(i) the front end\n\n(ii) the back end", "(a) the compiler, with these parts:"),  # the nearest lead-in
        ("(b) the debugger", "Install the tools:"),  # (a)'s own sub-list is not (b)'s
    ]


def test_no_lead_in_without_an_introducing_line_or_outside_a_list():
    body = "\n\n".join(["Some plain text before the list.", "- first item of a list", "- second item of a list",
                        "Plain text after the list ends."])
    chunks = chunk_sections([sec("6", "Notes", 1, body)], max_chars=40, min_chars=0)
    assert [c.lead_in for c in chunks] == ["", "", "", ""]


def test_lead_in_in_the_same_chunk_is_not_carried():
    body = "Do the following:\n\n" + "\n\n".join(f"{k}. Check part number {k} of the kit." for k in range(1, 7))
    chunks = chunk_sections([sec("7", "Checks", 1, body)], max_chars=120, min_chars=0)
    assert chunks[0].text.startswith("Do the following:") and chunks[0].lead_in == ""
    assert len(chunks) > 1 and all(c.lead_in == "Do the following:" for c in chunks[1:])
    overlapped = chunk_sections([sec("7", "Checks", 1, body)], max_chars=120, min_chars=0, overlap_chars=60)
    assert all(c.lead_in not in c.text for c in overlapped if c.lead_in)  # shown once, never twice


def test_lead_in_on_lines_without_paragraph_breaks():
    body = "Apply these changes:\n(i) first change to the method.\n(ii) second change to the method."
    chunks = chunk_sections([sec("8", "Changes", 1, body)], max_chars=60, min_chars=0)
    assert chunks[-1].text == "(ii) second change to the method." and chunks[-1].lead_in == "Apply these changes:"


def test_long_lead_in_is_cut_to_its_last_sentence_and_the_cap():
    long_sentence = "Before you start, read " + "every part of the plan carefully " * 12 + "and then do the following:"
    body = f"A first sentence. {long_sentence}\n\n- one step to take now\n\n- another step to take"
    chunks = chunk_sections([sec("9", "Steps", 1, body)], max_chars=30, min_chars=0)
    lead = chunks[-1].lead_in
    assert lead.startswith("…") and lead.endswith("do the following:") and len(lead) <= 300
    assert "A first sentence" not in lead


def test_prefix_puts_the_lead_in_into_the_text():
    chunks = one_per_chunk("\n\n".join(CHANGES), prefix=True)
    assert chunks[3].text == "2 Changes\n\n2.) Apply the following changes to Method 2:\n" + CHANGES[3]


def test_positional_chunk_construction_is_unchanged():
    chunk = Chunk("some text", ["1 Intro"], 0, 0, 1, 1)
    assert chunk.lead_in == "" and chunk.prefixed_text == "1 Intro\n\nsome text"
    assert Chunk("body", lead_in="Do this:").prefixed_text == "Do this:\nbody"


def test_a_sibling_subsection_does_not_take_the_previous_sub_lists_lead_in():
    body = "\n\n".join(["Revocation (6) The court must revoke the order in either of these cases\u2014",
                       "(a) where the debt was too high at the time, or", "(b) where the debt is now too high.",
                       "(7) The court may also revoke the order in other cases."])
    chunks = chunk_sections([sec("12", "Orders", 1, body)], max_chars=80, min_chars=0)
    assert [c.text[:3] for c in chunks] == ["Rev", "(a)", "(b)", "(7)"]
    assert [c.lead_in for c in chunks][1:] == ["Revocation (6) The court must revoke the order in either of these cases\u2014",
                                               "Revocation (6) The court must revoke the order in either of these cases\u2014", ""]


def test_a_lead_in_that_holds_an_item_of_its_own_list_is_not_carried():
    body = "\n\n".join(["Rules for entry, b) a rule that runs on:", "c) the next rule of the list"])
    chunks = chunk_sections([sec("13", "Entry", 1, body)], max_chars=45, min_chars=0)
    assert chunks[-1].text.startswith("c)") and chunks[-1].lead_in == ""


def test_merged_sibling_sections_do_not_lend_each_other_a_lead_in():
    secs = [sec("(a)", "Needs", 2, "The applicant must provide all of the following:"),
            sec("(b)", "Scope", 2, "This part covers the rest of the plan in some detail.")]
    for s in secs:
        s["parent"], s["heading_path"] = None, [f"{s['number']} {s['title']}"]
    chunks = chunk_sections(secs, max_chars=62, min_chars=150)
    assert any(c.text.startswith("(b) Scope") for c in chunks)
    assert all(c.lead_in == "" for c in chunks)  # (b)'s chunk starts its own section


def test_a_lead_in_that_cites_earlier_items_is_kept():
    body = "\n\n".join(["In addition to (a) and (b), the following apply:", "(c) the third rule of the plan",
                       "(d) the fourth rule of the plan"])
    chunks = chunk_sections([sec("14", "Rules", 1, body)], max_chars=50, min_chars=0)
    assert [c.lead_in for c in chunks][1:] == ["In addition to (a) and (b), the following apply:"] * 2


def test_lettered_items_i_v_x_are_letters_after_h_u_w():
    body = "Check these:\n\n" + "\n\n".join(f"({ch}) item {ch} of the list" for ch in "ghij")
    chunks = chunk_sections([sec("15", "Checks", 1, body)], max_chars=22, min_chars=0)
    assert [c.text[:3] for c in chunks] == ["Che", "(g)", "(h)", "(i)", "(j)"]
    assert all(c.lead_in == "Check these:" for c in chunks[1:])


def test_a_generic_lead_in_is_carried_even_if_its_words_recur_in_the_chunk():
    body = "Do the following:\n\n" + "\n\n".join(["1. Open the box.", "2. Read the note.",
                                                 "3. Do the following: check the seal.", "4. Close the box."])
    chunks = chunk_sections([sec("16", "Steps", 1, body)], max_chars=60, min_chars=0)
    late = next(c for c in chunks if c.text.startswith("3."))
    assert late.lead_in == "Do the following:"


def test_with_overlap_the_chunks_own_first_paragraph_decides():
    body = "Do these:\n\n- first step of many words\n\n- second step words"
    chunk = chunk_sections([sec("17", "Steps", 1, body)], max_chars=40, min_chars=0, overlap_chars=15)[-1]
    assert "- second step words" in chunk.text and not chunk.text.startswith("-")  # starts with the repeated tail
    assert chunk.lead_in == "Do these:"


def test_a_lead_in_glued_to_the_end_of_the_previous_item_is_carried():
    body = "\n\n".join(["Advantages of this pattern include:", "• one place to enforce policy for every API",
                       "• easy setup for teams. Disadvantages of this pattern include:",
                       "• shared outages for all of the APIs", "• noisy neighbours that slow other APIs"])
    chunks = chunk_sections([sec("18", "Gateway", 1, body)], max_chars=60, min_chars=0)
    assert chunks[-1].text.startswith("• noisy") and chunks[-1].lead_in == "Disadvantages of this pattern include:"


def test_a_list_that_starts_inside_another_item_has_no_lead_in():
    body = "\n\n".join(["(4) A person who breaks the rule shall be liable—", "(a) to a small fine, or",
                       "(b) to a larger fine.", "(5) (a) Where a company breaks the rule, its officers are liable too.",
                       "(b) Where a company is run by its members, (a) applies to each member."])
    chunks = chunk_sections([sec("19", "Penalties", 1, body)], max_chars=75, min_chars=0)
    assert chunks[-1].text.startswith("(b) Where a company") and chunks[-1].lead_in == ""
