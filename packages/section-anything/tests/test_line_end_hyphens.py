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
