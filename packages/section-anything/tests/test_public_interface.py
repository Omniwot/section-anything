"""The public interface added toward 1.0: `Usage` and `usage=`. Each addition keeps the old way working and gives the
same result. Hand-made PDFs and fake models: no network."""

from __future__ import annotations

import pytest
from conftest import body, write_pdf
from test_modes import _fake

import section_anything
import section_anything.guidance as g
import section_anything.llm as llm
from section_anything import ConfigError, Usage


def _same(a: section_anything.SectionTree, b: section_anything.SectionTree) -> None:
    """Two trees with the same output, the run's time left out."""
    da, db = a.to_dict(text=True), b.to_dict(text=True)
    da.pop("seconds"), db.pop("seconds")
    assert da == db
    assert a.to_markdown(body=True) == b.to_markdown(body=True)


# ── Usage and usage= ──


def test_usage_is_exported():
    assert "Usage" in section_anything.__all__
    assert section_anything.Usage is llm.Usage


def test_usage_counts_the_run_and_feeds_the_sink(paper_pdf, monkeypatch):
    _fake(monkeypatch)
    records: list[dict] = []

    async def sink(record: dict) -> None:
        records.append(record)

    usage = Usage(sink=sink)
    tree = section_anything.section(paper_pdf, "quick", api_key="sk-test", usage=usage)
    assert usage.calls == tree.usage["calls"] == 1 == len(records)
    assert records[0]["model"] == "gpt-6-luna" and records[0]["status"] == "ok"
    assert {"step", "cost_usd", "input_tokens", "output_tokens"} <= set(records[0])  # the keys the README names
    assert usage.summary() == tree.usage
    assert round(usage.cost_usd, 4) == tree.cost_usd


def test_usage_and_private_usage_give_the_same_tree(paper_pdf, monkeypatch):
    _fake(monkeypatch)
    old, new = Usage(), Usage()
    a = section_anything.section(paper_pdf, "quick", api_key="sk-test", _usage=old)
    b = section_anything.section(paper_pdf, "quick", api_key="sk-test", usage=new)
    c = section_anything.section(paper_pdf, "quick", api_key="sk-test")
    _same(a, b)
    _same(a, c)
    assert old.summary() == new.summary()


def test_usage_same_object_twice_is_allowed(paper_pdf, monkeypatch):
    _fake(monkeypatch)
    usage = Usage()
    section_anything.section(paper_pdf, "quick", api_key="sk-test", usage=usage, _usage=usage)
    assert usage.calls == 1


def test_usage_refusals(paper_pdf):
    with pytest.raises(ConfigError, match="not both"):
        section_anything.section(paper_pdf, usage=Usage(), _usage=Usage())
    with pytest.raises(ConfigError, match="must be a section_anything.Usage"):
        section_anything.section(paper_pdf, usage={"calls": 0})
    with pytest.raises(ConfigError, match="usage= counts one run"):
        list(section_anything.section_many([paper_pdf], usage=Usage()))


def test_usage_none_is_the_default(paper_pdf):
    _same(section_anything.section(paper_pdf, usage=None), section_anything.section(paper_pdf))


def test_write_guidance_takes_usage(tmp_path, monkeypatch):
    calls: list[dict] = []

    async def fake(**kw):
        calls.append(kw)
        return g.Sheet(sheet="- Numbered lines are level 1.")

    monkeypatch.setattr(g, "structured", fake)
    samples = [write_pdf(tmp_path / f"{n}.pdf", [[("1 Part one", 14, True), *body(4)]]) for n in "ab"]
    usage = Usage()
    new = section_anything.write_guidance(samples, api_key="sk-test", usage=usage)
    assert calls[-1]["usage"] is usage
    old = section_anything.write_guidance(samples, api_key="sk-test", _usage=Usage())
    assert new == old
    with pytest.raises(ConfigError, match="not both"):
        section_anything.write_guidance(samples, api_key="sk-test", usage=Usage(), _usage=Usage())


# ── consistent names, kept beside the old ones ──

ALIASES = [("SECTIONANY_MAX_USD_PER_DOC", "SECTIONANY_MAX_USD", "max_usd_per_doc", "1.5", 1.5),
           ("SECTIONANY_EXTRACT_TIMEOUT_SECONDS", "SECTIONANY_EXTRACT_TIMEOUT", "extract_timeout_seconds", "45", 45.0)]


# conftest's autouse fixture starts every test with no SECTIONANY_* variable set.


@pytest.mark.parametrize(("long", "short", "field", "raw", "value"), ALIASES)
def test_env_alias_sets_the_same_field(monkeypatch, long, short, field, raw, value):
    monkeypatch.setenv(long, raw)
    old = section_anything.Settings()
    monkeypatch.delenv(long)
    monkeypatch.setenv(short, raw)
    new = section_anything.Settings()
    assert getattr(old, field) == getattr(new, field) == value
    assert old.model_dump() == new.model_dump()
    monkeypatch.delenv(short)
    monkeypatch.setenv(short.lower(), raw)  # any case, as the long names
    assert getattr(section_anything.Settings(), field) == value


@pytest.mark.parametrize(("long", "short", "field", "raw", "value"), ALIASES)
def test_env_long_name_wins(monkeypatch, caplog, long, short, field, raw, value):
    import section_anything.config as config

    monkeypatch.setattr(config, "_ALIAS_WARNED", set(), raising=False)  # a fresh process
    monkeypatch.setenv(long, raw)
    for same in (raw, f" {raw}.000 " if "." not in raw else f"{raw}00"):  # the same value, written differently
        monkeypatch.setenv(short, same)
        with caplog.at_level("WARNING"):
            assert getattr(section_anything.Settings(), field) == value
        assert not caplog.records  # nothing to say
    monkeypatch.setenv(short, "7")
    with caplog.at_level("WARNING"):
        for _ in range(3):  # Settings() is made for every document: the warning comes once per process
            assert getattr(section_anything.Settings(), field) == value
    assert [r.getMessage() for r in caplog.records] == [f"{short} and {long} are both set, to different values: "
                                                       f"{long} is used"]


@pytest.mark.parametrize(("long", "short", "field", "raw", "value"), ALIASES)
def test_env_alias_loses_to_arguments_and_is_checked(monkeypatch, long, short, field, raw, value):
    monkeypatch.setenv(short, raw)
    assert getattr(section_anything.Settings(**{field: 2.0}), field) == 2.0
    assert getattr(section_anything.Settings().with_overrides(**{field: 3.0}), field) == 3.0
    monkeypatch.setenv(short, "-1")
    with pytest.raises(ValueError):
        section_anything.Settings()
    monkeypatch.delenv(short)
    monkeypatch.setenv(long, "-1")
    with pytest.raises(ValueError):  # the same refusal as the long name gives
        section_anything.Settings()


def test_unset_aliases_add_nothing(monkeypatch):
    from section_anything.config import _EnvAliases

    assert _EnvAliases(section_anything.Settings)() == {}
    monkeypatch.setenv("SECTIONANY_MAX_USD_PER_DOC", "1.5")  # only the long name: the aliases add nothing
    assert _EnvAliases(section_anything.Settings)() == {}


@pytest.mark.parametrize(("long", "short", "field", "raw", "value"), ALIASES)
@pytest.mark.parametrize("empty", ["", "  "])
def test_empty_env_alias_is_unset(monkeypatch, long, short, field, raw, value, empty):
    """0.1.22 ignored these names; set but empty, they still change nothing (no refusal, no warning)."""
    default = getattr(section_anything.Settings(), field)
    monkeypatch.setenv(short, empty)
    assert getattr(section_anything.Settings(), field) == default
    monkeypatch.setenv(long, raw)
    assert getattr(section_anything.Settings(), field) == value


def test_env_alias_follows_the_subclass_prefix(monkeypatch):
    """A `Settings` subclass with its own prefix reads the shorter names with that prefix, never SECTIONANY_*."""
    from pydantic_settings import SettingsConfigDict

    class Mine(section_anything.Settings):
        model_config = SettingsConfigDict(env_prefix="MYAPP_", env_file=None, extra="forbid", validate_default=True)

    monkeypatch.setenv("SECTIONANY_MAX_USD", "3")
    monkeypatch.setenv("SECTIONANY_EXTRACT_TIMEOUT", "30")
    assert Mine().max_usd_per_doc == 0.5 and Mine().extract_timeout_seconds == 120.0  # the defaults
    monkeypatch.setenv("MYAPP_MAX_USD", "2")
    monkeypatch.setenv("MYAPP_EXTRACT_TIMEOUT", "40")
    assert Mine().max_usd_per_doc == 2.0 and Mine().extract_timeout_seconds == 40.0
    monkeypatch.setenv("MYAPP_MAX_USD_PER_DOC", "1")
    assert Mine().max_usd_per_doc == 1.0  # its long name wins, as for the library's own prefix


def test_env_alias_not_read_from_an_env_file(tmp_path, monkeypatch):
    """Documented: the shorter names come from the process environment only."""
    from pydantic_settings import SettingsConfigDict

    path = tmp_path / "settings.env"
    path.write_text("SECTIONANY_MAX_USD_PER_DOC=0.75\nSECTIONANY_MAX_USD=3\nSECTIONANY_EXTRACT_TIMEOUT=30\n")

    class FromFile(section_anything.Settings):
        model_config = SettingsConfigDict(env_prefix="SECTIONANY_", env_file=path, extra="ignore",
                                          validate_default=True)

    got = FromFile()
    assert got.max_usd_per_doc == 0.75 and got.extract_timeout_seconds == 120.0


def test_env_alias_reaches_the_run(paper_pdf, monkeypatch):
    """The shorter names set the settings a run uses: the model call sees them, and a cap set this way is applied."""
    fake = _fake(monkeypatch)
    monkeypatch.setenv("SECTIONANY_MAX_USD", "0.3")
    monkeypatch.setenv("SECTIONANY_EXTRACT_TIMEOUT", "45")
    tree = section_anything.section(paper_pdf, "quick", api_key="sk-test")
    assert tree.mode == "quick" and fake.settings_seen.max_usd_per_doc == 0.3
    assert fake.settings_seen.extract_timeout_seconds == 45.0
    monkeypatch.setenv("SECTIONANY_MAX_USD", "0.00001")  # below one quick call: the run is downgraded
    tree = section_anything.section(paper_pdf, "quick", api_key="sk-test")
    assert tree.mode == "free" and tree.downgraded == ["quick: estimated $0.00, over the $0.00 per-document cap"]


def test_cli_extract_timeout_is_timeout(paper_pdf, capsys):
    from section_anything.cli import _options, build_parser, main

    old = _options(build_parser().parse_args([str(paper_pdf), "--timeout", "33"]))
    new = _options(build_parser().parse_args([str(paper_pdf), "--extract-timeout", "33"]))
    assert old == new and old["extract_timeout"] == 33.0
    assert main([str(paper_pdf), "--format", "json", "--body", "-q", "--timeout", "60"]) == 0
    a = capsys.readouterr().out
    assert main([str(paper_pdf), "--format", "json", "--body", "-q", "--extract-timeout", "60"]) == 0
    b = capsys.readouterr().out

    def drop_time(out: str) -> dict:
        import json

        data = json.loads(out)
        data.pop("seconds")
        return data

    assert drop_time(a) == drop_time(b)
    assert main([str(paper_pdf), "--extract-timeout", "0"]) == 2  # refused like --timeout 0
    assert main([str(paper_pdf), "--timeout", "0"]) == 2


@pytest.mark.parametrize("flag", ["--extract", "--extract=", "--e", "--extract-", "--extract-w"])
def test_cli_shortened_flags_mean_what_they_meant(flag):
    """The new --extract-timeout takes no shortened form: every shortened flag that 0.1.22 accepted means the same."""
    from section_anything.cli import build_parser

    argv = ["a.pdf", flag + "2"] if flag.endswith("=") else ["a.pdf", flag, "2"]
    args = build_parser().parse_args(argv)
    assert args.extract_workers == 2 and args.timeout is None


def test_cli_extract_timeout_is_not_shortened(capsys):
    from section_anything.cli import build_parser

    assert build_parser().parse_args(["a.pdf", "--extract-timeout=6"]).timeout == 6.0  # the full name, either form
    with pytest.raises(SystemExit):
        build_parser().parse_args(["a.pdf", "--extract-t", "8"])  # refused, as in 0.1.22
    assert "unrecognized arguments: --extract-t 8" in capsys.readouterr().err


def test_summary_section_count(paper_pdf):
    tree = section_anything.section(paper_pdf)
    s = tree.summary()
    assert s["section_count"] == s["sections"] == len(tree.sections) == 5
    d = tree.to_dict()
    assert "section_count" not in d and d["sections"] == tree.sections
    assert list(d)[:6] == ["section_anything", "mode", "model", "pages", "sections", "flagged"]  # order as before


def test_to_dict_with_a_summary_without_section_count(paper_pdf):
    """`to_dict()` removes the key only when it is there: a subclass whose summary() predates it still works."""

    class Older(section_anything.SectionTree):
        def summary(self) -> dict:
            out = super().summary()
            del out["section_count"]
            return out

    tree = section_anything.section(paper_pdf)
    older = Older(sections=tree.sections, mode=tree.mode, model=tree.model, pages=tree.pages, usage=tree.usage,
                  seconds=tree.seconds)
    assert older.to_dict() == tree.to_dict()
    assert "section_count" not in older.to_dict()


# ── saved extractions: a newer file with keys this version does not know still loads ──


def _hand_made() -> section_anything.Extraction:
    from section_anything.extract import Line, OutlineItem, Page

    texts = ["1 Opening", "Some plain words here.", "2 Closing"]
    lines, cursor = [], 0
    for i, text in enumerate(texts):
        lines.append(Line(i=i, page=1 + i // 2, text=text, x0=72.0, y0=700.0 - 20 * i, x1=300.0, y1=712.0 - 20 * i,
                          size=14.0 if i != 1 else 10.0, bold=i != 1, start=cursor, end=cursor + len(text),
                          words=[0, 1, 72.0, 80.0], italic=i == 1))
        cursor += len(text) + 1
    pages = [Page(n=n, width=612.0, height=792.0, origin_x=0.0, origin_y=0.0, rotation=0, has_text=True)
             for n in (1, 2)]
    outline = [OutlineItem(level=1, title="Opening", page=1, y=712.0), OutlineItem(level=1, title="Closing", page=2)]
    return section_anything.Extraction(pages, lines, "\n".join(texts), outline=outline, artifacts={1: "Pagination"},
                                       outline_cut=True)


def test_extraction_round_trip_is_byte_identical(tmp_path, paper_pdf):
    for ext in (_hand_made(), section_anything.extract_pdf(paper_pdf)):
        a, b = tmp_path / "a.json", tmp_path / "b.json"
        ext.save(a)
        back = section_anything.Extraction.load(a)
        back.save(b)
        assert a.read_bytes() == b.read_bytes()
        assert back.text == ext.text and back.lines == ext.lines and back.pages == ext.pages
        assert back.outline == ext.outline and back.artifacts == ext.artifacts and back.outline_cut == ext.outline_cut


def test_extraction_with_unknown_keys_loads(tmp_path):
    import json

    plain, newer = tmp_path / "plain.json", tmp_path / "newer.json"
    _hand_made().save(plain)
    raw = json.loads(plain.read_text())
    raw["a_new_top_level_key"] = {"anything": [1, 2]}
    raw["pages"][0]["a_new_page_key"] = 3
    raw["lines"][1]["direction"] = "rtl"  # only some lines carry it
    raw["outline"][0]["a_new_bookmark_key"] = None
    newer.write_text(json.dumps(raw))
    got, want = section_anything.Extraction.load(newer), section_anything.Extraction.load(plain)
    assert got.lines == want.lines and got.pages == want.pages and got.outline == want.outline
    assert got.text == want.text and got.version == want.version and got.artifacts == want.artifacts
    again = tmp_path / "again.json"
    got.save(again)
    assert again.read_bytes() == plain.read_bytes()  # the unknown keys are not written back


def test_extraction_missing_key_still_fails(tmp_path):
    import json

    path = tmp_path / "broken.json"
    _hand_made().save(path)
    raw = json.loads(path.read_text())
    del raw["lines"][0]["text"]
    raw["lines"][1]["direction"] = "rtl"
    path.write_text(json.dumps(raw))
    with pytest.raises(TypeError):
        section_anything.Extraction.load(path)


# ── small additions ──


def test_auto_info_and_referenced_section_are_exported():
    from section_anything.api import AutoInfo
    from section_anything.chunking import ReferencedSection

    assert {"AutoInfo", "ReferencedSection"} <= set(section_anything.__all__)
    assert section_anything.AutoInfo is AutoInfo and section_anything.ReferencedSection is ReferencedSection


class _Broken:
    """A provider whose every call fails, so the model layer itself raises `LlmCallFailed` after its retries."""

    def __init__(self) -> None:
        from types import SimpleNamespace

        self.calls = 0
        self.chat = SimpleNamespace(completions=SimpleNamespace(parse=self._parse))

    async def _parse(self, **_kwargs):
        self.calls += 1
        raise ValueError("made-up provider error")

    async def close(self) -> None:
        pass


def _broken(monkeypatch) -> _Broken:
    fake = _Broken()
    monkeypatch.setattr(llm, "_client", lambda model, settings: fake)

    async def no_wait(_seconds: float) -> None:
        return None

    monkeypatch.setattr(llm, "_sleep", no_wait)  # the retry waits
    monkeypatch.setenv("SECTIONANY_API_KEY", "sk-test")
    return fake


def test_cli_model_call_failure_exits_1_with_its_message(paper_pdf, monkeypatch, capsys):
    """An uncaught exception ended the command with exit code 1 and a traceback; the code stays 1."""
    from section_anything.cli import main

    fake = _broken(monkeypatch)
    assert main([str(paper_pdf), "--mode", "quick"]) == 1
    assert fake.calls == 2
    assert capsys.readouterr().err == "section-anything: model call failed after 2 attempts: ValueError\n"


def test_cli_folder_model_call_failure_exits_4(paper_pdf, tmp_path, monkeypatch, capsys):
    """Folder mode records each PDF whose model call failed and exits 4, as before."""
    from section_anything.cli import main

    other = write_pdf(tmp_path / "other.pdf", [[("1 Part one", 14, True), *body(4)]])
    fake = _broken(monkeypatch)
    assert main([str(paper_pdf), str(other), "--mode", "quick", "-o", str(tmp_path / "out")]) == 4
    assert fake.calls == 4
    assert "2 PDFs: 0 done, 2 failed, 0 skipped" in capsys.readouterr().err


def test_cli_guidance_model_call_failure_exits_1(tmp_path, monkeypatch, capsys):
    from section_anything.cli import main

    fake = _broken(monkeypatch)
    samples = [write_pdf(tmp_path / f"{n}.pdf", [[("1 Part one", 14, True), *body(4)]]) for n in "ab"]
    assert main(["guidance", *map(str, samples)]) == 1
    assert fake.calls >= 2
    assert capsys.readouterr().err == "section-anything guidance: model call failed after 2 attempts: ValueError\n"


@pytest.mark.parametrize("corrupt", ["line_is_list", "line_is_null", "line_is_string", "lines_is_dict", "page_is_list",
                                     "bookmark_is_null"])
def test_extraction_corrupt_file_is_a_type_error(tmp_path, corrupt):
    """The fallback for unknown keys applies only when every item is a mapping: a corrupt file raises the
    `TypeError` it raised before (the worker turns it into `ExtractionFailed`), not an `AttributeError`."""
    import json

    path = tmp_path / "corrupt.json"
    _hand_made().save(path)
    raw = json.loads(path.read_text())
    if corrupt == "line_is_list":
        raw["lines"][0] = list(raw["lines"][0].values())
    elif corrupt == "line_is_null":
        raw["lines"][0] = None
    elif corrupt == "line_is_string":
        raw["lines"][0] = "not a line"
    elif corrupt == "lines_is_dict":
        raw["lines"] = {"a": 1}
    elif corrupt == "page_is_list":
        raw["pages"][0] = [1, 2]
    else:
        raw["outline"] = [None]
    path.write_text(json.dumps(raw))
    with pytest.raises(TypeError, match="must be a mapping"):
        section_anything.Extraction.load(path)


def test_extraction_misspelt_optional_key_is_ignored(tmp_path):
    import json

    path = tmp_path / "misspelt.json"
    _hand_made().save(path)
    raw = json.loads(path.read_text())
    raw["lines"][1]["itallic"] = raw["lines"][1].pop("italic")  # documented: an unknown key, so it is ignored
    path.write_text(json.dumps(raw))
    assert section_anything.Extraction.load(path).lines[1].italic is False  # the field's default


# ── behaviour the Known limits page describes ──


def test_limit_no_heading_gives_no_sections(tmp_path, caplog):
    """docs/LIMITS.md: a PDF in which no heading is found gives no sections, no chunks and empty Markdown;
    `tree.warnings` says so, and its text is still in `tree.text`."""
    from section_anything.api import NO_SECTIONS

    pdf = write_pdf(tmp_path / "plain.pdf", [body(12), body(12)])
    with caplog.at_level("WARNING"):
        tree = section_anything.section(pdf)
    assert tree.sections == [] and tree.chunks() == [] and tree.warnings == [NO_SECTIONS]
    assert [r.getMessage() for r in caplog.records] == [NO_SECTIONS]
    assert tree.to_markdown() == "" and tree.to_markdown(body=True) == ""
    assert len(tree.text) > 1000  # the text is kept


def test_limit_edge_band_lines_leave_the_section_text(tmp_path):
    """docs/LIMITS.md: a line of body size or smaller reaching into the bottom 6% of the page is left out of the
    section text, the Markdown body and the chunks, bold or not, and stays in `tree.text`."""
    lines = [("1 Opening", 14, True), *body(37), ("plain words above the band", 10, False),
             ("Bold words in the band", 10, True)]
    pdf = write_pdf(tmp_path / "edge.pdf", [lines, [("2 Closing", 14, True), *body(3)]])
    tree = section_anything.section(pdf)
    band = next(ln for ln in tree.extraction.lines if ln.text == "Bold words in the band")
    assert band.bold and band.y0 < 792 * 0.06  # the line is in the band
    chunks = " ".join(c.text for c in tree.chunks())
    md = tree.to_markdown(body=True)
    assert "plain words above the band" in md and "plain words above the band" in chunks
    assert "Bold words in the band" in tree.text
    assert "Bold words in the band" not in md and "Bold words in the band" not in chunks
    assert [s["title"] for s in tree.sections] == ["Opening", "Closing"]


# ── a reused Usage: the cap's messages say what it already held ──


def test_cap_messages_name_what_a_reused_usage_held(paper_pdf, monkeypatch):
    _fake(monkeypatch)
    used = Usage()
    used.cost_usd = 0.4999  # spent by earlier runs
    tree = section_anything.section(paper_pdf, "standard", api_key="sk-test", max_usd=0.5, usage=used)
    assert tree.mode == "free" and tree.downgraded == [
        "standard: estimated $0.00, over the $0.50 per-document cap with the $0.50 the Usage passed in already held",
        "quick: estimated $0.00, over the $0.50 per-document cap with the $0.50 the Usage passed in already held"]
    used = Usage()
    used.cost_usd = 0.0003  # under a cent: shown to four places
    with pytest.raises(section_anything.CostCapExceeded) as err:
        section_anything.section(paper_pdf, "quick", api_key="sk-test", max_usd=0.0003, over_budget="fail",
                                 usage=used)
    assert str(err.value).startswith("quick: estimated $0.00, over the $0.00 per-document cap with the $0.0003 the "
                                     "Usage passed in already held (a safety limit; to allow more, use --max-usd ")


def test_cap_messages_for_a_fresh_usage_are_as_before(paper_pdf, monkeypatch):
    """0.1.22's wording, byte for byte, with no Usage, a new one, or the private `_usage`."""
    _fake(monkeypatch)
    want = ["standard: estimated $0.00, over the $0.00 per-document cap",
            "quick: estimated $0.00, over the $0.00 per-document cap"]
    for kw in ({}, {"usage": Usage()}, {"_usage": Usage()}):
        tree = section_anything.section(paper_pdf, "standard", api_key="sk-test", max_usd=0.00001, **kw)
        assert tree.downgraded == want
        with pytest.raises(section_anything.CostCapExceeded) as err:
            section_anything.section(paper_pdf, "quick", api_key="sk-test", max_usd=0.00001, over_budget="fail", **kw)
        assert str(err.value) == ("quick: estimated $0.00, over the $0.00 per-document cap (a safety limit; to allow "
                                  "more, use --max-usd 0.01, max_usd=0.01 in Python, or "
                                  "SECTIONANY_MAX_USD_PER_DOC=0.01)")


def test_cap_reached_mid_run_names_what_a_reused_usage_held(paper_pdf, monkeypatch):
    """The cap can also be reached during the calls; that message, too, says what the Usage held before the run."""
    import section_anything.pipeline as pipeline

    _fake(monkeypatch)
    real = pipeline.run

    async def run(ext, strategy, *args, **kwargs):
        if strategy == "rules":
            return await real(ext, strategy, *args, **kwargs)
        raise llm._cap_reached(kwargs["usage"], 0.5)

    monkeypatch.setattr(pipeline, "run", run)
    fresh = section_anything.section(paper_pdf, "quick", api_key="sk-test", max_usd=0.5, usage=Usage())
    assert fresh.downgraded[0] == ("quick: Run stopped at $0.00: the next call would pass the $0.50 per-document cap "
                                   "(a safety limit; to allow more, use --max-usd 1.00, max_usd=1.00 in Python, or "
                                   "SECTIONANY_MAX_USD_PER_DOC=1.00)")
    used = Usage()
    used.cost_usd = 0.4
    tree = section_anything.section(paper_pdf, "quick", api_key="sk-test", max_usd=0.5, usage=used)
    assert tree.downgraded[0] == fresh.downgraded[0].replace("$0.00", "$0.40") + (
        " The Usage passed in already held $0.40 of that before this run.")
    used = Usage()
    used.cost_usd = 0.4
    with pytest.raises(section_anything.CostCapExceeded, match=r"already held \$0\.40 of that before this run\.$"):
        section_anything.section(paper_pdf, "quick", api_key="sk-test", max_usd=0.5, over_budget="fail", usage=used)


# ── heading_text and markdown_heading: the heading lines the loader packages print ──


def test_heading_helpers_are_exported():
    assert {"heading_text", "markdown_heading"} <= set(section_anything.__all__)
    assert {"heading_text", "markdown_heading"} <= set(dir(section_anything))
    from section_anything import heading_text, markdown_heading

    assert callable(heading_text) and callable(markdown_heading)


@pytest.mark.parametrize("sec, text, line", [
    ({"number": "2.3", "title": "Cell  Cycle", "level": 2, "flags": []}, "2.3 Cell Cycle", "### 2.3 Cell Cycle"),
    ({"number": "", "title": "Results", "level": 1, "flags": []}, "Results", "## Results"),
    ({"number": None, "title": "A Study", "level": 1, "flags": ["doc_title"]}, "A Study", "# A Study"),
    ({"number": "1.1.1.1.1.1", "title": "Deep", "level": 9, "flags": []}, "1.1.1.1.1.1 Deep", "###### 1.1.1.1.1.1 Deep"),
    ({"number": "", "title": "Front matter", "level": 1, "flags": ["front_matter"]}, "Front matter", ""),
])
def test_heading_helpers_on_made_up_sections(sec, text, line):
    assert section_anything.heading_text(sec) == text
    assert section_anything.markdown_heading(sec) == line


def test_heading_helpers_match_the_markdown_and_heading_paths(paper_pdf, front_matter_pdf):
    for pdf in (paper_pdf, front_matter_pdf):
        tree = section_anything.section(pdf, "free")
        lines = [section_anything.markdown_heading(s) for s in tree.sections]
        assert tree.to_markdown() == "\n".join(x for x in lines if x) + "\n"
        body_md = tree.to_markdown(body=True)
        for sec, line, paras in zip(tree.sections, lines, tree.section_bodies(), strict=True):
            if "front_matter" in sec["flags"]:
                assert line == ""  # no heading line, whatever its title says
            else:
                assert "\n\n".join([line, *paras]) in body_md
            if sec["heading_path"]:
                assert sec["heading_path"][-1] == section_anything.heading_text(sec)
