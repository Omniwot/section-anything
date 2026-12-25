"""A hyphen at the end of a line in section text: a word broken there is joined, a hyphen of the text stays."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

import section_anything
from section_anything.export import line_end_hyphen, reflow, reflow_paragraphs, section_parts, word_forms
from section_anything.extract import Extraction, Line, Page

from conftest import write_pdf

CHAR = 5.0  # a character of the made-up lines is this wide, at 10 points
LEFT, TOP = 72.0, 700.0


class Mono(str):
    """A line of a listing in a monospaced font: its characters are 6 points wide."""


def _ext(rows: list) -> Extraction:
    """One page of made-up lines at 10 points. A row is a line's text, set at the left margin 12 points under the row
    before it (one paragraph), or (text, x, y) for a line that starts elsewhere. Several spaces in a row's text are a
    wide gap on the page; the line's text has one space there, as the extraction gives it. A row of a table whose cells
    came out as one line is ("cell|cell", (x, x), y)."""
    lines, pos, y = [], 0, TOP + 12
    for i, row in enumerate(rows):
        printed, x, y = row if isinstance(row, tuple) else (row, LEFT, y - 12)
        char = 6.0 if isinstance(printed, Mono) else CHAR
        text, words = "", []
        for cell, at in zip(printed.split("|"), x, strict=True) if isinstance(x, tuple) else [(printed, x)]:
            for m in re.finditer(r"\S+", cell):
                text += " " if text else ""
                words += [len(text), len(text) + len(m.group(0)), at + char * m.start(), at + char * m.end()]
                text += m.group(0)
        lines.append(Line(i=i, page=1, text=text, x0=words[2], y0=y, x1=words[-1], y1=y + 10, size=10, bold=False,
                          start=pos, end=pos + len(text), words=words))
        pos += len(text) + 1
    pages = [Page(n=1, width=612, height=792, origin_x=0, origin_y=0, rotation=0, has_text=True)]
    return Extraction(pages, lines, "\n".join(ln.text for ln in lines))


def _paras(rows: list) -> list[str]:
    ext = _ext(rows)
    return [p.text for p in reflow_paragraphs(ext.lines, forms=word_forms(ext), ext=ext)]


def _text(rows: list) -> str:
    paras = _paras(rows)
    assert len(paras) == 1
    return paras[0]


def _forms(*rows: str) -> tuple[dict[str, int], dict[str, int]]:
    return word_forms(_ext(list(rows)))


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


def test_a_short_line_that_ends_a_sentence_ends_its_paragraph():
    full = "The path runs along the river and past the old mill before it turns to the gate by the pond"
    assert _paras([full, "and the shed.", full, "and the bridge"]) == [f"{full} and the shed.", f"{full} and the bridge"]
    assert _paras([full, "and the shed (see the card).", full]) == [f"{full} and the shed (see the card).", full]
    # The last character decides: a short line that goes on, a full line at a sentence's end, a word joined to the short line.
    assert _paras([full, "and the shed. A", full]) == [f"{full} and the shed. A {full}"]
    assert _paras([full, "and to gate no.7", full]) == [f"{full} and to gate no.7 {full}"]
    assert _paras([f"{full}.", full]) == [f"{full}. {full}"]
    assert _paras([full, "and to the infor-", "mation.", full]) == [f"{full} and to the information.", full]


def test_a_page_break_after_a_sentence_ends_the_paragraph():
    for end, count in (("the shed.", 2), ("the shed", 1), ("the shed. A", 1)):
        ext = _ext([f"The path runs along the river and past the old mill to {end}", "The gate is by the pond."])
        ext.lines[1].page = 2
        assert len(reflow_paragraphs(ext.lines, forms=word_forms(ext), ext=ext)) == count


def test_offsets_point_at_each_line_when_the_hyphen_stays():
    ext = _ext(["A well-known path runs along the river and the path is well-", "known to every walker in the valley."])
    para = reflow_paragraphs(ext.lines, forms=word_forms(ext))[0]
    assert para.text[para.offsets[1]:].startswith("known to every walker")
    assert para.text[:para.offsets[1]].endswith("well-")


def test_offsets_point_at_each_line_when_the_hyphen_goes():
    ext = _ext(["The gardener writes the infor-", "mation on a card by the gate, and most e(cid:14)-", "ciently at night."])
    para = reflow_paragraphs(ext.lines, forms=word_forms(ext))[0]
    assert [para.text[a:b] for a, b in zip(para.offsets, [*para.offsets[1:], None], strict=True)] == [
        "The gardener writes the infor", "mation on a card by the gate, and most e(cid:14)", "ciently at night."]


def test_a_word_or_an_option_broken_over_three_lines_is_read_as_one():
    """In a narrow column a line can hold a single word: the word that a hyphen breaks starts on the line before."""
    assert _text(["An unself-conscious walk, and then another un-", "self-", "conscious walk."]).endswith("another unself-conscious walk.")
    rows = ["Set --max-wait=2 or --max-wait-ms=200 for slow disks, or a larger --max-", "wait-", "ms value."]
    assert _text(rows).endswith("or a larger --max-wait-ms value.")
    # But the word before it, or the last one of the paragraph above, is another word.
    assert _text(["A self-contained unit and a second", "self-", "contained unit."]).endswith("and a second self-contained unit.")
    rows = [("A self-contained unit stands by the gate", 72, 700), ("self-", 72, 660), ("contained units stand by the shed", 72, 648)]
    assert _paras(rows) == ["A self-contained unit stands by the gate", "self-contained units stand by the shed"]


@pytest.mark.parametrize("prints", [1, 8])
def test_a_name_broken_twice_is_not_taken_for_a_shorter_option(prints):
    # The document also prints --maxwait: "wait-" goes on, so the first break is not one inside "max-wait".
    rows = ["Pass --maxwait to hold on."] + ["Pass --max-wait-ms to be exact."] * prints + ["Or set a larger --max-", "wait-", "ms value."]
    assert " ".join(_paras(rows)).endswith("Or set a larger --max-wait-ms value.")
    # Nor is a part of it, up to a dot or inside a word: "file.max-" is not "file", nor "runs-" "run".
    assert line_end_hyphen("a --dry-", "runs-", ({}, {"--dry-run": 3})) == "drop"
    rows = ["Pass --logfile to name it."] + ["Pass --log-file.max-size to cut it."] * prints + ["Or set a larger --log-", "file.max-", "size value."]
    assert " ".join(_paras(rows)).endswith("Or set a larger --log-file.max-size value.")


def test_with_hyphens_off_no_line_end_is_undone():
    lines = _ext(["The gardener writes the infor-", "mation on a 32-", "bit card."]).lines
    assert reflow_paragraphs(lines, hyphens=False)[0].text == "The gardener writes the infor- mation on a 32- bit card."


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


# -- A glyph the PDF gives no character for: "(cid:N)" --------------------------------------------


def test_a_glyph_without_a_character_inside_a_word_is_a_letter():
    # Some PDFs give a ligature no character; it comes out as "(cid:N)". Inside a word it does not make the
    # line-end hyphen a dash: the word is joined as any other broken word.
    assert _text(["The pump runs most e(cid:14)-", "ciently at night."]) == "The pump runs most e(cid:14)ciently at night."
    assert _text(["The crate holds o(cid:11)(cid:11)-", "cuts of the board."]) == "The crate holds o(cid:11)(cid:11)cuts of the board."
    # Standing alone, it is a symbol, and the hyphen stays with a space, as before.
    assert _text(["Here the (cid:12)-", "dependent term is small."]) == "Here the (cid:12)- dependent term is small."
    assert line_end_hyphen("the pump runs e(cid:14)-", "Ciently") is None


def test_a_hyphen_after_a_glyph_stays_when_the_document_prints_the_compound_whole():
    # The same rule as for a word in plain letters ("off-" / "peak").
    rows = ["The o(cid:11)-peak rate is low, and an o(cid:11)-peak ticket costs less. The gate opens for o(cid:11)-",
            "peak visits only."]
    assert _text(rows).endswith("The gate opens for o(cid:11)-peak visits only.")
    assert _text(["The o(cid:11)-pro(cid:12)t plan is a dull one, and so is the second o(cid:11)-", "pro(cid:12)t plan."]).endswith(
        "the second o(cid:11)-pro(cid:12)t plan.")
    rows = ["A mul(cid:415)-year plan and a mul(cid:415)-year budget were agreed. The club has a mul(cid:415)-",
            "year plan for the pond."]
    assert _text(rows).endswith("The club has a mul(cid:415)-year plan for the pond.")
    # A mark after a letter, and the code itself written in a text about such files.
    rows = ["The C(cid:3)-shaped bed and the second C(cid:3)-shaped bed face south. Tulips fill the C(cid:3)-",
            "shaped bed by the wall."]
    assert _text(rows).endswith("Tulips fill the C(cid:3)-shaped bed by the wall.")
    rows = ["A glyph without a character is printed as f(cid:7)-style text. A search does not find f(cid:7)-", "style words."]
    assert _text(rows).endswith("A search does not find f(cid:7)-style words.")
    # A plain word before the hyphen: the letters of the next one up to its glyph decide, as in any word.
    assert line_end_hyphen("the self-", "e(cid:14)cient pump", _forms("One self-e(cid:14)cient pump.")) == "keep"
    # Before a capital, and after a glyph that stands alone.
    assert line_end_hyphen("the o(cid:11)-", "Broadway stage", _forms("One o(cid:11)-Broadway stage.")) == "keep"
    assert line_end_hyphen("the (cid:12)-", "shaped bed", _forms("One (cid:12)-shaped bed.")) == "keep"


def test_the_form_with_a_glyph_that_the_document_prints_more_often_wins():
    forms = _forms("The o(cid:11)set is small; that o(cid:11)set and this o(cid:11)-set differ.")
    assert line_end_hyphen("a large o(cid:11)-", "set of", forms) == "drop"
    assert line_end_hyphen("a large o(cid:11)-", "set of", _forms("One o(cid:11)set and one o(cid:11)-set.")) == "keep"
    # Another glyph is another word.
    assert line_end_hyphen("a large o(cid:12)-", "set of", _forms("One o(cid:11)-set.")) == "drop"


def test_a_word_whose_next_part_or_first_letters_are_a_glyph_is_left_as_it_was():
    assert _text(["The o(cid:12)cer keeps the key, and the key is kept by the of-", "(cid:12)cer of the club."]).endswith(
        "kept by the of- (cid:12)cer of the club.")
    assert _text(["The gardener (cid:12)-", "nally closed the gate."]) == "The gardener (cid:12)- nally closed the gate."


def test_reflow_without_word_counts_joins_a_word_after_a_glyph_and_no_option():
    lines = _ext(["The pump runs most e(cid:14)-", "ciently at night, with the option --", "keep-going set."]).lines
    assert reflow(lines) == ["The pump runs most e(cid:14)ciently at night, with the option -- keep-going set."]


# -- A long command option broken after its dashes ------------------------------------------------

# A page of plain body text, and two lines as wide that print the options --port and --timeout
FILLER = ["The path runs along the river and past the old mill before it turns to the gate by the pond and the shed"] * 40
PROSE = ["Start the server with both values fixed, as in server --port 8080 --timeout 30, or set them in the file that",
         "it reads first. Each setting has a line of its own there, and two dashes mean that it has no default value"]


def _under_full_lines(rows: list[str]) -> list[str]:
    """`rows` under two lines of other text as wide as the first of them, which show that its end is the text's right edge."""
    return ["x" * len(rows[0])] * 2 + rows


def test_a_long_option_broken_after_its_dashes_is_joined_as_the_document_prints_it():
    rows = ["Run the tool with --keep-going=yes to see every step. To stop early, leave out the option --",
            "keep-going and the tool ends at the first error."]
    assert _text(_under_full_lines(rows)).endswith("x Run the tool with --keep-going=yes to see every step. To stop early, leave out "
                                                   "the option --keep-going and the tool ends at the first error.")


@pytest.mark.parametrize(("option", "line"), [
    ("--3way", "3way to compare them."), ("--max_wait_ms=200", "max_wait_ms=90 once."), ("--name=ROSE", "name=TULIP."),
    ("--log.level=debug", "log.level=plain."), ("--list[=KIND]", "list, and the tool ends."),
    ("--quiet/--silent", "quiet) to hear nothing."),
])
def test_an_option_of_any_form_is_joined(option, line):
    rows = [f"The tool reads the names in the list once it has {option} from the user. To do so again, pass --", line]
    assert _text(_under_full_lines(rows)).endswith(f"To do so again, pass --{line}")


def test_an_option_in_brackets_or_after_other_marks_is_joined():
    rows = ["tool [--help] [--output FILE] [--theme NAME] [--no-color] [--drawing-sheet PATH] [--define NAME=VALUE] [--",
            "theme NAME] [--",
            "output FILE] INPUT"]
    assert _text(_under_full_lines(rows)).endswith("[--define NAME=VALUE] [--theme NAME] [-- output FILE] INPUT")  # the second line is short


def test_offsets_point_at_each_line_when_an_option_is_joined():
    ext = _ext(_under_full_lines(["Run the tool with --keep-going=yes to see every step. To stop early, leave out the option --",
                                  "keep-going and the tool ends."]))
    para = reflow_paragraphs(ext.lines, forms=word_forms(ext), ext=ext)[0]
    assert para.text[para.offsets[3]:] == "keep-going and the tool ends."
    assert para.text[:para.offsets[3]].endswith("the option --")


def test_an_option_with_capitals_inside_its_name_joins_when_printed_so():
    rows = ["Each port has its own switch: --portA=off for the first one, --portB=off for the second. To open the first one, pass --",
            "portA=on before the other options."]
    assert _text(_under_full_lines(rows)).endswith("pass --portA=on before the other options.")
    # The same name in another case is no evidence: case matters in an option's name.
    assert line_end_hyphen("pass --", "PortA=on before", ({}, {"--portA": 3}), wrapped=True) is None
    assert line_end_hyphen("pass --", "portA=on before", ({}, {"--portA": 3}), wrapped=True) == "keep"


def test_dashes_are_joined_only_where_the_line_was_broken_for_want_of_room():
    forms = ({}, {"--keep-going": 3})
    assert line_end_hyphen("leave out the option --", "keep-going and", forms, wrapped=True) == "keep"
    assert line_end_hyphen("leave out the option --", "keep-going and", forms) is None
    # Nothing printed whole, or only a longer or shorter name: no evidence.
    for other in ({}, {"--keep": 3}, {"--keep-going-on": 3}):
        assert line_end_hyphen("leave out the option --", "keep-going and", ({}, other), wrapped=True) is None


def test_an_empty_cell_drawn_as_dashes_is_not_joined_to_the_next_row():
    # A settings table: "--" says that there is no default. The rows are short lines on a page of wider text.
    assert _text([*PROSE, "host --", "port --", "timeout 30", "verbose no"]).endswith("host -- port -- timeout 30 verbose no")
    # The table alone on its page: the dashes stand in a column of their own.
    rows = ["host             --", "port             --", "timeout          30"]
    ext = _ext([*PROSE, *rows])
    assert reflow_paragraphs(ext.lines[2:], forms=word_forms(ext), ext=_ext(rows))[0].text == "host -- port -- timeout 30"


# A first page of ordinary size, which prints the options --port, --timeout, --file and --keep-going
BEFORE = [*FILLER, *PROSE,
          "Pass --file NAMES to read the names of the beds from a file, and --keep-going to see each step that it takes"]


def _above(rows: list) -> list:
    """`rows` one under another, well above the lines that a test sets at y = 700 and lower."""
    return [(text, LEFT, 1300.0 - 12 * k) for k, text in enumerate(rows)]


def _own_page(rows: list, before: list = BEFORE, width: int = 612) -> str:
    """The text of `rows` alone on the second page of a document whose first page, 612 points wide, holds `before`."""
    ext = _ext([*before, *rows])
    ext.pages.append(Page(n=2, width=width, height=792, origin_x=0, origin_y=0, rotation=0, has_text=True))
    for ln in ext.lines[len(before):]:
        ln.page = 2
    return " / ".join(p.text for p in reflow_paragraphs(ext.lines[len(before):], forms=word_forms(ext), ext=ext))


RESTORE = "tool restore [--quiet] [--file NAMES] [--to PLACE] --"


@pytest.mark.parametrize(("rows", "want"), [
    (["host = --", "port = --", "timeout = 30", "verbose = no"], "host = -- port = -- timeout = 30 verbose = no"),  # settings
    (["tool list [--quiet] [--all]", RESTORE, "file NAME", "tool sort [--by KEY]"], f"{RESTORE} file NAME tool sort [--by KEY]"),
    # A listing with its columns two spaces apart
    ([Mono(t) for t in ("name         default", "host         --", "port         8080", "log-to-file  --", "timeout      30")],
     "name default host -- port 8080 log-to-file -- timeout 30"),
    # A table with 8 points between its columns: the longest cell and the dashes come out as one line
    ([("host", 72, 700), ("--", 160, 700), ("place of the log|--", (72, 160), 688), ("timeout", 72, 676), ("30", 160, 676)],
     "host -- place of the log -- timeout 30"),
    # A reference card: commands in its left column, text in the right one
    ([("tool list", 72, 700), ("tool copy [--quiet] [--file NAMES] --", 72, 688), ("file NAME", 72, 676),
      ("The tool keeps the names of the trees in one file", 320, 700), ("for each bed and prints them in that order when", 320, 688)],
     "tool list tool copy [--quiet] [--file NAMES] -- file NAME The tool keeps"),
    # A slide, and a verse set in the middle of the page
    (["Settings to check --", "timeout in seconds", "port of the server"], "Settings to check -- timeout in seconds port of the server"),
    ([("The gate is old and the path is long --", 236, 700), ("timeout of the mind, a walk along the river", 226, 688),
      ("to the shed", 306, 676)], "the path is long -- timeout of the mind, a walk along the river to the shed"),
])
def test_on_a_page_of_short_lines_the_longest_one_is_not_a_full_line(rows, want):
    assert want in _own_page(rows)


SETTINGS = ["host = localhost", "log.file.directory = --", "timeout = 30", "port = 8080"]
COMMANDS = ["tool list [--quiet] [--all]", RESTORE, "file NAME", "tool sort [--by KEY]"]


@pytest.mark.parametrize("rows", [SETTINGS, COMMANDS, [RESTORE, "file NAME"]])
def test_on_the_only_page_of_its_width_the_longest_line_does_not_set_the_margin(rows):
    # The page is turned on its side after pages of text: no other page shows how far its lines could reach.
    for width in (612, 792):
        assert _own_page(rows, width=width) == " ".join(rows)


def test_in_a_document_of_one_page_the_longest_line_does_not_set_the_margin():
    for rows in ([RESTORE, "file NAME"], COMMANDS, ["server [--port N] [--timeout N]", *SETTINGS]):
        assert _text(rows) == " ".join(rows)


def test_two_other_lines_must_end_at_the_margin_that_a_line_is_measured_against():
    # They can stand anywhere on the pages of that width; here far above, in a paragraph of their own.
    broken = ["Pass --keep-going to see each step, and for no steps at all then leave out --", "keep-going and start again."]
    for short, others, want in ((0, 2, "--keep-going"), (0, 1, "-- keep-going"), (0, 0, "-- keep-going"), (4, 2, "--keep-going"), (5, 2, "-- keep-going")):
        above = [(text, LEFT, 1300.0 - 12 * k) for k, text in enumerate(["x" * (len(broken[0]) - short)] * others)]
        # The name's first piece, "keep-", has five characters: a line that is five shorter had room for it.
        rows = [*above, ("x" * 20, LEFT, 712), (broken[0], LEFT, 700), (broken[1], LEFT, 688)]
        assert f"then leave out {want} and start again." in " ".join(_paras(rows))
    # Lines that end in "--" too do not count.
    rows = [*_above(["x" * (len(broken[0]) - 3) + " --"] * 5), (broken[0], LEFT, 700), (broken[1], LEFT, 688)]
    assert " ".join(_paras(rows)).endswith("then leave out -- keep-going and start again.")


def test_lines_that_run_past_the_margin_do_not_show_where_it_is():
    # Many short commands and three long ones: the margin that all but a few lines keep is set by the line that ends in "--".
    short, long = ["tool list [--quiet] [--all]"] * 60, ["tool start --port 8080 --timeout 30 --output beds.txt --theme plain --keep-going"] * 3
    rows = [*short, RESTORE, "file NAME", *long]
    assert f"{RESTORE} file NAME" in _own_page(rows, width=792)
    assert f"{RESTORE} file NAME" in _text(rows)


def test_on_the_only_page_of_its_width_short_lines_are_short_by_the_rest_of_the_document():
    # Rows about as long as each other would show an edge, but they are less than half as wide as the document's lines mostly are.
    rows = ["place of the log.file = --", "timeout of the call = 30 s", "number of the gate = 80 or", "keeper of the gate = nobody"]
    assert _own_page(rows, width=792) == " ".join(rows)
    # Half of the median line, not of the mean one, which a few very long lines pull up.
    rows = ["x" * 26, "x" * 26, "x" * 23 + " --", "keep-going on."]
    assert _own_page(rows, ["Pass --keep-going once.", *["x" * 40] * 60, *["x" * 200] * 10], width=792).endswith("x --keep-going on.")
    # Lines of at least half that width are not: a narrower text on a page of its own.
    other = "The path runs along the river and past the old mill to the gate by the pond"
    broken = ["For no steps at all, on this page or on the next one, leave out the option --", "keep-going and start again."]
    assert _own_page([other, other, *broken], width=792).endswith("leave out the option --keep-going and start again.")


def test_in_a_document_of_mostly_short_lines_a_row_of_settings_is_still_a_short_one():
    names = [f"{color} {flower}" for color in ("red", "white", "yellow", "blue") for flower in ("rose", "tulip", "aster")] * 9
    rows = ["place of the log = --", "timeout of the call = 30", "number of the gate = 80"]
    assert _own_page(rows, [*FILLER[:12], *BEFORE[-3:], *names]) == " ".join(rows)


def test_the_usual_line_is_also_that_of_the_pages_as_wide():
    # Two pages turned on their side after many short lines: the lines of the first one are the usual ones for the second.
    for wide, want in ((9, "x -- keep-going on."), (0, "x --keep-going on.")):
        first = ["Pass --keep-going once.", *["x" * 40] * 60, *["x" * 120] * wide]
        ext = _ext([*first, "x" * 45, "x" * 45, "x" * 42 + " --", "keep-going on."])
        ext.pages += [Page(n=n, width=792, height=612, origin_x=0, origin_y=0, rotation=0, has_text=True) for n in (2, 3)]
        for ln in ext.lines[61:]:
            ln.page = 2 if ln.i < len(first) else 3
        assert " ".join(p.text for p in reflow_paragraphs(ext.lines[-4:], forms=word_forms(ext), ext=ext)).endswith(want)


def test_the_margin_is_that_of_the_pages_as_wide():
    # The document also has pages turned on their side, whose lines run much further to the right.
    wide = ["The path runs along the river and past the old mill before it turns to the gate by the pond and the shed, and goes on to the lane"] * 60
    full = "To see each step pass the option on the first line of the file, and for no steps at all then leave out --"
    ext = _ext([*BEFORE, *wide, full, "keep-going and start again."])
    ext.pages += [Page(n=n, width=w, height=612, origin_x=0, origin_y=0, rotation=0, has_text=True) for n, w in ((2, 792), (3, 612))]
    for ln in ext.lines[len(BEFORE):]:
        ln.page = 2 if ln.i < len(BEFORE) + len(wide) else 3
    text = reflow_paragraphs(ext.lines[-2:], forms=word_forms(ext), ext=ext)[0].text
    assert text.endswith("then leave out --keep-going and start again.")


def test_only_the_margin_or_other_lines_show_where_the_text_ends():
    full = "To see each step pass the option on the first line of the file, and for no steps at all then leave out --"
    rest = "keep-going and start again by the gate."
    assert len(full) == len(FILLER[0]) + 1
    # A line that reaches the margin of the document's other pages is full, also when nothing else stands on its page.
    assert _own_page([full, rest]).endswith("leave out --keep-going and start again by the gate.")
    # A page whose text ends further left: there its other lines show the edge. One can be as long by chance.
    short = "For no steps at all, on this page or on the next one, leave out the option --"
    other = "The path runs along the river and past the old mill to the gate by the pond"
    assert _own_page([other, other, short, rest]).endswith("leave out the option --keep-going and start again by the gate.")
    for others in ([other], []):
        assert _own_page([*others, short, rest]).endswith("leave out the option -- keep-going and start again by the gate.")
    # Lines that also end in "--" show nothing: three commands, each ended before what it works on.
    rows = [f"tool {name} [--quiet] [--file NAMES] [--to PLACE] [--owner NAME] --" for name in ("restore", "compare", "arrange")]
    rows = [line for row in rows for line in (row, "file NAME")]
    assert _own_page(rows) == " ".join(rows)
    # A line that runs past the margin does not end at it.
    rows = [f"{RESTORE[:-3]} [--owner NAME] [--since DATE] [--until DATE] [--limit NUMBER] [--sort KEY] [--by COLOR] --", "file NAME"]
    assert len(rows[0]) > len(full) + 5
    assert _own_page(rows) == " ".join(rows)


def test_a_line_of_less_than_half_the_usual_width_is_a_short_one():
    usual = len(FILLER[0])
    for width, joined in ((usual // 2 + 1, "x --keep-going"), (usual // 2 - 1, "x -- keep-going")):
        lines = ["x" * width] * 5 + ["x" * (width - 3) + " --", "keep-going to see each step."]  # a narrow block of text
        assert joined in _own_page(lines)


@pytest.mark.parametrize("gap", [6, 10])
def test_dashes_in_the_last_column_of_a_table_are_a_cell_of_their_own(gap):
    """A table nearly as wide as the text, on a page with text above it. The longest cell and the dashes beside it come out as
    one line; the other cells of that column show where it starts."""
    longest = "the place of the file that the server writes a line to for each call that comes in"
    last = 144 + CHAR * len(longest) + gap  # the last column starts so many points after the longest cell
    rows = [("Setting", 72, 700), ("Meaning", 144, 700), ("Default", last, 700),
            ("host", 72, 688), ("the name that the server answers to", 144, 688),
            (f"log-to-file|{longest}|--", (72, 144, last), 676),
            ("timeout", 72, 664), ("the seconds that the server waits", 144, 664), ("30", last, 664)]
    assert " ".join(_paras([*_above(BEFORE), *rows])).endswith(
        f"log-to-file {longest} -- timeout the seconds that the server waits 30")


def test_dashes_two_spaces_after_the_text_of_a_listing_are_a_cell_of_their_own():
    rows = ["name         meaning                                                            default",
            "host         the name that the server answers to                                --",
            "log-to-file  the place of the file that the server writes a line to by the call  --",
            "timeout      the seconds that the server waits                                  30"]
    assert _text([*BEFORE, *map(Mono, rows)]).endswith("writes a line to by the call -- timeout the seconds that the server waits 30")


def test_a_wide_gap_before_the_dashes_is_a_cell_and_a_wide_space_of_a_justified_line_is_not():
    # A line stretched to the margin, at 10 points: with spaces of 12 points it is a loose line of text, with 16 a row of cells.
    under = ("keep-going and start again.", LEFT, 688)
    for space, want in ((12, "leave out the --keep-going"), (16, "leave out the -- keep-going")):
        words, at = "To see each step pass --keep-going to it, and for no steps at all leave out the --".split(), [LEFT]
        for word in words:
            at.append(at[-1] + CHAR * len(word) + space)
        row, full = ("|".join(words), tuple(at[:-1]), 700), "x" * round((at[-1] - space - LEFT) / CHAR)
        assert want in " ".join(_paras([*_above([full] * 30), row, under]))
    # The dashes 20 points after a line of ordinary spaces
    text = "To see each step pass --keep-going to it, and for no steps at all or for the first of them leave out the"
    row = (f"{text}|--", (LEFT, LEFT + CHAR * len(text) + 20), 700)
    full = "x" * (len(text) + 6)
    assert " ".join(_paras([*_above([full] * 30), row, under])).endswith("leave out the -- keep-going and start again.")


def test_one_line_that_starts_right_where_the_dashes_stand_does_not_make_them_a_cell():
    line = "Pass --keep-going to see each step, and to see no steps at all or only the first of them all leave out --"
    assert len(line) == len(FILLER[0]) + 1
    number = ("12", LEFT + CHAR * (len(line) - 2), 40)  # a page number in the corner
    rows = [number, *_above(FILLER), (line, LEFT, 700), ("keep-going and go on.", LEFT, 688)]
    assert " ".join(_paras(rows)).endswith("leave out --keep-going and go on.")


# -- The exact values of the page test: at 10 points, with characters 5 points wide -----------------


def _joined(gaps: list[float], *others: tuple, room: float = 0) -> bool:
    """Is "--" / "keep-going" joined after a line of words of 20 characters with `gaps` points between them, the last gap before
    the dashes? Two lines of the page end `room` points further to the right. `others`: more lines, as (text, x from the dashes, y)."""
    at = [LEFT]
    for gap in gaps:
        at.append(at[-1] + CHAR * 20 + gap)
    end = at[-1] + CHAR * 2
    rows = [("Pass --keep-going once.", LEFT, 1300.0), *((text, at[-1] + x, y) for text, x, y in others),
            *(("x|x", (LEFT, end + room - CHAR), y) for y in (1200.0, 1100.0)),
            ("|".join(["x" * 20] * len(gaps) + ["--"]), tuple(at), 700.0), ("keep-going on.", LEFT, 688.0)]
    text = " ".join(_paras(rows))
    assert text.endswith(("x --keep-going on.", "x -- keep-going on."))
    return text.endswith("x --keep-going on.")


@pytest.mark.parametrize(("gaps", "joined"), [
    ([10, 10, 14], True), ([10, 10, 15], True), ([10, 10, 15.5], False),  # one and a half font sizes
    ([5, 5, 10], True), ([5, 5, 10.5], False), ([8, 8, 12], True), ([8, 8, 12.5], False),  # one, and one and a half usual gaps
    ([10, 10, 4, 10, 14], True), ([5, 5, 14, 5, 14], False),  # the usual gap is neither the smallest nor the widest
    ([8, 13], False),  # nor is the gap before the dashes one of the usual ones
    ([10], True), ([10.5], False),  # one word before the dashes: no usual gap
])
def test_how_wide_a_gap_makes_the_dashes_a_cell(gaps, joined):
    assert _joined(gaps) == joined


def test_how_near_other_lines_must_start_to_make_a_column():
    for x, joined in ((0, False), (0.5, False), (-1, False), (1, False), (1.5, True), (-1.5, True), (4, True)):
        assert _joined([5, 5, 5], ("12", x, 1000.0), ("30", x, 900.0)) == joined


def test_how_much_room_the_first_piece_of_the_name_needs():
    # "keep-" is 25 points wide, its hyphen included
    for room, joined in ((0, True), (20, True), (24.5, True), (25, False), (40, False)):
        assert _joined([5, 5, 5], room=room) == joined


def _alone(short: int, ends: list[float]) -> bool:
    """The same for a line alone on the second page. The first page holds `short` short lines and, for each of `ends`, a line that
    ends so many points to the right of the line under test."""
    end = 400.0
    first = ["Pass --keep-going once.", *["x" * 20] * short, *(("x|x", (LEFT, end + e - CHAR), 1300.0 - 12 * k) for k, e in enumerate(ends))]
    line = "x" * 40
    text = _own_page([(f"{line}|--", (end - 215, end - CHAR * 2), 700.0), ("keep-going on.", end - 215, 688.0)], first)
    assert text in (f"{line} --keep-going on.", f"{line} -- keep-going on.")
    return "--keep" in text


@pytest.mark.parametrize(("short", "ends", "joined"), [
    (5, [0, 0], True), (5, [0], False), (5, [], False),  # two other lines of the document end there
    (5, [-24.5, -24.5], True), (5, [-25, -25], False), (5, [0, -25], False),  # "there": the name's first piece would not fit between
    (5, [24.5, 24.5], True), (5, [25, 25], False),  # the line itself ends that near to the margin
    (5, [-1] * 60, True), (5, [-1.5] * 60, False),  # or a point past it, but no more
    (60, [1, 1, 1], True), (60, [1.5, 1.5, 1.5], False),  # and so do the two others (here the line itself sets the margin)
])
def test_how_near_the_margin_a_line_and_two_others_must_end(short, ends, joined):
    assert _alone(short, ends) == joined


@pytest.mark.parametrize(("chars", "joined"), [(28, True), (24, False)])
def test_the_text_begins_where_all_but_a_few_lines_start(chars, joined):
    """In a document of mostly short lines a short one is less than a quarter as wide as the text: 520 points here, from 72 on. A
    number in the margin does not make it wider, nor the lines of a second column narrower."""
    first = ["Pass --keep-going once.", *["x" * 10] * 60, *["x" * 104] * 12, ("12", 12, 500), *[("x" * 10, 400, 400.0 - k) for k in range(12)]]
    assert _own_page(["x" * chars, "x" * chars, "x" * (chars - 3) + " --", "keep-going on."], first).endswith("x --keep-going on.") == joined


def test_a_line_without_the_places_of_its_words_says_nothing_about_the_page():
    ext = _ext(_under_full_lines(["Pass --keep-going to see each step, and for no steps at all then leave out --", "keep-going and start again."]) + ["The end"])
    ext.lines[-1].words = []
    assert "then leave out --keep-going and" in reflow_paragraphs(ext.lines, forms=word_forms(ext), ext=ext)[0].text


def test_a_table_read_cell_by_cell_keeps_its_dashes_apart():
    # Long form, short form, meaning; "--" says that there is no short form. The first column is the evidence.
    cells = [[("--port", 72, 700), ("-p", 160, 700), ("port to listen on", 220, 700)],
             [("--timeout", 72, 688), ("--", 160, 688), ("timeout in seconds, 30 when not given", 220, 688)],
             [("--quiet", 72, 676), ("--", 160, 676), ("quiet start", 220, 676)]]
    assert _text([c for row in cells for c in row]) == \
        "--port -p port to listen on --timeout -- timeout in seconds, 30 when not given --quiet -- quiet start"
    by_column = " ".join(_paras([row[k] for k in range(3) for row in cells]))
    assert by_column == ("--port --timeout --quiet -p -- -- port to listen on timeout in seconds, 30 when not given quiet start")


def test_a_two_column_option_table_read_out_of_order_keeps_the_dashes_apart():
    # The option column ends in "--"; the next line read is the first line of the description column, which stands
    # beside it and starts with the same word as the option. The option's name comes later.
    above = [(text, LEFT, 736.0 - 12 * k) for k, text in enumerate(PROSE)]
    option = [("-o <file name>, --", 72, 700), ("output <file name>", 72, 688)]
    for word in ("output", "Output"):
        meaning = [(f"{word} file for the weekly summary of the garden, one line", 200, 700), ("for each bed.", 200, 688)]
        evidence = [("Pass --output beds.txt or --output=trees.txt to choose the file, once for each run that the tool makes.", 72, 748)]
        by_row = " ".join(_paras([*evidence, *above, option[0], *meaning, option[1]]))
        assert by_row.endswith(f"-o <file name>, -- {word} file for the weekly summary of the garden, one line for each bed. "
                               "output <file name>")
        # The column alone is no wider than its longest line, so only the place of the next line tells the two apart.
        by_column = " ".join(_paras([*evidence, *above, option[1], (option[0][0], 72, 676), *meaning]))
        assert f"-o <file name>, -- {word} file" in by_column


def test_the_end_of_a_commands_options_is_not_joined_to_what_follows():
    # "--" ends the options, and what follows is not the option "--file": a file's name, an address, a call.
    for name in ("file.txt", "file.txt;", "file/a.txt", "file:3", "file@host", "file(3)"):
        rows = ["Read the names with --file names.txt or --file more.txt. To bring back one file only, run tool restore --",
                f"{name} and look at the result."]
        assert _text(_under_full_lines(rows)).endswith(f"run tool restore -- {name} and look at the result.")
    # The document also prints the marker before that very word.
    rows = [*FILLER,
            "Read the names with --file a.txt, --file b.txt or --file c.txt, not with tool restore -- file but with restore --",
            "file only for one."]
    assert _text(rows).endswith("but with restore -- file only for one.")
    # A command's outline ends there, with room to spare.
    rows = ["Name the input with --input when it is not the last word; --input also takes a list of names, one on each line,",
            "tool [--quiet] [--output FILE] --", "input ..."]
    assert _text(rows).endswith("tool [--quiet] [--output FILE] -- input ...")


def test_a_dash_between_words_stays_a_dash_when_the_document_sets_it_apart():
    # "--then" is printed once, "-- then" more often: the line-end "--" is a dash, joined with a space.
    rows = ["The flag --then is rare. It rained -- then it cleared -- then it rained all morning --",
            "then the sun came out."]
    assert _text(_under_full_lines(rows)).endswith("all morning -- then the sun came out.")
    # Printed once each way: still a dash.
    rows = ["The flag --then is rare. It rained -- then it cleared, and then it rained all the morning --",
            "then the sun came out."]
    assert _text(_under_full_lines(rows)).endswith("all the morning -- then the sun came out.")


def test_a_dash_in_a_document_that_writes_with_dashes_is_not_joined_to_a_word_that_is_also_an_option():
    # The document never prints "-- output", but it sets many other dashes apart and prints "--output" once.
    rows = ["Pass --output to name the file. The tool is small -- one file -- and quick -- a second or two at most.",
            "It reads one file -- the list of plants -- and stops. It reads the list first, then writes the summary --",
            "output goes to the screen unless a file is named."]
    assert _text(_under_full_lines(rows)).endswith(
        "then writes the summary -- output goes to the screen unless a file is named.")
    # A dash typed without its second space ("--and") is not an option either.
    rows = ["It rained --and then it cleared. The path is dry -- mostly. The gate is old -- very old. The bench is wet --",
            "and the grass is too."]
    assert _text(_under_full_lines(rows)).endswith("The bench is wet -- and the grass is too.")


def test_an_option_is_joined_in_a_document_that_also_writes_with_dashes():
    # "going" is a common word there; "keep-going", the option's whole name, is not.
    plain = ["The path is going along the river and past the old mill before it turns to the gate by the pond and shed"] * 40
    dashes = ["The path runs along the river -- past the mill and the old gate -- to the pond, where the trees grow"] * 4
    rows = [*plain, *dashes, "Pass --keep-going to see every step, or --quiet for none of them. To stop at the first error, leave out --",
            "keep-going and start again."]
    assert _text(rows).endswith("leave out --keep-going and start again.")


def test_marks_made_of_dashes_are_not_joined_to_the_next_line():
    wide = [*FILLER, "The dump tool takes --create to write the table, --local to stay on this machine and --port to name a port,"]
    for rows, want in (
        (["-- weekly totals", "--", "create table totals"], "-- weekly totals -- create table totals"),  # SQL
        (["-- count the trees", "--", "local n = 0"], "-- count the trees -- local n = 0"),  # Lua
        (["<!--", "port to listen on", "-->"], "<!-- port to listen on -->"),  # XML
        (['<server name="gate"> <!--', "port to listen on", "-->"], '<server name="gate"> <!-- port to listen on -->'),
        (["Kind", "-- --", "local"], "Kind -- -- local"),  # a rule under a table's head
        ([("--", 90, 688), ("local names", 110, 688), ("--", 90, 676), ("port names", 110, 676)],  # marks of a list
         "-- local names -- port names"),
    ):
        assert _text([*wide, *rows]).endswith(want)
        # The same lines alone on their page: nothing there is wider.
        ext = _ext([*wide, *rows])
        assert reflow_paragraphs(ext.lines[len(wide):], forms=word_forms(ext), ext=_ext(rows))[0].text == want


def test_only_a_line_under_the_dashes_can_go_on_with_the_option():
    text = [("The tool prints one line for each bed.", 72, 724), ("The path runs to the gate by the pond.", 72, 712),
            ("Pass --keep-going to see every step;", 72, 700), ("for no steps leave out the option --", 72, 688)]

    def joined(x: float, y: float, page: int = 1) -> bool:
        ext = _ext([*text, ("keep-going and start again", x, y)])
        ext.lines[-1].page = page
        whole = " ".join(p.text for p in reflow_paragraphs(ext.lines, forms=word_forms(ext), ext=ext))
        assert whole.endswith(("the option --keep-going and start again", "the option -- keep-going and start again"))
        return whole.endswith("the option --keep-going and start again")

    assert joined(72, 676) and joined(90, 676)  # under it, also when it is set in
    assert not joined(320, 700)  # at the top of the next column
    assert not joined(320, 676)  # in the next column or cell, lower
    assert not joined(72, 740)  # higher on the page, read after it
    assert not joined(90, 684)  # in the same row, a little lower
    assert not joined(-60, 676)  # lower, but in the margin or in the first cell of the next row, with nothing above it
    assert not joined(72, 676, page=2)  # on the next page, whatever its height there
    assert not joined(72, 700, page=2)


# A page of two columns, an option broken in the left one
COLUMNS = [("The tool prints one line for each bed.", 72, 712), ("Pass --keep-going to see each step, and", 72, 700),
           ("for no steps at all leave out the word --", 72, 688), ("keep-going and start again", 72, 676),
           ("The other column of this page is as wide as", 320, 712), ("the first one, and says nothing of note", 320, 700)]


def test_an_option_broken_in_one_column_of_a_page_is_joined():
    assert "for no steps at all leave out the word --keep-going and start again" in " ".join(_paras(COLUMNS))


@pytest.mark.parametrize("across", [
    ("The Garden Guide, volume 3", 230, 760),  # a running head in the middle of the page
    ("Figure 1. The path by the river, the gate and the shed, with the pond and the old mill to the left of the lane", 72, 300),
])
def test_a_line_across_both_columns_keeps_an_option_in_the_left_one_apart(across):
    """Known limit: that line is taken for the edge of the left column, so every line there seems to have had room."""
    assert "for no steps at all leave out the word -- keep-going and start again" in " ".join(_paras([across, *COLUMNS]))


def test_lines_without_the_places_of_their_words_keep_the_dashes_apart():
    ext = _ext(["Run the tool with --keep-going to see every step. To stop early, leave out the option --", "keep-going once."])
    for ln in ext.lines:
        ln.words = []
    assert "the option -- keep-going once." in reflow_paragraphs(ext.lines, forms=word_forms(ext), ext=ext)[0].text


def test_a_line_of_code_past_the_margin_does_not_make_a_full_line_short():
    option = ["Pass --keep-going to see every step that it takes, one line for each. To stop at one error, leave out --",
              "keep-going and start again."]
    code = "tool --keep-going --output notes.txt --list names.txt --theme plain --port 8080 --timeout 30 --name first --last yes"
    assert len(option[0]) == len(FILLER[0]) < len(code)
    assert _text([*FILLER, code, *option]).endswith("leave out --keep-going and start again.")
    # A line that ends half a point past the others is still a line of the text, not one of code.
    rows = [*FILLER, code, (option[0], LEFT + 0.5, TOP - 12 * (len(FILLER) + 1)), option[1]]
    assert _text(rows).endswith("leave out --keep-going and start again.")
    # Seven characters short of the margin the line had room for the name's first part ("keep-"): it was ended on purpose.
    short = [option[0].replace("at one error", "early"), option[1]]
    assert _text([*FILLER, *short]).endswith("leave out -- keep-going and start again.")
    # A row of a table that is wider than the text is measured against the table.
    rows = ["port the number that the server listens on, chosen by the server itself when it is not given in the file --",
            "timeout the seconds that the server waits for an answer before it gives up and says so in its list of events 30",
            "host the name that the server answers to, as in the list of names that is kept on the shelf by the door of the shed main"]
    assert len(FILLER[0]) < len(rows[0]) < len(rows[2]) - 10
    evidence = "Start the server with --port 8080 --timeout 30 when both values are fixed"
    assert _text([*FILLER, *FILLER, evidence, rows[2], rows[0], rows[1]]).endswith("not given in the file -- " + rows[1])


# -- A long command option broken inside its name -------------------------------------------------


def test_a_long_option_broken_after_an_inner_hyphen_keeps_it_when_the_document_prints_it_whole():
    rows = ["Set --max-wait-ms=200 for slow disks; a larger --max-wait-",
            "ms value makes the tool wait longer."]
    assert _text(rows) == "Set --max-wait-ms=200 for slow disks; a larger --max-wait-ms value makes the tool wait longer."
    rows = ["Set --log.max-size=9 for short logs, and for longer ones a larger --log.max-", "size value."]
    assert _text(rows).endswith("a larger --log.max-size value.")
    # The other way round: the document prints the option without that hyphen, so it goes.
    forms = ({"stepwise": 2}, {"--stepwise": 2, "step-wise": 3})
    assert line_end_hyphen("try the --step-", "wise option", forms) == "drop"
    # No evidence either way, or as much for both forms: as any other line-end hyphen.
    assert line_end_hyphen("use the --step-", "wise option", ({}, {})) == "drop"
    assert line_end_hyphen("use the --step-", "wise option", ({"stepwise": 4}, {"--stepwise": 2, "--step-wise": 2, "step-wise": 2})) == "drop"
    assert line_end_hyphen("use the --step-", "wise option", ({"stepwise": 2}, {"--stepwise": 2, "--step-wise": 2, "step-wise": 2})) == "keep"
    assert line_end_hyphen("use the --", "keep-going option", ({}, {})) is None


@pytest.mark.parametrize("rest", ["ms; or a larger one.", "ms(2) too.", "ms/s as well.", "ms@gate once.", "ms:90 once."])
def test_at_an_inner_hyphen_it_does_not_matter_what_follows_the_name(rest):
    rows = ["Set --max-wait-ms=200 for slow disks, or try a larger --max-wait-", rest]
    assert _text(rows) == f"Set --max-wait-ms=200 for slow disks, or try a larger --max-wait-{rest}"
    # Nor in the lines that print the option whole.
    printed = f"Try --max-wait-{rest}"
    assert _text([printed, "The card says so, and it also names a larger --max-wait-", "ms value."]).endswith("a larger --max-wait-ms value.")
    # A name with a dot in it too ("log.max-size;").
    assert _forms(f"Try --log.max-wait-{rest}")[1]["--log.max-wait-ms"] == 1
    # After a lone "--" it does: "going;" can be a word after a dash.
    assert line_end_hyphen("try the --", f"max-wait-{rest}", _forms(printed), wrapped=True) is None


# -- What counts as an option ---------------------------------------------------------------------


@pytest.mark.parametrize(("printed", "name"), [
    ("Set --log.level=debug or --log.format=plain to change the log.", "log"),  # only longer names
    ("Every switch that starts with --no- turns a part off.", "no"),  # the start of a group of names
    ("To see every step, run the tool with the option --keep-", "keep"),  # a name broken at the line's end
    ("Every switch that starts with --keep-going- is new.", "keep-going"),  # a longer name of a group
    ("while (n > 0) { --count; water(tree); }", "count"),  # code that counts down
    ("<!--config file--> opens the list.", "config"),  # a comment
    ("+--docs", "docs"),  # a drawing of folders
    ("He ate--then he left.", "then"),  # a dash without spaces
])
def test_what_only_looks_like_an_option_is_no_evidence(printed, name):
    forms = _forms(printed)
    assert f"--{name}" not in forms[1]
    assert line_end_hyphen("the shed has two parts --", f"{name} and plank", forms, wrapped=True) is None
    assert line_end_hyphen("the shed has two parts --", f"{name} and plank", _forms(f"Pass --{name} once."), wrapped=True) == "keep"


def test_a_dash_typed_without_the_space_after_it_is_no_option():
    # A slip, in a text that sets no other dash apart. "and" is one of its commonest words.
    rows = [*FILLER, "It rained --and then it cleared, so the path is dry by now but the bench is not. The gate by the shed is wet --",
            "and the grass is too."]
    assert _text(rows).endswith("The gate by the shed is wet -- and the grass is too.")


def test_an_option_named_like_a_common_word_needs_more_than_one_print():
    def joined(uses: int, prints: int, total: int = 1000) -> bool:
        forms = ({"and": uses, "the": total - uses}, {"--and": prints})
        return line_end_hyphen("pass --", "and once", forms, wrapped=True) == "keep"

    # One print for every hundredth of the text's words that the name makes up
    assert joined(10, 1) and not joined(11, 1)
    assert joined(20, 2) and not joined(22, 2)
    assert joined(300, 3, 10_000) and not joined(320, 3, 10_000)
    # In a short text any word is common: up to ten uses are few.
    assert joined(10, 1, 100) and not joined(11, 1, 100)
    # A name of two words is as rare as the pair.
    forms = ({"keep": 50, "going": 50, "the": 900}, {"--keep-going": 1, "keep-going": 2})
    assert line_end_hyphen("pass --", "keep-going once", forms, wrapped=True) == "keep"
    # A dash set apart before the very word weighs as much as twenty prints of the option.
    for prints, how in ((21, "keep"), (19, None)):
        forms = ({"file": 10, "the": 9990}, {"--file": prints, "-- file": 1, "-- ": 1})
        assert line_end_hyphen("pass --", "file once", forms, wrapped=True) == how


def test_dashes_in_a_row_and_a_number_after_dashes_are_no_option():
    for before in ("leave out ---", "leave out ----"):
        assert line_end_hyphen(before, "keep-going and go on", _forms("Pass --keep-going once."), wrapped=True) is None
    rows = ["Pass --keep-going to see every step of the run, or take the bridge. A rule drawn by hand stands here ---",
            "keep-going is not its name."]
    assert _text(_under_full_lines(rows)).endswith("stands here --- keep-going is not its name.")
    # "--9" has no letters to look up among the words.
    assert line_end_hyphen("the shed has --", "9 gates", _forms("Pass --9 once."), wrapped=True) is None


def test_dashes_inside_other_marks_are_neither_an_option_nor_set_apart():
    forms = _forms("Pass --_x once, then draw a rule --- like this ---- one.")[1]
    assert not any(k.startswith("--") for k in forms)
    option = ({}, {"--keep-going": 3, "--_keep-going": 3})
    for before in ("docs +--", "<!--", "ate--"):  # a drawing of folders, a comment, a dash without spaces
        assert line_end_hyphen(before, "keep-going on", option, wrapped=True) is None
    for before in ("docs +--keep-", "<!--keep-", "ate--keep-", "--_keep-"):  # joined as any other word
        assert line_end_hyphen(before, "going on", option) == "drop"


def test_options_are_counted_with_the_marks_that_may_follow_them():
    forms = _forms('Pass --list, --list=KIND, --list[=KIND], (--list), "--list" or --list. Also: --list: all; --quiet/--list')
    assert forms[1]["--list"] == 8 and forms[1]["--quiet"] == 1


def test_options_and_words_after_dashes_are_counted_in_the_case_printed():
    forms = _forms("Pass --portA once. It rained -- Then it cleared -- then it rained -- (a little) all day.")[1]
    assert {k: n for k, n in forms.items() if k.startswith("--")} == {"--portA": 1, "-- ": 3, "-- Then": 1, "-- then": 1}
    # The word counts only where it is a whole name, not in a path or before a mark of code.
    forms = _forms("Restore with -- file/a.txt or with -- file; not with -- file, then.")[1]
    assert {k: n for k, n in forms.items() if k.startswith("--")} == {"-- ": 3, "-- file": 1}


def test_dashes_right_after_a_word_are_neither_an_option_nor_set_apart():
    forms = _forms("He ate--then he left. He ate-- then he left.")
    assert not any(k.startswith("--") for k in forms[1])
    forms = _forms("Pass --then once.")
    assert line_end_hyphen("he ate--", "then went out", forms, wrapped=True) is None
    rows = ["Pass --then once and see what the tool does to the list of the names. In the evening he ate--", "then he went out."]
    assert _text(_under_full_lines(rows)).endswith("he ate-- then he went out.")


# -- From a PDF ------------------------------------------------------------------------------------


def test_a_pdf_with_a_broken_option_and_a_settings_table(tmp_path: Path):
    wide = "The path runs along the river and past the old mill before it turns to the gate by the pond and to the shed"
    lines = [wide, wide, "Start the server with server --port 8080 --timeout 30 when both are fixed. To leave a port free, omit --",
             "port and let the server choose one. The other settings are in a file, one to a line, as below:",
             "host --", "port --", "timeout 30"]
    pdf = write_pdf(tmp_path / "manual.pdf", [[("1 Running the server", 14, True), *((t, 10, False) for t in lines)]])
    tree = section_anything.section(pdf)
    want = ("To leave a port free, omit --port and let the server choose one. The other settings are in a file, one to a "
            "line, as below: host -- port -- timeout 30")
    assert tree.to_markdown(body=True).rstrip().endswith(want)
    assert tree.chunks()[-1].text.endswith(want)
    # The saved extraction gives the same text.
    assert tree.extraction is not None
    tree.extraction.save(tmp_path / "saved.json")
    again = section_parts(Extraction.load(tmp_path / "saved.json"), tree.resolved)
    assert [[p.text for p in paras] for _head, paras in again] == tree.section_bodies()


def test_a_pdf_with_settings_and_commands_on_pages_of_their_own(tmp_path: Path):
    prose = ["The path runs along the river and past the old mill before it turns to the gate by the pond and the shed.",
             "The key hangs on the board by the lamp, and the card under it names the trees that were cut in the spring"]
    first = "Start the server with server --port 8080 --timeout 30 when both are fixed, and pass --file NAMES to read names."
    pdf = write_pdf(tmp_path / "manual.pdf", [
        [("1 Running the server", 14, True), (first, 10, False), *((t, 10, False) for t in prose * 8)],
        [(t, 10, False) for t in ("tool list [--quiet] [--all]", RESTORE, "file NAME", "tool sort [--by KEY]")],
        [("2 Settings file", 14, True), *((t, 10, False) for t in prose * 8)],
        [(t, 10, False) for t in ("host = --", "port = --", "timeout = 30", "verbose = no")],
    ])
    before, *pages = pdf.read_bytes().split(b"[0 0 612 792]")
    # As it is; then with the page of commands, and with that of settings, the only one of its width.
    for wide in (None, 1, 3):
        pdf.write_bytes(before + b"".join((b"[0 0 792 792]" if n == wide else b"[0 0 612 792]") + page for n, page in enumerate(pages)))
        tree = section_anything.section(pdf)
        assert [s["title"] for s in tree.sections] == ["Running the server", "Settings file"]
        for want in (f"{RESTORE} file NAME tool sort [--by KEY]", "host = -- port = -- timeout = 30 verbose = no"):
            assert want in tree.to_markdown(body=True)
            assert any(want in c.text for c in tree.chunks())
