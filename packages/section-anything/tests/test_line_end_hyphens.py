"""A hyphen at the end of a line in section text: a word broken there is joined, a hyphen of the text stays."""

from __future__ import annotations

from section_anything.export import line_end_hyphen, reflow_paragraphs, section_parts, word_forms
from section_anything.extract import Extraction, Line, Page


def _ext(rows: list[str]) -> Extraction:
    """One page; each row a line of body text, set close under the one before (one paragraph)."""
    lines, pos, y = [], 0, 700.0
    for i, text in enumerate(rows):
        lines.append(Line(i=i, page=1, text=text, x0=72, y0=y, x1=540, y1=y + 10, size=10, bold=False,
                          start=pos, end=pos + len(text)))
        pos += len(text) + 1
        y -= 12
    pages = [Page(n=1, width=612, height=792, origin_x=0, origin_y=0, rotation=0, has_text=True)]
    return Extraction(pages, lines, "\n".join(ln.text for ln in lines))


def _text(rows: list[str]) -> str:
    ext = _ext(rows)
    paras = reflow_paragraphs(ext.lines, forms=word_forms(ext))
    assert len(paras) == 1
    return paras[0].text


def test_a_word_broken_at_the_end_of_a_line_is_joined():
    assert _text(["The gardener writes the infor-", "mation on a card by the gate."]) == \
        "The gardener writes the information on a card by the gate."


def test_a_compound_the_document_prints_whole_keeps_its_hyphen():
    rows = ["A well-known path runs along the river and the path is well-", "known to every walker in the valley."]
    assert _text(rows) == "A well-known path runs along the river and the path is well-known to every walker in the valley."


def test_the_form_the_document_prints_more_often_wins():
    rows = ["The cooperation of the two clubs and their cooperation with the town grew into close co-",
            "operation, though one co-operation plan failed."]
    assert _text(rows).startswith("The cooperation of the two clubs and their cooperation with the town grew into close "
                                  "cooperation,")


def test_a_compound_before_a_capital_keeps_its_hyphen_without_a_space():
    rows = ["Some non-English names and a few non-", "English words appear on the old signs."]
    assert _text(rows) == "Some non-English names and a few non-English words appear on the old signs."
    # Without the compound printed anywhere, a line before a capital still joins with a space.
    assert _text(["The walk ends at the Mill-", "Pond Bridge by the lane."]) == "The walk ends at the Mill- Pond Bridge by the lane."


def test_a_hyphen_after_a_digit_or_a_dash_is_never_a_broken_word():
    assert _text(["The counter holds a 32-", "bit value for each gate."]) == "The counter holds a 32-bit value for each gate."
    assert _text(["It rained all morning --", "then the sun came out."]) == "It rained all morning -- then the sun came out."


def test_offsets_point_at_each_line_when_the_hyphen_stays():
    ext = _ext(["A well-known path runs along the river and the path is well-", "known to every walker in the valley."])
    para = reflow_paragraphs(ext.lines, forms=word_forms(ext))[0]
    assert para.text[para.offsets[1]:].startswith("known to every walker")
    assert para.text[:para.offsets[1]].endswith("well-")


def test_without_word_counts_a_hyphen_before_a_lower_case_letter_after_a_letter_goes():
    assert line_end_hyphen("the path is well-", "known") == "drop"
    assert line_end_hyphen("the path is well-", "Known") is None
    assert line_end_hyphen("a 32-", "bit") == "keep"
    assert line_end_hyphen("all morning --", "then") is None


def test_section_text_uses_the_documents_own_forms():
    ext = _ext(["A self-contained unit and a second self-", "contained unit stand by the shed."])
    sections = [{"first_line": 0, "flags": ["front_matter"], "number": "", "title": "", "level": 1}]
    [(_head, paras)] = section_parts(ext, sections)
    assert [p.text for p in paras] == ["A self-contained unit and a second self-contained unit stand by the shed."]


def test_a_glyph_without_a_character_inside_a_word_is_a_letter():
    # Some PDFs give a ligature no character; it comes out as "(cid:N)". Inside a word it does not make the
    # line-end hyphen a dash: the word is joined as any other broken word.
    assert _text(["The pump runs most e(cid:14)-", "ciently at night."]) == "The pump runs most e(cid:14)ciently at night."
    assert _text(["The crate holds o(cid:11)(cid:11)-", "cuts of the board."]) == "The crate holds o(cid:11)(cid:11)cuts of the board."
    # Standing alone, it is a symbol, and the hyphen stays with a space, as before.
    assert _text(["Here the (cid:12)-", "dependent term is small."]) == "Here the (cid:12)- dependent term is small."
    assert line_end_hyphen("the pump runs e(cid:14)-", "Ciently") is None


def test_a_long_option_broken_after_its_dashes_is_joined_as_the_document_prints_it():
    rows = ["Run the tool with --keep-going=yes to see every step. To stop early, leave out the option --",
            "keep-going and the tool ends at the first error."]
    assert _text(rows) == ("Run the tool with --keep-going=yes to see every step. To stop early, leave out the option "
                           "--keep-going and the tool ends at the first error.")


def test_a_dash_between_words_stays_a_dash_when_the_document_sets_it_apart():
    # "--then" is printed once, "-- then" more often: the line-end "--" is a dash, joined with a space.
    rows = ["The flag --then is rare. It rained -- then it cleared -- then it rained all morning --",
            "then the sun came out."]
    assert _text(rows).endswith("all morning -- then the sun came out.")


def test_a_long_option_broken_after_an_inner_hyphen_keeps_it_when_the_document_prints_it_whole():
    rows = ["Set --max-wait-ms=200 for slow disks; a larger --max-wait-",
            "ms value makes the tool wait longer."]
    assert _text(rows) == "Set --max-wait-ms=200 for slow disks; a larger --max-wait-ms value makes the tool wait longer."
    # The other way round: the document prints the option without that hyphen, so it goes.
    forms = ({"stepwise": 2}, {"--stepwise": 2, "step-wise": 3})
    assert line_end_hyphen("try the --step-", "wise option", forms) == "drop"
    # No evidence either way: as any other line-end hyphen.
    assert line_end_hyphen("use the --step-", "wise option", ({}, {})) == "drop"
    assert line_end_hyphen("use the --", "keep-going option", ({}, {})) is None


def test_a_two_column_option_table_read_out_of_order_keeps_the_dashes_apart():
    # The option column ends in "--" and the next line read is the first line of the description column; the
    # option's name comes later. The document prints "--report" in lower case only, so a capital word after the
    # dashes is not the option's name: the dashes stay apart, as on the page.
    rows = ["Write the summary with --report summary.txt or name another file with --report notes.txt and so on.",
            "-r <file name>, --",
            "Report file for the weekly garden summary. When this argument is",
            "report <file name>"]
    assert "-r <file name>, -- Report file for the weekly garden summary." in _text(rows)
    forms = ({}, {"--report": 2})
    assert line_end_hyphen("-r <file name>, --", "Report file for the weekly summary.", forms) is None


def test_an_option_with_capitals_inside_its_name_joins_when_printed_so():
    rows = ["Each port has its own switch: --portA=off for the first one, --portB=off for the second. To turn the first one on, pass --",
            "portA=on before the other options."]
    assert _text(rows).endswith("pass --portA=on before the other options.")
    # The same name in another case is no evidence: case matters in an option's name.
    assert line_end_hyphen("pass --", "PortA=on before", ({}, {"--portA": 3})) is None
    assert line_end_hyphen("pass --", "portA=on before", ({}, {"--portA": 3})) == "keep"
