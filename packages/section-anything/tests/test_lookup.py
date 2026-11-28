"""Number-first section lookup (`lookup_section`, `SectionIndex`, `SectionTree.lookup`): each step of the design
and each fix for the weak spots found in research finding F178."""

from __future__ import annotations

import section_anything
from section_anything.api import SectionTree
from section_anything.lookup import STEPS, SectionIndex, lookup_section, mentions, number_path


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
    ms = mentions("Refer to section 2.2.4.1(b) paragraph 3 within 30 days; also sec. 3A, Art. IV and § 4(b)")
    assert [(m.label, m.num) for m in ms] == [("section", "2.2.4.1(b)"), ("paragraph", "3"), (None, "30"),
                                               ("sec", "3A"), ("art", "IV"), ("§", "4(b)")]
    assert number_path("2.2.4.1(b)") == ("2", "2", "4", "1", "b")
    assert number_path("2a") == number_path("2A") == number_path("2(a)") == ("2", "a")
    assert number_path("Appendix A") == ("a",) and number_path("Title III") == ("iii",)


def test_ordinals_and_plurals_are_not_numbers():
    assert [m.num for m in mentions("the 2nd and 3rd time, follow the steps in the rules")] == []
    assert [m.num for m in mentions("Apply the rules under section 4.")] == ["4"]


def test_letter_suffix_numbers_are_read_whole():
    """F178 weak spot: "587BB(a)" was not read because only one suffix letter was allowed."""
    assert [m.num for m in mentions("Follow the steps in article587BB(a) exactly.")] == ["587BB(a)"]
    assert number_path("587BB(a)") == ("587", "bb", "a")
    assert [m.num for m in mentions("Review Section 1240L–2(e)(1).")] == ["1240L–2(e)(1)"]  # a dash printed as an en dash
    assert number_path("1240L–2(e)(1)") == ("1240", "l", "2", "e", "1")


# --------------------------------------------------------------------------- step 2: lookup and parent fallback


def test_exact_number_and_label_words_ignored():
    secs = manual()
    assert found(secs, "Refer to section 2.2.4.") == ([5], "exact")
    assert found(secs, "Refer to clause 2.2.4.") == ([5], "exact")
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
            sec("Division 3", "Powers", 2), sec("3", "Saving of laws", 2)]
    assert found(secs, "Refer to § 3.") == ([4], "exact")
    assert found(secs, "Refer to Division 3 of Part 2.")[0] == [3]


# --------------------------------------------------------------------------- steps 5 and 6: paths and context


def test_full_paths_let_a_relative_child_be_found_under_its_context():
    secs = [sec("Article 2", "Lawful basis", 1), sec("2.1", "Consent", 2), sec("2.4", "Contract", 2),
            sec("Article 3", "Rights", 1), sec("3.4", "Erasure", 2)]
    assert found(secs, "In article 2: refer to rule 2.4(a).")[0] == [2]
    assert found(secs, "Under article 3, see paragraph 4.") == ([4], "exact")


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
            sec("299", "Appeals", 1)]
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
    secs = [sec("26", "Regulations", 1), sec("27", "Orders", 1), sec("28", "Procedure for regulations under section 26 or 27", 1)]
    assert found(secs, "Follow Procedure for regulations under section 26 or 27.") == ([2], "title")
    assert found(secs, 'Apply the rules under "Special rule for section 26 cases".') == ([], "none")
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
    assert set(r) == {"sections", "step", "number", "remainder", "remainder_start", "remainder_end", "candidates", "note"}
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
    assert section_anything.lookup_section is lookup_section and section_anything.SectionIndex is SectionIndex
    assert "Lookup" in section_anything.__all__ and "lookup_section" in section_anything.__all__
