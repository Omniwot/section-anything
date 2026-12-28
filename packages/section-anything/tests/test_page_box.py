"""Pages whose box (/MediaBox) does not start at zero: stored places are in PDF user space, bookmarks land on their own
line, and everything else is as on the same page with its box at zero."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from section_anything import Settings, section
from section_anything.extract import (
    EXTRACTOR_VERSION,
    PARALLEL_MIN_PAGES,
    TEXT_COMPATIBLE_SINCE,
    Extraction,
    Line,
    Page,
    extract,
)
from section_anything.footnotes import _non_margin_furniture
from section_anything.structure import anchor_bookmarks, furniture_of

from conftest import BODY

W, H = 612, 792  # a page as it is read
OFFSETS = [(0, 20), (0, 50), (60, 100), (-40, 150), (60, 300), (0, -50), (-40, -50), (60, 0)]
IN_PROCESS = Settings(isolate_extraction=False)


def _user(x: float, y: float, box: tuple[int, int], turn: int) -> tuple[float, float]:
    """A point of the page as it is read, in PDF user space."""
    ux, uy = {0: (x, y), 90: (H - y, x), 180: (W - x, H - y), 270: (y, W - x)}[turn]
    return ux + box[0], uy + box[1]


def _write(path: Path, pages: list[list[tuple[float, float, str, bool]]], boxes: list[tuple[int, int]], turn: int = 0,
           crop: bool = False, corner: bytes | None = None) -> Path:
    """Pages of (x, y, text, bookmarked) lines in 10 pt; `boxes`: each page box's lower-left corner; `corner`: that corner
    as it is written in the file."""
    objects = [b"", b"", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"]
    kids, marks = [], []
    a, b, c, d = {0: (1, 0, 0, 1), 90: (0, 1, -1, 0), 180: (-1, 0, 0, -1), 270: (0, -1, 1, 0)}[turn]
    for lines, box in zip(pages, boxes, strict=True):
        ops = []
        for x, y, text, marked in lines:
            ux, uy = _user(x, y, box, turn)
            ops.append(f"BT /F1 10 Tf {a} {b} {c} {d} {ux:g} {uy:g} Tm ({text}) Tj ET")
            if marked:
                marks.append((text, len(objects) + 2, *_user(x, y + 12, box, turn)))
        stream = "\n".join(ops).encode()
        objects.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream))
        w, h = (H, W) if turn in (90, 270) else (W, H)
        left, bottom = box
        cut = b" /CropBox [%d %d %d %d]" % (left + 40, bottom + 50, left + w - 20, bottom + h - 10) if crop else b""
        objects.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [%s %d %d]%s /Rotate %d /Resources << /Font << /F1 3 0 R >> >>"
                       b" /Contents %d 0 R >>" % (corner or b"%d %d" % box, left + w, bottom + h, cut, turn, len(objects)))
        kids.append(len(objects))
    outline = b""
    if marks:
        root = len(objects) + 1
        outline = b" /Outlines %d 0 R" % root
        objects.append(b"<< /First %d 0 R /Last %d 0 R /Count %d >>" % (root + 1, root + len(marks), len(marks)))
        for k, (text, page, x, y) in enumerate(marks, 1):
            links = (b" /Prev %d 0 R" % (root + k - 1) if k > 1 else b"") + (b" /Next %d 0 R" % (root + k + 1) if k < len(marks) else b"")
            objects.append(b"<< /Title (%s) /Parent %d 0 R /Dest [%d 0 R /XYZ %g %g 0]%s >>" % (text.encode(), root, page, x, y, links))
    objects[0] = b"<< /Type /Catalog /Pages 2 0 R%s >>" % outline
    objects[1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (b" ".join(b"%d 0 R" % k for k in kids), len(kids))
    out, offsets = bytearray(b"%PDF-1.5\n"), []
    for n, obj in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (n, obj)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    path.write_bytes(bytes(out))
    return path


def _equal_titles(which: int | None, pages: int = 3) -> list[list[tuple[float, float, str, bool]]]:
    """Three equal titles a page, set like the body, so that only a bookmark says which one is meant (`which`; None:
    each has its own). The titles stand 17 pt lower on each page than on the page before."""
    out = []
    for p in range(pages):
        lines, y = [], 700.0 - 17 * (p % 3)
        for k in range(3):
            lines.append((72, y, f"Notes of week {p + 1}", which in (None, k)))
            y -= 24
            for j in range(6):
                lines.append((72, y, BODY[(j + p + k) % 4], False))
                y -= 14
            y -= 30
        out.append(lines)
    return out


def _outputs(tree) -> dict:
    """Everything a caller reads, but the time and the heading boxes (compared apart: their last digit is rounded)."""
    tree_dict = json.loads(json.dumps(tree.to_dict(text=True, references=True)))
    tree_dict.pop("seconds", None)
    for sec in tree_dict["sections"]:
        sec.pop("heading_bbox")
    return {"tree": tree_dict, "chunks": [vars(c) for c in tree.chunks()], "markdown": tree.to_markdown(body=True)}


@pytest.mark.parametrize("turn", [0, 90, 180, 270])
@pytest.mark.parametrize("crop", [False, True])
def test_stored_places_are_those_of_the_page_at_zero_plus_the_box_corner(tmp_path, turn, crop):
    pages = _equal_titles(None, 1)
    zero = extract(_write(tmp_path / "zero.pdf", pages, [(0, 0)], turn, crop))
    for box in OFFSETS:
        ext = extract(_write(tmp_path / "moved.pdf", pages, [box], turn, crop))
        dx, dy = box[::-1] if turn in (90, 270) else box  # a turned page's places are the turned page's, so is its corner
        assert (ext.pages[0].origin_x, ext.pages[0].origin_y) == (dx, dy)
        assert [ln.text for ln in ext.lines] == [ln.text for ln in zero.lines]
        for ln, at_zero in zip(ext.lines, zero.lines, strict=True):
            assert (ln.x0 - dx, ln.x1 - dx) == pytest.approx((at_zero.x0, at_zero.x1), abs=0.011)
            assert (ln.y0 - dy, ln.y1 - dy) == pytest.approx((at_zero.y0, at_zero.y1), abs=0.011)


@pytest.mark.parametrize("box", [(0, 0), *OFFSETS])
def test_a_line_is_stored_where_it_is_printed(tmp_path, box):
    """Against the places written into the PDF, not against another extraction."""
    pages = _equal_titles(None, 1)
    lines = extract(_write(tmp_path / "a.pdf", pages, [box])).lines
    for ln, (x, y, text, _marked) in zip(lines, pages[0], strict=True):
        assert ln.text == text
        assert ln.x0 == pytest.approx(x + box[0], abs=0.05)
        assert ln.y0 <= y + box[1] <= ln.y1


@pytest.mark.parametrize("box", [(0, 0), *OFFSETS])
@pytest.mark.parametrize("which", [None, 0, 1, 2])
def test_a_bookmark_lands_on_its_own_one_of_three_equal_titles(tmp_path, box, which):
    tree = section(_write(tmp_path / "a.pdf", _equal_titles(which), [box] * 3), "free", settings=IN_PROCESS)
    own = [21 * p + 7 * k for p in range(3) for k in range(3) if which in (None, k)]
    assert [a.line for a in anchor_bookmarks(tree.extraction)] == own
    assert [s["first_line"] for s in tree.resolved if "front_matter" not in s["flags"]] == own


@pytest.mark.parametrize("boxes", [*([box] * 3 for box in OFFSETS), [(0, 0), (60, 50), (-40, 301)]])
def test_the_tree_and_the_chunks_are_those_of_the_page_at_zero(tmp_path, boxes):
    pages = _equal_titles(1)
    zero = section(_write(tmp_path / "zero.pdf", pages, [(0, 0)] * 3), "free", settings=IN_PROCESS)
    moved = section(_write(tmp_path / "moved.pdf", pages, boxes), "free", settings=IN_PROCESS)
    assert _outputs(moved) == _outputs(zero)
    for a, b in zip(moved.to_dict()["sections"], zero.to_dict()["sections"], strict=True):
        assert a["heading_bbox"] == pytest.approx(b["heading_bbox"], abs=0.011)


def test_a_repeated_line_is_found_on_pages_whose_boxes_differ(tmp_path):
    """The same words at the same place of every page as it is read, outside the margins."""
    pages = [[(72, 200, "Yard book", False), *lines] for lines in _equal_titles(0, 4)]
    ext = extract(_write(tmp_path / "a.pdf", pages, [(0, 0), (0, 50), (0, 100), (0, -30)]))
    heads = {ln.i for ln in ext.lines if ln.text == "Yard book"}
    assert len(heads) == 4
    assert heads <= furniture_of(ext)
    assert _non_margin_furniture(ext, heads) == heads


def test_page_workers_store_the_same_places(tmp_path):
    n = PARALLEL_MIN_PAGES
    pdf = _write(tmp_path / "a.pdf", _equal_titles(1, n), [(7 * k - 90, 13 * k - 200) for k in range(n)])
    files = []
    for workers in (1, 2):
        tree = section(pdf, "free", page_workers=workers)
        tree.extraction.save(tmp_path / "saved.json")
        files.append((tmp_path / "saved.json").read_bytes())
    assert files[0] == files[1]
    assert [p.origin_y for p in tree.extraction.pages] == [13 * k - 200 for k in range(n)]


def test_a_height_of_minus_zero_is_stored_as_zero(tmp_path):
    extract(_write(tmp_path / "a.pdf", _equal_titles(0, 1), [(0, 0)], corner=b"0 -0.0")).save(tmp_path / "saved.json")
    assert '"origin_x":0.0,"origin_y":0.0' in (tmp_path / "saved.json").read_text()


def test_the_saved_file_says_that_its_heights_are_the_new_ones(tmp_path):
    """The text did not change with them, so character offsets from version 9 still hold."""
    extract(_write(tmp_path / "a.pdf", _equal_titles(0, 1), [(0, 50)])).save(tmp_path / "saved.json")
    assert json.loads((tmp_path / "saved.json").read_text())["version"] == EXTRACTOR_VERSION == 10
    assert TEXT_COMPATIBLE_SINCE == 9


def test_a_height_on_the_edge_of_two_bands_is_in_the_same_one_wherever_the_box_starts():
    """114.0 is as near to one 12 pt band as to the next. Taking 14.01 off 128.01 leaves a little less than 114."""
    corners = [0.0, 14.01, 0.0, 14.01]
    assert 128.01 - 14.01 < 114
    pages = [Page(n, W, H, 0.0, y, 0, True) for n, y in enumerate(corners, 1)]
    lines = [Line(k, k + 1, "Yard book", 72.0, round(114 + y, 2), 120.0, round(124 + y, 2), 10.0, False, 10 * k,
                  10 * k + 9) for k, y in enumerate(corners)]
    ext = Extraction(pages, lines, "\n".join(ln.text for ln in lines))
    assert furniture_of(ext) == _non_margin_furniture(ext, set(range(4))) == set(range(4))


@pytest.mark.parametrize(("corner", "at_zero", "stored"), [(0.004, 113.99, 114.0), (13.337, 114.0, 127.33), (-7.2149, 114.0, 106.78)])
def test_a_repeated_line_is_found_on_a_page_whose_box_starts_between_two_hundredths(corner, at_zero, stored):
    """The line stands at one height above the foot of every page (113.9925, or 113.9955), at the edge of a 12 pt band (114). It is
    stored to 0.01 with the corner added, so taking the corner off again gives the hundredth on the other side of the edge."""
    corners = [0.0, corner, 0.0, corner]
    pages = [Page(n, W, H, 0.0, y, 0, True) for n, y in enumerate(corners, 1)]
    lines = [Line(k, k + 1, "Yard book", 72.0, y0, 120.0, y0 + 10, 10.0, False, 10 * k, 10 * k + 9)
             for k, y0 in enumerate([at_zero, stored, at_zero, stored])]
    ext = Extraction(pages, lines, "\n".join(ln.text for ln in lines))
    assert furniture_of(ext) == _non_margin_furniture(ext, set(range(4))) == set(range(4))


def test_a_height_is_in_one_band_but_on_the_edge_of_two_of_a_box_with_more_than_two_decimals():
    from section_anything.structure import height_bands

    assert height_bands(113.99, 0.0) == {9} and height_bands(114.0, 0.0) == {10}
    assert height_bands(128.0, 14.01) == {9} and height_bands(128.01, 14.01) == {10}  # 113.99 and 114.00
    assert height_bands(114.0, 0.004) == {9, 10}  # 113.996: 113.99 or 114.00
    assert height_bands(113.99, 0.004) == {9} and height_bands(114.02, 0.004) == {10}


def _saved(path: Path, tmp_path: Path, version: object, boxes: list[tuple[int, int]]) -> Path:
    """A saved extraction as a file of `version`; None: without one, as the first files were."""
    extract(_write(tmp_path / "a.pdf", _equal_titles(0, len(boxes)), boxes)).save(path)
    raw = json.loads(path.read_text())
    raw["version"] = version
    if version is None:
        del raw["version"]
    path.write_text(json.dumps(raw, separators=(",", ":")))
    return path


@pytest.mark.parametrize("version", [9, 4, None])
def test_an_old_saved_file_with_a_moved_box_loads_as_it_is_with_a_warning(tmp_path, caplog, version):
    path = _saved(tmp_path / "old.json", tmp_path, version, [(0, 0), (0, 50), (60, -30)])
    with caplog.at_level(logging.WARNING):
        ext = Extraction.load(path)
    (record,) = caplog.records
    assert record.levelname == "WARNING" and record.name == "section_anything.extract"
    message = record.getMessage()
    assert "old.json" in message and f"version {version or 1} has wrong heights" in message and "2 of 3 pages" in message
    assert "extract the PDF again" in message
    assert [p.origin_y for p in ext.pages] == [0, 50, -30] and ext.version == (version or 1)  # nothing is repaired
    if version is not None:
        ext.save(tmp_path / "again.json")
        assert (tmp_path / "again.json").read_bytes() == path.read_bytes()


@pytest.mark.parametrize(("version", "boxes"), [(10, [(0, 50)]), (9, [(0, 0), (60, 0)]), (11, [(0, 50)]), ("9", [(0, 50)])],
                         ids=["this version", "boxes at height zero", "a later version", "a version that is no number"])
def test_no_other_saved_file_gives_a_warning(tmp_path, caplog, version, boxes):
    path = _saved(tmp_path / "a.json", tmp_path, version, boxes)
    with caplog.at_level(logging.WARNING):
        assert Extraction.load(path).version == version
    assert not caplog.records
