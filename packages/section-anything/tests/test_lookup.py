"""Number-first section lookup (`lookup_section`, `SectionIndex`, `SectionTree.lookup`): each step of the design
and each fix for the weak spots found in research finding F178."""

from __future__ import annotations

import section_anything
from section_anything.api import SectionTree
from section_anything.lookup import STEPS, SectionIndex, _opens_part, lookup_section, mentions, number_path, section_numbers


def sec(number: str, title: str, level: int, text: str = "", flags: list[str] | None = None) -> dict:
    head = f"{number} {title}".strip()
    return {"number": number, "title": title, "level": level, "flags": flags or [], "page_start": 1, "page_end": 1,
            "text": f"{head}\n{text}" if text else head}


def manual() -> list[dict]:
    """A handbook: numbered chapters and sections, two appendices, a few markers in the text."""
    return [
        sec("", "Operations Handbook", 1, flags=["doc_title"]),
        sec("1", "Scope", 1, "(a) what is covered\n(b) what is not covered\n(c) who reads this"),
        sec("2", "Storage", 1),
        sec("2.1", "Cold storage", 2, "Keep the room below 4 degrees at all times, day and night.\n\n"
                                      "Check the seal every day and record the reading in the log.\n\n"
                                      "Rotate stock weekly and note any gap in the log."),
        sec("2.2", "Dry storage", 2),
        sec("2.2.4", "Shelving", 3, "(a) metal shelves only\n(b) no wooden pallets\n(c) label every shelf"),
        sec("3", "Handling", 1),
        sec("3.1", "Lifting", 2),
        sec("3.2", "Carrying", 2),
        sec("Appendix A", "Forms", 1),
        sec("A.1", "Incident form", 2),
        sec("Appendix B", "Contacts", 1),
    ]


def found(sections: list[dict], instruction: str, **kw) -> tuple[list[int], str]:
    r = lookup_section(sections, instruction, **kw)
    return r["sections"], r["step"]


# --------------------------------------------------------------------------- step 1: the number


def test_number_pattern_reads_dotted_paren_letter_and_roman_forms():
    ms = mentions("Refer to section 2.2.4.1(b) paragraph 3 within 30 days; also sec. 3A, Ch. IV and § 4(b)")
    assert [(m.label, m.num) for m in ms] == [("section", "2.2.4.1(b)"), ("paragraph", "3"), (None, "30"),
                                               ("sec", "3A"), ("ch", "IV"), ("§", "4(b)")]
    assert number_path("2.2.4.1(b)") == ("2", "2", "4", "1", "b")
    assert number_path("2a") == number_path("2A") == number_path("2(a)") == ("2", "a")
    assert number_path("Appendix A") == ("a",) and number_path("Title III") == ("iii",)


def test_ordinals_and_plurals_are_not_numbers():
    assert [m.num for m in mentions("the 2nd and 3rd time, follow the steps in the rules")] == []
    assert [m.num for m in mentions("Apply the rules under section 4.")] == ["4"]


def test_letter_suffix_numbers_are_read_whole():
    """F178 weak spot: "587BB(a)" was not read because only one suffix letter was allowed."""
    assert [m.num for m in mentions("Follow the steps in section587BB(a) exactly.")] == ["587BB(a)"]
    assert number_path("587BB(a)") == ("587", "bb", "a")
    assert [m.num for m in mentions("Review Section 1240L–2(e)(1).")] == ["1240L–2(e)(1)"]  # a dash printed as an en dash
    assert number_path("1240L–2(e)(1)") == ("1240", "l", "2", "e", "1")


# --------------------------------------------------------------------------- step 2: lookup and parent fallback


def test_exact_number_and_label_words_ignored():
    secs = manual()
    assert found(secs, "Refer to section 2.2.4.") == ([5], "exact")
    assert found(secs, "Refer to item 2.2.4.") == ([5], "exact")
    assert found(secs, "See 2.1 for the requirement.") == ([3], "exact")
    assert found(secs, "SEC. 3.2 applies here.") == ([8], "exact")


def test_parent_fallback_and_remainder_span():
    secs = manual()
    r = lookup_section(secs, "Refer to section 2.2.4.1(b).")
    assert (r["sections"], r["step"]) == ([5], "parent")
    assert r["remainder"] == "(1)(b)"  # deeper than the stored 2.2.4; the first marker is looked for
    r = lookup_section(secs, "Refer to section 2.2.4(b).")
    assert (r["sections"], r["step"], r["remainder"]) == ([5], "parent", "(b)")
    text = secs[5]["text"]
    assert text[r["remainder_start"]:r["remainder_end"]] == "(b)"


def test_paragraph_remainder_is_the_nth_paragraph():
    secs = manual()
    r = lookup_section(secs, "Refer to section 2.1, paragraph 2.")
    assert (r["sections"], r["remainder"]) == ([3], "paragraph 2")
    assert secs[3]["text"][r["remainder_start"]:r["remainder_end"]].startswith("Check the seal")
    # "paragraph 3" when the paragraph is the cited number itself is not a remainder
    r = lookup_section(secs, "Refer to paragraph 3.")
    assert (r["sections"], r["step"], r["remainder"]) == ([6], "exact", "")


# --------------------------------------------------------------------------- step 4: label words as depth


def test_skip_level_joins_two_numbers():
    secs = manual()
    assert found(secs, "See section 2 item 1.") == ([3], "exact")
    assert found(secs, "Section 3, paragraph (2) applies here.") == ([8], "exact")
    assert found(secs, "Follow chapter 2 part 2 item 4.") == ([5], "exact")


def test_label_word_depth_is_inferred_from_the_headings():
    secs = [sec("Part 1", "General", 1), sec("1", "Scope", 2), sec("2", "Terms", 2),
            sec("Part 2", "Duties", 1), sec("1", "Care", 2), sec("2", "Records", 2)]
    idx = SectionIndex(secs)
    assert idx.depth_of("part") == 1
    assert found(secs, "Refer to Part 2.") == ([3], "exact")
    assert found(secs, "In Part 2: see paragraph 2.") == ([5], "exact")


def test_a_heading_with_another_word_gives_way_to_a_bare_number():
    """"section 3" in a document with "Division 3" headings and one plain "3"."""
    secs = [sec("Part 1", "A", 1), sec("Division 3", "Interpretation", 2), sec("Part 2", "B", 1),
            sec("Division 3", "Powers", 2), sec("3", "Saving of settings", 2)]
    assert found(secs, "Refer to § 3.") == ([4], "exact")
    assert found(secs, "Refer to Division 3 of Part 2.")[0] == [3]


# --------------------------------------------------------------------------- steps 5 and 6: paths and context


def test_full_paths_let_a_relative_child_be_found_under_its_context():
    secs = [sec("Chapter 2", "Storage", 1), sec("2.1", "Cold rooms", 2), sec("2.4", "Shelving", 2),
            sec("Chapter 3", "Handling", 1), sec("3.4", "Lifting", 2)]
    assert found(secs, "In chapter 2: refer to section 2.4(a).")[0] == [2]
    assert found(secs, "Under chapter 3, see paragraph 4.") == ([4], "exact")


def test_context_chooses_among_repeated_numbers_and_unique_numbers_win():
    secs = [sec("Schedule 1", "Specification", 1), sec("1", "Materials", 2), sec("2", "Tolerances", 2),
            sec("Schedule 2", "Prices", 1), sec("1", "Base price", 2), sec("2", "Indexation", 2), sec("3", "Review", 2)]
    assert found(secs, "Under Schedule 2, see paragraph 2.")[0] == [5]  # the joined path exists: "exact"
    assert found(secs, "Refer to paragraph 2 of Schedule 2.")[0] == [5]  # read under its scope first
    assert found(secs, "Refer to paragraph 3.") == ([6], "exact")
    r = lookup_section(secs, "Refer to paragraph 2.")
    assert (r["sections"], r["step"]) == ([2, 5], "ambiguous")
    assert r["candidates"][:2] == [2, 5]


def test_context_argument_scopes_but_is_never_the_answer():
    secs = [sec("Schedule 1", "Specification", 1), sec("1", "Materials", 2), sec("2", "Tolerances", 2),
            sec("Schedule 2", "Prices", 1), sec("1", "Base price", 2), sec("2", "Indexation", 2)]
    assert found(secs, "See paragraph 2.", context="Schedule 2 — Prices") == ([5], "context")


def test_a_child_numbered_from_the_document_not_the_parent():
    """"In part 2: item 3" when the stored child under "2" is numbered 3.3 (a tree quirk)."""
    secs = [sec("2", "Method", 1), sec("3.1", "Dataset", 2), sec("3.2", "Model", 2), sec("3.3", "Evaluation", 2)]
    assert found(secs, "In part 2: refer to item 3.") == ([3], "parent")


# --------------------------------------------------------------------------- weak spot: exact forms before normalised


def test_exact_printed_form_wins_over_the_folded_one():
    """"298C" (a lettered section) and "298(c)" (a part of 298) stay distinct when both exist."""
    secs = [sec("297", "Fees", 1), sec("298", "General", 1, "(a) one\n(b) two\n(c) three"), sec("298C", "Special", 1),
            sec("299", "Reviews", 1)]
    assert found(secs, "See section 298C.") == ([2], "exact")
    r = lookup_section(secs, "See section 298(c).")
    assert (r["sections"], r["step"], r["remainder"]) == ([1], "parent", "(c)")
    assert secs[1]["text"][r["remainder_start"]:r["remainder_end"]] == "(c)"
    # with only one form stored, the folded form still finds it; with "2" stored as well, "2(a)" is a part of 2
    assert found([sec("1", "A", 1), sec("2A", "B", 1)], "See section 2(a).")[0] == [1]
    assert found([sec("2", "A", 1), sec("2(a)", "B", 2)], "See section 2a.")[0] == [1]
    r = lookup_section([sec("2", "A", 1), sec("2A", "B", 1)], "See section 2(a).")
    assert (r["sections"], r["step"], r["remainder"]) == ([0], "parent", "(a)")


# --------------------------------------------------------------------------- step 7: titles


def test_title_only_reference_quoted_or_bare():
    secs = manual()
    assert found(secs, 'Check the "Cold storage" section.') == ([3], "title")
    assert found(secs, "See the section on dry storage.") == ([4], "title")
    assert found(secs, "Follow Incident form.") == ([10], "title")


def test_longer_title_wins_over_a_title_it_contains():
    """F178 weak spot: of two titles both found in the instruction, the one that explains more wins."""
    secs = [sec("1", "Reports", 1), sec("2", "Elimination of obsolete reports", 1), sec("3", "Obsolete", 1)]
    assert found(secs, 'Check the "elimination of obsolete reports" section.') == ([1], "title")
    assert found(secs, "See the section on Elimination of obsolete reports.") == ([1], "title")


def test_a_number_inside_a_written_out_title_belongs_to_the_title():
    secs = [sec("26", "Settings", 1), sec("27", "Defaults", 1), sec("28", "Procedure for settings under section 26 or 27", 1)]
    assert found(secs, "Follow Procedure for settings under section 26 or 27.") == ([2], "title")
    assert found(secs, 'Apply the steps under "Special case for section 26 items".') == ([], "none")
    assert found(secs, "Refer to section 26.") == ([0], "exact")


def test_repeated_titles_are_ambiguous_not_guessed():
    secs = [sec("1", "Overview", 1), sec("1.1", "In general", 2), sec("2", "Duties", 1), sec("2.1", "In general", 2)]
    r = lookup_section(secs, 'See the "In general" section.')
    assert (sorted(r["sections"]), r["step"]) == ([1, 3], "ambiguous")


# --------------------------------------------------------------------------- step 8: the optional callable


def test_choose_is_called_only_when_the_rules_are_not_enough():
    secs = [sec("Schedule 1", "Specification", 1), sec("1", "Materials", 2), sec("2", "Tolerances", 2),
            sec("Schedule 2", "Prices", 1), sec("1", "Base price", 2), sec("2", "Indexation", 2)]
    calls: list[tuple[str, list[int]]] = []

    def choose(instruction: str, candidates: list[dict]) -> int | None:
        calls.append((instruction, [c["index"] for c in candidates]))
        return candidates[-1]["index"]

    assert found(secs, "Refer to paragraph 1.", choose=choose) == ([4], "choice")
    assert calls == [("Refer to paragraph 1.", [1, 4])]
    assert found(secs, "See Schedule 1.", choose=choose) == ([0], "exact") and len(calls) == 1
    # nothing found: every section is offered (the full-list fallback)
    assert found(secs, "Do the thing described somewhere.", choose=choose) == ([5], "fallback")
    assert calls[-1][1] == [0, 1, 2, 3, 4, 5]
    # the callable cannot answer outside the candidates
    assert found(secs, "Refer to paragraph 1.", choose=lambda i, c: 99) == ([1, 4], "ambiguous")
    assert found(secs, "Refer to paragraph 1.", choose=lambda i, c: None) == ([1, 4], "ambiguous")


def test_candidates_are_ranked_and_capped():
    secs = manual()
    r = lookup_section(secs, "Refer to section 2.2.4(b).", limit=4)
    assert r["candidates"][0] == 5 and len(r["candidates"]) == 4
    r = lookup_section(secs, "See the section on dry storage.")
    assert r["candidates"][0] == 4 and 3 in r["candidates"]
    assert set(r) == {"sections", "step", "number", "remainder", "remainder_start", "remainder_end", "candidates", "note",
                      "section_number", "section_title", "is_named_section"}
    assert r["step"] in STEPS


def test_number_is_the_mention_that_answered_and_prose_label_words_do_not_hijack():
    secs = manual()
    r = lookup_section(secs, "Since 2019, follow 3.")
    assert (r["sections"], r["number"]) == ([6], "3")
    assert found(secs, "Step 1: refer to section 3.") == ([6], "exact")
    assert found(secs, "In the company's policy, section 2.1 applies to the employee's conduct.") == ([3], "exact")


def test_remainder_marker_at_a_line_start_beats_one_in_prose_and_the_heading_is_not_a_paragraph():
    secs = [sec("5", "Duties of the operator in respect of records and monthly reporting", 1,
                "The duties below apply, subject to paragraph (b) and (c) of this section.\n(a) keep records\n(b) report monthly"),
            sec("6", "Cold storage requirements for perishable goods in transit and at rest", 1,
                "First body paragraph, long enough to be counted as one by the rules.\n\nSecond body paragraph, long enough too.")]
    r = lookup_section(secs, "See section 5(b).")
    assert secs[0]["text"][r["remainder_start"]:] == "(b) report monthly"
    r = lookup_section(secs, "See section 6, paragraph 1.")
    assert secs[1]["text"][r["remainder_start"]:r["remainder_end"]].startswith("First body paragraph")


def test_nothing_fits():
    r = lookup_section(manual(), "Refer to section 9.4.")
    assert (r["sections"], r["step"], r["number"]) == ([], "none", "9.4")
    r = lookup_section(manual(), "Just do it.")
    assert (r["sections"], r["step"]) == ([], "none")


# --------------------------------------------------------------------------- the tree


def test_tree_lookup_builds_the_index_once_and_is_exported():
    secs = manual()
    text = "".join(s["text"] + "\n" for s in secs)
    pos, start = [], 0
    for s in secs:
        pos.append((start, start + len(s["text"]) + 1))
        start += len(s["text"]) + 1

    class Ext:
        pass

    ext = Ext()
    ext.text = text
    sections = [{k: v for k, v in s.items() if k != "text"} | {"start": a, "end": b, "confidence": None}
                for s, (a, b) in zip(secs, pos, strict=True)]
    tree = SectionTree(sections=sections, mode="free", model=None, pages=1, usage={}, seconds=0.0, extraction=ext)  # type: ignore[arg-type]
    r = tree.lookup("Refer to section 2.2.4(b).")
    assert (r["sections"], r["step"], r["remainder"]) == ([5], "parent", "(b)")
    assert tree.text[pos[5][0]:pos[5][1]][r["remainder_start"]:r["remainder_end"]] == "(b)"
    assert tree._lookup_index is not None and tree.lookup("See 3.1.")["sections"] == [7]
    assert tree.lookup("Refer to section 2.2.4(b).", strict=True)["sections"] == []
    assert section_anything.lookup_section is lookup_section and section_anything.SectionIndex is SectionIndex
    assert "Lookup" in section_anything.__all__ and "lookup_section" in section_anything.__all__


# --------------------------------------------------------------------------- weak spots found on real instructions (F189)


def test_letter_prefixed_numbers_are_numbers():
    """"S1.3.1", "A1.2" and "B12" were not read, so the next number in the line was used instead."""
    ms = mentions("Section S1.3.1 (Table S1.1(1): item 26); see A1.2 and item B12.")
    assert [(m.label, m.num) for m in ms] == [("section", "S1.3.1"), (None, "S1.1(1)"), ("item", "26"), (None, "A1.2"),
                                               ("item", "B12")]
    assert number_path("S1.3.1") == ("s", "1", "3", "1") and number_path("B12") == ("b", "12")
    # the shorthand "s3(1)" is still the label "s"; a bare "A4" or "Q3" in prose is not a citation
    assert [(m.label, m.num) for m in mentions("see s. 3, s 4, s3(1) and §4(b)")] == [("s", "3"), ("s", "4"), ("s", "3(1)"),
                                                                                         ("§", "4(b)")]
    assert [m.num for m in mentions("Print on A4 paper in Q3, then follow 3.")] == ["3"]
    assert found(manual(), "Print on A4 paper in Q3, then follow 3.") == ([6], "exact")
    secs = [sec("Part S1.1", "General", 1), sec("S1.1.1", "Terms", 2), sec("Part S1.3", "Reports", 1), sec("S1.3.1", "Scope", 2)]
    assert found(secs, "Section S1.3.1 (Table S1.1(1): item 26)") == ([3], "parent")
    assert found(secs, "See S1.1.1.") == ([1], "exact")


def test_chained_citation_is_read_from_the_outer_end_inward():
    """"subparagraph (e) of paragraph (1) of Section 8": 8, then (1), then (e); the bare "(1)" is not a section."""
    secs = [sec("1", "Scope", 1, "(1) one\n(e) five"), sec("7", "Fees", 1),
            sec("8", "Margins", 1, "(1) first:\n(a) aa\n(e) ee\n(2) second"), sec("9", "Duties", 1)]
    r = lookup_section(secs, "subparagraph (e) of paragraph (1) of Section 8")
    assert (r["sections"], r["step"], r["remainder"]) == ([2], "parent", "(1)(e)")
    assert secs[2]["text"][r["remainder_start"]:r["remainder_end"]] == "(1)"
    assert found(secs, "paragraph (1) of Section 8") == ([2], "parent")
    # a stored level in the chain is walked through; an outer scope that is not stored falls back to the next one
    secs = [sec("7", "Fees", 1), sec("8", "Margins", 1, "(1) first\n(2) second"), sec("8.1", "Initial", 2, "(a) aa\n(2) bb")]
    assert found(secs, "paragraph 1 of section 8") == ([2], "exact")
    r = lookup_section(secs, "item (2) of paragraph 8.1 of section 8")
    assert (r["sections"], r["step"], r["remainder"]) == ([2], "parent", "(2)")
    assert found(secs, "item (2) of section 8 of Part 9") == ([1], "parent")
    # the outer end of the chain carried by two sections: the ambiguity on "8" is what is decided, not the bare inner
    # "(1)"; here the main text's 8, since the citation names no back-matter part (F200), and the schedule's 8 when
    # it names the schedule
    secs = [sec("1", "Scope", 1), sec("8", "Margins", 1, "(1) first"), sec("Schedule 2", "Forms", 1), sec("8", "Fee form", 2)]
    r = lookup_section(secs, "subparagraph (e) of paragraph (1) of section 8")
    assert (r["sections"], r["step"], r["number"], r["remainder"]) == ([1], "parent", "8", "(1)(e)")
    r = lookup_section(secs, "subparagraph (e) of paragraph (1) of section 8 of Part 9")  # an outer link not stored
    assert (r["sections"], r["step"], r["number"]) == ([1], "parent", "8")
    assert found(secs, "subparagraph (e) of paragraph (1) of item 8 of Schedule 2")[0] == [3]
    secs = [sec("1", "Scope", 1), sec("8", "Margins", 1, "(1) first"), sec("Part 2", "Forms", 1), sec("8", "Fee form", 2)]
    r = lookup_section(secs, "subparagraph (e) of paragraph (1) of section 8")  # neither is back matter: still a tie
    assert (sorted(r["sections"]), r["step"], r["number"]) == ([1, 3], "ambiguous", "8")
    # a unique inner link under one of the repeated outer sections decides
    secs = [sec("Part 1", "A", 1), sec("Schedule 1", "S", 2), sec("1", "x", 3), sec("2", "y", 3), sec("Schedule 2", "T", 2),
            sec("1", "x", 3), sec("2", "y", 3), sec("Part 1", "A again", 1), sec("5", "z", 2)]
    assert found(secs, "paragraph 2 of Schedule 2 of Part 1") == ([6], "exact")


def test_a_number_at_the_start_of_the_title_is_indexed_like_a_stored_one():
    secs = [sec("", "Section 7 Access", 1, "text"), sec("", "Section 7b Monitoring", 1, "(1) one\n(3) three"),
            sec("", "S1.3.1 Scope", 1, "body"), sec("", "Part S1.3 Information", 1), sec("", "3D printing", 1)]
    assert section_numbers(secs) == ["Section 7", "Section 7b", "S1.3.1", "Part S1.3", ""]
    r = lookup_section(secs, "Section 7b(3)")
    assert (r["sections"], r["step"], r["remainder"]) == ([1], "parent", "(3)")
    assert (r["section_number"], r["section_title"]) == ("Section 7b", "Monitoring")  # an exact 7b beats the parent 7
    assert found(secs, "Section 7") == ([0], "exact")
    assert found(secs, "Section S1.3.1 (item 26)") == ([2], "parent")


def test_a_number_at_the_start_of_the_body_needs_a_sibling_run():
    """Headings that print the number after the title: "Training" / "24.—(1) Each team must"."""
    def body(number: str, title: str, text: str, parent: int) -> dict:
        return {"number": number, "title": title, "level": 2, "flags": [], "parent": parent, "text": f"{title}\n{text}"}

    secs = [sec("PART 3", "Duties", 1), body("", "Training", "24.—(1) Each team must—\n(a) train", 0),
            body("", "Supervision", "25. —(1) The body must", 0), body("", "Approvals", "26A. No person may", 0),
            body("", "Records", "1. Keep the following:\n2. Files", 0)]
    assert section_numbers(secs) == ["PART 3", "24", "25", "26A", ""]
    r = lookup_section(secs, "item 25(1)")
    assert (r["sections"], r["step"], r["remainder"]) == ([2], "parent", "(1)")
    assert (r["section_number"], r["section_title"]) == ("25", "Supervision")
    assert secs[2]["text"][r["remainder_start"]:r["remainder_end"]] == "(1)"
    assert found(secs, "item 26A") == ([3], "exact")
    # numbered lists in the bodies are not heading numbers: the numbers do not form a run
    lists = [sec("A", "Intro", 1), body("", "Steps", "1. The first\n2. The second", 0), body("", "More", "1. The first", 0),
             body("", "Last", "1. The only", 0)]
    assert section_numbers(lists) == ["A", "", "", ""]
    ranges = [sec("A", "Intro", 1), body("", "Timing", "2 - 3 weeks after onset", 0), body("", "Dose", "5 - 10 mg daily", 0)]
    assert section_numbers(ranges) == ["A", "", ""]
    # a single numbered sibling is not a run either, and a stored number is never replaced
    assert section_numbers([sec("A", "Intro", 1), body("", "Steps", "5. The first", 0)]) == ["A", ""]
    assert section_numbers([sec("A", "Intro", 1), body("3", "Steps", "5. The first", 0), body("", "More", "6. x", 0),
                            body("", "Last", "7. y", 0)]) == ["A", "3", "6", "7"]
    assert SectionIndex(secs).number_of(2) == "25" and SectionIndex(secs).title_of(2) == "Supervision"
    assert section_anything.section_numbers is section_numbers


# --------------------------------------------------------------------------- back matter and sub-numbers (F200)


def test_headings_that_open_a_back_matter_part():
    assert _opens_part("SCHEDULE 2 Fees") == ("schedule", "2")
    assert _opens_part("FIRST SCHEDULE") == _opens_part("Schedule 1") == _opens_part("SCHEDULE I") == ("schedule", "1")
    assert _opens_part("Third Schedule [see section 38]") == ("schedule", "3")
    assert _opens_part("135[Fourth Schedule Fees") == ("schedule", "4")  # an editorial marker in front
    assert _opens_part("Appendix B: Forms") == ("appendix", "b")
    assert _opens_part("Annex IV List of sites") == ("annex", "4")
    assert _opens_part("FORM-I Application form") == ("form", "1")
    assert _opens_part("Form IV-A") == ("form", "iv-a")
    assert _opens_part("SCHEDULES SCHEDULE 1") == ("schedule", "1")
    assert _opens_part("SCHEDULE") == _opens_part("THE SCHEDULE") == _opens_part("SCHEDULES") == ("schedule", None)
    for heading in ("Schedule of fees", "Annex I to another report", "Forms", "3 Forms", "Schedule", "Form and manner of reporting",
                    "Reinforcement Schedules", "PART 2 SCHEDULE TO THE PLAN", "ANNEX LIST OF SERVICES"):
        assert _opens_part(heading) is None, heading


def handbook_with_schedule() -> list[dict]:
    """A main text in two parts and a schedule that repeats its numbers."""
    return [sec("Part 1", "General", 1), sec("1", "Scope", 2), sec("2", "Terms", 2, "(1) In this text: (26) a term"),
            sec("Part 2", "Duties", 1), sec("3", "Records", 2), sec("6", "Members", 2, "(1) one\n(4) four"),
            sec("Schedule 1", "Forms", 1), sec("1", "Form fields", 2), sec("2", "Form rules", 2), sec("3", "Form index", 2),
            sec("Schedule 6", "Changes", 1), sec("1", "Interpretation", 2), sec("4", "Open requests", 2)]


def test_a_number_a_schedule_repeats_goes_to_the_main_text_unless_the_schedule_is_named():
    secs = handbook_with_schedule()
    assert found(secs, "section 2(1)") == ([2], "parent")  # was ambiguous between 2 and the schedule's 2
    assert found(secs, "section 3") == ([4], "exact")
    assert found(secs, "Schedule 1, item 2") == ([8], "exact")
    assert found(secs, "item 2 of Schedule 1") == ([8], "exact")
    assert found(secs, "paragraph 3 of the Schedule") == ([9], "exact")  # a part named without a number: back matter
    # "6(1)" is section 6, paragraph (1), not paragraph 1 of Schedule 6; naming the schedule gives the schedule's
    r = lookup_section(secs, "section 6(1)")
    assert (r["sections"], r["step"], r["remainder"]) == ([5], "parent", "(1)")
    assert found(secs, "section 6(4)") == ([5], "parent")
    assert found(secs, "Schedule 6, paragraph 1") == ([11], "exact")
    # still several in the main text, or only headings that print another word: no guess
    twice = [sec("2", "Terms", 1), sec("Part 2", "Duties", 1), sec("2", "Terms again", 2), sec("Schedule 2", "Forms", 1)]
    assert found(twice, "section 2(1)")[1] == "ambiguous"
    words = [sec("Chapter 6", "Requests", 1), sec("6.1", "Form", 2), sec("Schedule 6", "Changes", 1)]
    assert found(words, "section 6(2)")[1] == "ambiguous"  # "section 6" is neither "Chapter 6" nor "Schedule 6"


def test_a_flat_tree_puts_back_matter_after_the_first_heading_that_opens_a_part():
    def flat(number: str, title: str, text: str = "") -> dict:
        return {"number": number, "title": title, "level": 1, "flags": [], "parent": None, "text": f"{title}\n{text}"}

    secs = [flat("1", "Short title"), flat("2", "Terms", "(1) In this text: (ga) a term"), flat("3", "Duties"),
            flat("", "FIRST SCHEDULE Application"), flat("1.", "General information"), flat("2.", "Details of applicant"),
            flat("", "FORM B Certificate"), flat("1.", "Certificate number"),
            flat("", "SECOND SCHEDULE Fees"), flat("1.", "Fee table")]
    assert found(secs, "section 2(1), item (ga)") == ([1], "parent")
    assert found(secs, "item 1") == ([0], "exact")
    assert found(secs, "First Schedule, Form A, item 1") == ([4], "exact")  # Form A is not a heading; the schedule is
    assert found(secs, "Form B, item 1") == ([7], "exact")
    assert found(secs, "Second Schedule, item 1") == ([9], "exact")
    # a part listed twice among the top-level headings (a contents line first) opens at its second heading
    listed = [flat("", "SCHEDULE 1"), flat("1", "Scope"), flat("2", "Terms"), flat("", "SCHEDULE 1"), flat("1", "Fees"), flat("2", "Rates")]
    assert found(listed, "section 2") == ([2], "exact")
    assert found(listed, "Schedule 1, item 2") == ([5], "exact")


def test_a_sub_number_after_the_unit_stays_in_the_unit():
    """"section 2(1), item (26)": (26) is a part of 2(1), not the section 26; the "first number is no section" rule
    still lets "Since 2019, follow 26" find 26."""
    secs = [sec(str(n), f"Topic {n}", 1, "(1) In this text: (26) a term") for n in (1, 2, 11, 26, 47, 59)]
    r = lookup_section(secs, "section 2(1), item (26)")
    assert (r["sections"], r["step"], r["remainder"]) == ([1], "parent", "(1)(26)")
    assert found(secs, "section 2(1), items (47) to (50)") == ([1], "parent")
    assert found(secs, "section 59(4), item (i)") == ([5], "parent")
    assert found(secs, "Since 2019, follow 26.") == ([3], "exact")


def test_an_of_chain_keeps_an_inner_number_that_carries_the_outer_one():
    secs = [sec("Chapter 2", "Members", 1), sec("Part 2.2", "Cover", 2), sec("2.2.4", "Claims", 3),
            sec("Part 2.4", "Training", 2), sec("2.4.1", "Courses", 3)]
    assert found(secs, "Part 2.4 of Chapter 2") == ([3], "exact")  # not 2.2.4
    assert found(secs, "section 4 of Part 2.2") == ([2], "exact")
    # a chain under a scope is joined before its members are tried one at a time
    secs = [sec("Part 1", "General", 1), sec("8", "Dues", 2), sec("Schedule 2", "Rates", 1), sec("8", "Rate table", 2),
            sec("8.2", "Late rates", 3)]
    assert found(secs, "section 8 paragraph 2 of Schedule 2") == ([4], "exact")
    assert found(secs, "section 8 of Schedule 2") == ([3], "exact")


def test_a_lettered_number_not_stored_lands_on_the_one_before_it_in_its_series():
    secs = [sec("19", "Other", 1)] + [sec(f"19{c}", f"Topic {c}", 1) for c in "ABCM"] + [sec("20", "Next", 1)]
    r = lookup_section(secs, "item 19T")
    assert (r["sections"], r["step"], r["remainder"]) == ([4], "parent", "")  # 19M, not 19 with a part "(t)"
    assert r["note"].startswith("not stored")
    assert found(secs, "item 19B") == ([2], "exact")
    secs = [sec("10", "Exemptions", 1), sec("10A", "First", 1), sec("10C", "Third", 1), sec("11", "Next", 1)]
    assert found(secs, "item 10E") == ([2], "parent")
    # no stored series: the parent fallback as before
    r = lookup_section([sec("52", "Disclosure", 1), sec("53", "Next", 1)], "item 52B")
    assert (r["sections"], r["step"], r["remainder"]) == ([0], "parent", "(b)")


def test_a_named_part_scopes_a_unit_the_tree_keeps_beside_its_part():
    """"First Schedule, Part 1, item 10(10)" when the tree put Part 1 one level deeper than its items."""
    secs = [sec("1", "Scope", 1), sec("10", "Fees", 1), sec("", "FIRST SCHEDULE", 1), sec("Part 1", "Terms of the plan", 3),
            sec("9", "Exceptions", 2), sec("10", "Conditions", 2, "(1) one\n(10) ten")]
    r = lookup_section(secs, "First Schedule, Part 1, item 10(10)")
    assert (r["sections"], r["step"], r["remainder"]) == ([5], "parent", "(10)")
    assert found(secs, "item 10") == ([1], "exact")  # the main text's 10 when no part is named
    assert found(secs, "Part 1, item 10(10)") == ([3], "parent")  # no named part: the stored Part 1, as before



def test_review_cases_for_back_matter_and_sub_numbers():
    """Cases from the code review of the F200 changes."""
    def flat(number: str, title: str) -> dict:
        return {"number": number, "title": title, "level": 1, "flags": [], "parent": None, "text": title}

    # an "of" scope keeps to sections under it: not the main text's 2.2 for "paragraph 2 of Schedule 2"
    secs = [sec("2", "Terms", 1), sec("2.2", "More terms", 2), sec("Schedule 2", "Forms", 1), sec("Part 1", "Fields", 2),
            sec("2", "Field rules", 3)]
    assert found(secs, "paragraph 2 of Schedule 2") == ([4], "exact")
    # a part the context names scopes a tie in a flat tree, as a context does
    secs = [flat("1", "Scope"), flat("3", "Duties"), flat("", "SCHEDULE 2"), flat("3", "Fee duties")]
    assert found(secs, "paragraph 3", context="Schedule 2") == ([3], "context")
    assert found(secs, "paragraph 3") == ([1], "exact")
    # a lower-case part word with a number names the part; a plural with letters does too
    secs = [sec("6", "Members", 1, "(1) one"), sec("Exhibit 6", "Charts", 1), sec("1", "Chart rules", 2)]
    assert found(secs, "see exhibit 6(1)") == ([2], "exact")
    secs = [sec("3", "Duties", 1), sec("Appendix A", "Forms", 1), sec("3", "Form duties", 2), sec("Appendix B", "Lists", 1)]
    assert found(secs, "Appendices A and B, item 3") == ([2], "exact")
    # "the first form it took" names no part, so the main text still wins the tie
    assert found(secs, "apply section 3 in the first form it took") == ([0], "exact")
    # one lettered sibling is no series: "2b" stays part (b) of 2
    r = lookup_section([sec("2", "Terms", 1), sec("2a", "More", 1), sec("3", "Next", 1)], "section 2b")
    assert (r["sections"], r["step"], r["remainder"]) == ([0], "parent", "(b)")
    # a figure labelled "Exhibit 1" in the body of a flat report does not start its back matter; "APPENDIX A" does
    secs = [flat("1", "Intro"), flat("", "Exhibit 1: Revenue chart"), flat("2", "Results"), flat("3", "Outlook"),
            flat("", "APPENDIX A"), flat("2", "Data")]
    assert found(secs, "section 2") == ([2], "exact")
    # two citations of the same kind are not a unit and its part
    assert found([sec("2", "Terms", 1), sec("26", "Other", 1)], "section 2.9, section 26") == ([1], "exact")
    assert [(m.label, m.num) for m in mentions("points (47) to (50); items 3 and 4")] == [
        ("point", "(47)"), (None, "(50)"), ("item", "3"), (None, "4")]


# --------------------------------------------------------------------------- label words and printed forms (F215, F225, F226)


def standard_with_annex() -> list[dict]:
    """A standard whose clauses print their word, and an annex of test methods numbered 2.1, 2.3, 3.2; the tree keeps
    every heading at the top level."""
    return [sec("Clause 1", "Scope", 1), sec("Clause 2", "Terms", 1, "(1) unit\n(3) batch"), sec("Clause 3", "Limits", 1),
            sec("Annex A", "Test methods", 1), sec("2.1", "Sampling", 1), sec("2.3", "Ageing", 1), sec("3.2", "Reporting", 1)]


def test_a_bracketed_part_stays_in_the_heading_that_prints_the_word():
    """"Clause 2(3)" is part (3) of Clause 2, not a heading printed "2.3" outside it."""
    secs = standard_with_annex()
    r = lookup_section(secs, "Clause 2(3)")
    assert (r["sections"], r["step"], r["remainder"]) == ([1], "parent", "(3)")
    assert secs[1]["text"][r["remainder_start"]:r["remainder_end"]] == "(3)"
    assert found(secs, "Clause 3(2), item (a)") == ([2], "parent")
    assert found(secs, "Clause 2, point (3)") == ([1], "parent")  # a deeper word after a comma is read the same way
    assert found(secs, "Clause 2.3") == ([5], "exact")  # the printed form "2.3" keeps its heading
    assert found(secs, "See 2.3.") == ([5], "exact")
    # a heading inside the unit still answers: here 2.3 is a sub-clause of Clause 2, nested or side by side
    nested = [sec("Clause 1", "Scope", 1), sec("Clause 2", "Terms", 1), sec("2.3", "Batch", 2), sec("Clause 3", "Limits", 1)]
    assert found(nested, "Clause 2(3)") == ([2], "exact")
    flat = [sec("Part 1", "General", 1), sec("1.1", "Scope", 1), sec("Part 2", "Use", 1), sec("2.3", "Cleaning", 1),
            sec("Part 3", "Care", 1)]
    assert found(flat, "Part 2, item 3") == ([3], "exact")
    # a number read under a separate context is left as it was
    ctx = [sec("Chapter 1", "Basics", 1), sec("Clause 2", "Terms", 2), sec("Chapter 2", "Use", 1), sec("2.2", "Setup", 2),
           sec("2.2.1", "Mounting", 3)]
    assert found(ctx, "clause 2(1)", context="In chapter 2") == ([4], "exact")


def test_label_words_must_agree_when_the_document_prints_the_cited_word():
    """"Annex VII" is not "Chapter VII" in a document with annexes. A word its headings never print is still not
    matched by name, and "section" names any heading."""
    secs = [sec("Chapter VI", "Operation", 1), sec("Chapter VII", "Maintenance", 1), sec("Annex VI", "Wiring tables", 1),
            sec("Appendix F", "Spare parts", 1)]
    assert found(secs, "Annex VII") == ([], "none")
    assert found(secs, "Annex VI") == ([2], "exact")
    assert found(secs, "Chapter VII") == ([1], "exact")
    assert found(secs, "VII") == ([1], "exact")
    assert found(secs, "Section VII") == ([1], "exact")
    assert found(secs, "Part VII") == ([1], "exact")  # no heading prints "Part"
    assert found(secs, "Section F") == ([3], "exact")
    assert found(secs, "Annex VII(2)") == ([], "none")  # nor is Chapter VII the parent of a part of Annex VII
    chapters = [sec("Chapter 1:", "Introduction", 1), sec("Part 1.2", "Terms", 2), sec("1.2.3", "Meaning of device", 3),
                sec("Chapter 2:", "Operation", 1)]
    assert found(chapters, "item 1") == ([0], "exact")
    r = lookup_section(chapters, "clause 1.2.3(2) (table item 1)")
    assert (r["sections"], r["step"]) == ([2], "parent")  # the number in brackets is a part of 1.2.3


def test_a_number_in_brackets_after_its_unit_stays_in_the_unit():
    """"clause 1.2.3(2) (table item 2)" is in 1.2.3 even when a plain "2" is stored; "Since 2019, follow 2" still finds 2,
    and a cross-reference in brackets is read as it is outside them."""
    secs = [sec("1", "General", 1), sec("1.2", "Terms", 2), sec("1.2.3", "Limits", 3), sec("2", "Other", 1)]
    assert found(secs, "clause 1.2.3(2) (table item 2)") == ([2], "parent")
    assert found(secs, "Since 2019, follow 2.") == ([3], "exact")
    assert found(secs, "clause 1.2.3(2) (see item 2)") == found(secs, "clause 1.2.3(2), see item 2")


def test_the_child_rule_needs_the_whole_first_number():
    """"Clause 38(1), point (a)" never lands on a "Clause 47a" that the tree nests under Clause 38."""
    secs = [sec("Clause 38", "Penalties", 1), sec("Chapter X", "Closing notes", 2), sec("Clause 47", "Review", 3),
            sec("Clause 47a", "Expiry", 3)]
    r = lookup_section(secs, "Clause 38(1), point (a)")
    assert (r["sections"], r["step"], r["remainder"]) == ([0], "parent", "(1)(a)")
    assert found(secs, "Clause 47a") == ([3], "exact")


def test_numbers_printed_in_titles_with_a_colon_a_two_letter_suffix_or_a_dotted_appendix():
    secs = [sec("", "2.2.4: Process calls", 1), sec("", "Appendix A.2. Module listing", 1),
            sec("", "Clause 8ab Data exchange", 1, "(14) the record:\n(c) its date"), sec("", "2nd edition notes", 1),
            sec("", "Clause 4th review", 1), sec("", "5G: The next network", 1), sec("", "3D. Printing", 1)]
    assert section_numbers(secs) == ["2.2.4", "Appendix A.2", "Clause 8ab", "", "", "", ""]
    assert SectionIndex(secs).title_of(1) == "Module listing"
    assert found(secs, "Section 2.2.4") == ([0], "exact")
    assert found(secs, "Section A.2") == ([1], "exact")
    assert found(secs, "Clause 8ab(14), point (c)") == ([2], "parent")


def test_two_lower_case_letters_after_a_label_word_and_their_series():
    assert [(m.label, m.num) for m in mentions("Clause 8ab(14), point (c); the 2nd and 4th steps; 5pm")] == [
        ("clause", "8ab(14)"), ("point", "(c)")]
    assert number_path("8ab(14)") == ("8", "ab", "14")
    # an inserted unit that is not stored lands on the one it follows: "27da" after 27d, "27ia" after 27i
    secs = [sec("Clause 27", "Scope", 1), sec("Clause 27a", "Forms", 1), sec("Clause 27d", "Fees", 1),
            sec("Clause 27i", "Records", 1), sec("Clause 28", "Review", 1)]
    r = lookup_section(secs, "Clause 27da")
    assert (r["sections"], r["step"]) == ([2], "parent") and r["note"].startswith("not stored")
    assert found(secs, "Clause 27ia") == ([3], "parent")
    # the order is the stored series': upper-case doubled letters run on after Z, lower-case ones are alphabetical
    secs = [sec("587", "Base", 1), sec("587Y", "Y", 1), sec("587Z", "Z", 1), sec("587AA", "AA", 1), sec("588", "Next", 1)]
    assert found(secs, "item 587BB") == ([3], "parent")
    assert found(secs[:3] + secs[4:], "section 587aa") == ([2], "parent")
    secs = [sec("Clause 8", "Base", 1), sec("Clause 8a", "A", 1), sec("Clause 8aa", "AA", 1), sec("Clause 8ab", "AB", 1),
            sec("Clause 9", "Next", 1)]
    assert found(secs, "Clause 8b") == ([3], "parent")


def test_lettered_numbers_in_titles_need_their_series():
    secs = [sec("11", "Monitoring", 1), sec("", "11A. Conditions to meet", 1), sec("", "11B Effects of a missed condition", 1),
            sec("", "3D printing", 1), sec("", "5G: Networks", 1), sec("12", "Reporting", 1)]
    assert section_numbers(secs) == ["11", "11A", "11B", "", "", "12"]
    assert found(secs, "Section 11A(1)") == ([1], "parent")
    r = lookup_section(secs, "item 11B(1)")
    assert (r["sections"], r["step"], r["section_number"], r["section_title"]) == ([2], "parent", "11B", "Effects of a missed condition")


def test_appendix_letters_printed_without_a_dot_need_a_run():
    secs = [sec("1", "Introduction", 1), sec("2", "Results", 1), sec("", "A Dataset Construction", 1),
            sec("", "B Evaluation Protocol", 1), sec("", "C Prompt Templates", 1)]
    assert section_numbers(secs) == ["1", "2", "A", "B", "C"]
    assert SectionIndex(secs).title_of(3) == "Evaluation Protocol"
    assert found(secs, "See Appendix B, paragraph 2.") == ([3], "parent")
    # one or two such titles are titles, not numbers
    assert section_numbers([sec("1", "Introduction", 1), sec("", "A Note on Terms", 1), sec("2", "Results", 1)]) == ["1", "", "2"]
    assert section_numbers([sec("1", "Intro", 1), sec("", "A Study of Lenses", 1), sec("", "B Vitamins", 1)]) == ["1", "", ""]


def test_lower_case_appendix_letters():
    assert [(m.label, m.num) for m in mentions("see appendix b and appendix c.2")] == [("appendix", "b"), ("appendix", "c.2")]
    assert [(m.label, m.num) for m in mentions("Please schedule a review of item 3.")] == [("item", "3")]
    assert [(m.label, m.num) for m in mentions("Annex a copy of the notice to section 5.")] == [("section", "5")]
    assert found(manual(), "appendix b") == ([11], "exact")


def test_the_usual_depth_of_a_word_never_moves_a_citation_into_back_matter():
    """The word "Clause" sits mostly at depth 3 here (under chapter and section) and so does the annex's own Clause 2;
    "Clause 2, point (13)" names no annex, so it stays with the main text's Clause 2."""
    secs = [sec("Chapter I", "Common rules", 1), sec("Clause 1", "Scope", 2), sec("Clause 2", "Terms", 2),
            sec("Chapter II", "Specific rules", 1), sec("Section 1", "Small units", 2), sec("Clause 3", "Size", 3),
            sec("Clause 4", "Weight", 3), sec("Clause 5", "Height", 3), sec("Part 8", "Annexes", 1),
            sec("Annex I", "Unit definitions", 2), sec("Clause 2", "Unit sizes", 3)]
    assert SectionIndex(secs).depth_of("clause") == 3
    assert found(secs, "Clause 2, point (13)") == ([2], "parent")
    assert found(secs, "Annex I, Clause 2")[0] == [10]


def test_the_section_sign_is_a_label_word_in_citations_and_in_headings():
    """A manual whose sections print "§ 4.2 Title." with an empty number field, after a contents list that the tree keeps
    as sections numbered "4.1", "4.2" ...: "§ 4.2(b)" is § 4.2 with the remainder (b), not "Part 4" plus "(2)" and not
    the contents line; a cross-reference the tree kept as a heading ("§ 4.2.) See ...") is no heading."""
    secs = [sec("Part 4", "Maintenance", 1), sec("4.1", "Scope.", 2), sec("4.2", "Lubrication.", 2), sec("4.3", "Filters.", 2),
            sec("", "§ 4.1 Scope.", 2, "This part covers the pumps."),
            sec("", "§ 4.2 Lubrication.", 2, "(a) Grease monthly.\n(b) Oil yearly."),
            sec("", "§ 4.2.) See the chart below for grades.", 3), sec("", "§ 4.3 Filters.", 2, "(a) Replace yearly.")]
    assert section_numbers(secs) == ["Part 4", "4.1", "4.2", "4.3", "§ 4.1", "§ 4.2", "", "§ 4.3"]
    assert SectionIndex(secs).title_of(5) == "Lubrication."
    r = lookup_section(secs, "§ 4.2(b)")
    assert (r["sections"], r["step"], r["remainder"], r["section_number"]) == ([5], "parent", "(b)", "§ 4.2")
    assert secs[5]["text"][r["remainder_start"]:r["remainder_end"]] == "(b)"
    assert found(secs, "§ 4.2") == ([5], "exact")
    assert found(secs, "§4.3(a)") == ([7], "parent")
    assert found(secs, "§§ 4.2 and 4.3") == ([5], "exact")
    assert found(secs, "Section 4.1") == ([4], "exact")
    # the same when the number field already holds the sign
    stored = [dict(s) for s in secs]
    stored[5] = sec("§ 4.2", "Lubrication.", 2, "(a) Grease monthly.\n(b) Oil yearly.")
    assert found(stored, "§ 4.2(b)") == ([5], "parent")
    assert found(stored, "§ 4.2") == ([5], "exact")


# --------------------------------------------------------------------------- the named section, or a nearby one


def test_is_named_section_is_true_only_for_the_section_the_citation_names():
    secs = manual()
    assert lookup_section(secs, "Refer to section 2.1.")["is_named_section"] is True  # the number is stored
    assert lookup_section(secs, "Appendix A.1")["is_named_section"] is True
    assert lookup_section(secs, "Check the 'Cold storage' section.")["is_named_section"] is True  # named by its title
    r = lookup_section(secs, "Refer to section 2.2.3.")  # 2.2.3 is not stored: its parent 2.2 answers
    assert (r["sections"], r["step"], r["is_named_section"]) == ([4], "parent", False)
    r = lookup_section(secs, "Refer to section 2.2.4(b).")  # a part deeper than the stored section looks the same
    assert (r["sections"], r["is_named_section"]) == ([5], False)
    r = lookup_section(secs, "Refer to section 2.1, paragraph 2.")
    assert (r["sections"], r["is_named_section"]) == ([3], False)
    r = lookup_section(secs, "Refer to section 9.4.")  # nothing near: no section, and so not the named one
    assert (r["sections"], r["step"], r["is_named_section"]) == ([], "none", False)


def test_is_named_section_is_false_for_several_sections_a_series_neighbour_and_a_fallback_pick():
    twice = [sec("1", "Scope", 1), sec("1", "Scope of the annex", 1), sec("2", "Terms", 1)]
    r = lookup_section(twice, "See 1.")
    assert (r["step"], r["is_named_section"]) == ("ambiguous", False)
    r = lookup_section(twice, "See 1.", choose=lambda _i, cands: cands[1]["index"])
    assert (r["sections"], r["step"], r["is_named_section"]) == ([1], "choice", True)  # picked among the carriers of "1"
    r = lookup_section(twice, "See 7.", choose=lambda _i, cands: cands[0]["index"])
    assert (r["step"], r["is_named_section"]) == ("fallback", False)  # picked among every section
    series = [sec("19", "Pumps", 1), sec("19A", "Valves", 1), sec("19B", "Seals", 1), sec("20", "Filters", 1)]
    r = lookup_section(series, "See section 19D.")
    assert (r["sections"], r["step"], r["is_named_section"]) == ([2], "parent", False)


def test_is_named_section_is_false_when_a_title_answers_for_a_number_that_is_not_stored():
    secs = [sec("1", "Scope", 1), sec("2", "Changes since version 4.1", 1), sec("3", "Terms", 1)]
    r = lookup_section(secs, "4.1")
    assert (r["sections"], r["step"], r["is_named_section"]) == ([1], "title", False)
    r = lookup_section(secs, "4.1", strict=True)
    assert (r["sections"], r["step"]) == ([], "none")
    assert r["note"] == 'section 4.1 is not in the tree; nearest is 2' and r["candidates"][0] == 1


def test_default_results_keep_their_values_when_the_named_section_is_missing():
    secs = manual()
    r = lookup_section(secs, "Refer to section 2.2.3.")
    assert (r["sections"], r["step"], r["number"], r["remainder"]) == ([4], "parent", "2.2.3", "(3)")
    assert (r["section_number"], r["section_title"]) == ("2.2", "Dry storage")


def test_default_note_says_when_a_nearby_section_answers_in_the_words_of_strict():
    secs = manual()
    for instruction, nearest in (("Refer to section 2.2.3.", [4]), ("Refer to section 2.2.4(b).", [5]),
                                 ("item 7 of section 2", [2])):
        r = lookup_section(secs, instruction)
        strict = lookup_section(secs, instruction, strict=True)
        assert (r["sections"], r["is_named_section"], strict["sections"]) == (nearest, False, [])
        assert r["note"] == strict["note"] and " is not in the tree; nearest is " in r["note"]
    assert lookup_section(secs, "Refer to section 2.2.3.")["note"] == "section 2.2.3 is not in the tree; nearest is 2.2"
    assert lookup_section(secs, "Refer to section 2.2.4(b).")["note"] == "section 2.2.4(b) is not in the tree; nearest is 2.2.4"
    titled = [sec("1", "Scope", 1), sec("2", "Changes since version 4.1", 1), sec("3", "Terms", 1)]
    r = lookup_section(titled, "4.1")  # a title answers for a number that is not stored
    assert (r["sections"], r["note"]) == ([1], "section 4.1 is not in the tree; nearest is 2")


def test_default_note_keeps_the_text_it_already_carries():
    series = [sec("19", "Pumps", 1), sec("19A", "Valves", 1), sec("19B", "Seals", 1), sec("20", "Filters", 1)]
    r = lookup_section(series, "See section 19D.")
    assert (r["sections"], r["step"], r["is_named_section"]) == ([2], "parent", False)
    assert r["note"] == "not stored: the section before it in its series; section 19D is not in the tree; nearest is 19B"


def test_default_note_is_unchanged_for_the_named_section_several_sections_none_and_a_fallback_pick():
    secs = manual()
    for instruction in ("Refer to section 2.1.", "Appendix A.1", "Check the 'Cold storage' section."):
        r = lookup_section(secs, instruction)
        assert (r["is_named_section"], r["note"]) == (True, "")
    assert lookup_section(secs, "Refer to section 9.4.")["note"] == "no such number"
    twice = [sec("1", "Scope", 1), sec("1", "Scope of the annex", 1), sec("2", "Terms", 1)]
    assert lookup_section(twice, "See 1.")["note"] == "several sections carry this number"
    r = lookup_section(twice, "See 1.", choose=lambda _i, cands: cands[1]["index"])
    assert (r["step"], r["is_named_section"], r["note"]) == ("choice", True, "")
    r = lookup_section(twice, "See 7.", choose=lambda _i, cands: cands[0]["index"])  # picked among every section
    assert (r["step"], r["is_named_section"], r["note"]) == ("fallback", False, "")


def test_default_note_changes_no_other_field_of_the_result():
    secs = manual()
    r = lookup_section(secs, "Refer to section 2.2.4(b).")
    assert (r["sections"], r["step"], r["number"], r["remainder"]) == ([5], "parent", "2.2.4(b)", "(b)")
    assert (r["section_number"], r["section_title"], r["candidates"][0]) == ("2.2.4", "Shelving", 5)
    for instruction in ("Refer to section 2.2.3.", "Refer to section 2.1, paragraph 2.", "item 7 of section 2"):
        r = lookup_section(secs, instruction)
        assert len(r["sections"]) == 1 and r["is_named_section"] is False
        assert r["note"] == lookup_section(secs, instruction, strict=True)["note"]


def stored_parts():
    para = "The first paragraph of this section runs over more than forty characters."
    return [sec("1", "Scope", 1), sec("2", "Storage", 1),
            sec("2.1", "Cold storage", 2, f"{para}\n\nThe second paragraph is also longer than forty characters.\n\n(a) one\n(b) two"),
            sec("4", "Cleaning", 1), sec("4.1", "Daily cleaning", 2, "(a) wipe the trays\n(b) rinse the racks")]


def test_note_for_a_part_below_a_stored_section_does_not_say_the_section_is_missing():
    secs = stored_parts()
    for strict in (False, True):
        r = lookup_section(secs, "section 2.1, paragraph 2", strict=strict)
        assert r["sections"] == ([] if strict else [2]) and r["is_named_section"] is False
        assert r["note"] == "paragraph 2 of section 2.1 is not a section in the tree; section 2.1 holds it"
        r = lookup_section(secs, "Section 2.1, item (b)", strict=strict)
        assert r["note"] == "(b) of section 2.1 is not a section in the tree; section 2.1 holds it"
    # a paragraph the section's text does not have: nothing is said to hold it
    r = lookup_section(secs, "section 2.1, paragraph 9")
    assert (r["sections"], r["note"]) == ([2], "paragraph 9 of section 2.1 is not a section in the tree; section 2.1 is returned")
    r = lookup_section(secs, "section 2.1, paragraph 9", strict=True)
    assert (r["sections"], r["note"]) == ([], "paragraph 9 of section 2.1 is not a section in the tree; section 2.1 is the nearest")


def test_note_for_a_number_that_is_not_stored_keeps_its_sentence_in_both_modes():
    secs = stored_parts()
    for instruction, note in (("Section 4.1(b)", "section 4.1(b) is not in the tree; nearest is 4.1"),
                              ("Section 4.1.2", "section 4.1.2 is not in the tree; nearest is 4.1")):
        r = lookup_section(secs, instruction)
        assert (r["sections"], r["is_named_section"], r["note"]) == ([4], False, note)
        r = lookup_section(secs, instruction, strict=True)
        assert (r["sections"], r["step"], r["note"]) == ([], "none", note)


def test_note_never_names_one_number_as_both_missing_and_nearest():
    import re

    from section_anything.lookup import _Found, _same_number

    assert _same_number("2.1", "2.1.") and _same_number("B", "Appendix B") and not _same_number("4.1(b)", "4.1")
    index = SectionIndex(stored_parts())
    for strict in (False, True):  # an answer that carries the cited number itself, however the lookup came by it
        for found in (_Found([2], "parent", ("2",), number="2.1"), _Found([2], "title", number="x", missed="2.1"),
                      _Found([2], "exact", number="2.1."), _Found([1, 2], "ambiguous", ("b",), number="2")):
            note = index._absent("see it", found, strict=strict)
            assert "is not in the tree" not in note and "not a section in the tree" in note
    assert index._absent("see it", _Found([1, 2], "ambiguous", ("b",), number="2"), strict=True) \
        == "(b) of section 2 is not a section in the tree; 2 sections are nearest"
    assert index._absent("see it", _Found([2], "title", number="x", missed="2.1")) \
        == "a part below section 2.1 was cited that is not a section in the tree; section 2.1 is returned"
    said = re.compile(r"section (.+) is not in the tree; nearest (?:is|are) (.+?)(?: and \d+ more)?$")
    asked = ["section 2.1, paragraph 2", "Section 2.1, item (b)", "Section 4.1(b)", "Section 4.1.2", "item 7 of section 2",
             "item 2 of section 2", "Section 2.1.3", "Section 2, paragraph 1", "Section 4(a)", "section 1, paragraph 3",
             "Refer to section 2.2.3.", "Refer to section 2.2.4(b).", "Refer to section 2.1, paragraph 2.", "Appendix A.9"]
    for secs in (stored_parts(), manual()):
        for instruction in asked:
            for strict in (False, True):
                m = said.search(lookup_section(secs, instruction, strict=strict)["note"])
                if m:
                    assert not any(_same_number(m.group(1), near) for near in m.group(2).split(", ")), (instruction, m.group(0))


def test_strict_returns_no_section_and_says_which_one_is_nearest():
    secs = manual()
    r = lookup_section(secs, "Refer to section 2.2.3.", strict=True)
    assert (r["sections"], r["step"], r["is_named_section"]) == ([], "none", False)
    assert r["note"] == "section 2.2.3 is not in the tree; nearest is 2.2"
    assert r["candidates"][0] == 4 and r["number"] == "2.2.3"
    assert (r["remainder"], r["remainder_start"], r["section_number"], r["section_title"]) == ("", None, "", "")
    r = lookup_section(secs, "Refer to section 2.2.4(b).", strict=True)
    assert (r["sections"], r["note"]) == ([], "section 2.2.4(b) is not in the tree; nearest is 2.2.4")
    series = [sec("19", "Pumps", 1), sec("19A", "Valves", 1), sec("19B", "Seals", 1), sec("20", "Filters", 1)]
    r = lookup_section(series, "See section 19D.", strict=True)
    assert (r["sections"], r["note"]) == ([], "section 19D is not in the tree; nearest is 19B")


def test_strict_keeps_the_named_section_and_the_sections_that_share_its_number():
    secs = manual()
    for instruction in ("Refer to section 2.1.", "Appendix A.1", "Check the 'Cold storage' section.", "Refer to section 9.4."):
        assert lookup_section(secs, instruction, strict=True) == lookup_section(secs, instruction)
    twice = [sec("1", "Scope", 1), sec("1", "Scope of the annex", 1), sec("2", "Terms", 1)]
    assert lookup_section(twice, "See 1.", strict=True) == lookup_section(twice, "See 1.")  # ambiguous, both listed
    pick = lambda _i, cands: cands[1]["index"]  # noqa: E731
    assert lookup_section(twice, "See 1.", strict=True, choose=pick)["sections"] == [1]


def test_strict_never_asks_choose_to_pick_a_section_for_a_number_that_is_not_stored():
    secs = manual()
    asked = []

    def choose(_instruction, cands):
        asked.append(len(cands))
        return cands[0]["index"]

    assert lookup_section(secs, "Refer to section 9.4.", strict=True, choose=choose)["sections"] == []
    assert lookup_section(secs, "Refer to section 2.2.3.", strict=True, choose=choose)["sections"] == []
    assert asked == []
    assert lookup_section(secs, "Refer to section 9.4.", choose=choose)["step"] == "fallback" and asked


def test_strict_is_an_option_of_the_index_and_the_tree():
    secs = manual()
    assert SectionIndex(secs).lookup("Refer to section 2.2.3.", strict=True)["sections"] == []
    import inspect

    from section_anything.api import SectionTree

    for fn in (lookup_section, SectionIndex.lookup, SectionTree.lookup):
        assert inspect.signature(fn).parameters["strict"].default is False
