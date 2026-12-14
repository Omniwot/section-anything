"""Pages of one PDF read by several worker processes (`page_workers`): the joined extraction and the tree are
the ones a single worker gives."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from section_anything import Settings, section
from section_anything.errors import PdfError, PdfTooLarge
from section_anything.extract import PARALLEL_MIN_PAGES, PartError, join_parts, page_parts
from section_anything.isolate import extract_pdf

from conftest import BODY

WIDTHS = b"[" + b" ".join(b"500" for _ in range(32, 127)) + b"]"


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def write_pdf(path: Path, pages: list[list[tuple[str, float, str]]], early_slanted: set[int] = frozenset()) -> Path:
    """A PDF whose pages hold (text, size, font) lines top to bottom; font "R" regular, "B" bold, "S" a face named
    "Plainface" with no italic flag. Pages in `early_slanted` also list, unused, a second "Plainface" whose font
    descriptor marks it italic."""
    objects: list[bytes] = []

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    catalog = add(b"")
    pages_obj = add(b"")
    regular = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    bold = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
    plain_desc = add(b"<< /Type /FontDescriptor /FontName /Plainface /Flags 32 /ItalicAngle 0 /Ascent 700"
                     b" /Descent -200 /CapHeight 700 /StemV 80 /FontBBox [0 -200 1000 900] >>")
    plain = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Plainface /FirstChar 32 /LastChar 126 /Widths "
                + WIDTHS + b" /FontDescriptor %d 0 R /Encoding /WinAnsiEncoding >>" % plain_desc)
    slant_desc = add(b"<< /Type /FontDescriptor /FontName /Plainface /Flags 96 /ItalicAngle -12 /Ascent 700"
                     b" /Descent -200 /CapHeight 700 /StemV 80 /FontBBox [0 -200 1000 900] >>")
    slanted = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Plainface /FirstChar 32 /LastChar 126 /Widths "
                  + WIDTHS + b" /FontDescriptor %d 0 R /Encoding /WinAnsiEncoding >>" % slant_desc)
    names = {"R": "F1", "B": "F2", "S": "F3"}
    kids = []
    for n, lines in enumerate(pages, 1):
        y = 740.0
        ops = []
        for text, size, font in lines:
            y -= size * 1.6
            ops.append(f"BT /{names[font]} {size:g} Tf 72 {y:.1f} Td ({_escape(text)}) Tj ET")
            y -= size * 0.6 if size > 11 else 0
        stream = "\n".join(ops).encode("latin-1")
        content = add(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        fonts = b"/F1 %d 0 R /F2 %d 0 R /F3 %d 0 R" % (regular, bold, plain)
        if n in early_slanted:
            fonts += b" /F4 %d 0 R" % slanted
        kids.append(add(
            b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 612 792] /Resources << /Font << " % pages_obj
            + fonts + b" >> >> /Contents %d 0 R >>" % content
        ))
    objects[catalog - 1] = b"<< /Type /Catalog /Pages %d 0 R >>" % pages_obj
    objects[pages_obj - 1] = (b"<< /Type /Pages /Kids [" + b" ".join(b"%d 0 R" % k for k in kids)
                              + b"] /Count %d >>" % len(kids))
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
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


def _body(k: int, n: int = 6) -> list[tuple[str, float, str]]:
    return [(BODY[(k + j) % len(BODY)], 10, "R") for j in range(n)]


def long_pdf(path: Path, pages: int = 44) -> Path:
    """Numbered chapters and sections over `pages` pages; a quoted line in the "Plainface" face on some pages."""
    out = []
    for p in range(1, pages + 1):
        lines = []
        if p % 6 == 1:
            lines.append((f"{p // 6 + 1} Chapter on topic {p // 6 + 1}", 16, "B"))
        if p % 3 == 0:
            lines.append((f"{p // 6 + 1}.{p % 6} A section on page {p}", 12, "B"))
        lines += _body(p)
        if p % 5 == 0:
            lines.append(("A quoted remark set in another face.", 10, "S"))
        lines += _body(p + 1, 4)
        out.append(lines)
    return write_pdf(path, out, early_slanted={1})


def _saved(ext, tmp_path: Path, name: str) -> str:
    p = tmp_path / name
    ext.save(p)
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_page_parts_cover_every_page_once_and_spread_over_the_document():
    for total in (PARALLEL_MIN_PAGES, 44, 100, 473, 500):
        for workers in (2, 3, 4):
            parts = page_parts(total, workers)
            assert 1 < len(parts) <= workers
            assert sorted(p for part in parts for p in part) == list(range(1, total + 1))
            assert all(part == sorted(part) for part in parts)
            if total >= 100:  # every worker reads pages from both halves of the document
                assert all(part[0] <= total / 2 < part[-1] for part in parts)


def test_short_documents_and_one_worker_are_not_split():
    assert page_parts(PARALLEL_MIN_PAGES - 1, 4) == [list(range(1, PARALLEL_MIN_PAGES))]
    assert page_parts(200, 1) == [list(range(1, 201))]


def test_page_workers_is_checked():
    assert Settings().page_workers == 1
    with pytest.raises(ValueError):
        Settings(page_workers=0)
    with pytest.raises(ValueError):
        Settings(page_workers=5)


def test_four_workers_give_the_same_extraction_and_tree(tmp_path):
    pdf = long_pdf(tmp_path / "long.pdf")
    one = extract_pdf(pdf, settings=Settings(page_workers=1))
    four = extract_pdf(pdf, settings=Settings(page_workers=4))
    assert len(one.pages) == 44 and len(one.lines) > 400
    assert _saved(one, tmp_path, "one.json") == _saved(four, tmp_path, "four.json")
    a = section(pdf, "free").to_dict(text=False)
    b = section(pdf, "free", page_workers=4).to_dict(text=False)
    a.pop("seconds")
    b.pop("seconds")
    assert a == b


def test_an_italic_font_seen_on_an_earlier_page_counts_as_in_one_worker(tmp_path):
    """A face whose italic flag sits on a font listed only on page 1 makes that face's lines italic on later pages
    when one worker reads every page; a worker that starts later must give the same answer."""
    pdf = long_pdf(tmp_path / "long.pdf")
    one = extract_pdf(pdf, settings=Settings(page_workers=1))
    four = extract_pdf(pdf, settings=Settings(page_workers=4))
    quoted = [ln for ln in one.lines if ln.text.startswith("A quoted remark")]
    assert quoted and all(ln.italic for ln in quoted)
    assert [ln.italic for ln in four.lines] == [ln.italic for ln in one.lines]


def test_progress_counts_every_page_once(tmp_path):
    pdf = long_pdf(tmp_path / "long.pdf", pages=40)
    seen: list[tuple[int, int]] = []
    extract_pdf(pdf, settings=Settings(page_workers=3), on_page=lambda n, total: seen.append((n, total)))
    assert seen == [(n, 40) for n in range(1, 41)]


def test_a_text_cap_is_refused_as_with_one_worker(tmp_path):
    pdf = long_pdf(tmp_path / "long.pdf")
    with pytest.raises(PdfTooLarge) as one:
        extract_pdf(pdf, settings=Settings(max_chars=5000))
    with pytest.raises(PdfTooLarge) as four:
        extract_pdf(pdf, settings=Settings(max_chars=5000, page_workers=4))
    assert str(one.value) == str(four.value)


def _part(pages: list[int], lines_per_page: int = 1, text: str = "x" * 9, **extra) -> dict:
    lines = []
    for n in pages:
        for _ in range(lines_per_page):
            lines.append({"i": 0, "page": n, "text": text, "x0": 0.0, "y0": 0.0, "x1": 1.0, "y1": 1.0, "size": 10.0,
                          "bold": False, "start": 0, "end": 0, "words": [], "italic": False})
    return {"part": pages, "pages": [{"n": n, "width": 612.0, "height": 792.0, "origin_x": 0.0, "origin_y": 0.0,
                                      "rotation": 0, "has_text": True} for n in pages],
            "lines": lines, "page_lines": [lines_per_page] * len(pages), "artifacts": [],
            "italic_adds": [[] for _ in pages], "pending": [], "stopped": 0, **extra}


def test_join_numbers_lines_and_ranges_in_page_order():
    ext = join_parts([_part([1, 2, 5, 6]), _part([3, 4])], 6)
    assert [ln.page for ln in ext.lines] == [1, 2, 3, 4, 5, 6]
    assert [ln.i for ln in ext.lines] == list(range(6))
    assert [(ln.start, ln.end) for ln in ext.lines] == [(10 * k, 10 * k + 9) for k in range(6)]
    assert ext.text == "\n".join(["x" * 9] * 6)


def test_join_raises_the_error_one_worker_meets_first():
    early = {"kind": "too_large", "message": "too many characters", "page": 0}
    late = {"kind": "internal", "message": "KeyError", "page": 5}
    first = {"kind": "pdf", "message": "damaged page", "page": 3}
    with pytest.raises(PartError) as got:
        join_parts([_part([1, 2], error=early), _part([3, 4])], 4)
    assert got.value.error is early
    with pytest.raises(PartError) as got:
        join_parts([_part([1, 2, 5], error=late), _part([3], error=first)], 6)
    assert got.value.error is first


def test_join_checks_the_text_cap_page_by_page():
    with pytest.raises(PdfTooLarge, match="characters"):
        join_parts([_part([1, 3], lines_per_page=3), _part([2], lines_per_page=3, stopped=2)], 3, max_chars=45)
    assert len(join_parts([_part([1, 3]), _part([2])], 3, max_chars=45).lines) == 3


def test_join_counts_pending_italic_names_only_after_the_page_that_adds_them():
    part0 = _part([1, 2])
    part0["italic_adds"] = [["Plainface"], []]
    part1 = _part([3])
    part1["pending"] = [[0, 10, 4, [["Plainface", 6]]]]
    assert join_parts([part0, part1], 3).lines[2].italic
    part0["italic_adds"] = [[], []]
    assert not join_parts([part0, part1], 3).lines[2].italic


def test_a_pdf_error_from_a_part_is_the_same_error(tmp_path):
    with pytest.raises(PdfError):
        extract_pdf(b"%PDF-1.4\nnot a real pdf", settings=Settings(page_workers=4))
