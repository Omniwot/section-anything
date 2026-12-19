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
