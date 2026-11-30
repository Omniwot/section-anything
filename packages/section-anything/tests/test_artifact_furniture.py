"""Artifact marks in tagged PDFs as page furniture (research finding F236).

A tagged PDF marks its running heads, page numbers and watermarks as artifacts ("/Artifact" marked content). The
extractor records which lines are drawn in artifacts, and the furniture rules add those of /Type /Pagination, with
guards: only in tagged PDFs, not where artifacts hold an implausible share of the text, and never a line that a
bookmark names as its heading. The PDFs are written by hand (an invented widget protocol manual).
"""

from __future__ import annotations

from pathlib import Path

from conftest import BODY, _escape

from section_anything import section
from section_anything.extract import Extraction, extract
from section_anything.structure import furniture_of

HEADER = b"<< /Type /Pagination /Subtype /Header >>"
FOOTER = b"<< /Type /Pagination /Subtype /Footer >>"


def _tagged_pdf(path: Path, pages: list[list[tuple]], *, tagged: bool = True, bookmark: tuple[str, int, float] | None = None,
                raw: list[bytes] | None = None) -> Path:
    """Pages of (text, size, bold, y, mark) lines; mark is None, ("P", mcid) for structure content, or ("Artifact",
    property list or None for BMC). `tagged` gives the catalog /MarkInfo << /Marked true >> and a /StructTreeRoot.
    `bookmark` is (title, page, y). `raw` replaces a page's generated content stream."""
    objects: list[bytes] = []

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    catalog, pages_obj = add(b""), add(b"")
    regular = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    bold = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
    kids = []
    for k, lines in enumerate(pages):
        ops = []
        for text, size, is_bold, y, mark in lines:
            show = b"BT /%s %g Tf 72 %.1f Td (%s) Tj ET" % (b"F2" if is_bold else b"F1", size, y, _escape(text).encode("latin-1"))
            if mark is None:
                ops.append(show)
            elif mark[0] == "Artifact":
                ops.append((b"/Artifact %s BDC " % mark[1] if mark[1] else b"/Artifact BMC ") + show + b" EMC")
            else:
                ops.append(b"/%s << /MCID %d >> BDC " % (mark[0].encode(), mark[1]) + show + b" EMC")
        stream = raw[k] if raw and k < len(raw) and raw[k] else b"\n".join(ops)
        content = add(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        kids.append(add(
            b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 %d 0 R /F2 %d 0 R >> >>"
            b" /Contents %d 0 R >>" % (pages_obj, regular, bold, content)
        ))
    extra = b""
    if tagged:
        extra += b" /MarkInfo << /Marked true >> /StructTreeRoot %d 0 R" % add(b"<< /Type /StructTreeRoot >>")
    if bookmark:
        title, page, y = bookmark
        outlines = add(b"")
        item = add(b"<< /Title (%s) /Parent %d 0 R /Dest [%d 0 R /XYZ 72 %.1f 0] >>"
                   % (title.encode("latin-1"), outlines, kids[page - 1], y))
        objects[outlines - 1] = b"<< /Type /Outlines /First %d 0 R /Last %d 0 R /Count 1 >>" % (item, item)
        extra += b" /Outlines %d 0 R" % outlines
    objects[catalog - 1] = b"<< /Type /Catalog /Pages %d 0 R%s >>" % (pages_obj, extra)
    objects[pages_obj - 1] = (b"<< /Type /Pages /Kids [" + b" ".join(b"%d 0 R" % k for k in kids)
                              + b"] /Count %d >>" % len(kids))
    out = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for n, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % n + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, catalog, xref)
    path.write_bytes(bytes(out))
    return path


def _manual(head_mark=("Artifact", HEADER), foot_mark=("Artifact", FOOTER), body_mark: tuple | None = None) -> list:
    """Two pages of a widget protocol manual: a running head in bold at the top of each page (low enough to miss the
    margin rule, on too few pages to repeat), numbered headings, body text and a page number."""
    def para(y: float, mcid: int) -> list:
        return [(BODY[k % len(BODY)], 10, False, y - 14 * k, body_mark or ("P", mcid + k)) for k in range(4)]

    return [
        [("WIDGET PROTOCOL MANUAL", 10, True, 735, head_mark), ("1 Scope", 14, True, 690, body_mark or ("H1", 0)),
         *para(660, 1), ("2 Message format", 14, True, 580, body_mark or ("H1", 5)), *para(550, 6),
         ("1", 9, False, 40, foot_mark)],
        [("WIDGET PROTOCOL MANUAL", 10, True, 735, head_mark), ("3 Error handling", 14, True, 690, body_mark or ("H1", 10)),
         *para(660, 11), ("4 Version negotiation", 14, True, 580, body_mark or ("H1", 15)), *para(550, 16),
         ("2", 9, False, 40, foot_mark)],
    ]


def _titles(pdf: Path) -> list[str]:
    return [f"{s['number']} {s['title']}".strip() for s in section(pdf, mode="free").sections]


def test_marked_running_head_is_furniture(tmp_path):
    pdf = _tagged_pdf(tmp_path / "manual.pdf", _manual())
    ext = extract(pdf)
    marked = {ext.lines[i].text: kind for i, kind in ext.artifacts.items()}
    assert marked == {"WIDGET PROTOCOL MANUAL": "Pagination", "1": "Pagination", "2": "Pagination"}
    furniture = {ext.lines[i].text for i in furniture_of(ext)}
    assert "WIDGET PROTOCOL MANUAL" in furniture
    titles = _titles(pdf)  # through the extraction worker: the marks survive saving and loading
    assert "WIDGET PROTOCOL MANUAL" not in " ".join(titles)
    assert ["1 Scope", "2 Message format", "3 Error handling", "4 Version negotiation"] == [t for t in titles if t[0].isdigit()]


def test_untagged_pdf_marks_are_not_read(tmp_path):
    """The same marks in a PDF that does not say it is tagged are ignored: the rules alone decide."""
    pdf = _tagged_pdf(tmp_path / "untagged.pdf", _manual(), tagged=False)
    ext = extract(pdf)
    assert ext.artifacts == {}
    assert "WIDGET PROTOCOL MANUAL" not in {ext.lines[i].text for i in furniture_of(ext)}


def test_everything_marked_as_artifact_is_not_trusted(tmp_path):
    """A producer that wraps all text in artifacts: the marks are recorded but not read as furniture."""
    every = ("Artifact", HEADER)
    pdf = _tagged_pdf(tmp_path / "wrapped.pdf", _manual(head_mark=every, foot_mark=every, body_mark=every))
    ext = extract(pdf)
    assert len(ext.artifacts) == len(ext.lines)
    furniture = {ext.lines[i].text for i in furniture_of(ext)}
    assert "1 Scope" not in furniture and BODY[0] not in furniture
    assert "4 Version negotiation" in _titles(pdf)


def test_other_artifact_types_stay_text(tmp_path):
    """Only pagination artifacts count: a /Layout artifact or one of no stated type holds figure labels and captions
    in real documents."""
    pdf = _tagged_pdf(tmp_path / "layout.pdf", _manual(head_mark=("Artifact", b"<< /Type /Layout >>"), foot_mark=("Artifact", None)))
    ext = extract(pdf)
    assert sorted(ext.artifacts.values()) == ["", "", "Layout", "Layout"]
    assert "WIDGET PROTOCOL MANUAL" not in {ext.lines[i].text for i in furniture_of(ext)}  # the page numbers are, by rule


def test_bookmarked_heading_marked_as_artifact_is_kept(tmp_path):
    """A heading that a bookmark names is never dropped, even when the producer marked it as an artifact."""
    pages = _manual()
    pages[1][1] = ("3 Error handling", 14, True, 690, ("Artifact", HEADER))
    pdf = _tagged_pdf(tmp_path / "bookmarked.pdf", pages, bookmark=("3 Error handling", 2, 704))
    ext = extract(pdf)
    line = next(i for i in ext.artifacts if ext.lines[i].text == "3 Error handling")
    assert line not in furniture_of(ext)
    assert "3 Error handling" in _titles(pdf)


def test_nested_marked_content_inside_an_artifact(tmp_path):
    """Text after a sequence nested in an artifact is still artifact text (pdfplumber alone forgets the outer tag)."""
    nested = (b"/Artifact " + HEADER + b" BDC BT /F2 10 Tf 72 735 Td /Span << /ActualText (W) >> BDC (WIDGET) Tj EMC"
              b" ( PROTOCOL MANUAL) Tj ET EMC\n")
    plain = b"\n".join(b"/P << /MCID %d >> BDC BT /F1 10 Tf 72 %d Td (%s) Tj ET EMC" % (k, 660 - 14 * k, _escape(BODY[k]).encode())
                       for k in range(4))
    pdf = _tagged_pdf(tmp_path / "nested.pdf", [[("x", 10, False, 0, None)]], raw=[nested + plain])
    ext = extract(pdf)
    assert {ext.lines[i].text for i in ext.artifacts} == {"WIDGET PROTOCOL MANUAL"}


def test_artifacts_round_trip_and_old_extractions_load(tmp_path):
    ext = extract(_tagged_pdf(tmp_path / "manual.pdf", _manual()))
    ext.save(tmp_path / "ext.json")
    again = Extraction.load(tmp_path / "ext.json")
    assert again.artifacts == ext.artifacts and again.lines == ext.lines
    plain = extract(_tagged_pdf(tmp_path / "plain.pdf", _manual(), tagged=False))
    plain.save(tmp_path / "plain.json")
    assert '"artifacts"' not in (tmp_path / "plain.json").read_text()  # untagged: saved as before, no new key
    assert Extraction.load(tmp_path / "plain.json").artifacts == {}
