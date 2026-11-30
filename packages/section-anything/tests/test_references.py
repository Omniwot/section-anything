"""Internal cross-references: the grammar (`detect`), the resolver (`find_references`) and the
tree, chunker, MCP and CLI entry points."""

from __future__ import annotations

import asyncio
import json
import random
import signal
import time

import pytest

import section_anything
from section_anything.api import SectionTree, TreeDict
from section_anything.chunking import chunk_sections
from section_anything.cli import main
from section_anything.references import STATUSES, Targets, Vocabulary, detect, find_references, referenced_sections

from conftest import body, write_pdf


def sec(number: str, title: str, level: int, text: str = "", flags: list[str] | None = None) -> dict:
    head = f"{number} {title}".strip()
    return {"number": number, "title": title, "level": level, "flags": flags or [], "page_start": 1, "page_end": 1,
            "text": f"{head}\n{text}" if text else head}


def contract(text: str, where: int = 1) -> list[dict]:
    """A flat agreement: clauses 1 to 12 and two schedules with paragraphs; `text` is the body of
    section index `where` (clause 1 by default)."""
    secs = [sec("", "Widget Supply Agreement", 1, flags=["doc_title"])]
    secs += [sec(str(n), f"Clause {n} heading", 1) for n in range(1, 13)]
    secs += [sec("Schedule 1", "Specification", 1), sec("1", "Materials", 2), sec("2", "Tolerances", 2), sec("3", "Tests", 2),
             sec("Schedule 2", "Prices", 1), sec("1", "Base price", 2), sec("2", "Indexation", 2)]
    secs[where] = {**secs[where], "text": secs[where]["text"] + "\n" + text}
    return secs


def links(sections: list[dict], **kw) -> list[tuple]:
    """(matched text, status, targets) per reference."""
    return [(r["text"], r["status"], r["targets"]) for r in find_references(sections, **kw)]


def one(sections: list[dict], k: int = 0) -> dict:
    return find_references(sections)[k]


# --------------------------------------------------------------------------- the grammar


def mentions(text: str, sections: list[dict] | None = None) -> list[tuple]:
    vocab = Vocabulary(Targets(sections or contract("")))
    return [(m.kind.name, m.plural, [(i.path, i.to) for i in m.items]) for m in detect(text, vocab)]


def test_detect_single_list_range_and_nested_path():
    assert mentions("see Section 4.2 for details") == [("section", False, [(("4", "2"), None)])]
    assert mentions("clauses 3, 5 and 9 apply") == [("clause", True, [(("3",), None), (("5",), None), (("9",), None)])]
    assert mentions("sections 4 to 7") == [("section", True, [(("4",), ("7",))])]
    assert mentions("subject to clause 12(3)(a)(ii)") == [("clause", False, [(("12", "3", "a", "ii"), None)])]
    # a list mixed with a nested path and a range: later members fill their leading parts in
    assert mentions("clauses 3, 5(2)(a) to (c) and 9 to 11, and 12(1)(a) and (b)") == [("clause", True, [
        (("3",), None), (("5", "2", "a"), ("5", "2", "c")), (("9",), ("11",)), (("12", "1", "a"), None), (("12", "1", "b"), None)])]


def test_detect_relative_plural_and_abbreviated_forms():
    assert mentions("under subsection (2) or paragraphs (a) to (c)") == [
        ("subsection", False, [(("2",), None)]), ("paragraph", True, [(("a",), ("c",))])]
    assert mentions("subsections (2) and (3) apply") == [("subsection", True, [(("2",), None), (("3",), None)])]
    for text in ("Sec. 5", "Sect. 5", "§ 5", "§5", "s. 5", "section 5", "SECTION 5"):
        assert mentions(f"as in {text} here") == [("section", False, [(("5",), None)])], text
    assert mentions("ss. 4 and 5") == [("section", True, [(("4",), None), (("5",), None)])]
    assert mentions("§§ 4-6 and Secs. 8 and 9") == [("section", True, [(("4",), ("6",))]),
                                                    ("section", True, [(("8",), None), (("9",), None)])]
    assert mentions("Sections 3.1–3.3") == [("section", True, [(("3", "1"), ("3", "3"))])]
    assert mentions("Art. 5, para. 2 and Sch. 1") == [("article", False, [(("5",), None)]), ("paragraph", False, [(("2",), None)]),
                                                      ("schedule", False, [(("1",), None)])]


def test_detect_leaves_ordinary_words_and_quantities_alone():
    assert mentions("the first part of the section on clauses and a schedule") == []
    assert mentions("in part 2 of the experiment") == []  # "Part" as a division is capitalised
    assert mentions("J. S. 5 Smith") == []  # initials, not "s. 5"
    assert mentions("section 5 and 12 months later") == [("section", False, [(("5",), None)])]
    assert mentions("within section 5 or 30 days") == [("section", False, [(("5",), None)])]
    assert mentions("Regulation (EU) 2016/679 and section 10:30") == []
    assert mentions("see Section 4-7 of the manual") == [("section", False, [(("4", "7"), None)])]  # one number with a hyphen
    assert mentions("Section A applies") == []  # this document numbers nothing with letters
    lettered = [sec("A", "Scope", 1), sec("A.1", "Terms", 2), sec("B", "Use", 1)]
    assert mentions("Section A.1 and Appendix B apply", lettered) == [
        ("section", False, [(("a", "1"), None)]), ("appendix", False, [(("b",), None)])]


def test_detect_reads_the_qualifier_and_the_document_meant():
    vocab = Vocabulary(Targets(contract("")))

    def marks(text: str) -> list[tuple]:
        return [(m.kind.name, m.marker, m.why, m.scope, m.of.kind.name if m.of else None) for m in detect(text, vocab)]

    assert marks("paragraph 2 of Schedule 1") == [("paragraph", None, None, None, "schedule")]
    assert marks("paragraph 2 of this Schedule") == [("paragraph", "internal", None, ("this", "schedule"), None)]
    assert marks("clause 4 of this Agreement") == [("clause", "internal", None, None, None)]
    assert marks("clause 4 above and clause 5 hereof") == [("clause", None, None, None, None), ("clause", "internal", None, None, None)]
    assert marks("section 5 of the 1998 Act") == [("section", "external", "named_document", None, None)]
    assert marks("Section 3.1 of [RFC7230]") == [("section", "external", "citation", None, None)]
    assert marks("as [RFC7230], Section 3.1 says") == [("section", "external", "citation", None, None)]
    assert marks("RFC 7230, Section 3.1") == [("section", "external", "citation", None, None)]
    assert marks("Article 6 of Regulation (EU) 2016/679") == [("article", "external", "named_document", None, None)]
    assert marks("Schedule 2 to the Data Protection Act 2018 (c. 12)") == [("schedule", "external", "named_document", None, None)]
    assert marks("the reference in clause 5 to the Buyer") == [("clause", None, None, None, None)]  # "to the" is not "of the"
    assert marks("clause 5 of the Widget Supply Agreement") == [("clause", "own", None, None, None)]  # its own title
    assert marks("clause 5 of that Agreement") == [("clause", "unclear", "target_document_unclear", None, None)]


# --------------------------------------------------------------------------- resolution


def test_single_reference_and_its_span():
    secs = contract("The price is set as defined in clause 3. Nothing else.")
    ref = one(secs)
    assert (ref["source"], ref["text"], ref["kind"], ref["label"], ref["number"]) == (1, "clause 3", "single", "clause", "3")
    assert (ref["status"], ref["reason"], ref["targets"], ref["partial"]) == ("resolved", None, [3], False)
    assert secs[1]["text"][ref["start"]:ref["end"]] == "clause 3"
    assert ref["page"] == 1 and ref["status"] in STATUSES


def test_list_members_are_separate_links_with_one_expression():
    secs = contract("Subject to clauses 3, 5 and 9, the Buyer pays.")
    refs = find_references(secs)
    assert [(r["text"], r["targets"]) for r in refs] == [("clauses 3", [3]), ("5", [5]), ("9", [9])]
    spans = {(r["expression_start"], r["expression_end"]) for r in refs}
    assert len(spans) == 1 and secs[1]["text"][slice(*spans.pop())] == "clauses 3, 5 and 9"


def test_range_has_two_ends_and_every_covered_section():
    ref = one(contract("See sections 4 to 7."))
    assert (ref["kind"], ref["status"], ref["number"]) == ("range", "resolved", "4 to 7")
    assert (ref["range_start"], ref["range_end"], ref["targets"]) == (4, 7, [4, 5, 6, 7])
    assert one(contract("See clauses 7 to 4."))["reason"] == "range_out_of_order"
    ref = one(contract("See clauses 10 to 14."))  # the far end does not exist: no half range
    assert (ref["status"], ref["reason"], ref["targets"]) == ("unresolved", "no_such_number", [])


def test_deep_path_links_the_nearest_section_that_exists():
    ref = one(contract("Subject to clause 12(3)(a)(ii)."))
    assert (ref["status"], ref["targets"], ref["partial"], ref["remainder"]) == ("resolved", [12], True, "(3)(a)(ii)")
    assert ref["reason"] == "target_deeper_than_tree"
    # a dotted number below a section that holds others
    secs = [sec("3", "Use", 1, "See Section 3.2.5 and Section 4.1."), sec("3.1", "A", 2), sec("3.2", "B", 2), sec("3.2.1", "C", 3)]
    assert [(r["targets"], r["partial"], r["remainder"], r["status"]) for r in find_references(secs)] == [
        ([2], True, ".5", "resolved"), ([], False, "", "unresolved")]


def test_deep_path_reaches_parenthesised_sections_when_the_tree_has_them():
    secs = [sec("12", "Liability", 1, "As limited by clause 12(3)(a) and clause 12(2)(b)."),
            sec("(1)", "", 2), sec("(2)", "", 2), sec("(3)", "", 2), sec("(a)", "", 3, "Subject to paragraph (b) and subsection (2)."),
            sec("(b)", "", 3), sec("13", "Notices", 1), sec("(1)", "", 2), sec("(a)", "", 3)]
    refs = find_references(secs)
    assert [(r["text"], r["targets"], r["partial"], r["remainder"]) for r in refs[:2]] == [
        ("clause 12(3)(a)", [4], False, ""), ("clause 12(2)(b)", [2], True, "(b)")]
    # relative, from inside 12(3)(a): its own (b) is not in reach of this simple tree, so the link is partial
    assert [(r["kind"], r["status"], r["targets"]) for r in refs[2:]] == [("relative", "resolved", [4]), ("relative", "resolved", [4])]


def test_mixed_list_with_a_nested_path_and_a_range():
    refs = find_references(contract("Clauses 3, 5(2)(a) to (c) and 9 to 11 survive termination."))
    assert [(r["text"], r["kind"], r["number"], r["targets"], r["partial"]) for r in refs] == [
        ("Clauses 3", "single", "3", [3], False),
        ("5(2)(a) to (c)", "range", "5(2)(a) to 5(2)(c)", [5], True),
        ("9 to 11", "range", "9 to 11", [9, 10, 11], False)]


def test_relative_references_resolve_from_the_referring_section():
    secs = [sec("", "An Act", 1, flags=["doc_title"]), sec("Part 1", "General", 1), sec("1", "Scope", 2),
            sec("Part 2", "Duties", 1), sec("2", "Care", 2, "In this Part, subsection (2) and paragraphs (a) to (c) apply. "
                                                            "See also paragraph (b) of subsection (3) of section 1."),
            sec("3", "Skill", 2)]
    refs = find_references(secs)
    assert [(r["text"], r["kind"], r["status"], r["targets"], r["partial"], r["remainder"]) for r in refs] == [
        ("this Part", "relative", "resolved", [3], False, ""),
        ("subsection (2)", "relative", "resolved", [4], True, "(2)"),
        ("paragraphs (a) to (c)", "range", "resolved", [4], True, "(a)"),
        ("paragraph (b)", "relative", "resolved", [2], True, "(3)(b)"),
        ("subsection (3)", "relative", "resolved", [2], True, "(3)"),
        ("section 1", "single", "resolved", [2], False, "")]


def test_external_references_are_typed_and_never_linked():
    secs = contract("By section 5 of the 1998 Act, Section 3.1 of [RFC7230] and Article 6 of Regulation (EU) 2016/679, "
                    "and by sections 4 and 5 of the Sale of Goods Act 1979, clause 5 of this Agreement applies.")
    assert links(secs) == [("section 5", "external", []), ("Section 3.1", "external", []), ("Article 6", "external", []),
                           ("sections 4", "external", []), ("5", "external", []), ("clause 5", "resolved", [5])]
    assert [r["reason"] for r in find_references(secs)[:3]] == ["named_document", "citation", "named_document"]


def test_internal_markers_and_direction():
    assert links(contract("See clause 9 below, clause 1 above and clause 4 hereof.", where=3)) == [
        ("clause 9", "resolved", [9]), ("clause 1", "resolved", [1]), ("clause 4", "resolved", [4])]
    ref = one(contract("See clause 9 above.", where=3))  # clause 9 comes later: not linked
    assert (ref["status"], ref["reason"]) == ("unresolved", "direction_mismatch")


def test_the_same_sentence_as_an_external_reference_is_not_guessed():
    refs = find_references(contract("In section 5 of the 1998 Act, subsection (2) is spent. Subsection (3) is not."))
    assert [(r["text"], r["status"], r["reason"], r["targets"]) for r in refs] == [
        ("section 5", "external", "named_document", []), ("subsection (2)", "unresolved", "external_context", []),
        ("Subsection (3)", "resolved", "target_deeper_than_tree", [1])]  # the next sentence is the clause's own again
    # a document named without a reference still governs the numbered references after it, until this one is named
    refs = find_references(contract("The Sale of Goods Act 1979 applies. Section 4 implies terms. But clause 4 of this "
                                    "Agreement prevails, as does clause 5."))
    assert [(r["text"], r["status"], r["reason"]) for r in refs] == [
        ("Section 4", "unresolved", "external_context"), ("clause 4", "resolved", None), ("clause 5", "resolved", None)]


def test_amending_and_quoted_text_is_not_linked():
    refs = find_references(contract("After clause 4 insert the text in the notice. In clause 5, the words “or clause 6” are "
                                    "deleted. Clause 7 is amended as follows. In clause 8 a comma is added."))
    assert [(r["text"], r["status"], r["reason"]) for r in refs] == [
        ("clause 4", "unresolved", "external_context"), ("clause 5", "unresolved", "external_context"),
        ("clause 6", "unresolved", "quoted_text"), ("Clause 7", "unresolved", "external_context"),
        ("clause 8", "unresolved", "external_context")]
    # under a heading that names another dated instrument
    secs = [sec("", "Widget Act 2020", 1, flags=["doc_title"]), sec("1", "Scope", 1), sec("2", "Duties", 1),
            sec("Schedule 1", "Amendments", 1), sec("", "Gadget Act 1990 (c. 4)", 2, "Section 2 is repealed."),
            sec("", "Savings", 2, "Section 2 of this Act is unaffected, but section 1 may not be."),
            sec("Schedule 2", "Forms", 1, "See section 1.")]
    assert [(r["source"], r["text"], r["status"], r["reason"]) for r in find_references(secs)] == [
        (4, "Section 2", "unresolved", "external_context"), (5, "Section 2", "resolved", None),
        (5, "section 1", "unresolved", "external_context"),  # still under the other Act's heading, and not marked
        (6, "section 1", "resolved", None)]


def test_a_number_reused_across_parts():
    secs = [sec("", "Rules", 1, "Section 2 matters, and so does section 2 of Part 1.", ["doc_title"]),
            sec("Part 1", "Members", 1), sec("1", "Joining", 2), sec("2", "Leaving", 2),
            sec("Part 2", "Meetings", 1), sec("1", "Notice", 2, "See section 2 and section 2 of Part 1."), sec("2", "Quorum", 2),
            sec("Schedule 1", "Forms", 1), sec("1", "Form A", 2, "Under section 2, or paragraph 2, or section 2 of Part 2."),
            sec("2", "Form B", 2)]
    refs = find_references(secs)
    by = [(r["source"], r["text"], r["status"], r["targets"], r["candidates"]) for r in refs]
    assert by[0] == (0, "Section 2", "ambiguous", [], [3, 6, 9])  # from outside every Part: listed, not guessed
    assert by[1] == (0, "section 2", "resolved", [3], []) and by[2][1:4] == ("Part 1", "resolved", [1])
    assert by[3] == (5, "section 2", "resolved", [6], [])  # inside Part 2: its own run of numbers
    assert by[4] == (5, "section 2", "resolved", [3], [])  # "of Part 1"
    # inside a schedule a unit word may mean the body's: ambiguous, nearest first; a minor word is the schedule's own
    assert by[6] == (8, "section 2", "ambiguous", [], [9, 6, 3])
    assert by[7] == (8, "paragraph 2", "resolved", [9], [])
    assert by[8] == (8, "section 2", "resolved", [6], [])
    assert refs[0]["reason"] == "several_candidates"


def test_the_documents_own_words_settle_a_reused_number():
    body_text = "In this section a widget is any part. " * 2
    secs = [sec("", "Widget Act", 1, flags=["doc_title"])]
    secs += [sec(str(n), f"Rule {n}", 1, body_text + "This section binds.") for n in (1, 2, 3)]
    secs += [sec("Schedule 1", "Forms", 1),
             sec("1", "", 2, "For the purposes of this paragraph and section 2, see paragraph 2 and paragraph 3."),
             sec("2", "", 2, "This paragraph applies. This paragraph is short. In this paragraph, x.")]
    by = [(r["text"], r["status"], r["targets"], r["partial"]) for r in find_references(secs) if r["source"] == 5]
    assert by == [("section 2", "resolved", [2], False),  # the body calls its numbers "section"
                  ("paragraph 2", "resolved", [6], False),  # the schedule's own
                  ("paragraph 3", "resolved", [4], True)]  # not the body's section 3: the schedule, as a partial link


def test_a_number_that_does_not_exist_and_a_label_the_document_lacks():
    refs = find_references(contract("See clause 40, Schedule 9, Annex B and paragraph 7 of Schedule 2."))
    assert [(r["text"], r["status"], r["reason"], r["targets"], r["partial"]) for r in refs] == [
        ("clause 40", "unresolved", "no_such_number", [], False),
        ("Schedule 9", "unresolved", "no_such_number", [], False),
        ("Annex B", "unresolved", "no_such_number", [], False),
        ("paragraph 7", "resolved", "target_deeper_than_tree", [17], True),  # Schedule 2 has no paragraph 7: the schedule
        ("Schedule 2", "resolved", None, [17], False)]
    plain = [sec("1", "Intro", 1, "See Part 2 and Section 9."), sec("2", "Method", 1)]
    assert [(r["status"], r["reason"]) for r in find_references(plain)] == [
        ("unresolved", "no_such_label"), ("unresolved", "no_such_number")]


def test_reference_like_text_in_headings_and_labels_is_not_read():
    secs = [sec("1", "Changes to Section 2", 1, "Section 3: Further reading\nChapter 9\nSchedule 12 — Taking control\n"
                                                "2004 CHAPTER 17\nBut see Section 2 for the rest."),
            sec("2", "See Section 1", 1), sec("3", "More", 1)]
    assert links(secs) == [("Section 2", "resolved", [1])]


def test_contents_entries_are_neither_read_nor_targets():
    secs = [sec("", "Contents", 1, "Section 2 ... 4"), sec("2", "Method", 2, "see Section 3"), sec("3", "Results", 2),
            sec("1", "Intro", 1, "See Section 2 and Section 3."), sec("2", "Method", 1), sec("3", "Results", 1),
            sec("", "List of Figures", 1), sec("2", "A figure caption", 2)]
    assert links(secs) == [("Section 2", "resolved", [4]), ("Section 3", "resolved", [5])]
    # the same heading printed twice (a contents entry taken for a section) is one target: the copy that reaches furthest
    twice = [sec("Part 1", "— General", 1), sec("Part 2", "— Duties", 1), sec("PART 1", "GENERAL", 1, "x " * 50),
             sec("1", "Scope", 2, "See Part 2 and Part 1."), sec("PART 2", "DUTIES", 1, "y " * 50), sec("2", "Care", 2)]
    for s, n in zip(twice, (0, 10, 20, 200, 400, 500), strict=True):
        s["start"], s["end"] = n, n + len(s["text"])
    assert links(twice) == [("Part 2", "resolved", [4]), ("Part 1", "resolved", [2])]


def test_vocabulary_comes_from_the_tree():
    labelled = [sec("Chapter 1", "Start", 1, "See Chapter 2, Section 2.1, Lesson 2, Part III and Appendix A."),
                sec("1.1", "Aims", 2), sec("Chapter 2", "Middle", 1), sec("2.1", "Detail", 2),
                sec("Lesson 2", "Practice", 2), sec("Part III", "Later", 1), sec("Part IV", "Last", 1),
                sec("Appendix A", "Tables", 1)]
    assert links(labelled) == [("Chapter 2", "resolved", [2]), ("Section 2.1", "resolved", [3]), ("Lesson 2", "resolved", [4]),
                               ("Part III", "resolved", [5]), ("Appendix A", "resolved", [7])]
    bare = [sec("1", "Start", 1, "See Chapter 2, Part 3, Chapter II and Lesson 2."), sec("1.1", "Aims", 2), sec("2", "Middle", 1),
            sec("2.1", "Detail", 2), sec("Part III", "Later", 1), sec("Part IV", "Last", 1)]
    # "Chapter 2" is the bare 2 where no heading says "Chapter"; "Part 3" is Part III; no chapter here has a
    # roman number, and "Lesson" is not this document's word
    assert links(bare) == [("Chapter 2", "resolved", [2]), ("Part 3", "resolved", [4])]
    titled = [sec("", "Chapter 1 Introduction", 1, "Chapter 2 and Section 2.1 follow."), sec("", "Chapter 2 Methods", 1),
              sec("2.1", "Data", 2)]
    assert links(titled) == [("Chapter 2", "resolved", [1]), ("Section 2.1", "resolved", [2])]


def test_a_stray_list_item_is_not_a_chapter():
    secs = [sec("1", "Intro", 1), sec("1.1", "Questions", 2, "As Section 2 shows."), sec("1.", "First question", 3),
            sec("2.", "Second question", 3), sec("1.2", "Plan", 2), sec("2", "Method", 1), sec("2.1", "Data", 2)]
    assert links(secs) == [("Section 2", "resolved", [5])]


def test_a_numbered_list_in_the_referring_section_makes_the_number_ambiguous():
    licence = ("0. PREAMBLE\n1. DEFINITIONS\n2. COPYING\nYou may copy.\n3. QUANTITY\nSee section 2 and Section 2.1.\n"
               "4. CHANGES\n5. COMBINING")
    secs = [sec("1", "Intro", 1), sec("2", "Use", 1), sec("2.1", "Detail", 2), sec("Appendix A", "Licence", 1, licence)]
    refs = find_references(secs)
    assert [(r["text"], r["status"], r["reason"], r["candidates"]) for r in refs] == [
        ("section 2", "ambiguous", "local_numbering", [1]), ("Section 2.1", "resolved", None, [])]
    # the steps of a calculation, or a short list, do not shadow the document's sections
    steps = "Steps:\n1. u = hash(msg)\n2. q = map(u)\n3. p = clear(q)\n4. x = 1\n5. return p\nAs in Section 2."
    assert links([*secs[:3], sec("Appendix A", "Method", 1, steps)]) == [("Section 2", "resolved", [1])]
    assert links([*secs[:3], sec("Appendix A", "Notes", 1, "1. First\n2. Second\n3. Third\nSee Section 2.")]) == [
        ("Section 2", "resolved", [1])]


def test_qualifiers_scope_the_search_and_wrong_order_is_no_qualifier():
    refs = find_references(contract("See paragraph 2 of Schedule 1, paragraphs 1 and 2 of Schedule 2, Schedule 1 and clause 3, "
                                    "and paragraph 3 of Schedule 2."))
    assert [(r["text"], r["targets"], r["partial"]) for r in refs] == [
        ("paragraph 2", [15], False), ("Schedule 1", [13], False), ("paragraphs 1", [18], False), ("2", [19], False),
        ("Schedule 2", [17], False), ("Schedule 1", [13], False), ("clause 3", [3], False),
        ("paragraph 3", [17], True), ("Schedule 2", [17], False)]
    refs = find_references(contract("In this Schedule, paragraph 1 and paragraph 2 of this Schedule apply.", where=14))
    assert [(r["text"], r["targets"]) for r in refs] == [("this Schedule", [13]), ("paragraph 1", [14]), ("paragraph 2", [15])]


def test_deterministic_and_review_hook():
    secs = contract("Clauses 3, 5(2)(a) to (c), 40 and 9 to 11; section 5 of the 1998 Act; this Schedule.")
    assert find_references(secs) == find_references(secs)
    seen = []

    def review(found, sections):
        seen.append((len(found), len(sections)))
        return [r for r in found if r["status"] != "unresolved"]

    kept = find_references(secs, review=review)
    assert seen == [(len(find_references(secs)), len(secs))] and all(r["status"] != "unresolved" for r in kept)


def test_keep_pieces_map_spans_back_and_skip_removes_sections():
    text = "1 Intro\nAs set out in section\nRUNNING HEAD 12\n2 and in Section 3."
    secs = [{**sec("1", "Intro", 1), "text": text}, sec("2", "Method", 1), sec("3", "Results", 1)]
    head = text.index("RUNNING")
    keep = [[(8, head - 1, 4), (head + len("RUNNING HEAD 12\n"), len(text), 5)], None, None]
    refs = find_references(secs, keep=keep)
    assert [(r["text"], r["targets"], r["page"]) for r in refs] == [("section 2", [1], 4), ("Section 3", [2], 5)]
    assert text[refs[0]["start"]:refs[0]["end"]] == "section\nRUNNING HEAD 12\n2"  # the span runs over the unread line
    assert links(secs, keep=keep, skip={1}) == [("section 2", "unresolved", []), ("Section 3", "resolved", [2])]


# --------------------------------------------------------------------------- tree, export, chunks, MCP, CLI


@pytest.fixture
def refs_pdf(tmp_path):
    """Two pages; section 1 refers to 2 and 1.1, section 2 to 3 and to a section that does not exist."""
    return write_pdf(tmp_path / "refs.pdf", [
        [("A Study of References", 20, True), ("1 Introduction", 14, True), *body(3),
         ("The method is in Section 2 and the scope in Section 1.1.", 10, False),
         ("1.1 Scope", 12, True), *body(4)],
        [("2 Methods", 14, True), *body(3), ("Results follow in Section 3; see also Section 9.", 10, False),
         ("3 Results", 14, True), *body(4)],
    ])


def test_tree_references_incoming_and_outgoing(refs_pdf):
    tree = section_anything.section(refs_pdf, mode="free")
    index = {s["number"]: i for i, s in enumerate(tree.sections)}
    refs = tree.references()
    assert [(r["source"], r["text"], r["status"], r["targets"], r["page"]) for r in refs] == [
        (index["1"], "Section 2", "resolved", [index["2"]], 1), (index["1"], "Section 1.1", "resolved", [index["1.1"]], 1),
        (index["2"], "Section 3", "resolved", [index["3"]], 2), (index["2"], "Section 9", "unresolved", [], 2)]
    for r in refs:
        s = tree.sections[r["source"]]
        assert tree.text[s["start"]:s["end"]][r["start"]:r["end"]] == r["text"]
    assert tree.references() is refs  # found once
    assert [r["text"] for r in tree.references_from(index["2"])] == ["Section 3", "Section 9"]
    assert [r["source"] for r in tree.references_to(index["2"])] == [index["1"]]
    assert tree.references_to(index["1"]) == [] and tree.references_from(index["3"]) == []


def test_json_export_carries_references_only_on_request(refs_pdf):
    tree = section_anything.section(refs_pdf, mode="free")
    assert "references" not in tree.to_dict() and "references" not in json.loads(tree.to_json())
    out = json.loads(tree.to_json(references=True))
    assert [r["text"] for r in out["references"]] == ["Section 2", "Section 1.1", "Section 3", "Section 9"]
    from pydantic import TypeAdapter

    TypeAdapter(TreeDict).validate_python(tree.to_dict(references=True))
    TypeAdapter(TreeDict).validate_python(tree.to_dict())
    schema = SectionTree.json_schema()
    assert "references" not in schema["required"] and "Reference" in schema["$defs"]


def test_hand_built_tree_has_no_text_and_no_references():
    tree = SectionTree(sections=[sec("1", "A", 1), sec("2", "B", 1)], mode="free", model=None, pages=1, usage={}, seconds=0.0)  # type: ignore[list-item]
    assert tree.references() == []


def test_chunks_expand_references_only_on_request(refs_pdf):
    tree = section_anything.section(refs_pdf, mode="free")
    plain = tree.chunks(min_chars=0)
    assert all(c.referenced == [] for c in plain)
    expanded = tree.chunks(min_chars=0, expand_references=1, reference_chars=40)
    assert [c.text for c in expanded] == [c.text for c in plain]  # the chunks themselves do not change
    by = {c.section_index: c for c in expanded}
    index = {s["number"]: i for i, s in enumerate(tree.sections)}
    got = by[index["1"]].referenced
    assert [(r["section_index"], r["heading_path"], r["truncated"]) for r in got] == [(index["2"], ["2 Methods"], True)]  # capped at one
    assert got[0]["text"] == "Sectioning splits a long document into p" and by[index["3"]].referenced == []
    both = {c.section_index: c for c in tree.chunks(min_chars=0, expand_references=5)}[index["1"]].referenced
    assert [r["section_index"] for r in both] == [index["2"], index["1.1"]]


def test_chunk_sections_expands_per_piece_of_a_split_section():
    filler = "Keep the material cool and dry at all times. " * 4
    secs = [sec("1", "Intro", 1, f"{filler}See Section 2.\n\n{filler}See Section 3."), sec("2", "Storage", 1, "Cold."),
            sec("3", "Disposal", 1, "Burn.")]
    chunks = chunk_sections(secs, max_chars=220, min_chars=0, expand_references=3)
    first = [c for c in chunks if c.section_index == 0]
    assert len(first) == 2 and [[r["section_index"] for r in c.referenced] for c in first] == [[1], [2]]
    assert first[0].referenced[0] == {"section_index": 1, "heading_path": ["2 Storage"], "text": "Cold.", "truncated": False}
    assert all(c.referenced == [] for c in chunk_sections(secs, max_chars=220, min_chars=0))
    with pytest.raises(ValueError):
        chunk_sections(secs, expand_references=-1)


def test_referenced_sections_caps_and_skips_the_sources():
    refs = find_references(contract("See clauses 2, 3 and 4 to 6, clause 1 and clause 40."))
    assert referenced_sections(refs, [1], 10) == [(2, [1]), (3, [1]), (4, [1]), (6, [1])]  # a range gives its two ends
    assert referenced_sections(refs, [1], 2) == [(2, [1]), (3, [1])]
    assert referenced_sections(refs, [1, 2], 10) == [(3, [1]), (4, [1]), (6, [1])]
    assert referenced_sections(refs, [5], 10) == []


def test_mcp_read_sections_can_return_the_referenced_sections(refs_pdf):
    pytest.importorskip("mcp")
    from mcp import Client

    from section_anything.mcp_server import build_server

    async def call(args: dict):
        async with Client(build_server()) as client:
            return await client.call_tool("read_sections", args)

    res = asyncio.run(call({"path": str(refs_pdf), "indexes": [1]}))
    assert "referenced" not in res.structured_content  # off by default
    res = asyncio.run(call({"path": str(refs_pdf), "indexes": [1], "referenced": 5, "referenced_max_chars": 30}))
    got = res.structured_content["referenced"]
    assert [(r["heading_path"], r["referenced_by"], r["truncated"], len(r["text"])) for r in got] == [
        (["2 Methods"], [1], True, 30), (["1 Introduction", "1.1 Scope"], [1], True, 30)]
    res = asyncio.run(call({"path": str(refs_pdf), "indexes": [1], "referenced": 1}))
    assert len(res.structured_content["referenced"]) == 1
    res = asyncio.run(call({"path": str(refs_pdf), "indexes": [1], "referenced": 500}))
    assert res.is_error and "0 to 20" in res.content[0].text


def test_cli_references(refs_pdf, capsys):
    assert main([str(refs_pdf), "--references", "-q"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["mode"] == "free" and data["sections"] == 5
    first, last = data["references"][0], data["references"][-1]
    assert (first["text"], first["status"], first["kind"], first["page"], first["source_number"]) == (
        "Section 2", "resolved", "single", 1, "1")
    assert first["target_sections"] == [{"index": 3, "number": "2", "label": None, "title": "Methods", "page_start": 2,
                                         "number_read": "2"}]
    assert first["document_end"] - first["document_start"] == len("Section 2") == first["end"] - first["start"]
    assert (last["text"], last["status"], last["reason"], last["target_sections"]) == ("Section 9", "unresolved", "no_such_number", [])
    assert main([str(refs_pdf), "--format", "json", "-q"]) == 0
    assert "references" not in json.loads(capsys.readouterr().out)  # unchanged without the flag


def test_inserted_and_amending_text_is_not_linked_even_when_it_says_above():
    secs = contract("After clause 3 there is inserted—\n“(3A) Subject to clause 2 above and clause 4 of this Agreement, x.”.\n"
                    "The phrase “see clause 5” in the notice stays. Clause 6 applies.")
    assert [(r["text"], r["status"], r["reason"]) for r in find_references(secs)] == [
        ("clause 3", "unresolved", "external_context"), ("clause 2", "unresolved", "quoted_text"),
        ("clause 4", "unresolved", "quoted_text"),  # "this Agreement" inside quoted text is the quoted document's
        ("clause 5", "unresolved", "quoted_text"), ("Clause 6", "unresolved", "external_context")]
    # one stray opening mark in the middle of a line does not hide what follows
    assert links(contract("The so-called “gap period is short. See clause 6.")) == [("clause 6", "resolved", [6])]
    # the provision an amendment is made in, named before the amending words
    refs = find_references(contract("In clause 8 (notices)—\n(a)\nfor “seven” substitute “ten”. Later, clause 9 applies."))
    assert [(r["text"], r["status"], r["reason"]) for r in refs] == [("clause 8", "unresolved", "external_context"),
                                                                    ("clause 9", "unresolved", "external_context")]


def test_a_heading_that_says_it_amends_puts_its_section_out_of_reach():
    secs = [sec("", "Widget Act 2020", 1, flags=["doc_title"]), sec("1", "Scope", 1), sec("2", "Duties", 1),
            sec("Schedule 1", "Changes", 1), sec("", "Amendments of the gadget rules", 2, "In section 2, subsection (1) is short."),
            sec("", "Extent of repeal", 2, "Section 1."), sec("3", "Amendments", 1, "Section 2 and Schedule 1 have effect.")]
    assert [(r["source"], r["text"], r["status"], r["reason"]) for r in find_references(secs)] == [
        (4, "section 2", "unresolved", "external_context"), (4, "subsection (1)", "unresolved", "external_context"),
        (5, "Section 1", "unresolved", "external_context"),
        (6, "Section 2", "resolved", None), (6, "Schedule 1", "resolved", None)]  # a numbered section of its own is read


def test_a_document_named_after_a_dangling_of_is_unclear():
    refs = find_references(contract("Under clause 5 of, and Schedule 1 to, the Supply of Goods Act 1982, and Schedule 2 to, SGA 1979."))
    assert [(r["text"], r["status"], r["reason"]) for r in refs] == [
        ("clause 5", "unresolved", "target_document_unclear"), ("Schedule 1", "external", "named_document"),
        ("Schedule 2", "external", "named_document")]


def test_a_dash_that_opens_a_list_is_not_a_range_and_range_ends_match():
    assert mentions("In subsection (2)—\n(a) a bank is x") == [("subsection", False, [(("2",), None)])]
    assert mentions("under subsections (2)–(4) and paragraphs (a)-(c)") == [
        ("subsection", True, [(("2",), ("4",))]), ("paragraph", True, [(("a",), ("c",))])]
    assert mentions("under subsection (2) to (b)") == [("subsection", False, [(("2",), None)])]


def test_a_number_in_another_annex_is_not_meant_without_naming_it():
    secs = [sec("1", "Aims", 1), sec("Annex A", "Method", 1), sec("", "Design", 2, "Section 2 gives detail; so does Section 1."),
            sec("Annex B", "Results", 1), sec("2", "Tables", 2), sec("3", "Charts", 2, "Section 2 has the tables. See Annex A.")]
    assert [(r["source"], r["text"], r["status"], r["reason"], r["targets"]) for r in find_references(secs)] == [
        (2, "Section 2", "unresolved", "no_such_number", []), (2, "Section 1", "resolved", None, [0]),
        (5, "Section 2", "resolved", None, [4]), (5, "Annex A", "resolved", None, [1])]
    # "paragraph 3" in an annex whose text never says "this paragraph" is not pinned to the annex
    assert links([*secs[:2], sec("", "Design", 2, "See the Terms of Reference, paragraph 3.")]) == [("paragraph 3", "unresolved", [])]


def test_a_section_named_by_its_quoted_title():
    secs = [sec("1", "Scope", 1, 'See Section "Security Considerations" and Section “Overview” in the Regex manual. '
                                 'Then Section "Syntax" of RFC 7285. Last, Section "Nothing Here".'),
            sec("2", "Security Considerations", 1)]
    assert [(r["text"], r["kind"], r["number"], r["status"], r["reason"], r["targets"]) for r in find_references(secs)] == [
        ('Section "Security Considerations"', "single", '"Security Considerations"', "resolved", None, [1]),
        ("Section “Overview”", "single", '"Overview"', "external", "named_document", []),
        ('Section "Syntax"', "single", '"Syntax"', "external", "named_document", [])]  # "Nothing Here" heads nothing: not read


def test_the_running_head_names_the_document():
    secs = [sec("1", "Scope", 1, "See Section 2 of RFC 9999, RFC 9999, Section 2, Section 2 of RFC 7841 and Section 2 (Use) of RFC 7841."),
            sec("2", "Use", 1)]
    assert links(secs, own_names=["RFC 9999  Widgets  May 2026"]) == [
        ("Section 2", "resolved", [1]), ("Section 2", "resolved", [1]), ("Section 2", "external", []), ("Section 2", "external", [])]
    assert [status for _, status, _ in links(secs)] == ["external"] * 4  # without it, a named document is another one


def test_a_name_that_is_missing_or_not_capitalised_after_of_is_another_document():
    secs = contract("See clause 5 of ). Then clause 6 of draft-widget-terms, its clause 7. But clause 8 of which two parts matter, "
                    "clause 4.e of the Trust Legal Provisions and clause 9 and Figure 2 of RFC 4187.")
    assert [(r["text"], r["status"]) for r in find_references(secs)] == [
        ("clause 5", "external"), ("clause 6", "external"), ("clause 7", "external"), ("clause 8", "resolved"),
        ("clause 4.e", "external"), ("clause 9", "external")]


def test_a_unit_word_alone_on_a_line_is_read_and_a_division_label_is_not():
    secs = [sec("1", "Registry", 1, "Name\nSection 2\nOther\nSections 2 and 3\nPART 2\nChapter 3\nSECTION 3\nend"),
            sec("2", "A", 1), sec("3", "B", 1)]
    assert links(secs) == [("Section 2", "resolved", [1]), ("Sections 2", "resolved", [1]), ("3", "resolved", [2])]
    # a document that writes "section 2" in its sentences: a capitalised "Section 2" alone is a label in a table
    prose = "As section 2 says, under section 3, and by section 2 and in section 3, see section 2 again.\nSection 3\nUtilities"
    assert [t for t, _, _ in links([sec("1", "Applied", 1, prose), *secs[1:]])] == ["section 2", "section 3", "section 2", "section 3", "section 2"]


def test_a_number_printed_in_the_title_is_a_target():
    secs = [sec("Appendix H", "Scripts", 1, "See Appendix H.1 and Section 8.1."), sec("", "H.1. Finding Z", 2),
            sec("", "8.1 Suites", 1), sec("", "3D Printing", 1)]
    assert links(secs) == [("Appendix H.1", "resolved", [1]), ("Section 8.1", "resolved", [2])]


def test_pieces_join_hyphenated_words_and_keep_spans_sane():
    text = "1 Intro\nas the delegations show (see Sec-\ntion 2) and in Appen-\ndix A."
    secs = [{**sec("1", "Intro", 1), "text": text}, sec("2", "Method", 1), sec("Appendix A", "Tables", 1)]
    lines, pos = [], 0
    for line in text.split("\n"):
        lines.append((pos, pos + len(line), 1))
        pos += len(line) + 1
    refs = find_references(secs, keep=[lines[1:], None, None])
    assert [(r["text"], r["targets"]) for r in refs] == [("Section 2", [1]), ("Appendix A", [2])]
    assert text[refs[0]["start"]:refs[0]["end"]] == "Sec-\ntion 2"


def within(seconds: int, fn):
    """`fn()` and its run time; stopped with an error after `seconds` where the platform has SIGALRM (main's pattern
    would otherwise run for hours)."""
    def late(*_):
        raise TimeoutError(f"still running after {seconds} s")

    alarm = hasattr(signal, "SIGALRM")
    if alarm:
        previous = signal.signal(signal.SIGALRM, late)
        signal.alarm(seconds)
    t = time.perf_counter()
    try:
        return fn(), time.perf_counter() - t
    finally:
        if alarm:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, previous)


@pytest.mark.parametrize("upper", [False, True])
def test_capitals_joined_by_upper_case_words_and_no_name_after_them_are_read_quickly(upper):
    # "OF", "AND", "FOR" and "THE" were read both as words and as joining words of a name ("CODE OF PRACTICE"):
    # on a run of capitals with no "... Act 2001" at its end, each one doubled the work (hours on a long table of
    # upper-case control names). Read one way, the run was still read again from every capital letter in it (seconds
    # for a few thousand words); now each position is read once. 4,000 words here, 2,000 of them such joining words.
    words = ["Widget", "OF", "Gadget", "AND", "SPROCKET", "FOR", "Flange", "THE"]
    run = " ".join(words[i % len(words)] for i in range(4000))
    secs = contract((run.upper() if upper else run) + "\nSection 2 of the Gadget Act 2001 applies, as clause 3 of this "
                    "Agreement says.")
    refs, seconds = within(30, lambda: find_references(secs))
    assert [(r["text"], r["status"], r["reason"]) for r in refs] == [
        ("Section 2", "external", "named_document"), ("clause 3", "resolved", None)]
    assert seconds < 1.0


def test_the_linear_scan_finds_what_the_pattern_finds():
    # `_instrument_names` gives the spans of INSTRUMENT_NAME.finditer: the furthest name end a run reaches, starts in the
    # middle of a word or inside brackets, and the other two forms ("1998 Act", "Regulation (EU) 2016/679")
    from section_anything.references import INSTRUMENT_NAME, _instrument_names

    texts = ["the Widget Protection Act 2018 and the 1998 Act", "Regulation (EU) 2016/679 and Directive 95/46/EC",
             "THE CODE OF PRACTICE ACT 1998", "xGADGET ACT 1998", "XACT 1998", "Foo Act (1998) Bar Code (2001) Baz Rules 2005",
             "(Widget Protection Act 1998)", "(x (Foo) Bar Act 1999", "1998 Act-Foo Code 2002", "Act OF 1998 and Act of 1999",
             "Sprocket Act 2006 Amendment Act 2010", "Foo, Bar & Baz etc. Act 1999", "Widget OF Gadget AND Sprocket", "", "(",
             "Decision 2001/1 of the Widget Order 1700"]
    tokens = ["OF", "AND", "FOR", "THE", "of", "and", "the", "&", "etc.", "Act", "ACT", "Code", "Rules", "Regulation",
              "Widget", "GADGET", "U.S.", "xACT", "(1998)", "(c. 12)", "(EU)", "(No. 2)", "1998", "2016/679", "No", "(", ")",
              "’s", ",", ";", "x", "under", "(Gadget Order 2001)"]
    seps = [" ", " ", "\n", ", ", "", " (", ") "]
    rng = random.Random(0)
    for _ in range(3000):
        k = rng.randint(1, 30)
        texts.append("".join(rng.choice(tokens) + rng.choice(seps) for _ in range(k)))
    for text in texts:
        assert _instrument_names(text) == [m.span() for m in INSTRUMENT_NAME.finditer(text)], text
