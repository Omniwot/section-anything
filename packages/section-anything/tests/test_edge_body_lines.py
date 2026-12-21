"""Body lines that reach into the page's top or bottom band come back in the section text.

The band test of `structure._furniture` drops a line of body size whose box reaches into the top or bottom 6% of the
page. On a page whose text column starts high or ends low, that is the column's own first or last line.
`text_furniture_of` brings such lines back when the document's column reaches that height on three pages or more at the
body's line pitch; running heads, footers and page numbers stay out, and the sections do not change. The PDFs are
written by hand (invented notes about a garden).
"""

from __future__ import annotations

from pathlib import Path

from conftest import _escape

import section_anything
from section_anything.structure import furniture_of, text_furniture_of

WORDS = ("soil water seed bean pea root leaf stem sun rain shade path bed row hoe rake moss clay sand loam "
         "mint sage thyme basil chive fern ivy rose oak elm ash pine fir yew bark twig bud bloom petal").split()
PITCH = 14.0
TOP, FOOT = 742.0, 42.0  # baselines of a full page's first and last line: both boxes reach into the 6% bands


def _line(p: int, k: int) -> str:
    """A body line that repeats nowhere: words picked by page and line."""
    n = len(WORDS)
    return " ".join(WORDS[(p * 7 + k * 3 + j * (k + 2)) % n] for j in range(9)) + f" {p}{k:02d}."


def _write(path: Path, pages: list[list[tuple[str, float, bool, float]]]) -> Path:
    """A PDF whose pages hold (text, size, bold, baseline y) lines on US Letter pages."""
    objects: list[bytes] = []

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    catalog, pages_obj = add(b""), add(b"")
    regular = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    bold = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
    kids = []
    for lines in pages:
        ops = [f"BT /{'F2' if b else 'F1'} {size:g} Tf 72 {y:.1f} Td ({_escape(text)}) Tj ET" for text, size, b, y in lines]
        stream = "\n".join(ops).encode("latin-1")
        content = add(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        kids.append(add(
            b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 %d 0 R /F2 %d 0 R >> >>"
            b" /Contents %d 0 R >>" % (pages_obj, regular, bold, content)
        ))
    objects[catalog - 1] = b"<< /Type /Catalog /Pages %d 0 R >>" % pages_obj
    objects[pages_obj - 1] = b"<< /Type /Pages /Kids [" + b" ".join(b"%d 0 R" % k for k in kids) + b"] /Count %d >>" % len(kids)
    out = bytearray(b"%PDF-1.4\n")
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


def _column(p: int, first: str | None = None) -> list[tuple[str, float, bool, float]]:
    """A full page of body lines from `TOP` to `FOOT`; `first` replaces the first line's text."""
    rows = []
    y, k = TOP, 0
    while y >= FOOT - 0.1:
        rows.append((first if k == 0 and first else _line(p, k), 10.0, False, y))
        y -= PITCH
        k += 1
    return rows


def _book(path: Path, *, header: str | None = None, heads: dict[int, str] | None = None) -> Path:
    """Six pages: a heading on page 1 over its body, then five full pages. `header` takes the place of the first body
    line on pages 3 and 5 (a running head set at the column's top); `heads` puts a running head that changes per page
    above the column; every page has its page number under the column."""
    pages = []
    first = [("Planting the beds", 16.0, True, 700.0)]
    y = 676.0
    while y >= FOOT - 0.1:
        first.append((_line(1, len(first)), 10.0, False, y))
        y -= PITCH
    pages.append(first)
    for p in range(2, 7):
        rows = _column(p, header if header and p in (3, 5) else None)
        if heads and p in heads:
            rows.insert(0, (heads[p], 9.0, False, 770.0))
        pages.append(rows)
    for p, rows in enumerate(pages, 1):
        rows.append((str(p), 10.0, False, 20.0))
    return _write(path, pages)


def _text(tree) -> str:
    return "\n".join(c.text for c in tree.chunks(min_chars=0))


def test_first_line_of_a_page_in_the_top_band_comes_back(tmp_path):
    pdf = _book(tmp_path / "notes.pdf")
    tree = section_anything.section(pdf)
    ext = tree.extraction
    tops = [ln for ln in ext.lines if ln.page > 1 and ln.text == _line(ln.page, 0)]
    assert len(tops) == 5
    page = {p.n: p for p in ext.pages}
    assert all(ln.y1 > 0.94 * page[ln.page].height for ln in tops)  # they reach into the top band
    assert all(ln.i in furniture_of(ext) for ln in tops)  # the sections are still found without them
    assert not any(ln.i in text_furniture_of(ext) for ln in tops)  # but the text has them
    text = _text(tree)
    assert all(ln.text in text for ln in tops)
    assert [s["title"] for s in tree.sections] == ["Planting the beds"]


def test_bottom_line_comes_back_and_page_numbers_stay_out(tmp_path):
    pdf = _book(tmp_path / "notes.pdf")
    tree = section_anything.section(pdf)
    ext = tree.extraction
    feet = [ln for ln in ext.lines if ln.y0 < 0.06 * 792 < ln.y1]
    assert len(feet) == 6 and all(ln.i in furniture_of(ext) for ln in feet)
    assert not any(ln.i in text_furniture_of(ext) for ln in feet)
    text = _text(tree)
    assert all(ln.text in text for ln in feet)
    numbers = [ln for ln in ext.lines if ln.text.isdigit()]
    assert len(numbers) == 6 and all(ln.i in text_furniture_of(ext) for ln in numbers)


def test_running_head_at_the_column_top_stays_out(tmp_path):
    """A running head set where the column starts, at the body's pitch, comes back on two pages: it stays out, while
    the body lines at the same height on the other pages come back."""
    pdf = _book(tmp_path / "notes.pdf", header="Notes from the allotment")
    tree = section_anything.section(pdf)
    ext = tree.extraction
    heads = [ln for ln in ext.lines if ln.text == "Notes from the allotment"]
    assert [ln.page for ln in heads] == [3, 5]
    assert all(ln.i in text_furniture_of(ext) for ln in heads)
    assert "allotment" not in _text(tree)
    for p in (2, 4, 6):
        assert _line(p, 0) in _text(tree)


def test_changing_running_head_above_the_column_stays_out(tmp_path):
    """A running head that changes from page to page, set above the column with a gap, is not at the body's pitch
    and not at the column's height: it stays out."""
    heads = {p: f"Season {w}" for p, w in zip(range(2, 7), ("spring", "summer", "autumn", "winter", "thaw"), strict=True)}
    tree = section_anything.section(_book(tmp_path / "notes.pdf", heads=heads))
    text = _text(tree)
    assert not any(h in text for h in heads.values())
    assert all(_line(p, 0) in text for p in range(2, 7))


def test_a_single_page_gives_no_column_edge(tmp_path):
    """With the column at the band on one page only, nothing comes back: three pages are needed."""
    pages = [[("Planting the beds", 16.0, True, 700.0)] + [(_line(1, k), 10.0, False, 676.0 - k * PITCH) for k in range(47)]]
    pdf = _write(tmp_path / "one.pdf", pages)
    tree = section_anything.section(pdf)
    ext = tree.extraction
    assert text_furniture_of(ext) == furniture_of(ext)
    assert furniture_of(ext)
