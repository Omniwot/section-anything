"""Free trees on layouts that the section-lookup tests found wanting (research finding F229): contents lists and
outline entries, figures above headings, and documents set in one type (a plain-text file printed to PDF), whose
headings carry only their numbers and the space around them."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

from section_anything import pipeline, section
from section_anything.extract import Extraction, Line, Page
from section_anything.structure import anchor_toc, toc_of

BODY = [
    "The widget protocol carries status reports between a controller and its sensors.",
    "Each report holds a header, a list of readings and a checksum over both of them.",
    "Receivers check the checksum first and drop any report whose checksum is wrong.",
    "A controller polls each sensor in turn and keeps the last report from every one.",
]


def _ext(rows: list[tuple[int, str]], per_page_top: float = 690.0, pitch: float = 14.0) -> Extraction:
    """An extraction from (page, text) rows in body type, one under another at `pitch`; "" leaves a blank line."""
    lines, pos, y, page = [], 0, per_page_top, 1
    for p, text in rows:
        if p != page:
            page, y = p, per_page_top
        if text:
            words: list[float] = []
            for w in re.finditer(r"\S+", text):
                words += [w.start(), w.end(), 72 + 5.5 * w.start(), 72 + 5.5 * w.end()]
            lines.append(Line(i=len(lines), page=p, text=text, x0=72, y0=y, x1=72 + 5.5 * len(text), y1=y + 10,
                              size=10, bold=False, start=pos, end=pos + len(text), words=words))
            pos += len(text) + 1
        y -= pitch
    pages = [Page(n=n, width=612, height=792, origin_x=0, origin_y=0, rotation=0, has_text=True)
             for n in range(1, max(p for p, _ in rows) + 1)]
    return Extraction(pages, lines, "\n".join(ln.text for ln in lines))


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def write_text_pdf(path: Path, pages: list[list[str]]) -> Path:
    """A plain-text file printed to PDF: every line drawn as it is, leading spaces included, in Courier 10 pt at 11 pt
    from one baseline to the next; an empty line keeps its place."""
    objects: list[bytes] = []

    def add(obj: bytes) -> int:
        objects.append(obj)
        return len(objects)

    catalog, pages_obj = add(b""), add(b"")
    font = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>")
    kids = []
    for page in pages:
        ops = [f"BT /F1 10 Tf 54 {750 - 11 * k} Td ({_escape(text)}) Tj ET" for k, text in enumerate(page) if text.strip()]
        stream = "\n".join(ops).encode("latin-1")
        content = add(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        kids.append(add(b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 %d 0 R >> >>"
                        b" /Contents %d 0 R >>" % (pages_obj, font, content)))
    objects[catalog - 1] = b"<< /Type /Catalog /Pages %d 0 R >>" % pages_obj
    objects[pages_obj - 1] = (b"<< /Type /Pages /Kids [" + b" ".join(b"%d 0 R" % k for k in kids)
                              + b"] /Count %d >>" % len(kids))
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for n, obj in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % n + obj + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, catalog, xref)
    path.write_bytes(bytes(out))
    return path


def _paragraph(k: int, indent: str = "   ") -> list[str]:
    return [indent + BODY[(k + j) % len(BODY)] for j in range(3)]


def _contents(entries: list[tuple[str, int]]) -> list[tuple[int, str]]:
    lead = " " + "." * 40
    return [(1, "Table of Contents")] + [(1, f"{t}{lead} {p}") for t, p in entries]


def _body(page: int, heading: str, k: int = 0, lines: int = 3) -> list[tuple[int, str]]:
    return [(page, ""), (page, heading), (page, "")] + [(page, BODY[(k + j) % len(BODY)]) for j in range(lines)]


def test_a_figure_border_above_a_heading_names_no_heading():
    """A line with no letters or digits (a figure's border) joined with the heading under it would name the heading; the
    entry is anchored to the heading's own line."""
    rows = _contents([("1. Overview", 2), ("2. Report Format", 2), ("2.1. Header Fields", 3), ("3. Checksums", 3)])
    rows += _body(2, "1. Overview") + _body(2, "2. Report Format", 1)
    rows += [(3, BODY[3]), (3, ""), (3, "+--------+--------+"), (3, "| header | body   |"), (3, "+--------+--------+"),
             (3, "2.1. Header Fields")] + [(3, BODY[j]) for j in range(3)]
    rows += _body(3, "3. Checksums", 2)
    ext = _ext(rows)
    heading = next(ln.i for ln in ext.lines if ln.text == "2.1. Header Fields")
    assert [a.line for a in anchor_toc(ext) if a.title == "Header Fields"] == [heading]


def test_the_first_heading_after_the_contents_list_is_not_an_entry():
    """The body's first heading repeats an entry without the entry's page number: the list ends before it, even when the
    paragraph under it starts with a short line."""
    rows = [(1, "The Widget Status Protocol"), (1, "")]
    rows += _contents([("1. Overview", 1), ("2. Report Format", 2), ("3. Checksums", 2), ("4. Polling", 3)])
    rows += [(1, ""), (1, "1. Overview"), (1, ""), (1, "The widget protocol carries status reports between sensors"),
             (1, BODY[1]), (1, BODY[2])]
    rows += _body(2, "2. Report Format", 1) + _body(2, "3. Checksums", 2) + _body(3, "4. Polling", 3)
    ext = _ext(rows)
    heading = next(ln.i for ln in ext.lines if ln.text == "1. Overview")
    assert heading not in toc_of(ext).lines
    assert anchor_toc(ext)[0].line == heading


def test_an_outline_entry_takes_the_title_printed_beyond_it():
    """A contents entry shorter than its printed heading ("Header Fields and Their Layout" listed, "... : pp. 2-3"
    printed) names it: the section shows the printed title, not the entry's."""
    rows = _contents([("1. Overview", 1), ("2. Report Format", 2), ("2.1. Header Fields and Their Layout", 2),
                      ("3. Checksums", 3)])
    rows += _body(1, "1. Overview") + _body(2, "2. Report Format", 1)
    rows += _body(2, "2.1. Header Fields and Their Layout: pp. 2-3", 2) + _body(3, "3. Checksums", 3)
    _raw, secs, _m = asyncio.run(pipeline.run(_ext(rows), "rules", "", 0.0))
    assert ("2.1.", "Header Fields and Their Layout: pp. 2-3") in [(s["number"], s["title"]) for s in secs]


def _plain_document() -> list[list[str]]:
    head = ["Widget Working Group                                          A. Writer",
            "Specification: 4711                                          June 2026", "", "",
            "                    The Widget Status Protocol", "", "Abstract", ""]
    page1 = head + _paragraph(0) + ["", "1.  Introduction", ""] + _paragraph(1) + ["", *_paragraph(2)]
    page1 += ["", "2.  Report Format", ""] + _paragraph(3) + ["", "2.1.  Header Fields", ""] + _paragraph(0)
    page2 = ["Specification 4711           Widget Status Protocol           June 2026", "", "",
             "3.  Processing of reports that arrive out of order from a remote", "    controller", ""] + _paragraph(1)
    page2 += ["", "   The receiver takes these steps in turn:", "", "   1.  The receiver reads the header of the report.", "",
              "   2.  The receiver checks the checksum of the report.", "", "4.  Checksums", ""] + _paragraph(2)
    page2 += ["", *_paragraph(3), "", "5.  Security Considerations", ""] + _paragraph(0)
    return [page1, page2]


def test_a_document_in_one_type_keeps_its_top_level_numbered_headings(tmp_path):
    """A plain-text file printed to PDF: single numbers that start a line at the margin, stand apart and run 1, 2, 3 are
    headings; the indented numbered steps of a list are not."""
    pdf = write_text_pdf(tmp_path / "plain.pdf", _plain_document())
    found = [(s["number"], s["title"]) for s in section(pdf, mode="free").sections if s["number"]]
    assert found[:2] == [("1.", "Introduction"), ("2.", "Report Format")]
    assert ("2.1.", "Header Fields") in found and ("4.", "Checksums") in found and ("5.", "Security Considerations") in found
    assert not any(n in ("1.", "2.") and t.startswith("The receiver") for n, t in found)


def test_a_document_in_one_type_keeps_a_wrapped_title_whole(tmp_path):
    """The title's second line, set right under it and followed by a blank line, belongs to the title."""
    pdf = write_text_pdf(tmp_path / "plain.pdf", _plain_document())
    titles = {s["number"]: s["title"] for s in section(pdf, mode="free").sections if s["number"]}
    assert titles["3."] == "Processing of reports that arrive out of order from a remote controller"


def test_a_sentence_wrapped_onto_a_reference_is_not_a_heading():
    """A full line that does not end its sentence, then a line that starts with a reference ("Section 4 (2), the
    ..."): the line goes on with the sentence. A label heading with its row to itself stays a heading."""
    rows = [(1, "Calibration Guide"), (1, ""), (1, "Section 3 Sensors"), (1, ""),
            (1, "The sensors report their readings every second, and as the steps of paragraph 2 of"),
            (1, "Section 4 (2), the controller checks each"),
            (1, "reading before it is stored or sent on to the logging service."),
            (1, BODY[0]), (1, ""), (1, "Section 4 Checks"), (1, ""), (1, BODY[1]), (1, BODY[2])]
    _raw, secs, _m = asyncio.run(pipeline.run(_ext(rows), "rules", "", 0.0))
    found = [(s["number"], s["title"]) for s in secs]
    assert ("Section 3", "Sensors") in found and ("Section 4", "Checks") in found
    assert not any(t.startswith("(2)") for _n, t in found), found


def test_a_document_in_one_type_leaves_packed_numbered_rows_out(tmp_path):
    """In a document set in one type a heading stands apart: the rows of an outline printed as a list, one under
    another, and a sentence wrapped onto a number are not headings."""
    doc = _plain_document()
    doc[1] += ["", "6.  Template Outline", "", "   The outline of a status report lists these parts:", "",
               "   6.1  Date of last update", "   6.2  Sensor names", "   6.3  Reading units", "",
               "   A controller that keeps a copy of the outline for each sensor described in",
               "   6.4.1 of the template sends it with the first report of the day.", ""] + _paragraph(1)
    pdf = write_text_pdf(tmp_path / "plain.pdf", doc)
    found = [(s["number"], s["title"]) for s in section(pdf, mode="free").sections if s["number"]]
    assert ("6.", "Template Outline") in found
    assert not any(n.startswith("6.") and n != "6." for n, _t in found), found


def test_a_label_heading_at_the_top_of_a_page_is_not_a_running_head():
    """Sections that start at the top of a page put their bare label ("Section 7") in the page's top margin zone, under
    the running head, on many pages; a label that heads its own bold title there is a heading, not a running head."""
    lines, pos = [], 0

    def add(page: int, text: str, y: float, bold: bool = False) -> None:
        nonlocal pos
        lines.append(Line(i=len(lines), page=page, text=text, x0=200, y0=y, x1=200 + 5.5 * len(text), y1=y + 10, size=10,
                          bold=bold, start=pos, end=pos + len(text)))
        pos += len(text) + 1

    titles = ["Unpacking", "Mounting", "Wiring", "Power", "Zero point", "Span", "Drift", "Logging", "Alarms", "Storage"]
    for page, title in enumerate(titles, 1):
        top = 770 - 13 * (page % 5)  # sections start at different heights in the page's top zone
        add(page, f"Widget Calibration Manual {page}", 800)
        add(page, f"Section {page}", top)
        add(page, title, top - 20, bold=True)
        for k in range(8):
            add(page, BODY[k % len(BODY)], top - 50 - 14 * k)
    pages = [Page(n=n, width=595, height=842, origin_x=0, origin_y=0, rotation=0, has_text=True) for n in range(1, 11)]
    ext = Extraction(pages, lines, "\n".join(ln.text for ln in lines))
    _raw, secs, _m = asyncio.run(pipeline.run(ext, "rules", "", 0.0))
    found = {(s["number"], s["title"]) for s in secs}
    assert {(f"Section {p}", t) for p, t in enumerate(titles, 1)} <= found, found


def test_a_label_heading_keeps_its_own_number_over_a_numbered_paragraph():
    """An italic label heading ("Section 12") over a paragraph whose number stands at the margin ("1."): the heading
    keeps its own number; the "1" is its first paragraph's."""
    lines, pos = [], 0

    def add(text: str, x0: float, y: float, italic: bool = False) -> None:
        nonlocal pos
        lines.append(Line(i=len(lines), page=1, text=text, x0=x0, y0=y, x1=x0 + 5.0 * len(text), y1=y + 10, size=10,
                          bold=False, italic=italic, start=pos, end=pos + len(text)))
        pos += len(text) + 1

    y = 700.0
    for section_number in (12, 13):
        add(f"Section {section_number}", 270, y, italic=True)
        y -= 30
        add("1.", 72, y)
        add("The controller keeps one record for every sensor it polls, in the order of the poll,", 90, y)
        for text in ("and writes the record to the log before it polls the next sensor on its list.",
                     "A record that cannot be written is kept until the log accepts it again later."):
            y -= 12
            add(text, 72, y)
        y -= 40
    pages = [Page(n=1, width=595, height=842, origin_x=0, origin_y=0, rotation=0, has_text=True)]
    ext = Extraction(pages, lines, "\n".join(ln.text for ln in lines))
    _raw, secs, _m = asyncio.run(pipeline.run(ext, "rules", "", 0.0))
    heads = [(s["number"], s["title"]) for s in secs if s["title"].startswith("Section")]
    assert heads == [("", "Section 12"), ("", "Section 13")], heads


def test_a_document_in_one_type_reads_lettered_and_colon_numbers(tmp_path):
    """Appendix numbers ("A.1.", "A.2.") and a number closed by a colon ("4.1:") mark headings in a document set in one
    type; an appendix's lettered sections nest under it."""
    doc = _plain_document()
    doc[1] += ["", "5.1:  Status Call", ""] + _paragraph(2)
    doc.append(["Specification 4711           Widget Status Protocol           June 2026", "", "",
                "Appendix A.  Sample Reports", ""] + _paragraph(0) + ["", "A.1.  Short Report", ""] + _paragraph(1)
               + ["", "A.2.  Long Report", ""] + _paragraph(2) + ["", "Appendix B.  Field Codes", ""] + _paragraph(3)
               + ["", "B.1.  Reading Codes", ""] + _paragraph(0) + ["", "B.2.  Alarm Codes", ""] + _paragraph(1))
    pdf = write_text_pdf(tmp_path / "plain.pdf", doc)
    secs = {s["number"]: s for s in section(pdf, mode="free").sections if s["number"]}
    assert secs["5.1:"]["title"] == "Status Call"
    assert [secs[n]["title"] for n in ("A.1.", "A.2.", "B.1.", "B.2.")] == [
        "Short Report", "Long Report", "Reading Codes", "Alarm Codes"]
    assert secs["A.1."]["level"] > secs["Appendix A."]["level"] and secs["B.2."]["level"] > secs["Appendix B."]["level"]


def test_a_contents_list_that_ends_at_the_top_of_the_next_page():
    """A contents list without page numbers runs onto the top of the next page, above the body's first heading: the
    entries there are contents lines, not a second copy of each section."""
    lines, pos = [], 0

    def add(page: int, text: str, y: float, size: float = 10, bold: bool = False) -> None:
        nonlocal pos
        lines.append(Line(i=len(lines), page=page, text=text, x0=72, y0=y, x1=72 + 0.55 * size * len(text), y1=y + size,
                          size=size, bold=bold, start=pos, end=pos + len(text)))
        pos += len(text) + 1

    heads = ["1. Overview", "2. Report Format", "2.1. Header Fields", "2.2. Reading List", "3. Checksums",
             "3.1. Checksum Range", "3.2. Checksum Errors", "4. Polling", "4.1. Polling Order", "4.2. Polling Limits",
             "5. Logging", "5.1. Log Records"]
    add(1, "Contents", 700, 14, True)
    for k, h in enumerate(heads[:9]):
        add(1, h, 670 - 20 * k)
    for k, h in enumerate(heads[9:]):
        add(2, h, 700 - 20 * k)
    y, page = 600.0, 2
    for h in heads:
        if y < 200:
            page, y = page + 1, 700.0
        add(page, h, y, 14 if h.count(".") == 1 else 12, True)
        for j in range(4):
            add(page, BODY[j], y - 24 - 14 * j)
        y -= 100
    pages = [Page(n=n, width=612, height=792, origin_x=0, origin_y=0, rotation=0, has_text=True) for n in range(1, page + 1)]
    ext = Extraction(pages, lines, "\n".join(ln.text for ln in lines))
    _raw, secs, _m = asyncio.run(pipeline.run(ext, "rules", "", 0.0))
    found = [f"{s['number']} {s['title']}" for s in secs if "front_matter" not in s["flags"]]
    assert found.count("4.2. Polling Limits") == 1 and found.count("5.1. Log Records") == 1, found


def test_contents_entries_with_dotted_appendix_and_colon_numbers():
    """A contents entry's number may be a label with a dotted number ("Appendix B.1.") or a multi-level number closed by
    a colon ("2.1.4:"): both are the entry's number, not part of its title."""
    ext = _ext(_contents([("1. Overview", 2), ("2.1.4: Status Call", 3), ("Appendix B. Samples", 4),
                          ("Appendix B.1. Short Report", 4)]) + _body(2, "1. Overview"))
    assert [(e.number, e.title) for e in toc_of(ext).entries][:4] == [
        ("1.", "Overview"), ("2.1.4:", "Status Call"), ("Appendix B.", "Samples"), ("Appendix B.1.", "Short Report")]


def test_a_title_read_before_its_label_stays_with_it():
    """A bold title printed under its label ("Section 7") but read before it, right after the bold title of the part
    above: it is the label's title, not a wrapped line of the part's title, and the label ranks the heading like the
    other sections."""
    lines, pos = [], 0

    def add(text: str, y: float, size: float = 9.6, bold: bool = False, italic: bool = False, x0: float = 120) -> None:
        nonlocal pos
        lines.append(Line(i=len(lines), page=1 + (700 - y) // 700, text=text, x0=x0, y0=y, x1=x0 + 0.5 * size * len(text),
                          y1=y + size, size=size, bold=bold, italic=italic, start=pos, end=pos + len(text)))
        pos += len(text) + 1

    add("Part 2", 700, 8.4, italic=True, x0=280)
    add("Device setup and first start", 682, bold=True, x0=230)
    for k, title in ((6, "Unpacking the device"), (7, "Calibrating the sensor heads"), (8, "Storing the readings")):
        top = 650 - 140 * (k - 6)
        if k in (6, 7):
            add(title, top - 18, bold=True, x0=220)  # read before its label
            add(f"Section {k}", top, italic=True, x0=280)
        else:
            add(f"Section {k}", top, italic=True, x0=280)
            add(title, top - 18, bold=True, x0=220)
        for j in range(4):
            add(BODY[j], top - 44 - 12 * j, x0=72)
    pages = [Page(n=1, width=595, height=842, origin_x=0, origin_y=0, rotation=0, has_text=True)]
    ext = Extraction(pages, lines, "\n".join(ln.text for ln in lines))
    _raw, secs, _m = asyncio.run(pipeline.run(ext, "rules", "", 0.0))
    found = {f"{s['number']} {s['title']}".strip(): s["level"] for s in secs}
    assert "Part 2 Device setup and first start" in found and "Section 6 Unpacking the device" in found, found
    assert found["Section 6 Unpacking the device"] == found["Section 7 Calibrating the sensor heads"] == found[
        "Section 8 Storing the readings"] > found["Part 2 Device setup and first start"], found


def test_a_title_of_three_lines_under_its_label_is_kept_whole():
    """A bare label over a title that wraps onto three lines ("Section 9" over a long bold title whose last line is a
    reference code): the label is not one of the title's lines, so all three are kept."""
    lines, pos = [], 0

    def add(text: str, y: float, bold: bool = False, x0: float = 110) -> None:
        nonlocal pos
        lines.append(Line(i=len(lines), page=1, text=text, x0=x0, y0=y, x1=x0 + 5.0 * len(text), y1=y + 9.5, size=9.5,
                          bold=bold, start=pos, end=pos + len(text)))
        pos += len(text) + 1

    title = ["Additional checks after a power failure of the controller", "for the sensors listed in table 4 of the service bulletin",
             "(SB) No 47/2026"]
    for k, head in ((8, ["Storing the readings"]), (9, title), (10, ["Sending the reports"])):
        top = 700 - 160 * (k - 8)
        add(f"Section {k}", top, x0=270)
        for j, t in enumerate(head):
            add(t, top - 18 - 11 * j, bold=True)
        for j in range(4):
            add(BODY[j], top - 30 - 11 * len(head) - 11 * j, x0=72)
    pages = [Page(n=1, width=595, height=842, origin_x=0, origin_y=0, rotation=0, has_text=True)]
    ext = Extraction(pages, lines, "\n".join(ln.text for ln in lines))
    _raw, secs, _m = asyncio.run(pipeline.run(ext, "rules", "", 0.0))
    found = {s["number"]: s["title"] for s in secs}
    assert found["Section 9"] == " ".join(title), found


def _sign_manual(with_list: bool) -> Extraction:
    """A manual whose sections are headed "§ 4.11 Scope of the checks." in bold at body size, optionally after a list of
    its sections in small type without page numbers (a wrapped entry ends without a full stop); a range of sections
    with no text ("§§ 4.27–4.28 [Reserved]") stands right above a heading, and the last title wraps onto a reference
    ("§ 4.13 (b) and (c).")."""
    lines, pos = [], 0

    def add(page: int, text: str, y: float, size: float = 10, bold: bool = False, x0: float = 72) -> None:
        nonlocal pos
        lines.append(Line(i=len(lines), page=page, text=text, x0=x0, y0=y, x1=x0 + 0.5 * size * len(text), y1=y + size,
                          size=size, bold=bold, start=pos, end=pos + len(text)))
        pos += len(text) + 1

    titles = ["Scope of the checks", "Calibration intervals", "Reference sensors and their", "Recording the readings",
              "Drift limits", "Repairs after a failed check", "Spare parts", "Storage of the reference sensors", "Training",
              "Records kept by the operator", "Checks after a power failure", "Sensor heads", "Cables and plugs",
              "Software versions", "Seals and covers", "Reports to the manufacturer"]
    heads = [(f"4.{11 + k}", t) for k, t in enumerate(titles)]
    y, page = 700.0, 1
    add(1, "PART 4—CALIBRATION OF SENSORS", y, 12, True)
    if with_list:
        add(1, "Sec.", y - 20, 8)
        for k, (n, t) in enumerate(heads):
            add(1, f"{n} {t}", y - 30 - 9 * k, 8)
        y -= 200
    for n, t in heads:
        if y < 200:
            page, y = page + 1, 700.0
        add(page, f"§ {n} {t}{'' if t.endswith('their') else '.'}", y, 10, True)
        if t.endswith("their"):
            add(page, "storage.", y - 12, 10, True)
            y -= 12
        for j in range(6):
            add(page, BODY[j % len(BODY)], y - 16 - 12 * j)
        y -= 95
    if y < 200:
        page, y = page + 1, 700.0
    add(page, "§§ 4.27–4.28 [Reserved]", y, 10, True)
    add(page, "§ 4.29 Spare sensors.", y - 12, 10, True)
    for j in range(4):
        add(page, BODY[j % len(BODY)], y - 28 - 12 * j)
    add(page, "§ 4.30 Checks of the sensors listed in", y - 90, 10, True)
    add(page, "§ 4.13 (b) and (c).", y - 102, 10, True)
    for j in range(4):
        add(page, BODY[j % len(BODY)], y - 118 - 12 * j)
    pages = [Page(n=n, width=612, height=792, origin_x=0, origin_y=0, rotation=0, has_text=True) for n in range(1, page + 1)]
    return Extraction(pages, lines, "\n".join(ln.text for ln in lines))


def test_a_heading_after_the_section_sign_has_its_number():
    """"§ 4.12 Calibration intervals." is numbered like "Section 4.12 ...": the sign and the number are the number, and a
    range "§§ 4.27–4.28" is one too; the heading right under the range starts a section of its own, not a wrapped line
    of the range's title; a title that wraps onto a reference to a paragraph ("§ 4.13 (b) and (c).") keeps it."""
    _raw, secs, _m = asyncio.run(pipeline.run(_sign_manual(False), "rules", "", 0.0))
    found = {s["number"]: s["title"] for s in secs}
    assert found["§ 4.12"] == "Calibration intervals." and found["§ 4.19"] == "Training."
    assert found["§§ 4.27–4.28"] == "[Reserved]" and found["§ 4.29"] == "Spare sensors.", found
    assert found["§ 4.30"] == "Checks of the sensors listed in § 4.13 (b) and (c)."
    assert found["§ 4.13"] == "Reference sensors and their storage."


def test_a_list_of_sections_without_page_numbers_is_not_a_set_of_headings():
    """A part's own list of its sections (small type, no page numbers, no known title) is found by its entries, which the
    body prints again as headings: its lines are not a second copy of each section."""
    _raw, secs, _m = asyncio.run(pipeline.run(_sign_manual(True), "rules", "", 0.0))
    numbered = [s["number"] for s in secs if "4.12" in s["number"] or "4.13" in s["number"]]
    assert numbered == ["§ 4.12", "§ 4.13"], [(s["number"], s["title"]) for s in secs]


def _wrapped_heads(first: str, second: str, body_extra: str) -> list[dict]:
    lines, pos = [], 0

    def add(text: str, y: float, bold: bool = False) -> None:
        nonlocal pos
        lines.append(Line(i=len(lines), page=1, text=text, x0=72, y0=y, x1=72 + 5.0 * len(text), y1=y + 10, size=10, bold=bold,
                          start=pos, end=pos + len(text)))
        pos += len(text) + 1

    add("§ 4.11 Scope.", 700, True)
    for j in range(3):
        add(BODY[j], 684 - 12 * j)
    add(body_extra, 648)
    add(f"§ 4.12 {first}", 620, True)
    add(second, 608, True)
    for j in range(4):
        add(BODY[j], 592 - 12 * j)
    pages = [Page(n=1, width=612, height=792, origin_x=0, origin_y=0, rotation=0, has_text=True)]
    ext = Extraction(pages, lines, "\n".join(ln.text for ln in lines))
    return asyncio.run(pipeline.run(ext, "rules", "", 0.0))[1]


def test_a_title_wrapped_across_a_broken_word_is_joined():
    """A title broken inside a word at the end of a line ("calibra-" / "tion bench") is joined without the hyphen;
    a compound the document prints whole elsewhere keeps its hyphen ("self-" / "contained" -> "self-contained")."""
    secs = _wrapped_heads("Final check of the calibra-", "tion bench.",
                          "The calibration bench keeps one record for every sensor of the plant.")
    assert {s["number"]: s["title"] for s in secs}["§ 4.12"] == "Final check of the calibration bench."
    secs = _wrapped_heads("Checks of the self-", "contained units.",
                          "Each self-contained unit keeps one record for every sensor of the plant.")
    assert {s["number"]: s["title"] for s in secs}["§ 4.12"] == "Checks of the self-contained units."


def test_a_number_a_later_heading_prints_is_an_entry_not_a_section():
    """A short list of a part's sections in body type ("4.12 Calibration intervals"), too short to be found as a contents
    list: each entry's number is printed again further on by a heading in heading type ("§ 4.12 ..." in bold), which is
    the section; the entry is not a second one."""
    lines, pos = [], 0

    def add(text: str, y: float, bold: bool = False) -> None:
        nonlocal pos
        lines.append(Line(i=len(lines), page=1 + (700 - y) // 600, text=text, x0=72, y0=y, x1=72 + 5.0 * len(text),
                          y1=y + 10, size=10, bold=bold, start=pos, end=pos + len(text)))
        pos += len(text) + 1

    add("PART 4—CALIBRATION OF SENSORS", 700, bold=True)
    add("4.12 Calibration intervals", 680)
    add("4.13 Reference sensors", 668)
    add("4.14 Recording the readings", 656)
    y = 620.0
    for n, t in (("4.12", "Calibration intervals"), ("4.13", "Reference sensors"), ("4.14", "Recording the readings")):
        add(f"§ {n} {t}.", y, bold=True)
        for j in range(4):
            add(BODY[j], y - 16 - 12 * j)
        y -= 80
    pages = [Page(n=1, width=612, height=792, origin_x=0, origin_y=0, rotation=0, has_text=True)]
    ext = Extraction(pages, lines, "\n".join(ln.text for ln in lines))
    secs = asyncio.run(pipeline.run(ext, "rules", "", 0.0))[1]
    numbers = [s["number"] for s in secs if s["number"]]
    assert numbers == ["§ 4.12", "§ 4.13", "§ 4.14"], [(s["number"], s["title"]) for s in secs]
