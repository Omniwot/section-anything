"""The user's own model call (`model_call`): its contract, the cost cap with and without token counts, answers wrapped in
prose, errors, and the runs it must leave alone. Every model here is a plain function; no network, no key."""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import pickle
import re
import threading
import time
from types import SimpleNamespace

import pytest
from conftest import body, write_pdf
from pydantic import BaseModel
from test_modes import _fake
from test_parallel_windows import _doc, _strategy

import section_anything
import section_anything.api as api
import section_anything.guidance as guidance
import section_anything.llm as llm
from section_anything import pipeline
from section_anything import ConfigError, CostCapExceeded, LlmCallFailed, Settings, UnpricedModelError, Usage
from section_anything.model_call import BadAnswer, ModelPrompt, parse_answer
from section_anything.strategies.base import Context
from section_anything.strategies.llm_text import _cut_off

PRICES = {"mine": {"input": 0.10, "output": 0.50}}
MINE = {"model": "mine", "prices": PRICES}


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


def test_async_functions_are_refused(paper_pdf):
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
    held = api._with_model_call(s, mine, "quick", "mine")
    assert held.with_overrides(max_usd_per_doc=0.1)._model_call is mine  # a changed copy never falls back to a provider


def test_provider_settings_from_the_environment_do_not_matter(paper_pdf, monkeypatch):
    monkeypatch.setenv("SECTIONANY_PROVIDER", "anthropic")
    monkeypatch.setenv("SECTIONANY_BASE_URL", "http://localhost:1")
    mine = Calls()
    assert section_anything.section(paper_pdf, "quick", model_call=mine, **MINE).mode == "quick"
    s = api._with_model_call(Settings(), mine, "quick", "claude-haiku-5-5")
    assert not llm.can_ask_count("claude-haiku-5-5", s)  # the token-count endpoint is never asked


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
    assert any("the tokens and the cost are an estimate" in w and "1 of 1 model call," in w for w in tree.warnings)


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
    with pytest.raises(CostCapExceeded):
        run()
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


def test_a_price_of_zero_means_no_cap():
    usage = Usage()
    assert call_once(lambda p: '{"answer": "ok"}', cap=0.0, usage=usage, prices={"mine": {"input": 0, "output": 0}}).answer
    assert usage.cost_usd == 0 and usage.estimated_calls == 1


# ── answers ──

GOOD = '{"answer": "a {b} ```c```"}'


@pytest.mark.parametrize("text", [
    GOOD, f"\n {GOOD} \n", f"```json\n{GOOD}\n```", f"```\n{GOOD}\n```",
    f"Here is the result:\n\n```json\n{GOOD}\n```\nLet me know if you need more.", f"Sure. {GOOD} Done.",
    'First I thought {"answer": "a draft"}, but the final answer is:\n' + GOOD, "With {braces} and {\"other\": 1}: " + GOOD,
])
def test_answers_in_fences_and_prose(text):
    assert parse_answer(text, Out).answer == "a {b} ```c```"


@pytest.mark.parametrize("text, match, cut", [
    ("", "is empty", False), ("  \n", "is empty", False), ("I cannot do that.", "no JSON object", False),
    ("{not json}", "cannot be read", False), ('{"reply": "SECRET"}', r"does not fit the schema \(at answer: missing\)", False),
    ('{"answer": "SECRET', "stops before its end", True), ('```json\n{"answer": "x", "more": [1, 2', "stops before", True),
    ("{" * 5000, "cannot be read", False), ('{"a":' * 5000, "stops before|cannot be read", None),
    ('{"answer": ' + "9" * 5000 + "}", "does not fit|cannot be read", False),
])
def test_unusable_answers_name_the_problem_and_quote_nothing(text, match, cut):
    with pytest.raises(BadAnswer, match=match) as err:
        parse_answer(text, Out)
    assert "SECRET" not in str(err.value) and (cut is None or err.value.cut is cut)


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


@pytest.mark.parametrize("reply", ['{"answer": "x', ("no json", 10, 32_000)])
def test_a_cut_off_answer_is_reported_as_one(reply):
    with pytest.raises(LlmCallFailed, match="cut off") as err:
        call_once(lambda p: reply)
    assert _cut_off(err.value)


def test_a_cut_off_window_is_read_as_two_halves():
    def call(prompt):
        text = answer(prompt)
        return text[:3000] if len(text) > 3000 else text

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


def test_a_cancelled_error_of_its_own_does_not_cancel_the_run():
    def call(_prompt):
        raise asyncio.CancelledError

    with pytest.raises(LlmCallFailed, match="raised CancelledError"):
        call_once(call)


class Http(Exception):
    def __init__(self, status: int, where: str = "own", **headers: str) -> None:
        super().__init__("SECRET")
        self.response = SimpleNamespace(status_code=status, headers=headers)
        if where == "own":
            self.status_code = status
        elif where == "code":
            self.code, self.response = status, None


@pytest.mark.parametrize("where", ["own", "response", "code"])
def test_http_statuses_follow_the_providers_rules(waits, where):
    def failing(status):
        def call(_prompt):
            raise Http(status, where)
        return Calls(call)

    final = failing(401)
    with pytest.raises(LlmCallFailed, match="after 1 attempt: .*not retried"):
        call_once(final)
    assert len(final.prompts) == 1 and waits == []
    refused = failing(429)
    with pytest.raises(LlmCallFailed, match="turned away 7 times"):
        call_once(refused)
    assert len(refused.prompts) == 1 + llm.MAX_REFUSED and waits == [1.0, 2.0, 4.0, 8.0, 16.0, 30.0]  # today's limit


def test_retry_after_is_kept_and_a_dropped_connection_waits(waits):
    errors = iter([Http(429, "response", **{"retry-after": "7"}), ConnectionResetError()])

    def call(_prompt):
        exc = next(errors, None)
        if exc is not None:
            raise exc
        return '{"answer": "ok"}'

    assert call_once(call).answer == "ok" and waits == [7.0, 2.0]


def test_a_call_past_its_time_limit_is_given_up_and_counted():
    hold = threading.Event()
    mine, usage = Calls(lambda p: hold.wait(20) and "late"), Usage()
    t0 = time.monotonic()
    try:
        with pytest.raises(LlmCallFailed, match="no answer within 0.1 s"):
            call_once(mine, usage=usage, llm_timeout_seconds=0.1)
        assert time.monotonic() - t0 < 10  # the run does not wait for the thread left behind
    finally:
        hold.set()
    assert 1 <= len(mine.prompts) <= 2
    assert usage.calls == usage.estimated_calls == len(mine.prompts)
    assert usage.output_tokens == 32_000 * len(mine.prompts) and usage.cost_usd > 0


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


# ── calls at the same time ──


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


def test_writer_calls_can_run_together(monkeypatch):
    s = api._with_model_call(Settings(prices=PRICES, base_url="http://localhost:1"), answer, "standard", "mine")
    assert guidance._writer_pool("mine", s, Usage(), 1.0, ["a", "b"], None) == 2
