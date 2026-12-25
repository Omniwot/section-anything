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


def _ext(rows: list) -> Extraction:
    """One page of made-up lines at 10 points. A row is a line's text, set at the left margin 12 points under the row
    before it (one paragraph), or (text, x, y) for a line that starts elsewhere. Several spaces in a row's text are a
    wide gap on the page; the line's text has one space there, as the extraction gives it."""
    lines, pos, y = [], 0, TOP + 12
    for i, row in enumerate(rows):
        printed, x, y = row if isinstance(row, tuple) else (row, LEFT, y - 12)
        text, words = "", []
        for m in re.finditer(r"\S+", printed):
            text += " " if text else ""
            words += [len(text), len(text) + len(m.group(0)), x + CHAR * m.start(), x + CHAR * m.end()]
            text += m.group(0)
        lines.append(Line(i=i, page=1, text=text, x0=x, y0=y, x1=words[-1], y1=y + 10, size=10, bold=False,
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


def test_a_word_broken_over_three_lines_is_read_as_one():
    """In a narrow column a line can hold a single word: the word that a hyphen breaks starts on the line before."""
    assert _text(["An unself-conscious walk, and then another un-", "self-", "conscious walk."]).endswith("another unself-conscious walk.")
    # But the word before it, or the last one of the paragraph above, is another word.
    assert _text(["A self-contained unit and a second", "self-", "contained unit."]).endswith("and a second self-contained unit.")
    rows = [("A self-contained unit stands by the gate", 72, 700), ("self-", 72, 660), ("contained units stand by the shed", 72, 648)]
    assert _paras(rows) == ["A self-contained unit stands by the gate", "self-contained units stand by the shed"]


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
    rows = ["A mul(cid:415)-year plan and a mul(cid:415)-year budget were agreed. The club has a mul(cid:415)-",
            "year plan for the pond."]
    assert _text(rows).endswith("The club has a mul(cid:415)-year plan for the pond.")
    # A mark after a letter, and the code itself written in a text about such files.
    rows = ["The C(cid:3)-shaped bed and the second C(cid:3)-shaped bed face south. Tulips fill the C(cid:3)-",
            "shaped bed by the wall."]
    assert _text(rows).endswith("Tulips fill the C(cid:3)-shaped bed by the wall.")
    rows = ["A glyph without a character is printed as f(cid:7)-style text. A search does not find f(cid:7)-", "style words."]
    assert _text(rows).endswith("A search does not find f(cid:7)-style words.")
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


def test_a_long_option_broken_after_its_dashes_is_joined_as_the_document_prints_it():
    rows = ["Run the tool with --keep-going=yes to see every step. To stop early, leave out the option --",
            "keep-going and the tool ends at the first error."]
    assert _text(rows) == ("Run the tool with --keep-going=yes to see every step. To stop early, leave out the option "
                           "--keep-going and the tool ends at the first error.")


@pytest.mark.parametrize(("option", "line"), [
    ("--3way", "3way to compare them."), ("--max_wait_ms=200", "max_wait_ms=90 once."), ("--name=ROSE", "name=TULIP."),
    ("--log.level=debug", "log.level=plain."), ("--list[=KIND]", "list, and the tool ends."),
    ("--quiet/--silent", "quiet) to hear nothing."),
])
def test_an_option_of_any_form_is_joined(option, line):
    rows = [f"The tool reads the names in the list once it has {option} from the user. To do so again, pass --", line]
    assert _text(rows).endswith(f"To do so again, pass --{line}")


def test_an_option_in_brackets_or_after_other_marks_is_joined():
    rows = ["tool [--help] [--output FILE] [--theme NAME] [--no-color] [--drawing-sheet PATH] [--define NAME=VALUE] [--",
            "theme NAME] [--",
            "output FILE] INPUT"]
    assert _text(rows).endswith("[--define NAME=VALUE] [--theme NAME] [-- output FILE] INPUT")  # the second line is short


def test_offsets_point_at_each_line_when_an_option_is_joined():
    ext = _ext(["Run the tool with --keep-going=yes to see every step. To stop early, leave out the option --",
                "keep-going and the tool ends."])
    para = reflow_paragraphs(ext.lines, forms=word_forms(ext), ext=ext)[0]
    assert para.text[para.offsets[1]:] == "keep-going and the tool ends."
    assert para.text[:para.offsets[1]].endswith("the option --")


def test_an_option_with_capitals_inside_its_name_joins_when_printed_so():
    rows = ["Each port has its own switch: --portA=off for the first one, --portB=off for the second. To open the first one, pass --",
            "portA=on before the other options."]
    assert _text(rows).endswith("pass --portA=on before the other options.")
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
    for name in ("file.txt", "file/a.txt", "file:3", "file@host", "file(3)"):
        rows = ["Read the names with --file names.txt or --file more.txt. To bring back one file only, run tool restore --",
                f"{name} and look at the result."]
        assert _text(rows).endswith(f"run tool restore -- {name} and look at the result.")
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
    assert _text(rows).endswith("all morning -- then the sun came out.")
    # Printed once each way: still a dash.
    rows = ["The flag --then is rare. It rained -- then it cleared, and then it rained all the morning --",
            "then the sun came out."]
    assert _text(rows).endswith("all the morning -- then the sun came out.")


def test_a_dash_in_a_document_that_writes_with_dashes_is_not_joined_to_a_word_that_is_also_an_option():
    # The document never prints "-- output", but it sets many other dashes apart and prints "--output" once.
    rows = ["Pass --output to name the file. The tool is small -- one file -- and quick -- a second or two at most.",
            "It reads one file -- the list of plants -- and stops. It reads the list first, then writes the summary --",
            "output goes to the screen unless a file is named."]
    assert _text(rows).endswith("then writes the summary -- output goes to the screen unless a file is named.")
    # A dash typed without its second space ("--and") is not an option either.
    rows = ["It rained --and then it cleared. The path is dry -- mostly. The gate is old -- very old. The bench is wet --",
            "and the grass is too."]
    assert _text(rows).endswith("The bench is wet -- and the grass is too.")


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
    text = [("Pass --keep-going to see every step;", 72, 700), ("for no steps leave out the option --", 72, 688)]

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
    assert not joined(-60, 676)  # lower, but in the margin or in the first cell of the next row, with nothing above it
    assert not joined(72, 676, page=2)  # on the next page, whatever its height there
    assert not joined(72, 700, page=2)


def test_an_option_broken_in_one_column_of_a_page_is_joined():
    left = [("Pass --keep-going to see each step, and", 72, 700), ("for no steps at all leave out the word --", 72, 688),
            ("keep-going and start again", 72, 676)]
    right = [("The other column of this page is as wide as", 320, 700), ("the first one, and says nothing of note", 320, 688)]
    assert " ".join(_paras([*left, *right])).startswith(
        "Pass --keep-going to see each step, and for no steps at all leave out the word --keep-going and start again")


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
    # No evidence either way: as any other line-end hyphen.
    assert line_end_hyphen("use the --step-", "wise option", ({}, {})) == "drop"
    assert line_end_hyphen("use the --", "keep-going option", ({}, {})) is None


# -- What counts as an option ---------------------------------------------------------------------


@pytest.mark.parametrize(("printed", "name"), [
    ("Set --log.level=debug or --log.format=plain to change the log.", "log"),  # only longer names
    ("Every switch that starts with --no- turns a part off.", "no"),  # the start of a group of names
    ("To see every step, run the tool with the option --keep-", "keep"),  # a name broken at the line's end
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


def test_options_are_counted_with_the_marks_that_may_follow_them():
    forms = _forms('Pass --list, --list=KIND, --list[=KIND], (--list), "--list" or --list. Also: --list: all; --quiet/--list')
    assert forms[1]["--list"] == 8 and forms[1]["--quiet"] == 1


def test_options_and_words_after_dashes_are_counted_in_the_case_printed():
    forms = _forms("Pass --portA once. It rained -- Then it cleared -- then it rained -- (a little) all day.")[1]
    assert {k: n for k, n in forms.items() if k.startswith("--")} == {"--portA": 1, "-- ": 3, "-- Then": 1, "-- then": 1}


def test_dashes_right_after_a_word_are_neither_an_option_nor_set_apart():
    forms = _forms("He ate--then he left. He ate-- then he left.")
    assert not any(k.startswith("--") for k in forms[1])
    forms = _forms("Pass --then once.")
    assert line_end_hyphen("he ate--", "then went out", forms, wrapped=True) is None
    assert _text(["Pass --then once and see what the tool does to the list of the names. In the evening he ate--",
                  "then he went out."]).endswith("he ate-- then he went out.")


# -- From a PDF ------------------------------------------------------------------------------------


def test_a_pdf_with_a_broken_option_and_a_settings_table(tmp_path: Path):
    lines = ["Start the server with server --port 8080 --timeout 30 when both are fixed. To leave a port free, omit --",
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
