"""Pages of one PDF read by several worker processes (`page_workers`): the joined extraction and the tree are
the ones a single worker gives."""

from __future__ import annotations

import hashlib
import json
import logging
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from section_anything import ExtractionFailed, ExtractionTimeout, Settings, isolate, section
from section_anything.batch import _Batch, _page_workers_in_budget, section_many
from section_anything.cli import build_parser, main
from section_anything.errors import PdfError, PdfTooLarge
from section_anything.extract import PARALLEL_MIN_PAGES, PartError, extract_part, join_parts, page_parts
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


# Page counts that differ, errors in a worker, limits and stops, batches and the command line


def test_a_part_that_finds_another_page_count_stops_before_its_first_page(tmp_path):
    pdf = long_pdf(tmp_path / "long.pdf", pages=40)
    data, exc, page = extract_part(pdf, [1, 2, 3], first=True, total=39)  # pdfminer finds one page more
    assert exc is None and page == 0 and data["mismatch"] and data["lines"] == []
    data, exc, page = extract_part(pdf, [33, 40, 41], total=41)  # a page of this part is missing
    assert exc is None and page == 0 and data["mismatch"] and data["lines"] == []
    data, exc, page = extract_part(pdf, [1, 2], first=True, total=40)
    assert exc is None and "mismatch" not in data and len(data["pages"]) == 2


@pytest.mark.parametrize("counted", [39, 41])
def test_page_counts_that_differ_are_read_by_one_worker(tmp_path, monkeypatch, counted):
    """A split made from a page count pdfminer does not share would lose or miss pages: the PDF is read by one
    worker instead, and the extraction is the one a single worker gives."""
    pdf = long_pdf(tmp_path / "long.pdf", pages=40).resolve()
    one = extract_pdf(pdf)
    single = []
    real = isolate._extract_in_worker
    monkeypatch.setattr(isolate, "_extract_in_worker", lambda *a, **k: single.append(1) or real(*a, **k))
    got = isolate._extract_in_workers(pdf, Settings(page_workers=4), None, None, page_parts(counted, 4), counted)
    assert single == [1]
    assert _saved(one, tmp_path, "one.json") == _saved(got, tmp_path, "got.json")


def test_a_damaged_page_gives_the_same_error_with_four_workers(tmp_path):
    pdf = long_pdf(tmp_path / "long.pdf", pages=40)
    raw = pdf.read_bytes()
    box = b"/MediaBox [0 0 612 792]"
    at = -1
    for _ in range(30):  # page 30's box, which a later part reads
        at = raw.index(box, at + 1)
    pdf.write_bytes(raw[:at] + b"/MediaBox [0 0 /a1 792]" + raw[at + len(box):])
    with pytest.raises(ExtractionFailed) as one:
        extract_pdf(pdf)
    with pytest.raises(ExtractionFailed) as four:
        extract_pdf(pdf, settings=Settings(page_workers=4))
    assert str(one.value) == str(four.value)


# The real worker, with made-up errors on pages 20 and 30: one worker stops on page 20 first.
FAILING_WORKER = """
import sys
import section_anything.extract as e
real = e._page_text_lines
def lines(page, *args):
    if page.page_number == 20:
        raise ValueError("made up")
    if page.page_number == 30:
        raise KeyError("made up")
    return real(page, *args)
e._page_text_lines = lines
from section_anything._worker import main
sys.exit(main(sys.argv[1:]))
"""


def test_a_worker_error_is_the_first_one_worker_meets(tmp_path, monkeypatch):
    pdf = long_pdf(tmp_path / "long.pdf", pages=40)
    monkeypatch.setattr(isolate, "_worker_argv", lambda: [sys.executable, "-c", FAILING_WORKER])
    with pytest.raises(ExtractionFailed, match=r"\(ValueError\)") as one:
        extract_pdf(pdf)
    with pytest.raises(ExtractionFailed) as four:
        extract_pdf(pdf, settings=Settings(page_workers=4))
    assert str(one.value) == str(four.value)


def _spawned(monkeypatch) -> list[subprocess.Popen]:
    spawned: list[subprocess.Popen] = []
    real = subprocess.Popen

    def popen(*args, **kwargs):
        proc = real(*args, **kwargs)
        spawned.append(proc)
        return proc

    monkeypatch.setattr(isolate.subprocess, "Popen", popen)
    monkeypatch.setattr(isolate, "_worker_argv", lambda: [sys.executable, "-c", "import time; time.sleep(60)"])
    return spawned


def test_the_time_limit_stops_every_worker(tmp_path, monkeypatch):
    pdf = long_pdf(tmp_path / "long.pdf", pages=40)
    spawned = _spawned(monkeypatch)
    t0 = time.monotonic()
    with pytest.raises(ExtractionTimeout, match="longer than 1 s"):
        extract_pdf(pdf, settings=Settings(page_workers=4, extract_timeout_seconds=1))
    assert time.monotonic() - t0 < 15
    assert len(spawned) == 4 and all(proc.poll() is not None for proc in spawned)


def test_a_stop_kills_every_worker(tmp_path, monkeypatch):
    pdf = long_pdf(tmp_path / "long.pdf", pages=40)
    spawned = _spawned(monkeypatch)
    stop = threading.Event()
    threading.Timer(0.2, stop.set).start()
    with pytest.raises(isolate.ExtractionStopped):
        extract_pdf(pdf, settings=Settings(page_workers=4), stop=stop)
    assert len(spawned) == 4 and all(proc.poll() is not None for proc in spawned)


def test_a_crashed_worker_is_reported_as_with_one(tmp_path, monkeypatch):
    pdf = long_pdf(tmp_path / "long.pdf", pages=40)
    monkeypatch.setattr(isolate, "_worker_argv", lambda: [sys.executable, "-c", "raise SystemExit(9)"])
    with pytest.raises(ExtractionFailed, match="exit code 9") as one:
        extract_pdf(pdf)
    with pytest.raises(ExtractionFailed) as four:
        extract_pdf(pdf, settings=Settings(page_workers=4))
    assert str(one.value) == str(four.value)


def test_bytes_are_split_too(tmp_path):
    pdf = long_pdf(tmp_path / "long.pdf")
    one = extract_pdf(pdf)
    four = extract_pdf(pdf.read_bytes(), settings=Settings(page_workers=4))
    assert _saved(one, tmp_path, "one.json") == _saved(four, tmp_path, "four.json")


@pytest.mark.parametrize(("extract_limit", "asked", "allowed"), [
    (1, 4, 4), (2, 4, 2), (2, 2, 2), (3, 2, 1), (4, 4, 1), (4, 1, 1),
])
def test_a_batch_runs_at_most_four_extraction_workers(extract_limit, asked, allowed, caplog):
    batch = _Batch(["a.pdf"], "free", None, "record", None, {"page_workers": asked})
    with caplog.at_level(logging.WARNING, logger="section_anything.batch"):
        _page_workers_in_budget(batch, extract_limit)
    assert batch.kwargs["page_workers"] == allowed
    assert extract_limit * batch.kwargs["page_workers"] <= 4 or extract_limit == 1
    said = [r.getMessage() for r in caplog.records if r.name == "section_anything.batch"]
    assert len(said) == (asked != allowed)
    if said:
        assert f"page_workers={asked}" in said[0] and f"extract_workers={extract_limit}" in said[0]


def test_a_batch_lowers_page_workers_from_the_settings_too():
    batch = _Batch(["a.pdf"], "free", None, "record", None, {"settings": Settings(page_workers=4)})
    _page_workers_in_budget(batch, 2)
    assert batch.kwargs["page_workers"] == 2


def test_section_many_with_extract_workers_splits_each_pdf_into_fewer_parts(tmp_path, monkeypatch):
    pdfs = [long_pdf(tmp_path / f"long{k}.pdf") for k in range(2)]
    seen: list[tuple[int, int]] = []
    real = isolate._extract_in_workers

    def spy(src, s, on_page, stop, parts, pages):
        seen.append((s.page_workers, len(parts)))
        return real(src, s, on_page, stop, parts, pages)

    monkeypatch.setattr(isolate, "_extract_in_workers", spy)
    results = list(section_many(pdfs, "free", workers=2, extract_workers=2, page_workers=4))
    assert all(r.ok for r in results)
    assert seen == [(2, 2), (2, 2)]
    alone = section(pdfs[0], "free").to_dict(text=False)
    got = results[0].tree.to_dict(text=False)
    alone.pop("seconds")
    got.pop("seconds")
    assert got == alone


def test_cli_page_workers(tmp_path, monkeypatch, capsys):
    assert build_parser().parse_args(["a.pdf", "--page-workers", "3"]).page_workers == 3
    assert build_parser().parse_args(["a.pdf"]).page_workers is None
    pdf = long_pdf(tmp_path / "long.pdf")
    seen: list[int] = []
    real = isolate._extract_in_workers
    monkeypatch.setattr(isolate, "_extract_in_workers",
                        lambda src, s, *rest: seen.append(s.page_workers) or real(src, s, *rest))
    assert main([str(pdf), "--format", "json", "-q"]) == 0
    one = capsys.readouterr().out
    assert main([str(pdf), "--format", "json", "-q", "--page-workers", "4"]) == 0
    four = capsys.readouterr().out
    assert seen == [4]
    one_tree, four_tree = json.loads(one), json.loads(four)
    one_tree.pop("seconds")
    four_tree.pop("seconds")
    assert one_tree == four_tree
    assert main([str(pdf), "--page-workers", "5"]) == 2
    assert "page_workers" in capsys.readouterr().err
