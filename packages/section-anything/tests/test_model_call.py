"""The user's own model call (`model_call`): its contract, the cost cap with and without token counts, answers wrapped in
prose, errors, and the runs it must leave alone. Every model here is a plain function; no network, no key."""

from __future__ import annotations

import asyncio
import contextvars
import copy
import enum
import gc
import json
import logging
import pickle
import re
import threading
import time
import urllib.error
from email.message import Message
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import body, write_pdf
from pydantic import BaseModel
from test_anthropic import claude_api, sse  # noqa: F401 - a fixture
from test_modes import _fake
from test_parallel_windows import _doc, _strategy

import section_anything
import section_anything.api as api
import section_anything.guidance as guidance
import section_anything.llm as llm
from section_anything import pipeline
from section_anything import ConfigError, CostCapExceeded, LlmCallFailed, Settings, UnpricedModelError, Usage
from section_anything.model_call import BadAnswer, ModelPrompt, in_thread, parse_answer, read_return
from section_anything.strategies.base import Context
from section_anything.strategies.llm_text import TextResult, _cut_off

REPO = Path(__file__).resolve().parents[3]
PRICES = {"mine": {"input": 0.10, "output": 0.50}}
MINE = {"model": "mine", "prices": PRICES}
GOOD = '{"answer": "a {b} ```c```"}'
DRAFT = '{"answer": "SECRET draft"}'
EMPTY = '{"sections": []}'


def answer(prompt: ModelPrompt) -> str:
    """A careful model's answer, as JSON text: every candidate or larger bold line is a heading."""
    items = []
    if "items" in prompt.schema["properties"]:
        for m in re.finditer(r"^(\d+)\| p\d+ \S+ (.*?)  ⟶", prompt.user, re.M):
            num = re.match(r"(\d+(?:\.\d+)*)\s", m.group(2))
            items.append({"id": int(m.group(1)), "is_heading": True, "title": "", "reason": "",
                          "level": num.group(1).count(".") + 1 if num else 1, "number": num.group(1) if num else ""})
        return json.dumps({"items": items})
    for m in re.finditer(r"^(\d+)\| ⟨H\+\d+⟩⟨B⟩ (.*)$", prompt.user, re.M):
        num = re.match(r"(\d+(?:\.\d+)*)\s", m.group(2))
        items.append({"start_line": int(m.group(1)), "level": num.group(1).count(".") + 1 if num else 1,
                      "title_from_text": True, "title": ""})
    return json.dumps({"sections": items})


class Calls:
    """A function that notes its prompts and hands them to `reply` (default `answer`)."""

    def __init__(self, reply=answer) -> None:
        self.reply, self.prompts, self.threads = reply, [], []

    def __call__(self, prompt):
        self.prompts.append(prompt)
        self.threads.append(threading.current_thread())
        return self.reply(prompt)


class Out(BaseModel):
    answer: str


def call_once(model_call, *, cap: float = 1.0, usage: Usage | None = None, prices=PRICES, user: str = "doc", **settings):
    s = api._with_model_call(Settings(prices=prices, **settings), model_call, "quick", "mine")
    return asyncio.run(llm.structured(model="mine", system="sys", user=user, schema=Out, usage=usage or Usage(),
                                      cost_cap_usd=cap, step="t", settings=s))


@pytest.fixture
def waits(monkeypatch):
    seen: list[float] = []

    async def sleep(seconds):
        seen.append(seconds)

    monkeypatch.setattr(llm, "_sleep", sleep)
    monkeypatch.setattr(llm, "_random", lambda: 0.0)
    return seen


# ── the contract ──


@pytest.mark.parametrize("mode", ["quick", "standard"])
def test_a_plain_function_gives_the_built_in_path_s_sections(paper_pdf, monkeypatch, mode):
    mine = Calls()
    tree = section_anything.section(paper_pdf, mode, model_call=mine, **MINE)
    _fake(monkeypatch)
    built_in = section_anything.section(paper_pdf, mode, api_key="sk-test")
    assert tree.sections == built_in.sections and len(tree.sections) == 5
    assert tree.mode == mode and tree.model == "mine" and len(mine.prompts) == tree.usage["calls"] == 1
    assert mine.threads[0] is not threading.current_thread()


def test_what_the_function_gets(paper_pdf, monkeypatch):
    mine = Calls()
    section_anything.section(paper_pdf, "standard", model_call=mine, **MINE)
    fake = _fake(monkeypatch)
    section_anything.section(paper_pdf, "standard", api_key="sk-test")
    prompt, sent = mine.prompts[0], fake.requests[0]["messages"]
    assert isinstance(prompt, str) and prompt == f"{prompt.system}\n\n{prompt.user}"
    assert prompt.user == sent[1]["content"]  # the document text a built-in provider is sent
    assert prompt.system.startswith(sent[0]["content"]) and json.dumps(prompt.schema, ensure_ascii=False) in prompt.system
    assert prompt.schema == fake.requests[0]["response_format"].model_json_schema()
    assert prompt.max_output_tokens == 32_000
    for other in (copy.copy(prompt), pickle.loads(pickle.dumps(prompt))):
        assert other == prompt and other.schema == prompt.schema and other.max_output_tokens == 32_000


def test_auto_calls_the_function_only_when_free_is_unsure(paper_pdf):
    mine = Calls()
    sure = section_anything.section(paper_pdf, "auto", model_call=mine, **MINE)
    assert sure.mode == "free" and mine.prompts == [] and "estimated_calls" not in sure.usage
    unsure = section_anything.section(paper_pdf, "auto", model_call=mine, settings=Settings(auto_threshold=0.99), **MINE)
    assert unsure.mode == "quick" and unsure.model == "mine" and unsure.auto["path"] == "quick" and len(mine.prompts) == 1


def test_free_never_calls_it(paper_pdf):
    def never(_prompt):
        raise AssertionError("called")

    tree = section_anything.section(paper_pdf, model_call=never)
    plain = section_anything.section(paper_pdf)
    assert {**tree.to_dict(), "seconds": 0} == {**plain.to_dict(), "seconds": 0}


def test_section_many_and_write_guidance_take_it(tmp_path, paper_pdf, caplog):
    mine = Calls()
    with caplog.at_level(logging.WARNING):
        results = list(section_anything.section_many([paper_pdf] * 3, "quick", workers=3, model_call=mine, **MINE))
    assert [r.tree.mode for r in results] == ["quick"] * 3 and len(mine.prompts) == 3
    assert "one at a time" not in caplog.text
    samples = [write_pdf(tmp_path / f"{n}.pdf", [[("1 Part one", 14, True), *body(4)]]) for n in "ab"]
    sheet = section_anything.write_guidance(samples, model_call=lambda p: '{"sheet": "- Numbered lines are level 1."}', **MINE)
    assert sheet == "- Numbered lines are level 1.\n"
    with pytest.raises(ConfigError, match="needs model="):
        section_anything.write_guidance(samples, model_call=mine)


# ── refused before anything is read or called ──


@pytest.mark.parametrize("mode, opts, error, match", [
    ("quick", {"model_call": "ask"}, ConfigError, "must be a function"),
    ("quick", {"prices": PRICES}, ConfigError, "needs model="),
    ("auto", {"model": " "}, ConfigError, "needs model="),
    ("quick", {"model": "mine"}, UnpricedModelError, "no price for model 'mine'"),
    ("auto", {"model": "mine"}, UnpricedModelError, "no price for model 'mine'"),
    ("quick", {**MINE, "api_key": "k"}, ConfigError, "api_key= would do nothing"),
    ("quick", {**MINE, "base_url": "u", "provider": "openai"}, ConfigError, "base_url=, provider= would do nothing"),
    ("local:tag", {}, ConfigError, "local mode is answered by Ollama"),
    ("quick", {"model": "ollama/tag"}, ConfigError, "names that start with"),
    ("quick", {"model": "browser/tag"}, ConfigError, "names that start with"),
])
def test_refusals(paper_pdf, monkeypatch, mode, opts, error, match):
    def refuse(*_a, **_k):
        raise AssertionError("the PDF was read")

    monkeypatch.setattr(api, "extract_pdf", refuse)
    mine = Calls()
    with pytest.raises(error, match=match):
        section_anything.section(paper_pdf, mode, **{"model_call": mine, **opts})
    assert mine.prompts == []


@pytest.mark.parametrize("own", [{"api_key": "k"}, {"base_url": "http://localhost:1"}, {"provider": "openai"}])
def test_write_guidance_refuses_provider_arguments_too(paper_pdf, own):
    mine = Calls()
    with pytest.raises(ConfigError, match=f"{next(iter(own))}= would do nothing"):
        section_anything.write_guidance([paper_pdf, paper_pdf], model_call=mine, **MINE, **own)
    assert mine.prompts == []


def test_images_are_refused():
    mine = Calls()
    s = api._with_model_call(Settings(prices=PRICES), mine, "quick", "mine")
    with pytest.raises(ConfigError, match="text only"):
        asyncio.run(llm.structured(model="mine", system="s", user="u", schema=Out, usage=Usage(), cost_cap_usd=1.0, step="t",
                                   settings=s, images=["data:image/png;base64,AA=="]))
    assert mine.prompts == []


def test_async_functions_are_refused(paper_pdf, monkeypatch):
    def refuse(*_a, **_k):
        raise AssertionError("the PDF was read")

    monkeypatch.setattr(api, "extract_pdf", refuse)

    async def ask(_prompt):
        return "{}"

    class Asker:
        async def __call__(self, _prompt):
            return "{}"

    for call in (ask, Asker()):
        with pytest.raises(ConfigError, match="not an async one"):
            section_anything.section(paper_pdf, "quick", model_call=call, **MINE)


def test_the_user_s_settings_are_left_alone(paper_pdf, monkeypatch):
    mine, s = Calls(), Settings(prices=PRICES)
    section_anything.section(paper_pdf, "quick", settings=s, model="mine", model_call=mine)
    assert s._model_call is None
    fake = _fake(monkeypatch)
    section_anything.section(paper_pdf, "quick", settings=s, api_key="sk-test")
    assert len(mine.prompts) == 1 and len(fake.requests) == 1


# ── where the calls go ──


def test_provider_settings_change_nothing(tmp_path, monkeypatch):
    """A provider, a base URL and a key in the environment or in `settings=`: the same estimate, calls and result."""
    pdf = write_pdf(tmp_path / "long.pdf", [
        [*body(2), (f"{k} {'Pumps valves seals gauges hoses tanks'.split()[k - 1]}", 14, True), *body(20)] for k in range(1, 7)])

    def outcome(settings=None, **opts):
        mine = Calls(lambda p: (answer(p), 1000, 100))
        tree = section_anything.section(pdf, "standard", model_call=mine, model="mine", settings=settings,
                                        prices={"mine": {"input": 20, "output": 20}}, **opts)
        calls = [(str(p), p.max_output_tokens) for p in mine.prompts]
        return tree.downgraded, calls, {**tree.to_dict(text=True), "seconds": 0}

    caps = [{"max_usd": 20.0}, {"max_usd": 0.15}, {"max_usd": 0.06}]  # the last two: near the estimates
    plain = [outcome(**cap) for cap in caps]
    assert [len(p[1]) for p in plain] == [1, 1, 0] and plain[1][2]["mode"] == "quick"
    assert "standard: estimated $0." in plain[2][0][0] and plain[2][2]["mode"] == "free"
    other = {"provider": "anthropic", "base_url": "http://localhost:1", "api_key": "k"}
    assert [outcome(Settings(**other), **cap) for cap in caps] == plain
    for name, value in {**other, "llm_stall_seconds": "5", "langfuse": "true"}.items():
        monkeypatch.setenv(f"SECTIONANY_{name.upper()}", value)
    assert [outcome(**cap) for cap in caps] == plain


def test_the_run_s_settings_have_no_provider_and_no_key_in_any_copy(monkeypatch):
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.setenv(name, "sk-ant-not-a-key" if "ANT" in name else "sk-not-a-key")
    other = {"provider": "openai", "base_url": "http://localhost:1", "api_key": "k"}
    plain, loaded = Settings(), Settings(**other)
    for name, value in other.items():
        monkeypatch.setenv(f"SECTIONANY_{name.upper()}", value)
    for given in (plain, loaded, Settings()):
        mine = Calls()
        s = api._with_model_call(given, mine, "quick", "mine")
        copies = [s, s.with_overrides(max_usd_per_doc=0.1), s.with_overrides(**other), s.with_overrides(
            prices=PRICES).with_overrides(max_pages=3), copy.copy(s), copy.deepcopy(s)]
        for c in copies:
            assert (c.provider, c.api_key, c.base_url) == (None, None, "https://api.openai.com/v1")
            assert c._key_from_openai_env is False and isinstance(c._model_call, Calls)
            assert c.api_key_for("gpt-6-luna") is None and c.api_key_for("claude-haiku-5-5") is None
        assert copies[1].max_usd_per_doc == 0.1 and copies[1]._model_call is mine
    assert plain.api_key_for("gpt-6-luna") is not None and plain._key_from_openai_env  # the user's own are as they were
    assert loaded.provider == "openai" and loaded.with_overrides(max_pages=3).api_key.get_secret_value() == "k"


def test_a_claude_name_never_reaches_the_token_count_endpoint(monkeypatch, claude_api):  # noqa: F811
    """The case in which a built-in run asks it: windows that wait for room in the cap, on Anthropic's own endpoint."""
    anthropic = pytest.importorskip("anthropic")
    trips = []

    def trip(*_a, **_k):
        trips.append("client")
        raise RuntimeError("a built-in client was made")

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-not-a-key")
    monkeypatch.setattr(pipeline.BY_ID["llm_text"], "window_chars", 10_000)
    monkeypatch.setattr(api, "extract_pdf", lambda *_a, **_k: _doc(9))

    def run(**opts):
        return section_anything.section("x.pdf", "standard", model="claude-haiku-5-5", parallel_windows=True, max_usd=0.2,
                                        over_budget="fail", settings=Settings(keep_strong="off"), **opts)

    with monkeypatch.context() as m:
        m.setattr(anthropic, "AsyncAnthropic", trip)
        m.setattr(llm, "_client", trip)
        mine = Calls(lambda p: (answer(p), 1000, 500))
        usage = Usage()
        tree = run(model_call=mine, usage=usage)
    assert trips == [] and tree.mode == "standard" and len(mine.prompts) == 9
    assert usage.count_requests == 0 and usage.counts == {}
    # The same run without the function does ask, so the case is the right one.
    built_in = claude_api(sse('{"sections": []}'))
    run()
    assert built_in.count_requests > 0


def test_every_built_in_route_refuses_a_model_call_run(monkeypatch):
    s = api._with_model_call(Settings(prices=PRICES), answer, "quick", "mine")
    own = {"system": "s", "user": "u", "schema": Out, "usage": Usage(bridge=object()), "settings": s, "step": "t"}
    routes = [lambda: llm._client("gpt-6-luna", s), lambda: llm._client("ollama/tag", s),
              lambda: llm._anthropic_client("claude-haiku-5-5", s),
              lambda: asyncio.run(llm.structured(**{**own, "model": "browser/tag"}, cost_cap_usd=1.0))]
    monkeypatch.setattr(llm, "can_ask_count", lambda *_a: True)
    routes.append(lambda: asyncio.run(llm.ask_count("claude-haiku-5-5", "s", "u", Out, Usage(), s)))
    for route in routes:
        with pytest.raises(RuntimeError, match="nothing was sent. This is a fault in section_anything"):
            route()


# ── the cost cap ──


def test_reported_counts_are_priced_as_a_provider_s(paper_pdf):
    tree = section_anything.section(paper_pdf, "quick", model_call=lambda p: (answer(p), 1000, 100), **MINE)
    assert (tree.usage["input_tokens"], tree.usage["output_tokens"]) == (1000, 100)
    assert tree.cost_usd == round((1000 * 0.10 + 100 * 0.50) / 1e6, 4)
    assert "estimated_calls" not in tree.usage and not any("estimate" in w for w in tree.warnings)


@pytest.mark.parametrize("counts", [None, (None, None), (None, 7), (900, None)])
def test_missing_counts_are_estimated_and_the_result_says_so(paper_pdf, counts):
    mine = Calls(lambda p: answer(p) if counts is None else (answer(p), *counts))
    tree = section_anything.section(paper_pdf, "quick", model_call=mine, **MINE)
    prompt, (inp, out) = mine.prompts[0], counts or (None, None)
    used = tree.usage
    assert used["input_tokens"] == inp if inp else used["input_tokens"] > len(prompt.encode()) * 1.13
    assert used["output_tokens"] == out if out else used["output_tokens"] >= len(answer(prompt)) * 1.13
    assert used["estimated_calls"] == 1 and tree.cost_usd > 0
    assert any("the tokens and the cost are an estimate" in w and "1 of 1 model call came" in w for w in tree.warnings)


def test_the_format_written_into_the_prompt_is_counted():
    seen = []
    usage = Usage()
    call_once(lambda p: seen.append(p) or '{"answer": "ok"}', usage=usage)
    assert usage.input_tokens >= len(seen[0].encode()) * 1.13
    s = api._with_model_call(Settings(prices=PRICES), answer, "quick", "mine")
    assert usage.input_tokens == llm.prompt_tokens("mine", "sys\n\ndoc", Out, s) > llm.prompt_tokens("mine", "sys\n\ndoc", Out)


def test_the_output_limit_is_what_the_cap_can_pay():
    mine = Calls(lambda p: ('{"answer": "ok"}', 1000, 1000))
    usage = Usage()
    call_once(mine, cap=0.5, usage=usage, prices={"mine": {"input": 1.0, "output": 100.0}})
    assert 4_900 <= mine.prompts[0].max_output_tokens <= 5_000
    assert usage.cost_usd == pytest.approx(0.101) and usage.reserved_usd == 0 and usage.in_flight == 0


def test_a_call_that_does_not_fit_is_not_made():
    mine = Calls()
    with pytest.raises(CostCapExceeded):
        call_once(mine, cap=0.1, prices={"mine": {"input": 1.0, "output": 1000.0}})
    assert mine.prompts == []


def test_calls_at_the_same_time_each_hold_their_share_of_the_cap():
    """Four calls at once, each using its whole output limit: no more are made than the cap can pay."""
    mine = Calls(lambda p: time.sleep(0.05) or ('{"answer": "ok"}', len(p.encode()), p.max_output_tokens))
    s = api._with_model_call(Settings(prices={"mine": {"input": 1.0, "output": 1.0}}), mine, "quick", "mine")
    usage = Usage()

    async def go():
        return await asyncio.gather(*(llm.structured(
            model="mine", system="s", user="d", schema=Out, usage=usage, cost_cap_usd=0.05, step="t", settings=s)
            for _ in range(4)), return_exceptions=True)

    results = asyncio.run(go())
    assert [type(r).__name__ for r in results] == ["Out", "Out", "CostCapExceeded", "CostCapExceeded"]
    assert len(mine.prompts) == usage.calls == 2 and 0.03 < usage.cost_usd <= 0.05


@pytest.mark.parametrize("text", ["", " \n", '{"answer": "x', f"{DRAFT} {{"])
def test_an_empty_or_cut_off_answer_without_a_count_is_counted_at_its_limit(text):
    """It probably used the whole limit (hidden reasoning, or the cut itself), whatever little can be seen."""
    for reply, output, estimated in ((text, 64_000, 2), ((text, 100, None), 64_000, 2), ((text, 100, 9), 18, 0)):
        usage = Usage()
        with pytest.raises(LlmCallFailed):
            call_once(lambda p, reply=reply: reply, usage=usage)
        assert (usage.calls, usage.output_tokens, usage.estimated_calls) == (2, output, estimated)
    mine, usage = Calls(lambda p: text), Usage()  # the limit of that call, lowered by what is left of the cap
    with pytest.raises((LlmCallFailed, CostCapExceeded)):
        call_once(mine, cap=0.01, usage=usage)
    assert usage.output_tokens == sum(p.max_output_tokens for p in mine.prompts) < 32_000
    assert usage.cost_usd <= 0.01


def test_a_cut_off_answer_longer_than_its_limit_is_counted_by_its_length():
    """A function that ignored the limit: the larger of the two counts, so that the cost is not too low."""
    text, usage = '{"answer": "'.ljust(40_000, "x"), Usage()
    with pytest.raises(LlmCallFailed, match="cut off"):
        call_once(lambda p: text, usage=usage)
    assert usage.output_tokens == 2 * 45_200 > 2 * 32_000 and usage.estimated_calls == 2  # 1.13 tokens a byte


def test_other_unusable_answers_without_a_count_are_counted_by_their_length():
    usage = Usage()
    with pytest.raises(LlmCallFailed):
        call_once(lambda p: "no json", usage=usage)
    assert usage.output_tokens == 2 * 8 and usage.estimated_calls == 2


def test_a_count_of_zero_is_not_a_count():
    assert read_return(("x", 10**12, 10**12)) == ("x", 10**12, 10**12)  # the most that is taken
    assert read_return(("x", 0, 0)) == ("x", None, None) and read_return(("", 5, 0)) == ("", 5, 0)
    usage, estimated = Usage(), Usage()
    call_once(lambda p: ('{"answer": "ok"}', 0, 0), usage=usage)
    call_once(lambda p: '{"answer": "ok"}', usage=estimated)
    assert usage.cost_usd == estimated.cost_usd > 0 and usage.estimated_calls == 1


def test_counts_of_other_integer_types_are_counts():
    class N(enum.IntEnum):
        IN, OUT = 1000, 10

    class Index:
        def __index__(self):
            return 7

    usage = Usage()
    call_once(lambda p: ('{"answer": "ok"}', N.IN, Index()), usage=usage)
    assert (usage.input_tokens, usage.output_tokens, usage.estimated_calls) == (1000, 7, 0)


def test_more_tokens_than_the_cap_check_counted_are_flagged(caplog):
    usage = Usage()
    call_once(lambda p: ('{"answer": "ok"}', 50_000, 10), usage=usage)  # the function added text of its own
    assert usage.undercounted == 1 and usage.summary()["undercounted_calls"] == 1
    assert "may pass its cost cap" in caplog.text


def _windows(ext, call, cap: float, *, parallel: bool = False, prices=PRICES, **settings):
    """Standard's strategy on `ext`, one window a page."""
    usage = Usage()
    s = api._with_model_call(Settings(prices=prices, **settings), call, "standard", "mine")
    ctx = Context(model="mine", usage=usage, cost_cap_usd=cap, settings=s, parallel_windows=parallel)
    return usage, lambda: asyncio.run(_strategy().run(ext, ctx))


@pytest.mark.parametrize("counted", [True, False])
def test_the_cap_stops_a_document_midway(counted):
    price = {"mine": {"input": 1.0, "output": 0.01}}
    mine = Calls(lambda p: (answer(p), 15_000, 1_000) if counted else answer(p))
    usage, run = _windows(_doc(6), mine, 0.05, prices=price)
    with pytest.raises(CostCapExceeded) as err:
        run()
    assert ("(an estimate" in str(err.value)) is not counted
    assert 1 <= len(mine.prompts) < 6 and 0 < usage.cost_usd <= 0.05
    assert usage.estimated_calls == (0 if counted else len(mine.prompts))


def test_a_run_over_its_cap_goes_down_to_free_and_keeps_the_estimate(paper_pdf):
    mine = Calls(lambda p: "no json here " * 300)
    tree = section_anything.section(paper_pdf, "quick", model_call=mine, model="mine", max_usd=0.0125,
                                    prices={"mine": {"input": 1.0, "output": 1.0}})
    assert tree.mode == "free" and tree.downgraded and len(mine.prompts) == 1
    assert tree.usage["estimated_calls"] == 1 and any("are an estimate" in w for w in tree.warnings)


def test_standard_goes_down_to_quick_on_the_function(paper_pdf, monkeypatch):
    mine = Calls()
    monkeypatch.setattr(pipeline.BY_ID["llm_text"], "estimate", lambda *_a: SimpleNamespace(
        input_tokens=10**9, output_tokens=0, calls=1))
    tree = section_anything.section(paper_pdf, "standard", model_call=mine, **MINE)
    assert tree.mode == "quick" and tree.model == "mine" and len(mine.prompts) == 1


def test_the_estimate_is_told_wherever_the_figures_are(paper_pdf, tmp_path, caplog):
    usage = Usage()
    call_once(lambda p: '{"answer": "ok"}', usage=usage)
    tree = section_anything.section(paper_pdf, "auto", model_call=answer, usage=usage, **MINE)
    assert tree.mode == "free" and tree.usage["estimated_calls"] == 1
    assert [w for w in tree.warnings if "1 of 1 model call came without usable token counts" in w]
    assert str(llm._cap_reached(Usage(cost_usd=0.2), 0.5)).startswith(
        "Run stopped at $0.20: the next call would pass the $0.50 per-document cap (a safety limit")
    assert str(llm._cap_reached(usage, 0.5)).startswith("Run stopped at $0.00 (an estimate: model_call did not give")
    samples = [write_pdf(tmp_path / f"{n}.pdf", [[("1 Part one", 14, True), *body(4)]]) for n in "ab"]
    for reply, told in (('{"sheet": "- Level 1."}', True), (('{"sheet": "- Level 1."}', 900, 9), False)):
        caplog.clear()
        section_anything.write_guidance(samples, model_call=lambda p, reply=reply: reply, **MINE)
        assert ("the tokens and the cost are an estimate" in caplog.text) is told


def test_calls_that_raised_are_told_beside_the_cost(paper_pdf, tmp_path, caplog):
    """They stay "not billed", but the result says so: the provider may have answered before the function raised."""
    def once(reply):
        errors = iter([ValueError("SECRET")])

        def call(prompt):
            for error in errors:
                raise error
            return reply(prompt)

        return call

    counted = once(lambda p: (answer(p), 1000, 100))
    tree = section_anything.section(paper_pdf, "quick", model_call=counted, **MINE)
    line = ("1 call of the model_call function raised an error and is counted as not billed; if the provider had already "
            "answered, the real cost is higher than shown")
    assert tree.warnings == [line] and line in caplog.text and "SECRET" not in caplog.text
    assert tree.usage["raised_calls"] == 1 and tree.usage["calls"] == 1 and "estimated_calls" not in tree.usage
    assert tree.cost_usd == round((1000 * 0.10 + 100 * 0.50) / 1e6, 4)
    usage = Usage()
    for error in (KeyError("SECRET"), asyncio.CancelledError()):
        with pytest.raises(LlmCallFailed):
            call_once(Calls(lambda p, error=error: (_ for _ in ()).throw(error)), usage=usage)
    assert usage.raised_calls == 4 and usage.calls == 0 and usage.cost_usd == 0
    note = "(calls of model_call that raised an error, counted as not billed: 4)"
    assert f"Run stopped at $0.00 {note}: the next" in str(llm._cap_reached(usage, 0.5))
    usage.estimated_calls = 1
    assert "token counts; calls of model_call that raised an error, counted as not billed: 4): the next" in str(
        llm._cap_reached(usage, 0.5))
    shared = section_anything.section(paper_pdf, "auto", model_call=answer, usage=usage, **MINE)
    assert shared.mode == "free" and sum("4 calls of the model_call function raised an error and are" in w
                                         for w in shared.warnings) == 1
    caplog.clear()
    samples = [write_pdf(tmp_path / f"{n}.pdf", [[("1 Part one", 14, True), *body(4)]]) for n in "ab"]
    section_anything.write_guidance(samples, model_call=once(lambda p: ('{"sheet": "- Level 1."}', 900, 9)), **MINE)
    assert line in caplog.text


def test_other_endings_are_not_calls_that_raised(paper_pdf, monkeypatch):
    usage = Usage()
    for reply in ("no json", None):  # an unusable answer, a wrong return
        with pytest.raises(LlmCallFailed):
            call_once(lambda p, reply=reply: reply, usage=usage)
    assert usage.raised_calls == 0 and "raised_calls" not in usage.summary()
    _fake(monkeypatch)
    assert "raised_calls" not in section_anything.section(paper_pdf, "quick", api_key="sk-test").usage


def test_a_price_of_zero_means_no_cap():
    usage = Usage()
    assert call_once(lambda p: '{"answer": "ok"}', cap=0.0, usage=usage, prices={"mine": {"input": 0, "output": 0}}).answer
    assert usage.cost_usd == 0 and usage.estimated_calls == 1


def test_a_price_of_zero_with_a_priced_step_for_long_prompts_has_a_cap():
    step = {"input": 0, "output": 0, "long_prompt_tokens": 1_000, "long_prompt": {"input": 5, "output": 5}}
    mine = Calls(lambda p: ('{"answer": "ok"}', 10_000, p.max_output_tokens))
    usage = Usage()
    call_once(mine, cap=0.15, usage=usage, prices={"mine": step}, user="doc " * 2_500)
    assert mine.prompts[0].max_output_tokens < 32_000 and 0.1 < usage.cost_usd <= 0.15
    free = {**step, "long_prompt": {"input": 0, "output": 0}}
    call_once(mine, cap=0.0, prices={"mine": free}, user="doc " * 2_500)
    assert mine.prompts[1].max_output_tokens == 32_000  # free at every length: no cap, as before


# ── answers ──



@pytest.mark.parametrize("text", [
    GOOD, f"\n {GOOD} \n", f"```json\n{GOOD}\n```", f"```\n{GOOD}\n```",
    f"Here is the result:\n\n```json\n{GOOD}\n```\nLet me know if you need more.", f"Sure. {GOOD} Done.",
    f"{GOOD}\nOnce more, in a fence:\n```json\n{GOOD.replace(': ', ' :  ', 1)}\n```",  # the same answer twice
    "Closing } braces }} alone:\n```json\n" + GOOD + "\n```\nas } asked [1].",
])
def test_answers_in_fences_and_prose(text):
    assert parse_answer(text, Out).answer == "a {b} ```c```"


@pytest.mark.parametrize("text, match, cut", [
    ("", "is empty", False), ("  \n", "is empty", False), ("I cannot do that.", "no JSON object", False),
    ("{not json}", "cannot be read", False), ('{"reply": "SECRET"}', r"does not fit the schema \(at answer: missing\)", False),
    ('{"answer": "SECRET', "stops before its end", True), ('```json\n{"answer": "x", "more": [1, 2', "stops before", True),
    ("{" * 5000, "too many open braces in it", False), ('{"a":' * 100_000, "too many open braces in it", False),
    ('{"answer": ' + "9" * 5000 + "}", "its JSON cannot be read", False),
    (GOOD + '\nAn empty one would be {"answer": "SECRET"}.', "more than one JSON object in it fits", False),
    ('First I thought {"answer": "SECRET"}, but the final answer is:\n' + GOOD, "more than one JSON object in it fits", False),
    # The price of the rule: any other object is refused, also one that could not be an answer.
    (f'{GOOD} {GOOD[:-1]}, "SECRET": 1}}', "more than one JSON object in it fits", False),  # the answer again, with a key more
    (GOOD + ' {"confidence": 0.9}', "more than one JSON object in it, and one of them does not fit", False),
    ("{} " + GOOD, "more than one JSON object in it, and one of them does not fit", False),
    ('{"answer": 1, "SECRET": 2} {"SECRET": 3}', r"does not fit the schema \(at answer: string_type\)", False),
])
def test_unusable_answers_name_the_problem_and_quote_nothing(text, match, cut):
    with pytest.raises(BadAnswer, match=match) as err:
        parse_answer(text, Out)
    assert "SECRET" not in str(err.value) and err.value.cut is cut


@pytest.mark.parametrize("text", [
    f'First {DRAFT}, and finally:\n{{"answer": "SECRET fin',  # a draft, then the answer, cut off in a string,
    f'First {DRAFT}, and finally:\n{{"answer": "x", "more": [1, 2',  # in a list,
    *(f'First {DRAFT}, and finally:\n{{"more": {rest}' for rest in ("", "tru", "f", "nul", "-", '"\\', '"\\u00e')),  # in a value
    *(f'First {DRAFT}, and finally:\n{{"more": {before}{number}' for before in ("", "[1, ")  # in a number
      for number in ("-", "1", "1.", "-1.", "2e", "2E", "2e-", "1.5E+", "-1.5e")),
    '{"answer": "x", "more": 1.',  # without a draft
    f'First {DRAFT}, or {GOOD}, and finally:\n{{"answer": ',  # two drafts
    f'{{"result": {GOOD}, "notes": [',  # a whole object inside one that is not finished
    f"{GOOD} {{", f"```json\n{GOOD}\n```\n{{\n",  # the price: one stray open brace at the very end
])
def test_a_text_that_stops_inside_an_object_is_cut_off_whatever_fits(text):
    with pytest.raises(BadAnswer, match="^its JSON stops before its end$") as err:
        parse_answer(text, Out)
    assert err.value.cut


@pytest.mark.parametrize("text", [
    f"In {{x}} and {{y, {GOOD}", f"{GOOD} as in {{x}}.", f"{GOOD} as in {{x", f"{{true}} {GOOD}", f"{GOOD} {{-}}",
    f'{GOOD} as in {{"n": 1.x', f'{GOOD} as in {{"n": "1"e', f"{GOOD} as in {{1.",  # no number is cut off here
    "{x} " * 40 + GOOD, "{x} " * 25 + GOOD + " {x}" * 25,
    f'I begin: {{"answer": [ ... no, here it is: {GOOD}', f'Draft {{"a": 1, then: {GOOD}',  # an object broken off earlier
])
def test_a_brace_outside_the_answer_that_starts_no_object_is_refused(text):
    """The price of the rule below: words with a brace in them, around a good answer. None of these is a cut-off."""
    with pytest.raises(BadAnswer, match="^there is a '{' outside the answer that starts no JSON object$") as err:
        parse_answer(text, Out)
    assert not err.value.cut


BROKEN = [
    "{'sections': [{'start_line': 1, 'level': 1, 'title_from_text': True, 'title': 'SECRET'}]}",
    "{sections: [{start_line: 1, level: 1}]}",
    '{"sections": [{"start_line": 1, "level": 1, "title_from_text": false, "title": "SEC\nRET"}]}',
    '{\n  // the sections\n  "sections": [{"start_line": 1, // a line\n "level": 1}]}',
]


@pytest.mark.parametrize("broken", BROKEN)
@pytest.mark.parametrize("first", [True, False])
def test_an_answer_in_broken_json_is_never_replaced_by_an_example(broken, first):
    text = f"{broken}\nAn empty one: {EMPTY}" if first else f"For example {EMPTY}. My answer:\n{broken}"
    with pytest.raises(BadAnswer, match="outside the answer that starts no JSON object") as err:
        parse_answer(text, TextResult)
    assert "SEC" not in str(err.value) and not err.value.cut


def test_an_answer_in_single_quotes_is_asked_again_and_named(paper_pdf):
    def quoted(prompt):
        return f"{json.loads(answer(prompt))}\nFor a part without headings: {{\"items\": []}}"

    mine = Calls(quoted)
    with pytest.raises(LlmCallFailed, match="after 2 attempts: .*a '{' outside the answer that starts no JSON object"):
        section_anything.section(paper_pdf, "quick", model_call=mine, settings=Settings(keep_strong="off"), **MINE)
    assert len(mine.prompts) == 2


@pytest.mark.parametrize("text, match", [
    (GOOD + " {x}" * 60 + DRAFT, "outside the answer that starts no JSON object"),  # a different answer, never reached
    (GOOD + " {x}" * 60, "outside the answer that starts no JSON object"),
    ("{x} " * 60 + GOOD, "too many open braces in it that start no JSON object"),  # the answer is never reached
    (GOOD + DRAFT + " {x}" * 60, "more than one JSON object"),
    (GOOD + ("{" + "x" * 19) * 10_000, "outside the answer that starts no JSON object"),
    (("{" + "x" * 19) * 10_000 + GOOD, "too many open braces in it that start no JSON object"),
])
def test_an_answer_among_too_many_broken_braces_is_refused_at_once(text, match):
    t0 = time.monotonic()
    with pytest.raises(BadAnswer, match=match) as err:
        parse_answer(text, Out)
    assert time.monotonic() - t0 < 2 and "SECRET" not in str(err.value) and not err.value.cut


def test_an_unusable_answer_is_retried_once_and_counted():
    replies = iter(["no json", '```json\n{"answer": "ok"}\n```'])
    usage = Usage()
    assert call_once(lambda p: (next(replies), 100, 10), usage=usage).answer == "ok"
    assert usage.calls == 2 and usage.input_tokens == 200
    for text, match in (("", "the answer is empty"), ("SECRET", "no JSON object")):
        mine = Calls(lambda p, text=text: text)
        with pytest.raises(LlmCallFailed, match=match) as err:
            call_once(mine)
        assert len(mine.prompts) == 2 and "SECRET" not in str(err.value)


REAL = {"sections": [{"start_line": n, "level": n, "title_from_text": True, "title": ""} for n in (1, 2)]}
NOT_FITTING = json.dumps(REAL).replace('"level": 2', '"level": 9')  # a level is 1 to 8


@pytest.mark.parametrize("text", [
    f"{NOT_FITTING}\nAn empty one: {EMPTY}", f"For example {EMPTY}. My answer: {NOT_FITTING}",
    f"{json.dumps({'answer': REAL})} e.g. {EMPTY}", json.dumps(REAL).replace('"title_from_text": true, ', "", 1) + EMPTY,
    f"{json.dumps(REAL['sections'])} or {EMPTY}",
])
def test_an_answer_that_does_not_fit_is_never_replaced_by_one_that_does(text):
    with pytest.raises(BadAnswer, match="more than one JSON object in it, and one of them does not fit the schema"):
        parse_answer(text, TextResult)


@pytest.mark.parametrize("keep", ["off", "ask"])
@pytest.mark.parametrize("mode", ["quick", "standard"])
def test_a_wrong_level_beside_an_example_is_asked_again_and_named(paper_pdf, mode, keep):
    empty = {"quick": '{"items": []}', "standard": EMPTY}[mode]

    def wrong(prompt):
        return answer(prompt).replace('"level": 1', '"level": 0', 1) + f"\nFor a part without headings: {empty}"

    opts = {**MINE, "settings": Settings(keep_strong=keep)}
    mine = Calls(wrong)
    with pytest.raises(LlmCallFailed, match="after 2 attempts: .*one of them does not fit the schema"):
        section_anything.section(paper_pdf, mode, model_call=mine, **opts)
    assert len(mine.prompts) == 2
    replies = iter([wrong])  # wrong once, then right: every section is there
    tree = section_anything.section(paper_pdf, mode, model_call=lambda p: next(replies, answer)(p), **opts)
    assert len(tree.sections) == 5 and tree.usage["calls"] == 2


@pytest.mark.parametrize("counts", [None, (100, 10), (100, 32_000)])
def test_an_answer_far_over_its_limit_is_refused_unread(monkeypatch, counts):
    """16 characters for each output token the call was allowed; not a cut-off, whatever the count says."""
    read = []
    monkeypatch.setattr(llm, "parse_answer", lambda text, *a, **k: read.append(len(text)) or parse_answer(text, *a, **k))
    longest = 16 * 32_000
    whole = '{"answer": "SECRET"}'.ljust(longest)
    assert call_once(lambda p: whole).answer == "SECRET" and read == [longest]
    mine, usage = Calls(lambda p: whole + " " if counts is None else (whole + " ", *counts)), Usage()
    with pytest.raises(LlmCallFailed, match="after 2 attempts: .*unusable answer.* it is longer than 512,000 characters") as err:
        call_once(mine, usage=usage)
    assert len(mine.prompts) == 2 and read == [longest] and "SECRET" not in str(err.value) and not _cut_off(err.value)
    each = (longest + 1) * 1.13 if counts is None else counts[1]
    assert usage.output_tokens == pytest.approx(2 * each, abs=2)
    blank = Usage()  # by its length too, as it is neither empty nor cut off
    with pytest.raises(LlmCallFailed, match="longer than"):
        call_once(lambda p: " " * (longest + 1), usage=blank)
    assert blank.output_tokens == pytest.approx(2 * longest * 1.13, abs=4)
    short = Calls(lambda p: ('{"answer": "ok"}'.ljust(16 * p.max_output_tokens + 1), 100, 10))  # the limit of that call
    with pytest.raises(LlmCallFailed, match=r"longer than [\d,]+ characters"):
        call_once(short, cap=0.01)
    assert short.prompts[0].max_output_tokens < 32_000


@pytest.mark.parametrize("mode", ["quick", "standard"])
def test_an_example_beside_the_answer_never_takes_its_place(paper_pdf, mode):
    """An empty list fits every answer format: taken for the answer, it would lose every heading without a word."""
    empty = {"quick": '{"items": []}', "standard": '{"sections": []}'}[mode]
    mine = Calls(lambda p: f"{answer(p)}\n\nFor a part without headings I would answer {empty}")
    with pytest.raises(LlmCallFailed, match="after 2 attempts: .*more than one JSON object in it fits the schema"):
        section_anything.section(paper_pdf, mode, model_call=mine, **MINE)
    assert len(mine.prompts) == 2


@pytest.mark.parametrize("reply", ['{"answer": "x', ("no json", 10, 32_000)])
def test_a_cut_off_answer_is_reported_as_one(reply):
    with pytest.raises(LlmCallFailed, match="cut off") as err:
        call_once(lambda p: reply)
    assert _cut_off(err.value)


STOPPED = 'Draft: {"answer": "draft"}\nNow the final answer:'


@pytest.mark.parametrize("out", [32_000, 32_001, 50_000])
def test_words_around_an_object_at_the_output_limit_are_a_cut_off(out):
    """The text may have stopped before the real answer's brace; the same for a fence around one object."""
    for text in (STOPPED, f"```json\n{GOOD}\n```"):
        with pytest.raises(LlmCallFailed, match="after 2 attempts: .*answer cut off at max_tokens=32000") as err:
            call_once(lambda p, text=text: (text, 100, out))
        assert _cut_off(err.value)
    assert call_once(lambda p: (GOOD, 100, out)).answer == "a {b} ```c```"  # the object alone is whole


@pytest.mark.parametrize("text", ["", "  \n "])
def test_an_empty_reply_at_the_output_limit_is_a_cut_off(text):
    """A model that spends the whole limit on reasoning it does not show returns no text."""
    with pytest.raises(LlmCallFailed, match="answer cut off at max_tokens=32000") as err:
        call_once(lambda p: (text, 100, p.max_output_tokens))
    assert _cut_off(err.value)


@pytest.mark.parametrize("counts", [(100, 31_999), (100, None), None])
def test_below_the_limit_or_without_an_output_count_one_object_is_taken(counts):
    """Without a count the cut-off cannot be seen: the stated limit of the rule."""
    assert call_once(lambda p: STOPPED if counts is None else (STOPPED, *counts)).answer == "draft"


@pytest.mark.parametrize("counted", [True, False])
def test_a_window_that_stops_after_a_draft_is_read_as_two_halves(counted):
    def call(prompt):
        text = answer(prompt)
        if len(text) <= 3000:
            return text, 1000, 500
        text = f"Draft: {EMPTY}\nNow the final answer:"
        return (text, 1000, prompt.max_output_tokens) if counted else text

    usage, run = _windows(_doc(1), call, 1.0, coverage_retry=False)
    assert len(run()) == (50 if counted else 0) and len(usage.window_splits) == counted


@pytest.mark.parametrize("draft", ["", f"A first idea: {EMPTY}\nThe answer: "])
@pytest.mark.parametrize("number", [False, True])
def test_a_cut_off_window_is_read_as_two_halves(draft, number):
    def call(prompt):
        text = answer(prompt)
        if len(text) <= 3000:
            return text
        if number:  # a model that writes levels as 1.0, stopped after the point
            text = text.replace('"level": 1', '"level": 1.0')
            return draft + text[:text.index("1.0", 2500) + 2]
        return draft + text[:3000]

    ext = _doc(1)
    usage, run = _windows(ext, call, 1.0)
    usage_all, run_all = _windows(ext, answer, 1.0)
    found = [(s.start_line, s.number) for s in run()]
    assert found == [(s.start_line, s.number) for s in run_all()] and len(found) == 50
    assert len(usage.window_splits) == 1 and usage_all.window_splits == []


# ── errors ──


@pytest.mark.parametrize("bad, got", [
    (None, "NoneType"), (b"{}", "bytes"), ({"answer": "SECRET"}, "dict"), (("SECRET", 1), r"a tuple \(str, int\)"),
    (("x", -1, 2), "a tuple"), (("x", 1.5, 2), "a tuple"), (("x", True, 2), "a tuple"), ((None, 1, 2), "a tuple"),
    (("x", 10**400, 2), "a tuple"), (("x", 1, 10**12 + 1), "a tuple"),
])
def test_a_wrong_return_type_is_an_error_and_not_retried(bad, got):
    mine, usage = Calls(lambda p: bad), Usage()
    with pytest.raises(LlmCallFailed, match=f"model_call returned {got}.*not retried") as err:
        call_once(mine, usage=usage)
    assert len(mine.prompts) == 1 and "SECRET" not in str(err.value)
    assert usage.output_tokens == 32_000 and usage.estimated_calls == 1  # nothing to count: the whole amount held


def test_a_returned_coroutine_is_a_wrong_return(recwarn):
    async def ask():
        return "{}"

    with pytest.raises(LlmCallFailed, match="model_call returned coroutine"):
        call_once(lambda p: ask())
    gc.collect()  # the warning comes when the coroutine is collected
    assert not [w for w in recwarn if "never awaited" in str(w.message)]


@pytest.mark.parametrize("error", [ValueError("SECRET TEXT"), StopIteration(), TimeoutError("mine"), KeyError("SECRET")])
def test_an_exception_is_retried_once_then_chained(error, caplog):
    def call(_prompt):
        raise error

    mine, usage = Calls(call), Usage()
    with pytest.raises(LlmCallFailed, match=f"after 2 attempts: {type(error).__name__}") as err:
        call_once(mine, usage=usage)
    assert len(mine.prompts) == 2 and err.value.__cause__ is error
    assert "SECRET" not in str(err.value) and "SECRET" not in caplog.text
    assert usage.cost_usd == 0 and usage.calls == 0 and usage.reserved_usd == 0


@pytest.mark.parametrize("error", [asyncio.CancelledError("SECRET"), GeneratorExit("SECRET")])
def test_exceptions_that_python_keeps_apart_are_errors_too(error):
    def call(_prompt):
        raise error

    with pytest.raises(LlmCallFailed, match=f"after 2 attempts: .*model_call raised {type(error).__name__}$") as err:
        call_once(call)
    assert err.value.__cause__ is error


@pytest.mark.parametrize("kind", [KeyboardInterrupt, SystemExit])
def test_the_ways_to_end_a_program_pass_through(kind):
    mine = Calls(lambda p: (_ for _ in ()).throw(kind()))
    with pytest.raises(kind):
        call_once(mine)
    assert len(mine.prompts) == 1


class Http(Exception):
    """An error with an HTTP status where clients put it: `where` is the attribute."""

    def __init__(self, status: int, where: str = "status_code", headers=None, on_response: bool = True) -> None:
        super().__init__("SECRET")
        if where == "response":
            self.response = SimpleNamespace(status_code=status, headers=headers or {})
        else:
            setattr(self, where, status)
            if headers is not None and on_response:
                self.response = SimpleNamespace(headers=headers)
            elif headers is not None:
                self.headers = headers


def failing(*args, **opts):
    def call(_prompt):
        raise Http(*args, **opts)

    return Calls(call)


@pytest.mark.parametrize("where", ["status_code", "response", "status", "code"])
def test_http_statuses_follow_the_providers_rules(waits, where):
    final = failing(401, where)
    with pytest.raises(LlmCallFailed, match="after 1 attempt: .*not retried"):
        call_once(final)
    assert len(final.prompts) == 1 and waits == []
    refused = failing(429, where)
    with pytest.raises(LlmCallFailed, match="turned away 7 times"):
        call_once(refused)
    assert len(refused.prompts) == 1 + llm.MAX_REFUSED and waits == [1.0, 2.0, 4.0, 8.0, 16.0, 30.0]  # today's limit


def test_the_retry_sentence_of_the_page_is_true(waits):
    """docs/MODEL-CALL.md, "Errors": the calls and the waits for every status."""
    for status in range(400, 600):
        waits.clear()
        mine = failing(status)
        with pytest.raises(LlmCallFailed):
            call_once(mine)
        want = ((1, 0) if status in (400, 401, 402, 403, 404, 413, 422) else (7, 6) if status in (429, 503, 529)
                else (2, 1) if status in (408, 409) or status >= 500 else (2, 0))
        assert (len(mine.prompts), len(waits)) == want, status
    errors = iter([Http(429)] * 6 + [Http(500)] * 2)
    mine = Calls(lambda p: (_ for _ in ()).throw(next(errors)))
    with pytest.raises(LlmCallFailed, match="after 8 attempts"):  # the most one call can take
        call_once(mine)
    no_credit = Http(429)
    no_credit.type = "insufficient_quota"
    for error in (Http(429, headers={"X-Should-Retry": "false"}), no_credit):
        mine = Calls(lambda p, error=error: (_ for _ in ()).throw(error))
        with pytest.raises(LlmCallFailed, match="after 1 attempt"):
            call_once(mine)


class Num:
    """An integer type of a client's own."""

    def __init__(self, n: int) -> None:
        self.n = n

    def __index__(self) -> int:
        return self.n


def test_what_is_read_first_from_an_error(waits):
    """docs/MODEL-CALL.md: the error's own `status_code`, then its response's; a status is a whole number as a count is.
    When both carry headers, the response's win."""
    def calls(error):
        mine = Calls(lambda p: (_ for _ in ()).throw(error))
        with pytest.raises(LlmCallFailed):
            call_once(mine)
        return len(mine.prompts)

    own = Http(429)
    own.response = SimpleNamespace(status_code=500, headers={"Retry-After": "3"})
    own.headers = {"retry-after": "9"}
    assert calls(own) == 7 and waits == [3.0] * 6
    assert calls(Http(Num(401))) == 1 and calls(Http(True, "code")) == 2
    flag = Http(True)
    flag.status = 401  # a flag is not a status: the next place is read
    assert calls(flag) == 1


def _urllib_error(**headers: str) -> urllib.error.HTTPError:
    message = Message()
    for name, value in headers.items():
        message[name.replace("_", "-")] = value
    return urllib.error.HTTPError("http://localhost", 429, "SECRET", message, None)


@pytest.mark.parametrize("error", [
    Http(429, headers={"retry-after": "7"}), Http(429, headers={"Retry-After": "7"}), Http(429, "response", {"RETRY-AFTER": 7}),
    Http(429, "status", {"Retry-After": "7"}, on_response=False), _urllib_error(Retry_After="7"),
])
def test_the_wait_a_server_asks_for_is_kept(waits, error):
    errors = iter([error])

    def call(_prompt):
        for exc in errors:
            raise exc
        return '{"answer": "ok"}'

    assert call_once(call).answer == "ok" and waits == [7.0]


@pytest.mark.parametrize("value", ["inf", "-inf", "nan", "1e999"])
def test_a_wait_that_is_no_number_of_seconds_is_not_kept(waits, value):
    """The library's own wait is used, and the next try is made."""
    mine = failing(500, headers={"retry-after": value})
    with pytest.raises(LlmCallFailed, match="after 2 attempts"):
        call_once(mine)
    assert waits == [1.0]


class Awkward(Exception):
    @property
    def response(self):
        raise RuntimeError("SECRET: no response was set")


class Unreadable(Exception):
    @property
    def status_code(self):
        raise RuntimeError("SECRET: closed")


@pytest.mark.parametrize("error", [Awkward(), Unreadable(), Http(429, headers={"retry-after": ["7"]}),
                                   Http(429, headers={"retry-after": object()})])
def test_an_error_that_cannot_be_read_is_still_the_cause(waits, error):
    mine = Calls(lambda p: (_ for _ in ()).throw(error))
    with pytest.raises(LlmCallFailed, match=f"after 2 attempts: {type(error).__name__}") as err:
        call_once(mine)
    assert err.value.__cause__ is error and "SECRET" not in str(err.value) and waits == []


def test_retry_after_is_kept_and_a_dropped_connection_waits(waits):
    errors = iter([Http(429, "response", {"retry-after": "7"}), ConnectionResetError()])

    def call(_prompt):
        exc = next(errors, None)
        if exc is not None:
            raise exc
        return '{"answer": "ok"}'

    assert call_once(call).answer == "ok" and waits == [7.0, 2.0]


def test_a_call_past_its_time_limit_is_given_up_and_counted(monkeypatch):
    monkeypatch.setattr(llm, "_now", lambda: 0.0)  # the retry rule's clock: a slow machine takes no try away
    hold, begun = threading.Event(), threading.Semaphore(0)

    def call(_prompt):
        begun.release()
        hold.wait(20)
        return "late"

    usage = Usage()
    t0 = time.monotonic()
    try:
        with pytest.raises(LlmCallFailed, match="after 2 attempts: .*no answer within 0.1 s"):
            call_once(call, usage=usage, llm_timeout_seconds=0.1)
        assert time.monotonic() - t0 < 10  # the run does not wait for the threads left behind
        assert begun.acquire(timeout=20) and begun.acquire(timeout=20) and not begun.acquire(blocking=False)
    finally:
        hold.set()
    assert usage.calls == usage.estimated_calls == 2 and usage.output_tokens == 64_000 and usage.cost_usd > 0
    assert usage.reserved_usd == 0


def test_a_call_cancelled_while_it_runs_is_counted_at_its_hold():
    hold, begun = threading.Event(), threading.Event()
    records = []

    async def sink(entry):
        records.append(entry)

    def call(_prompt):
        begun.set()
        hold.wait(20)
        return "late"

    usage = Usage(sink=sink)
    s = api._with_model_call(Settings(prices=PRICES), call, "quick", "mine")

    async def go():
        task = asyncio.ensure_future(llm.structured(model="mine", system="s", user="u", schema=Out, usage=usage,
                                                    cost_cap_usd=1.0, step="t", settings=s))
        await asyncio.to_thread(begun.wait, 20)
        held = usage.reserved_usd
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return held

    try:
        held = asyncio.run(go())
    finally:
        hold.set()
    assert usage.cost_usd == pytest.approx(held) and held > 0 and usage.reserved_usd == 0
    assert usage.calls == usage.estimated_calls == 1 and usage.output_tokens == 32_000
    assert [(r["error"], r["output_tokens"]) for r in records] == [("cancelled", 32_000)]


def test_a_call_cancelled_before_it_starts_counts_nothing(monkeypatch):
    """The wait before a retry is cancelled: the first try raised, the second never started."""
    waiting = asyncio.Event()

    async def sleep(_seconds):
        waiting.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(llm, "_sleep", sleep)
    mine, usage = failing(429), Usage()
    s = api._with_model_call(Settings(prices=PRICES), mine, "quick", "mine")

    async def go():
        task = asyncio.ensure_future(llm.structured(model="mine", system="s", user="u", schema=Out, usage=usage,
                                                    cost_cap_usd=1.0, step="t", settings=s))
        await waiting.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(go())
    assert len(mine.prompts) == 1 and usage.calls == usage.estimated_calls == 0 and usage.cost_usd == 0


def test_windows_stopped_by_a_failed_one_are_counted():
    hold, together = threading.Event(), threading.Barrier(3, timeout=20)
    first = threading.Lock()

    def call(prompt):
        if first.acquire(blocking=False):
            return answer(prompt), 1000, 500
        together.wait()
        if "lines 150–299 " in prompt.user:
            raise Http(401)
        hold.wait(20)
        return "late"

    usage, run = _windows(_doc(4), call, 1.0, parallel=True)
    try:
        with pytest.raises(LlmCallFailed):
            run()
    finally:
        hold.set()
    assert usage.calls == 3 and usage.estimated_calls == 2 and usage.output_tokens == 500 + 2 * 32_000


@pytest.mark.parametrize("counted", [True, False])
def test_windows_that_meet_the_cap_midway_step_down_and_are_counted_once(monkeypatch, counted):
    """Windows 2 to 5 run together. Window 3 answers with a long text that is no answer and costs more than the cap, so it
    is not asked again. Window 2, before it, is waited for; windows 4 and 5 are stopped while they run. The run ends in
    `free`."""
    monkeypatch.setattr(pipeline.BY_ID["llm_text"], "window_chars", 10_000)
    monkeypatch.setattr(api, "extract_pdf", lambda *_a, **_k: _doc(5))
    hold, together, first, records = threading.Event(), threading.Barrier(4, timeout=20), threading.Lock(), []

    async def sink(entry):
        records.append(entry)

    def call(prompt):
        text = answer(prompt)
        if not first.acquire(blocking=False):
            together.wait()
            if "lines 300–449 " in prompt.user:
                text = "x" * 700_000  # the function did not keep to the limit it was given
            elif "lines 150–299 " not in prompt.user:
                hold.wait(20)
        return (text, 9_000, len(text) // 4 if len(text) < 700_000 else 700_000) if counted else text

    mine, usage = Calls(call), Usage(sink=sink)
    try:
        tree = section_anything.section("x.pdf", "standard", model_call=mine, model="mine", parallel_windows=True, usage=usage,
                                        max_usd=0.60, prices={"mine": {"input": 1.0, "output": 1.0}})
    finally:
        hold.set()
    assert tree.mode == "free" and tree.model is None and len(tree.sections) == 250
    stopped, skipped = tree.downgraded
    note = "" if counted else r" \(an estimate: model_call did not give every call's token counts\)"
    assert re.match(r"standard: Run stopped at \$\d\.\d\d" + note + r": the next call would pass the \$0\.60 per-document cap", stopped)
    assert re.match(r"quick: estimated \$\d\.\d\d, over the \$0\.60 per-document cap", skipped)
    assert len(mine.prompts) == len(records) == tree.usage["calls"] == 5
    assert [r["error"] for r in records].count("cancelled") == 2
    estimated = 2 if counted else 5
    assert tree.usage["estimated_calls"] == estimated
    assert sum(f"{estimated} of 5 model calls came without usable token counts" in w for w in tree.warnings) == 1
    assert tree.cost_usd == pytest.approx(sum(r["cost_usd"] for r in records), abs=1e-4) and tree.cost_usd > 0.60
    assert all(r["output_tokens"] == 32_000 for r in records if r["error"] == "cancelled")  # each at its hold, once
    assert usage.reserved_usd == 0 and usage.in_flight == 0


def test_call_records_have_the_built_in_path_s_keys(paper_pdf, monkeypatch):
    def records(**opts):
        seen: list[dict] = []

        async def sink(entry):
            seen.append(entry)

        usage = Usage(sink=sink)
        section_anything.section(paper_pdf, "quick", usage=usage, **opts)
        return seen, usage

    mine, usage = records(model_call=answer, **MINE)
    _fake(monkeypatch)
    theirs, _ = records(api_key="sk-test")
    assert list(mine[0]) == list(theirs[0]) and mine[0]["status"] == "ok" and mine[0]["prompt_text"] is None
    assert usage.by_step == {"review batch 1/1": mine[0]["cost_usd"]} and len(usage.attempt_stats) == 1


# ── the thread of a call ──

WHO = contextvars.ContextVar("who", default="nobody")


def test_a_call_runs_on_a_daemon_thread_with_the_caller_s_context():
    """A thread that is no daemon would hold up the end of the program when the function hangs."""
    seen = []

    def call(_prompt):
        seen.append((threading.current_thread().daemon, WHO.get()))
        return '{"answer": "ok"}'

    token = WHO.set("caller")
    try:
        call_once(call)
    finally:
        WHO.reset(token)
    assert seen == [(True, "caller")]


def _given_up(hold: threading.Event, threads: list):
    """Give up a call that is still running; then it can end when `hold` is set."""
    def call(_prompt):
        threads.append(threading.current_thread())
        hold.wait(20)
        return "late"

    async def go():
        with pytest.raises(TimeoutError):
            async with asyncio.timeout(0.05):
                await in_thread(call, ModelPrompt("s", "u", {}, 1))

    return go()


def test_a_late_answer_to_a_run_that_goes_on_is_dropped():
    hold, threads, problems = threading.Event(), [], []

    async def go():
        asyncio.get_running_loop().set_exception_handler(lambda _loop, context: problems.append(context))
        await _given_up(hold, threads)
        hold.set()
        await asyncio.to_thread(threads[0].join, 20)
        for _ in range(3):
            await asyncio.sleep(0)  # the late answer reaches the loop

    asyncio.run(go())
    assert not threads[0].is_alive() and problems == []


def test_a_late_answer_to_a_run_that_has_ended_is_dropped(monkeypatch):
    hold, threads, problems = threading.Event(), [], []
    monkeypatch.setattr(threading, "excepthook", problems.append)
    asyncio.run(_given_up(hold, threads))
    hold.set()
    threads[0].join(20)
    assert not threads[0].is_alive() and problems == []


# ── calls at the same time ──


def test_documents_and_windows_overlap_whatever_base_url_is_set(paper_pdf, monkeypatch, caplog):
    """A base URL of one's own makes the built-in providers' calls go one at a time. It is not the function's."""
    monkeypatch.setenv("SECTIONANY_BASE_URL", "http://localhost:1")
    monkeypatch.setenv("SECTIONANY_LLM_STALL_SECONDS", "5")
    documents = threading.Barrier(3, timeout=20)
    results = list(section_anything.section_many([paper_pdf] * 3, "quick", workers=3, model_call=Calls(
        lambda p: documents.wait() is not None and answer(p)), **MINE))
    assert [r.tree.mode for r in results] == ["quick"] * 3 and "one at a time" not in caplog.text
    windows, first = threading.Barrier(3, timeout=20), threading.Lock()

    def call(prompt):
        if not first.acquire(blocking=False):
            windows.wait()
        return answer(prompt), 1000, 500

    usage, run = _windows(_doc(4), call, 1.0, parallel=True)
    assert len(run()) == 200 and usage.calls == 4


def test_windows_read_together_call_the_function_from_several_threads():
    barrier = threading.Barrier(3, timeout=20)  # windows 2 to 4 must be in the function together
    lock, seen = threading.Lock(), []

    def call(prompt):
        with lock:
            seen.append(threading.get_ident())
            first = len(seen) == 1
        if not first:
            barrier.wait()
        return answer(prompt), 1000, 500

    ext = _doc(4)
    usage, run = _windows(ext, call, 1.0, parallel=True)
    together = [(s.start_line, s.level, s.number) for s in run()]
    _, run_serial = _windows(ext, answer, 1.0)
    assert together == [(s.start_line, s.level, s.number) for s in run_serial()] and len(together) == 200
    assert usage.calls == 4 and usage.input_tokens == 4000 and usage.in_flight == 0 and usage.reserved_usd == 0


def test_an_async_caller_s_loop_stays_free(paper_pdf):
    async def go():
        ticks, hold = [], threading.Event()

        async def tick():
            while not hold.is_set():
                ticks.append(1)
                if len(ticks) > 20:
                    hold.set()
                await asyncio.sleep(0.005)

        def call(prompt):
            return hold.wait(20) and answer(prompt)

        tree, _ = await asyncio.gather(section_anything.asection(paper_pdf, "quick", model_call=call, **MINE), tick())
        return tree, ticks

    tree, ticks = asyncio.run(go())
    assert tree.mode == "quick" and len(ticks) > 20


# ── the built-in providers are left alone ──


def test_built_in_requests_are_the_same_before_and_after_a_model_call_run(paper_pdf, monkeypatch):
    def requests(mode, **opts):
        fake = _fake(monkeypatch)
        tree = section_anything.section(paper_pdf, mode, api_key="sk-test", **opts)
        return fake.requests, {**tree.to_dict(), "seconds": 0}

    for mode in ("quick", "standard"):
        before = requests(mode)
        section_anything.section(paper_pdf, mode, model_call=answer, **MINE)
        assert requests(mode) == before == requests(mode, model_call=None)
        sent = before[0][0]
        assert set(sent) == {"model", "messages", "response_format", "reasoning_effort", "max_completion_tokens"}
        assert "ANSWER FORMAT" not in sent["messages"][0]["content"]


def test_writer_calls_can_run_together():
    s = api._with_model_call(Settings(prices=PRICES, base_url="http://localhost:1"), answer, "standard", "mine")
    assert guidance._writer_pool("mine", s, Usage(), 1.0, ["a", "b"], None) == 2


# ── the public text ──


def _public(name: str) -> str:
    path = REPO / name
    if not path.is_file():
        pytest.skip(f"{name} is not here: the tests run without the repository")
    return path.read_text(encoding="utf-8")


@pytest.mark.parametrize("name", ["README.md", "docs/MODEL-CALL.md"])
@pytest.mark.parametrize("counts", [True, False])
def test_the_printed_example_runs(paper_pdf, monkeypatch, name, counts):
    code = next(b for b in re.findall(r"```python\n(.*?)```", _public(name), re.S) if "model_call=ask" in b)
    line = "return reply.text, reply.input_tokens, reply.output_tokens"
    assert line in code
    asked = []

    class Client:
        def generate(self, prompt, max_tokens):
            asked.append(max_tokens)
            return SimpleNamespace(text=answer(prompt), input_tokens=900, output_tokens=90)

    monkeypatch.chdir(paper_pdf.parent)
    names = {"my_client": Client()}
    exec(compile(code if counts else code.replace(line, "return reply.text"), name, "exec"), names)
    tree = names["tree"]
    assert tree.mode == "quick" and len(tree.sections) == 5 and asked == [32_000]
    assert tree.usage.get("estimated_calls", 0) == (0 if counts else 1)
    assert bool(tree.warnings) is not counts


def test_the_stability_page_lists_the_new_names():
    page = _public("docs/STABILITY.md")
    from section_anything import model_call

    for name in model_call.__all__:
        assert hasattr(model_call, name) and f"`{name}`" in page.replace("section_anything.model_call.", "")
    said, stated = re.search(r"May change \((\d+)\):\n\n(.*?)\n\nPrivate", page, re.S).groups()
    names = [n for n in re.findall(r"`([\w.]+)`", stated)
             if n not in ("__all__", "section_anything.llm.Usage", "model_call")]  # an alias and two words, not names
    assert len(names) == len(set(names)) == int(said)
