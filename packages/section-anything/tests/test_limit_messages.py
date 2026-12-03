"""Every safety limit's error says it is one and how to raise it, with a value that would fit."""

from __future__ import annotations

import sys

import pytest

import section_anything
import section_anything.isolate as isolate
from section_anything import CostCapExceeded, ExtractionTimeout, PdfTooLarge, Settings, extract_pdf
from section_anything.cli import build_parser, main
from section_anything.errors import later_limits, limit_hint
from section_anything.extract import chars_needed


def test_hint_names_the_flag_the_python_setting_and_the_variable():
    assert limit_hint("SECTIONANY_MAX_PAGES", 900, flag="--max-pages", python="max_pages=900") == (
        "(a safety limit; to allow more, use --max-pages 900, max_pages=900 in Python, or SECTIONANY_MAX_PAGES=900)"
    )
    assert limit_hint("SECTIONANY_MAX_MB", 3) == "(a safety limit; to allow more, use SECTIONANY_MAX_MB=3)"


def test_page_limit_suggests_the_page_count(three_page_pdf):
    with pytest.raises(PdfTooLarge) as err:
        extract_pdf(three_page_pdf, settings=Settings(max_pages=2))
    assert "safety limit" in str(err.value)
    assert "--max-pages 3, max_pages=3 in Python, or SECTIONANY_MAX_PAGES=3" in str(err.value)


def test_size_limit_suggests_the_file_size(three_page_pdf):
    with pytest.raises(PdfTooLarge, match=r"--max-mb 1, max_mb=1 in Python, or SECTIONANY_MAX_MB=1\)"):
        extract_pdf(three_page_pdf, settings=Settings(max_mb=0.0001))


def test_each_refusal_names_the_limits_checked_after_it(three_page_pdf):
    """Size, pages, characters, time: one refusal tells the user about the ones still to come."""
    def refusal(**limits) -> str:
        with pytest.raises(PdfTooLarge) as err:
            extract_pdf(three_page_pdf, settings=Settings(**limits))
        return str(err.value)

    size, pages, chars = refusal(max_mb=0.0001), refusal(max_pages=2), refusal(max_chars=50)
    after = "usually needs the limits checked after this one raised too: "
    assert after + "--max-pages (pages), --max-chars (characters of text) and --timeout (seconds of extraction)" in size
    assert "in Python max_pages, max_chars and extract_timeout" in size
    assert "SECTIONANY_MAX_PAGES, SECTIONANY_MAX_CHARS and SECTIONANY_EXTRACT_TIMEOUT_SECONDS." in size
    assert after + "--max-chars (characters of text) and --timeout (seconds of extraction)" in pages
    assert "--max-pages (" not in pages and "--max-mb" not in pages  # only what is still to come
    assert "--max-chars 1000000, max_chars=1000000 in Python, or SECTIONANY_MAX_CHARS=1000000)" in chars
    assert "usually needs the limit checked after this one raised too: --timeout (seconds of extraction)" in chars
    assert later_limits() == ""


def test_the_size_limit_is_checked_before_the_file_is_opened(tmp_path, monkeypatch):
    """A file over the size limit is refused on its size alone: it need not even be a PDF."""
    big = tmp_path / "big.pdf"
    big.write_bytes(b"not a PDF at all " * 100)
    monkeypatch.setattr(isolate, "count_pages", lambda path: pytest.fail("the file was opened"))
    with pytest.raises(PdfTooLarge, match="--max-mb 1"):
        extract_pdf(big, settings=Settings(max_mb=0.001))


def test_command_line_flags_set_the_size_and_character_limits(three_page_pdf, capsys):
    assert main([str(three_page_pdf), "--max-mb", "0.0001"]) == 4
    assert "the limit is 0.0001 MB" in capsys.readouterr().err
    assert main([str(three_page_pdf), "--max-chars", "50"]) == 4
    assert "more than 50 characters of text" in capsys.readouterr().err
    assert main([str(three_page_pdf), "--max-mb", "5", "--max-pages", "9", "--max-chars", "90000", "--timeout", "60", "-q"]) == 0
    capsys.readouterr()
    assert main([str(three_page_pdf), "--max-mb", "0"]) == 2  # not a valid setting


def test_help_lists_the_four_limits_with_their_defaults():
    text = " ".join(build_parser().format_help().split())
    for flag in ("--max-mb MB", "--max-pages N", "--max-chars N", "--timeout SECONDS"):
        assert flag in text
    assert "(default 100)" in text and "(default 500)" in text and "(default 5,000,000)" in text and "(default 120)" in text


def test_python_arguments_set_the_size_and_character_limits(three_page_pdf):
    with pytest.raises(PdfTooLarge, match="MB; the limit is 0.0001 MB"):
        section_anything.section(three_page_pdf, max_mb=0.0001)
    with pytest.raises(PdfTooLarge, match="more than 50 characters"):
        section_anything.section(three_page_pdf, max_chars=50)
    assert section_anything.section(three_page_pdf, max_mb=5, max_chars=90000).pages == 3


@pytest.mark.parametrize("isolated", [True, False])
def test_text_limit_suggests_a_cap_for_the_whole_text(three_page_pdf, isolated):
    with pytest.raises(PdfTooLarge, match="SECTIONANY_MAX_CHARS=1000000"):
        extract_pdf(three_page_pdf, settings=Settings(max_chars=50, isolate_extraction=isolated))


def test_text_estimate_scales_with_the_pages_left():
    assert chars_needed(3_000_000, 1000, 5000) == 17_000_000  # 15M with a 10% margin, rounded up
    assert chars_needed(10, 0, 3) == 1_000_000


def test_timeout_suggests_a_longer_limit(paper_pdf, monkeypatch):
    monkeypatch.setattr(isolate, "_worker_argv", lambda: [sys.executable, "-c", "import time; time.sleep(60)"])
    with pytest.raises(ExtractionTimeout, match="--timeout 60, extract_timeout=60 in Python"):
        extract_pdf(paper_pdf, settings=Settings(extract_timeout_seconds=1))
    assert isolate._timeout_needed(120, 100, 5000) == 7500  # the pace so far, with a 25% margin


def test_cost_cap_suggests_the_estimate(paper_pdf):
    with pytest.raises(CostCapExceeded) as err:
        section_anything.section(paper_pdf, "standard", api_key="sk-test", max_usd=0.000001, over_budget="fail")
    assert "per-document cap (a safety limit; to allow more, use --max-usd " in str(err.value)
    assert "SECTIONANY_MAX_USD_PER_DOC=" in str(err.value)


def test_mcp_server_points_to_its_environment():
    pytest.importorskip("mcp")
    from section_anything.mcp_server import _server_hint

    assert "set the SECTIONANY_ variable in its environment" in _server_hint(PdfTooLarge("PDF has 9 pages; the limit is 5 (a safety limit; ...)"))
    assert _server_hint(PdfTooLarge("no pages")) == ""
