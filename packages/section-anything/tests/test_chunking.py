"""Section-aware chunks with a size cap: `chunk_sections` and `SectionTree.chunks`."""

from __future__ import annotations

import pytest
from conftest import body, write_pdf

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


# --- The pages and the character span of a chunk's own text ---

OLD_FIELDS = ("text", "heading_path", "section_index", "chunk_index", "page_start", "page_end", "referenced", "lead_in")


def _norm(text: str) -> str:
    return "".join(ch for ch in text.lower() if ch.isalnum())


def _on_pages(tree, first: int, last: int) -> str:
    return "".join(_norm(ln.text) for ln in tree.extraction.lines if first <= ln.page <= last)


@pytest.fixture
def long_pdf(tmp_path):
    """A title, a section that runs over three pages (body lines that wrap, so paragraphs cross the
    page breaks), two short sections on page 3 and a heading with no body on page 4."""
    words = "Each line of this paragraph runs on to the next line without ending its sentence and"
    lines = [(f"{words} line {k} goes", 10, False) for k in range(14)]
    return write_pdf(tmp_path / "long.pdf", [
        [("A Long Report", 20, True), ("1 Introduction", 14, True), *body(4), *lines[:6]],
        [*lines[6:12], *body(6)],
        [*lines[12:], *body(3), ("2 Methods", 14, True), ("2.1 Data", 12, True), ("Short data note.", 10, False),
         ("2.2 Tools", 12, True), ("Short tools note.", 10, False)],
        [("3 Results", 14, True)],
    ])


def test_tree_chunks_know_the_pages_and_span_of_their_own_text(long_pdf):
    tree = section_anything.section(long_pdf, mode="free")
    chunks = tree.chunks(max_chars=400, min_chars=0)
    intro = [c for c in chunks if c.heading_path == ["1 Introduction"]]
    assert len(intro) > 3 and all((c.page_start, c.page_end) == (1, 3) for c in intro)  # today's fields: the section's
    assert intro[0].text_page_start == 1 and intro[-1].text_page_end == 3
    assert any(c.text_page_end - c.text_page_start < 2 for c in intro)  # a piece claims fewer pages than its section
    for c in chunks:
        assert c.page_start <= c.text_page_start <= c.text_page_end <= c.page_end
        assert _norm(c.text) in _on_pages(tree, c.text_page_start, c.text_page_end)  # the text is on the pages claimed
        assert _norm(c.text) not in _on_pages(tree, c.text_page_start + 1, c.text_page_end)  # and needs the first one
        assert _norm(c.text) not in _on_pages(tree, c.text_page_start, c.text_page_end - 1)  # and the last one
        assert _norm(tree.text[c.start:c.end]) == _norm(c.text)  # the span holds the text and nothing else
        assert tree.text[c.start] == c.text[0] and tree.text[c.end - 1] == c.text[-1]
    crossing = [c for c in intro if c.text_page_start < c.text_page_end]
    assert crossing  # a paragraph that crosses a page break gives two pages


def test_merged_and_heading_only_chunks_take_their_heading_lines(long_pdf):
    tree = section_anything.section(long_pdf, mode="free")
    chunks = tree.chunks(max_chars=2000, min_chars=200)
    merged = next(c for c in chunks if c.text.startswith("2.1 Data"))
    assert merged.text == "2.1 Data\n\nShort data note.\n\n2.2 Tools\n\nShort tools note."
    assert (merged.text_page_start, merged.text_page_end) == (3, 3)
    assert tree.text[merged.start:merged.end].split("\n")[0] == "2.1 Data"  # from the first heading line
    results = next(c for c in chunks if c.text == "3 Results")  # a heading with no body
    assert (results.text_page_start, results.text_page_end) == (4, 4)
    assert tree.text[results.start:results.end] == "3 Results"


def test_new_fields_change_nothing_else(long_pdf):
    from section_anything.export import heading_text, section_bodies
    from section_anything.structure import furniture_of

    tree = section_anything.section(long_pdf, mode="free")
    bodies = section_bodies(tree.extraction, tree.resolved, furniture_of(tree.extraction))
    secs = [{**s, "text": "\n".join(p for p in ("" if "front_matter" in s["flags"] else heading_text(s), "\n\n".join(b)) if p)}
            for s, b in zip(tree.sections, bodies, strict=True)]
    for options in ({}, {"max_chars": 300, "min_chars": 0}, {"max_chars": 300, "overlap_chars": 80, "lead_in": True},
                    {"max_chars": 500, "prefix": True}):
        plain = chunk_sections(secs, **options)  # sections as plain dicts: no positions
        placed = tree.chunks(**options)
        assert [[getattr(c, f) for f in OLD_FIELDS] for c in placed] == [[getattr(c, f) for f in OLD_FIELDS] for c in plain]
        assert all((c.text_page_start, c.text_page_end, c.start, c.end) == (None,) * 4 for c in plain)
        assert all(None not in (c.text_page_start, c.text_page_end, c.start, c.end) for c in placed)


def test_overlap_and_prefix_leave_out_what_is_not_the_chunks_own_text(long_pdf):
    tree = section_anything.section(long_pdf, mode="free")
    own = tree.chunks(max_chars=300, min_chars=0)
    overlapping = tree.chunks(max_chars=300, min_chars=0, overlap_chars=120)
    prefixed = tree.chunks(max_chars=300, min_chars=0, prefix=True)
    assert [(c.text_page_start, c.text_page_end, c.start, c.end) for c in prefixed] == \
        [(c.text_page_start, c.text_page_end, c.start, c.end) for c in own]
    for c in overlapping:
        if c.chunk_index:  # its text starts with the previous chunk's tail, which its span leaves out
            own = _norm(tree.text[c.start:c.end])
            assert _norm(c.text).endswith(own) and len(own) < len(_norm(c.text))
            assert any(c.text[n - 1].isspace() and c.text[n] == tree.text[c.start] and _norm(c.text[n:]) == own
                       for n in range(1, len(c.text)))  # the own text starts after the tail, at the span's start


def test_a_chunk_with_no_text_on_a_line_takes_its_sections_pages():
    from section_anything.chunking import _Run, _TextSource

    sections = [sec("1", "Intro", 1, pages=(3, 3)), sec("2", "Methods", 1, "Body text of the methods.", pages=(3, 4))]
    body = _TextSource([_Run(len("2 Methods\n"), len(sections[1]["text"]), 4, 100, 125)])
    chunks = chunk_sections(sections, min_chars=0, _sources=[_TextSource([]), body])  # "1 Intro" has no line of its own
    assert [c.text for c in chunks] == ["1 Intro", "Body text of the methods."]
    assert (chunks[0].text_page_start, chunks[0].text_page_end, chunks[0].start, chunks[0].end) == (3, 3, None, None)
    assert (chunks[1].text_page_start, chunks[1].text_page_end, chunks[1].start, chunks[1].end) == (4, 4, 100, 125)


def test_chunk_sections_alone_has_no_positions():
    chunks = chunk_sections([sec("1", "Intro", 1, paragraphs(6), pages=(2, 5))], max_chars=320, min_chars=0)
    assert all((c.page_start, c.page_end) == (2, 5) for c in chunks)
    assert all((c.text_page_start, c.text_page_end, c.start, c.end) == (None, None, None, None) for c in chunks)


def test_text_source_maps_every_character_to_its_line():
    from section_anything.chunking import _text_source
    from section_anything.export import reflow_paragraphs
    from section_anything.extract import Line

    rows = [(1, "The first line ends with a hyphen-", 700), (1, "ated word and goes on", 688),
            (2, " to the next page, where it ends.", 760), (2, "A second paragraph starts here.", 700)]
    lines, pos = [], 0
    for i, (page, text, y) in enumerate(rows):
        lines.append(Line(i=i, page=page, text=text, x0=72, y0=y, x1=72 + 5 * len(text), y1=y + 10, size=10, bold=False,
                          start=pos, end=pos + len(text)))
        pos += len(text) + 1
    doc = "\n".join(ln.text for ln in lines)
    paras = reflow_paragraphs(lines)
    assert [p.text for p in paras] == ["The first line ends with a hyphenated word and goes on to the next page, where it ends.",
                                       "A second paragraph starts here."]
    text = "1 Intro\n" + "\n\n".join(p.text for p in paras)
    source = _text_source("1 Intro", [], paras)
    assert source.heading is None and source.runs[0].lo == len("1 Intro\n")
    for run in source.runs:
        for j in range(run.lo, run.hi):
            if not text[j].isspace():
                assert doc[run.start + j - run.lo] == text[j]
    assert [r.page for r in source.runs] == [1, 1, 2, 2]


# --- Lead-in carry: a chunk that starts inside a list carries the line that introduces the list ---

CHANGES = ["1.) Apply the following changes to Method 1: (i) Change Tool 1 to Tool 2.",
           "(ii) Upgrade Tool 2 to the latest version.",
           "2.) Apply the following changes to Method 2: (i) Remove the manual check in step 4.",
           "(ii) Record the result of step 5 in the log."]


def one_per_chunk(body: str, **options) -> list[Chunk]:
    """Chunks of one section, small enough that each paragraph is a chunk of its own; lead-in carry on
    unless `lead_in=False` is passed."""
    return chunk_sections([sec("2", "Changes", 1, body)], max_chars=90, min_chars=0, **{"lead_in": True, **options})


def test_lead_in_carried_into_a_chunk_that_starts_inside_a_list():
    chunks = one_per_chunk("\n\n".join(CHANGES))
    assert [c.text for c in chunks] == CHANGES
    assert [c.lead_in for c in chunks] == ["", "1.) Apply the following changes to Method 1:", "",
                                           "2.) Apply the following changes to Method 2:"]
    assert chunks[3].prefixed_text == ("2 Changes\n\n2.) Apply the following changes to Method 2:\n"
                                       "(ii) Record the result of step 5 in the log.")
    assert chunks[0].prefixed_text == f"2 Changes\n\n{CHANGES[0]}"  # no lead-in: unchanged


def test_lead_in_is_off_by_default_and_text_unchanged():
    on, off = one_per_chunk("\n\n".join(CHANGES)), one_per_chunk("\n\n".join(CHANGES), lead_in=False)
    default = chunk_sections([sec("2", "Changes", 1, "\n\n".join(CHANGES))], max_chars=90, min_chars=0)
    assert default == off  # the default is off: the same chunks as `lead_in=False`
    assert [c.text for c in on] == [c.text for c in off]
    assert all(c.lead_in == "" for c in off)
    # `prefixed_text` as 0.1.12 gave it: heading path, blank line, the chunk's own text, no lead-in line
    assert [c.prefixed_text for c in default] == [f"2 Changes\n\n{t}" for t in CHANGES]
    assert off[3].prefixed_text == f"2 Changes\n\n{CHANGES[3]}"


def test_tree_chunks_lead_in_is_off_by_default(paper_pdf):
    tree = section_anything.section(paper_pdf, mode="free")
    default, off = tree.chunks(max_chars=200, min_chars=0), tree.chunks(max_chars=200, min_chars=0, lead_in=False)
    assert default == off and all(c.lead_in == "" for c in default)
    assert all(c.prefixed_text in (c.text, " > ".join(c.heading_path), f"{' > '.join(c.heading_path)}\n\n{c.text}")
               for c in default)


def test_lead_in_from_a_paragraph_ending_in_a_colon():
    body = ("The board ships with several parts. It integrates the following projects:\n\n"
            "• RTOS: FreeRTOS under the MIT license\n\n• UI: LVGL under the MIT license\n\n"
            "• Storage: LittleFS under the BSD license")
    chunks = chunk_sections([sec("3", "Software", 1, body)], max_chars=80, min_chars=0, lead_in=True)
    assert [c.text.split(":")[0] for c in chunks] == [
        "The board ships with several parts. It integrates the following projects", "• RTOS", "• Storage"]
    assert [c.lead_in for c in chunks] == ["", *["It integrates the following projects:"] * 2]  # its last sentence only


def test_lead_in_ending_in_a_dash():
    body = "The report is to be sent—\n\n(a) to the project lead, and\n\n(b) to every reviewer named in the plan."
    chunks = chunk_sections([sec("4", "Reporting", 1, body)], max_chars=45, min_chars=0, lead_in=True)
    assert [c.lead_in for c in chunks][1:] == ["The report is to be sent—"] * 2


def test_nearest_lead_in_and_sibling_sub_lists_are_skipped():
    body = "\n\n".join(["Install the tools:", "(a) the compiler, with these parts:", "(i) the front end",
                       "(ii) the back end", "(b) the debugger"])
    chunks = chunk_sections([sec("5", "Setup", 1, body)], max_chars=40, min_chars=0, lead_in=True)
    assert [(c.text, c.lead_in) for c in chunks] == [
        ("Install the tools:", ""),
        ("(a) the compiler, with these parts:", "Install the tools:"),
        ("(i) the front end\n\n(ii) the back end", "(a) the compiler, with these parts:"),  # the nearest lead-in
        ("(b) the debugger", "Install the tools:"),  # (a)'s own sub-list is not (b)'s
    ]


def test_no_lead_in_without_an_introducing_line_or_outside_a_list():
    body = "\n\n".join(["Some plain text before the list.", "- first item of a list", "- second item of a list",
                        "Plain text after the list ends."])
    chunks = chunk_sections([sec("6", "Notes", 1, body)], max_chars=40, min_chars=0, lead_in=True)
    assert [c.lead_in for c in chunks] == ["", "", "", ""]


def test_lead_in_in_the_same_chunk_is_not_carried():
    body = "Do the following:\n\n" + "\n\n".join(f"{k}. Check part number {k} of the kit." for k in range(1, 7))
    chunks = chunk_sections([sec("7", "Checks", 1, body)], max_chars=120, min_chars=0, lead_in=True)
    assert chunks[0].text.startswith("Do the following:") and chunks[0].lead_in == ""
    assert len(chunks) > 1 and all(c.lead_in == "Do the following:" for c in chunks[1:])
    overlapped = chunk_sections([sec("7", "Checks", 1, body)], max_chars=120, min_chars=0, overlap_chars=60, lead_in=True)
    assert all(c.lead_in not in c.text for c in overlapped if c.lead_in)  # shown once, never twice


def test_lead_in_on_lines_without_paragraph_breaks():
    body = "Apply these changes:\n(i) first change to the method.\n(ii) second change to the method."
    chunks = chunk_sections([sec("8", "Changes", 1, body)], max_chars=60, min_chars=0, lead_in=True)
    assert chunks[-1].text == "(ii) second change to the method." and chunks[-1].lead_in == "Apply these changes:"


def test_long_lead_in_is_cut_to_its_last_sentence_and_the_cap():
    long_sentence = "Before you start, read " + "every part of the plan carefully " * 12 + "and then do the following:"
    body = f"A first sentence. {long_sentence}\n\n- one step to take now\n\n- another step to take"
    chunks = chunk_sections([sec("9", "Steps", 1, body)], max_chars=30, min_chars=0, lead_in=True)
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
    chunks = chunk_sections([sec("12", "Orders", 1, body)], max_chars=80, min_chars=0, lead_in=True)
    assert [c.text[:3] for c in chunks] == ["Rev", "(a)", "(b)", "(7)"]
    assert [c.lead_in for c in chunks][1:] == ["Revocation (6) The court must revoke the order in either of these cases\u2014",
                                               "Revocation (6) The court must revoke the order in either of these cases\u2014", ""]


def test_a_lead_in_that_holds_an_item_of_its_own_list_is_not_carried():
    body = "\n\n".join(["Rules for entry, b) a rule that runs on:", "c) the next rule of the list"])
    chunks = chunk_sections([sec("13", "Entry", 1, body)], max_chars=45, min_chars=0, lead_in=True)
    assert chunks[-1].text.startswith("c)") and chunks[-1].lead_in == ""


def test_merged_sibling_sections_do_not_lend_each_other_a_lead_in():
    secs = [sec("(a)", "Needs", 2, "The applicant must provide all of the following:"),
            sec("(b)", "Scope", 2, "This part covers the rest of the plan in some detail.")]
    for s in secs:
        s["parent"], s["heading_path"] = None, [f"{s['number']} {s['title']}"]
    chunks = chunk_sections(secs, max_chars=62, min_chars=150, lead_in=True)
    assert any(c.text.startswith("(b) Scope") for c in chunks)
    assert all(c.lead_in == "" for c in chunks)  # (b)'s chunk starts its own section


def test_a_lead_in_that_cites_earlier_items_is_kept():
    body = "\n\n".join(["In addition to (a) and (b), the following apply:", "(c) the third rule of the plan",
                       "(d) the fourth rule of the plan"])
    chunks = chunk_sections([sec("14", "Rules", 1, body)], max_chars=50, min_chars=0, lead_in=True)
    assert [c.lead_in for c in chunks][1:] == ["In addition to (a) and (b), the following apply:"] * 2


def test_lettered_items_i_v_x_are_letters_after_h_u_w():
    body = "Check these:\n\n" + "\n\n".join(f"({ch}) item {ch} of the list" for ch in "ghij")
    chunks = chunk_sections([sec("15", "Checks", 1, body)], max_chars=22, min_chars=0, lead_in=True)
    assert [c.text[:3] for c in chunks] == ["Che", "(g)", "(h)", "(i)", "(j)"]
    assert all(c.lead_in == "Check these:" for c in chunks[1:])


def test_a_generic_lead_in_is_carried_even_if_its_words_recur_in_the_chunk():
    body = "Do the following:\n\n" + "\n\n".join(["1. Open the box.", "2. Read the note.",
                                                 "3. Do the following: check the seal.", "4. Close the box."])
    chunks = chunk_sections([sec("16", "Steps", 1, body)], max_chars=60, min_chars=0, lead_in=True)
    late = next(c for c in chunks if c.text.startswith("3."))
    assert late.lead_in == "Do the following:"


def test_with_overlap_the_chunks_own_first_paragraph_decides():
    body = "Do these:\n\n- first step of many words\n\n- second step words"
    chunk = chunk_sections([sec("17", "Steps", 1, body)], max_chars=40, min_chars=0, overlap_chars=15, lead_in=True)[-1]
    assert "- second step words" in chunk.text and not chunk.text.startswith("-")  # starts with the repeated tail
    assert chunk.lead_in == "Do these:"


def test_a_lead_in_glued_to_the_end_of_the_previous_item_is_carried():
    body = "\n\n".join(["Advantages of this pattern include:", "• one place to enforce policy for every API",
                       "• easy setup for teams. Disadvantages of this pattern include:",
                       "• shared outages for all of the APIs", "• noisy neighbours that slow other APIs"])
    chunks = chunk_sections([sec("18", "Gateway", 1, body)], max_chars=60, min_chars=0, lead_in=True)
    assert chunks[-1].text.startswith("• noisy") and chunks[-1].lead_in == "Disadvantages of this pattern include:"


def test_a_list_that_starts_inside_another_item_has_no_lead_in():
    body = "\n\n".join(["(4) A person who breaks the rule shall be liable—", "(a) to a small fine, or",
                       "(b) to a larger fine.", "(5) (a) Where a company breaks the rule, its officers are liable too.",
                       "(b) Where a company is run by its members, (a) applies to each member."])
    chunks = chunk_sections([sec("19", "Penalties", 1, body)], max_chars=75, min_chars=0, lead_in=True)
    assert chunks[-1].text.startswith("(b) Where a company") and chunks[-1].lead_in == ""


def test_a_lowercase_fragment_between_items_continues_the_item_before():
    body = "\n\n".join(["The board has the following tasks:", "a) to review the yearly accounts of the body",
                       "b) to propose measures that improve the body's work, in particular with international",
                       "bodies and research institutions that could contribute to that work;",
                       "c) to coordinate with the data board on shared solutions"])
    chunks = chunk_sections([sec("20", "Tasks", 1, body)], max_chars=90, min_chars=0, lead_in=True)
    assert chunks[-1].text.startswith("c) to coordinate") and chunks[-1].lead_in == "The board has the following tasks:"


def test_an_equation_or_a_quoted_insertion_between_items_continues_the_item_before():
    body = "\n\n".join(["Given the data, determine:", "• whether the two sources of information are consistent, that is",
                       "= {g | y = g * u + e} (8)", "• if they are, a model and a bound on the worst-case error"])
    chunks = chunk_sections([sec("21", "Problem", 1, body)], max_chars=70, min_chars=0, lead_in=True)
    assert chunks[-1].text.startswith("• if they are") and chunks[-1].lead_in == "Given the data, determine:"
    body = "\n\n".join(["Section 3 is amended—", "(a) by the insertion of the following definition:",
                       "“ ‘instrument’ has the meaning given to it by section 3 of the Reform Act;”,",
                       "(b) by the substitution of “estate” for “interest”."])
    chunks = chunk_sections([sec("22", "Amendments", 1, body)], max_chars=80, min_chars=0, lead_in=True)
    assert chunks[-1].text.startswith("(b) by the substitution") and chunks[-1].lead_in == "Section 3 is amended—"


def test_a_capitalised_paragraph_between_items_still_ends_the_search():
    body = "\n\n".join(["Specific topics:", "• array and object methods", "Further reading", "• regular expressions"])
    chunks = chunk_sections([sec("23", "Topics", 1, body)], max_chars=35, min_chars=0, lead_in=True)
    assert chunks[-1].text.startswith("• regular") and chunks[-1].lead_in == ""


def test_a_marker_alone_on_its_line_is_an_item_and_the_next_line_its_words():
    body = "\n\n".join(["The council identified the following benefits of a direct subsidy:",
                       "(a) Lower development costs – helping to address any viability gaps.", "(b)",
                       "Increased housing supply – making development feasible will increase the overall supply.",
                       "(c) Enhanced financial stability – the subsidy can increase the stability of providers."])
    chunks = chunk_sections([sec("24", "Benefits", 1, body)], max_chars=100, min_chars=0, lead_in=True)
    assert chunks[-1].text.startswith("(c) Enhanced")
    assert chunks[-1].lead_in == "The council identified the following benefits of a direct subsidy:"


def test_a_lead_in_may_end_with_a_bare_marker():
    body = "\n\n".join(["In section 220 (initial examinations: time limits)— (a)",
                       "in the following provisions, after “head of the service” insert “or a deputy”;",
                       "(b) after subsection (6) insert the new subsection (7) set out in Schedule 2."])
    chunks = chunk_sections([sec("25", "Amendments", 1, body)], max_chars=90, min_chars=0, lead_in=True)
    assert chunks[-1].text.startswith("(b) after") and chunks[-1].lead_in == "In section 220 (initial examinations: time limits)—"


def test_inline_lead_in_before_a_bullet_or_a_numbered_item():
    body = "\n\n".join(["3. Three transition functions that say how each jump occurs: • pb(z|x): the density of a birth at z",
                       "• pd(x|x): the chance that the death concerns the particle x",
                       "• pt(z|x): the density of a transformation of x into z at the jump time"])
    chunks = chunk_sections([sec("26", "Model", 1, body)], max_chars=110, min_chars=0, lead_in=True)
    assert chunks[-1].text.startswith("• pt") and chunks[-1].lead_in == "Three transition functions that say how each jump occurs:"
    body = "\n\n".join(["We consider a digital call with a lower barrier L of the two following types: 1. a down-and-in call with L < K;",
                       "2. a down-and-out call with L > K.", "3. a down-and-out put with L > K."])
    chunks = chunk_sections([sec("27", "Barrier", 1, body)], max_chars=115, min_chars=0, lead_in=True)
    assert chunks[-1].text.startswith("2. a down")
    assert chunks[-1].lead_in == "We consider a digital call with a lower barrier L of the two following types:"


def test_a_chunk_that_starts_inside_an_item_carries_the_lists_lead_in():
    body = "\n\n".join(["There are two one-parameter families of solutions:",
                       "1. The first seed generates a crystal with 24 fields. It comes from the earlier relation by imposing a bound.",
                       "2. The second seed generates a crystal with 31 fields. It comes from the same relation by imposing another bound."])
    chunks = chunk_sections([sec("28", "Families", 1, body)], max_chars=80, min_chars=0, lead_in=True)
    inside = [c for c in chunks if c.text.startswith("It comes from")]
    assert len(inside) == 2 and all(c.lead_in == "There are two one-parameter families of solutions:" for c in inside)


def test_a_chunk_that_starts_at_an_items_detached_words_carries_the_lists_lead_in():
    body = "\n\n".join(["(6) An order under this section may—", "(a) provide for the payment of all or part of the amount by",
                       "(b)", "instalments of specified amounts, and require the instalments to be secured to the satisfaction of the court."])
    chunks = chunk_sections([sec("29", "Orders", 1, body)], max_chars=110, min_chars=0, lead_in=True)
    assert chunks[-1].text.startswith("instalments of") and chunks[-1].lead_in == "(6) An order under this section may—"
    body = "\n\n".join(["(3) The regulations may in particular make provision as to— (a)",
                       "cases and circumstances in which access is to be permitted and the conditions to which it is subject."])
    chunks = chunk_sections([sec("30", "Access", 1, body)], max_chars=110, min_chars=0, lead_in=True)
    assert chunks[-1].text.startswith("cases and") and chunks[-1].lead_in == "(3) The regulations may in particular make provision as to—"


def test_a_chunk_that_starts_inside_a_plain_paragraph_gets_no_lead_in():
    body = "\n\n".join(["Do these:", "- first step of the plan", "- second step of the plan",
                       "The plan then ends with a long closing paragraph. It has a second sentence of its own."])
    chunks = chunk_sections([sec("31", "Plan", 1, body)], max_chars=50, min_chars=0, lead_in=True)
    assert chunks[-1].text.startswith("It has a second") and chunks[-1].lead_in == ""


def test_a_long_list_still_finds_its_lead_in():
    items = [f"• project number {k} does something useful with packets" for k in range(400)]
    body = "\n\n".join(["Many projects are considering using the technology at various levels:", *items])
    chunks = chunk_sections([sec("32", "Projects", 1, body)], max_chars=2000, min_chars=0, lead_in=True)
    assert chunks[-1].text.startswith("• project") and chunks[-1].lead_in.endswith("at various levels:")


def test_glyph_codes_and_equation_numbers_are_not_items_or_lead_ins():
    body = "\n\n".join(["The bound follows from the inequality shown here:", "x ≤ y + z (cid:0)", "(cid:1)",
                       "for some positive constants c3 and c4 that do not depend on the sample."])
    chunks = chunk_sections([sec("33", "Bounds", 1, body)], max_chars=60, min_chars=0, lead_in=True)
    inside = [c for c in chunks if c.text.startswith("for some")]
    assert len(inside) == 1 and inside[0].lead_in == ""
    body = "\n\n".join(["The density solves the following problem:", "d h/dt = h'' on (a, b) (35)", "(36)",
                       "Proposition 5. If the tax is high enough then the density vanishes in the limit."])
    chunks = chunk_sections([sec("34", "Spatial", 1, body)], max_chars=80, min_chars=0, lead_in=True)
    assert chunks[-1].text.startswith("Proposition 5") and chunks[-1].lead_in == ""


def test_continuation_lines_must_hang_off_an_item_not_off_a_lead_in():
    body = "\n\n".join(["For example:", "@with newline and unquoted @@@", "@another, with one @@ char@",
                       "• Identifiers are case sensitive and keywords are in lower case only.",
                       "• Dates appear after the date keyword in the form Y.m.d.H.M.S."])
    chunks = chunk_sections([sec("35", "Format", 1, body)], max_chars=70, min_chars=0, lead_in=True)
    assert chunks[-1].text.startswith("• Dates") and chunks[-1].lead_in == ""


def test_items_later_on_a_line_count_for_the_letter_i_rule():
    body = "\n\n".join(["(2) Coroners rules may make—", "(e) provision for a direction; (f) provision for the delegation by— (i)",
                       "(ii)", "a senior coroner, of any of his or her functions; (g) provision as to disclosure; (h) provision for jurors;",
                       "(i) provision as to the matters to be taken into account by the Coroner for Treasure;"])
    chunks = chunk_sections([sec("36", "Rules", 1, body)], max_chars=110, min_chars=0, lead_in=True)
    assert chunks[-1].text.startswith("(i) provision") and chunks[-1].lead_in == "(2) Coroners rules may make—"


def test_a_lead_in_glued_to_a_sibling_item_but_followed_by_an_example_block_is_not_carried():
    body = "\n\n".join(["There are five kinds of parameter:",
                       "• positional-only: can be defined by including a / in the parameter list, for example in the following:",
                       "def func(posonly1, posonly2, /, positional_or_keyword): ...",
                       "• keyword-only: specifies an argument that can be supplied only by keyword."])
    chunks = chunk_sections([sec("37", "Glossary", 1, body)], max_chars=110, min_chars=0, lead_in=True)
    assert chunks[-1].text.startswith("• keyword-only") and chunks[-1].lead_in == "There are five kinds of parameter:"


def test_compound_markers_and_capital_symbols_alone_are_not_continuations_or_items():
    body = "\n\n".join(["(4) The reduction is equal to the lesser of—", "(i) ten percent of the annuity; or",
                       "(ii) twenty-five percent of the rate on October 1, 1993.",
                       "(5)(i) The reduction under paragraph (c)(2) of this section terminates on the date that the retiree dies.",
                       "(ii) If payment of the annuity is suspended and later reinstated, the reduction is recomputed."])
    chunks = chunk_sections([sec("38", "Reduction", 1, body)], max_chars=110, min_chars=0, lead_in=True)
    assert chunks[-1].text.startswith("(ii) If payment") and chunks[-1].lead_in == ""
    body = "\n\n".join(["The sequence of end homotopy groups yields us Theorem 9.10:", "(X)",
                       "Theorem. Let X be a connected proper metric space and let the base ray be fixed as before."])
    chunks = chunk_sections([sec("39", "Theorem", 1, body)], max_chars=70, min_chars=0, lead_in=True)
    inside = [c for c in chunks if c.text.startswith("Theorem.")]
    assert len(inside) == 1 and inside[0].lead_in == ""


def test_a_long_sibling_lead_in_is_still_told_from_the_lists_lead_in():
    long_item = "(a) the compiler, " + "with very many parts that are described in the manual " * 7 + "as listed below:"
    body = "\n\n".join(["Install the tools:", long_item, "(b) the debugger"])
    chunks = chunk_sections([sec("40", "Tools", 1, body)], max_chars=len(body) - 1, min_chars=0, lead_in=True)
    assert chunks[-1].text == "(b) the debugger" and chunks[-1].lead_in == "Install the tools:"


def test_a_lead_in_whose_end_is_in_the_overlap_tail_is_not_carried_again():
    body = "Apply the following changes to the method:\n\n- first step of the plan\n\n- second step of the plan"
    chunk = chunk_sections([sec("41", "Steps", 1, body)], max_chars=60, min_chars=0, overlap_chars=30, lead_in=True)[1]
    assert chunk.text.startswith("changes to the method:") and chunk.lead_in == ""


def test_an_abbreviation_does_not_cut_the_lead_in():
    body = "\n\n".join(["See Fig. 3 for the following:", "- one step to take now", "- another step to take"])
    chunks = chunk_sections([sec("42", "Steps", 1, body)], max_chars=30, min_chars=0, lead_in=True)
    assert chunks[-1].lead_in == "See Fig. 3 for the following:"


def test_a_lead_in_that_cites_a_paragraph_is_kept():
    body = "\n\n".join(["(6) The court must revoke the order made under paragraph (a) above in either of these cases—",
                       "(a) where the debt was too high, or", "(b) where the debt is now too high."])
    chunks = chunk_sections([sec("43", "Orders", 1, body)], max_chars=95, min_chars=0, lead_in=True)
    assert chunks[-1].text.startswith("(a)") and chunks[-1].lead_in.startswith("(6) The court must revoke")


def test_a_chunk_inside_a_hard_wrapped_item_line_carries_the_lead_in():
    body = "Apply these changes:\n(i) first change to the method that runs on Mondays\n(ii) second change to the method that also runs on Fridays. It runs twice."
    chunks = chunk_sections([sec("44", "Changes", 1, body)], max_chars=50, min_chars=0, lead_in=True)
    inside = [c for c in chunks if c.text.startswith("It runs twice")]
    assert len(inside) == 1 and inside[0].lead_in == "Apply these changes:"


def test_a_short_word_before_a_capital_still_ends_the_sentence_before_the_lead_in():
    body = "\n\n".join(["You may copy it. In addition, you must do these things:", "- preserve the title", "- preserve the notices"])
    chunks = chunk_sections([sec("45", "Terms", 1, body)], max_chars=58, min_chars=0, lead_in=True)
    assert chunks[-1].lead_in == "In addition, you must do these things:"
    body = "\n\n".join(["For example, Smith et al. (2009) set out three types of defaults:", "- a first type of default",
                       "- a second type of default"])
    chunks = chunk_sections([sec("46", "Defaults", 1, body)], max_chars=70, min_chars=0, lead_in=True)
    assert chunks[-1].lead_in == "For example, Smith et al. (2009) set out three types of defaults:"


def test_a_lead_in_at_the_end_of_a_run_of_bullets_reflowed_into_one_line_is_carried():
    run = " ".join(f"• Section {k} — Procedures for step {k} of the review of a candidate checklist" for k in range(2, 7))
    body = "\n\n".join(["This document is organized as follows:", f"{run} The following terminology is used in this appendix:",
                       "• Candidate is a checklist that has been screened and approved for public review."])
    chunks = chunk_sections([sec("47", "Terms", 1, body)], max_chars=len(body) - 1, min_chars=0, lead_in=True)
    assert chunks[-1].text.startswith("• Candidate")
    assert chunks[-1].lead_in.endswith("The following terminology is used in this appendix:") and chunks[-1].lead_in.startswith("…")
