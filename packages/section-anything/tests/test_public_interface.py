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


@pytest.fixture
def clean_env(monkeypatch):
    for long, short, *_ in ALIASES:
        monkeypatch.delenv(long, raising=False)
        monkeypatch.delenv(short, raising=False)
    return monkeypatch


@pytest.mark.parametrize(("long", "short", "field", "raw", "value"), ALIASES)
def test_env_alias_sets_the_same_field(clean_env, long, short, field, raw, value):
    clean_env.setenv(long, raw)
    old = section_anything.Settings()
    clean_env.delenv(long)
    clean_env.setenv(short, raw)
    new = section_anything.Settings()
    assert getattr(old, field) == getattr(new, field) == value
    assert old.model_dump() == new.model_dump()
    clean_env.delenv(short)
    clean_env.setenv(short.lower(), raw)  # any case, as the long names
    assert getattr(section_anything.Settings(), field) == value


@pytest.mark.parametrize(("long", "short", "field", "raw", "value"), ALIASES)
def test_env_long_name_wins(clean_env, caplog, long, short, field, raw, value):
    clean_env.setenv(long, raw)
    clean_env.setenv(short, raw)
    with caplog.at_level("WARNING"):
        assert getattr(section_anything.Settings(), field) == value
    assert not caplog.records  # the same value: nothing to say
    clean_env.setenv(short, "7")
    with caplog.at_level("WARNING"):
        assert getattr(section_anything.Settings(), field) == value
    assert f"both set, to different values: {long} is used" in caplog.text


@pytest.mark.parametrize(("long", "short", "field", "raw", "value"), ALIASES)
def test_env_alias_loses_to_arguments_and_is_checked(clean_env, long, short, field, raw, value):
    clean_env.setenv(short, raw)
    assert getattr(section_anything.Settings(**{field: 2.0}), field) == 2.0
    assert getattr(section_anything.Settings().with_overrides(**{field: 3.0}), field) == 3.0
    clean_env.setenv(short, "-1")
    with pytest.raises(ValueError):
        section_anything.Settings()
    clean_env.delenv(short)
    clean_env.setenv(long, "-1")
    with pytest.raises(ValueError):  # the same refusal as the long name gives
        section_anything.Settings()


def test_unset_aliases_add_nothing(clean_env):
    from section_anything.config import _EnvAliases

    assert _EnvAliases(section_anything.Settings)() == {}
    clean_env.setenv("SECTIONANY_MAX_USD_PER_DOC", "1.5")  # only the long name: the aliases add nothing
    assert _EnvAliases(section_anything.Settings)() == {}


def test_env_alias_same_tree(paper_pdf, clean_env):
    clean_env.setenv("SECTIONANY_EXTRACT_TIMEOUT_SECONDS", "60")
    clean_env.setenv("SECTIONANY_MAX_USD_PER_DOC", "0.25")
    old = section_anything.section(paper_pdf)
    for long, short, *_ in ALIASES:
        clean_env.delenv(long)
    clean_env.setenv("SECTIONANY_EXTRACT_TIMEOUT", "60")
    clean_env.setenv("SECTIONANY_MAX_USD", "0.25")
    _same(old, section_anything.section(paper_pdf))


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


def test_summary_section_count(paper_pdf):
    tree = section_anything.section(paper_pdf)
    s = tree.summary()
    assert s["section_count"] == s["sections"] == len(tree.sections) == 5
    d = tree.to_dict()
    assert "section_count" not in d and d["sections"] == tree.sections
    assert list(d)[:6] == ["section_anything", "mode", "model", "pages", "sections", "flagged"]  # order as before
