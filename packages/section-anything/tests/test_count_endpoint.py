"""Claude models on Anthropic's own API: the token-count endpoint is asked for a prompt's real size when the cap
check's byte count would cost the call something, at most once per call, never when it cannot help, and never for a
prompt that is not then sent. Every request is in the call records. No network: the real `anthropic` client runs over
a mocked HTTP transport."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import re

import pytest
from pydantic import BaseModel

import section_anything.llm as llm
from section_anything import CostCapExceeded, Settings
from section_anything.extract import Extraction, Line, Page
from section_anything.strategies import llm_text
from section_anything.strategies.base import Context
from section_anything.strategies.llm_text import LlmTextStrategy, TextResult

try:
    import anthropic
    import httpx2
except ImportError:
    anthropic = httpx2 = None
pytestmark = pytest.mark.skipif(anthropic is None, reason="needs the anthropic extra")

HAIKU = "claude-haiku-5-5"
STEP = 100_000  # the model's price step, in prompt tokens


class Out(BaseModel):
    answer: str


def sse(text: str, input_tokens: int, output_tokens: int = 200, stop_reason: str = "end_turn") -> bytes:
    usage = {"input_tokens": input_tokens, "output_tokens": 1, "cache_read_input_tokens": 0,
             "cache_creation_input_tokens": 0}
    events = [
        ("message_start", {"type": "message_start", "message": {
            "id": "msg_test", "type": "message", "role": "assistant", "content": [], "model": HAIKU,
            "stop_reason": None, "stop_sequence": None, "usage": usage}}),
        ("content_block_start", {"type": "content_block_start", "index": 0,
                                 "content_block": {"type": "text", "text": ""}}),
        ("content_block_delta", {"type": "content_block_delta", "index": 0,
                                 "delta": {"type": "text_delta", "text": text}}),
        ("content_block_stop", {"type": "content_block_stop", "index": 0}),
        ("message_delta", {"type": "message_delta", "delta": {"stop_reason": stop_reason, "stop_sequence": None},
                           "usage": {"output_tokens": output_tokens}}),
        ("message_stop", {"type": "message_stop"}),
    ]
    return "".join(f"event: {name}\ndata: {json.dumps(data)}\n\n" for name, data in events).encode()


class Api:
    """Stands in for the provider. `count` decides the token-count endpoint's answer: a number of tokens per byte
    of the prompt text, a fixed integer, or "404" / "500" / "html" / "timeout" / "zero". Messages are billed
    `bill` tokens per byte of the prompt text (or a fixed integer) and answered with `answer`."""

    def __init__(self, count, bill=0.46, answer: str = '{"answer": "ok"}', cut_first: bool = False) -> None:
        self.count, self.bill, self.answer, self.cut_first = count, bill, answer, cut_first
        self.paths: list[str] = []
        self.count_bodies: list[dict] = []
        self.message_bodies: list[dict] = []

    @staticmethod
    def _size(body: dict) -> int:
        user = body["messages"][0]["content"]
        return len(f'{body["system"]}\n\n{user}'.encode())

    def _tokens(self, how, body: dict) -> int:
        return how if isinstance(how, int) else int(self._size(body) * how)

    def handler(self, request):
        body = json.loads(request.content)
        self.paths.append(request.url.path)
        if request.url.path.endswith("/count_tokens"):
            self.count_bodies.append(body)
            if self.count == "404":
                return httpx2.Response(404, json={"type": "error", "error": {"type": "not_found_error", "message": "x"}})
            if self.count == "500":
                return httpx2.Response(500, json={"type": "error", "error": {"type": "api_error", "message": "x"}})
            if self.count == "html":
                return httpx2.Response(200, headers={"content-type": "text/html"}, content=b"<html>gateway</html>")
            if self.count == "timeout":
                raise httpx2.ReadTimeout("made up", request=request)
            if self.count == "zero":
                return httpx2.Response(200, json={"input_tokens": 0})
            return httpx2.Response(200, json={"input_tokens": self._tokens(self.count, body)})
        self.message_bodies.append(body)
        cut = self.cut_first and len(self.message_bodies) == 1
        return httpx2.Response(200, headers={"content-type": "text/event-stream", "request-id": "req_test"},
                               content=sse('{"answer": ' if cut else self.answer, self._tokens(self.bill, body),
                                           stop_reason="max_tokens" if cut else "end_turn"))


@pytest.fixture
def api(monkeypatch):
    real = anthropic._client.AsyncAnthropic

    def install(fake: Api) -> Api:
        def make(**kwargs):
            return real(**kwargs, http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(fake.handler)))

        monkeypatch.setattr(anthropic, "AsyncAnthropic", make)
        return fake

    return install


def _keep(records: list[dict]):
    async def sink(entry: dict) -> None:
        records.append(dict(entry))
    return sink


def _call(usage: llm.Usage, cap: float, user: str, *, model: str = HAIKU, settings: Settings | None = None):
    s = settings or Settings(api_key="sk-ant-made-up")
    return asyncio.run(llm.structured(model=model, system="sys", user=user, schema=Out, usage=usage,
                                      cost_cap_usd=cap, step="t", settings=s))


BIG = "words and more words. " * 5_000  # 110,000 bytes: its byte count is over the price step


# ── when it is asked ──

def test_a_prompt_over_the_price_step_is_asked_about_once_and_held_at_its_real_size(api):
    fake = api(Api(count=60_000, bill=60_000))
    usage = llm.Usage()
    # At the byte count this call is priced at the long-prompt rate and $0.10 leaves it a lowered output limit; at
    # its real size $0.10 pays for the whole output limit.
    _call(usage, 0.10, BIG)
    assert [p.rsplit("/", 1)[-1] for p in fake.paths] == ["count_tokens", "messages"]
    assert usage.count_requests == 1
    held = math.ceil(60_000 * 1.01) + 64
    assert list(usage.counts.values()) == [held]
    assert fake.message_bodies[0]["max_tokens"] == llm.MAX_OUTPUT_TOKENS
    sent = fake.count_bodies[0]
    assert sent["model"] == HAIKU and sent["system"] == "sys" and sent["messages"][0]["content"] == BIG
    assert sent["output_config"] == fake.message_bodies[0]["output_config"]  # the same format and effort
    assert "max_tokens" not in sent
    assert usage.cost_usd <= 0.10 and usage.undercounted == 0
    assert "count_requests" not in usage.summary()


def test_nothing_is_asked_when_the_byte_count_costs_nothing(api):
    fake = api(Api(count=0.46))
    usage = llm.Usage()
    _call(usage, 0.50, "a short prompt " * 1_000)  # 15,000 bytes: under the step, the full output limit fits
    assert usage.count_requests == 0 and fake.count_bodies == [] and usage.counts == {}
    assert fake.message_bodies[0]["max_tokens"] == llm.MAX_OUTPUT_TOKENS


def test_a_lowered_output_limit_is_a_reason_to_ask(api):
    user = "a short prompt " * 2_000  # 30,000 bytes
    worst = llm.prompt_tokens(HAIKU, f"sys\n\n{user}", Out, Settings(api_key="k"))
    cap = (worst * 0.10 + 20_000 * 0.50) / 1e6  # the byte count leaves 20,000 output tokens
    fake = api(Api(count=0.4))
    usage = llm.Usage()
    _call(usage, cap, user)
    assert usage.count_requests == 1
    assert fake.message_bodies[0]["max_tokens"] > 20_000


def test_a_call_the_byte_count_refuses_is_refused_without_asking(api):
    # The case of the code review: 104,000 bytes of made-up text under a $0.004 cap, which even the real size
    # (60,000 tokens) cannot pay for. Nothing at all is sent: no count request, no model call.
    fake = api(Api(count=60_000, bill=60_000))
    usage = llm.Usage()
    with pytest.raises(CostCapExceeded):
        _call(usage, 0.004, "made up words for a test. " * 4_000)
    assert fake.paths == [] and usage.count_requests == 0 and usage.counts == {}
    # Also when the real size would have fitted: the byte count refuses the call, so it is not made and not asked.
    with pytest.raises(CostCapExceeded):
        _call(usage, 0.01, BIG)
    assert fake.paths == [] and usage.count_requests == 0 and usage.cost_usd == 0


def test_a_spent_cap_is_no_reason_to_ask(api):
    fake = api(Api(count=60_000, bill=60_000))
    usage = llm.Usage()
    usage.cost_usd = 0.10  # the cap is reached: the call is refused whatever its size, so nothing is asked
    with pytest.raises(CostCapExceeded):
        _call(usage, 0.10, BIG)
    assert usage.count_requests == 0 and fake.paths == []


def test_one_count_request_for_a_call_with_two_attempts(api):
    fake = api(Api(count=60_000, bill=60_000, cut_first=True))
    usage = llm.Usage()
    _call(usage, 0.50, BIG)
    assert len(fake.message_bodies) == 2 and usage.count_requests == 1 == len(fake.count_bodies)


def test_the_held_count_is_never_above_the_byte_count(api):
    worst = llm.prompt_tokens(HAIKU, f"sys\n\n{BIG}", Out, Settings(api_key="k"))
    fake = api(Api(count=worst * 3, bill=60_000))
    usage = llm.Usage()
    _call(usage, 0.10, BIG)  # fits at the byte count with a lowered limit: asked, and the count it gets is higher
    assert usage.count_requests == 1 and list(usage.counts.values()) == [worst * 3 + math.ceil(worst * 3 * 0.01) + 64]
    assert llm.held_tokens(HAIKU, f"sys\n\n{BIG}", Out, usage, Settings(api_key="k")) == worst
    # The call runs with the limit the byte count leaves.
    assert fake.message_bodies[0]["max_tokens"] == int((0.10 - worst * 0.50 / 1e6) * 1e6 / 2.50)


# ── what the call records show ──

def test_every_count_request_is_its_own_call_record_with_no_cost(api):
    fake = api(Api(count=60_000, bill=60_000))
    records: list[dict] = []
    usage = llm.Usage(sink=_keep(records))
    _call(usage, 0.10, BIG)
    assert [r["status"] for r in records] == ["counted", "ok"]
    count, call = records
    assert count["attempt"] == 0 and call["attempt"] == 1
    assert count["cost_usd"] == 0.0 and count["input_tokens"] == count["output_tokens"] == 0
    assert count["response"] == {"input_tokens": 60_000}
    assert count["step"] == call["step"] == "t" and count["model"] == call["model"] == HAIKU
    assert count["prompt_sha256"] == call["prompt_sha256"] and count["prompt_chars"] == call["prompt_chars"]
    assert count["prompt_text"] is None  # as for a model call, only with store_prompts
    assert count.keys() == call.keys()  # the same fields, so a host that stores call records as rows takes it
    assert count["seq"] < call["seq"] and usage.calls == 1 and len(fake.count_bodies) == 1
    assert usage.summary()["cost_by_step"] == {"t": round(usage.cost_usd, 4)}


def test_a_count_record_keeps_the_prompt_only_with_store_prompts(api):
    api(Api(count=60_000, bill=60_000))
    records: list[dict] = []
    usage = llm.Usage(sink=_keep(records))
    _call(usage, 0.10, BIG, settings=Settings(api_key="sk-ant-made-up", store_prompts=True))
    assert records[0]["status"] == "counted" and records[0]["prompt_text"] == f"sys\n\n{BIG}"


# ── when it cannot be reached ──

@pytest.mark.parametrize("how", ["404", "500", "html", "timeout", "zero"])
def test_a_failed_count_leaves_the_byte_count(api, how, caplog):
    fake = api(Api(count=how, bill=60_000))
    records: list[dict] = []
    usage = llm.Usage(sink=_keep(records))
    with caplog.at_level(logging.INFO, logger="section_anything.llm"):
        _call(usage, 0.10, BIG)  # the count fails: the call runs at what the byte count leaves
        assert len(fake.message_bodies) == 1 and usage.count_requests == 1 == len(fake.count_bodies)
        assert list(usage.counts.values()) == [None]
        _call(usage, 0.20, BIG)  # the same prompt again: not asked about again
    assert usage.count_requests == 1 and len(fake.message_bodies) == 2
    worst = llm.prompt_tokens(HAIKU, f"sys\n\n{BIG}", Out, Settings(api_key="k"))
    assert worst > STEP
    # The limit the byte count leaves, at the long-prompt price.
    assert fake.message_bodies[0]["max_tokens"] == int((0.10 - worst * 0.50 / 1e6) * 1e6 / 2.50) < llm.MAX_OUTPUT_TOKENS
    assert usage.cost_usd <= 0.30
    assert "words and more words" not in caplog.text  # no prompt text in the log
    failed = [r for r in records if r["status"] == "count_failed"]
    assert len(failed) == 1 and failed[0]["error"] and "words" not in failed[0]["error"]
    assert failed[0]["response"] is None and failed[0]["cost_usd"] == 0.0


def test_a_slow_count_is_given_up(api, monkeypatch):
    class Slow(Api):
        def handler(self, request):
            if request.url.path.endswith("/count_tokens"):
                self.paths.append(request.url.path)
                raise httpx2.ConnectTimeout("made up", request=request)
            return super().handler(request)

    fake = api(Slow(count=0.4, bill=60_000))
    monkeypatch.setattr(llm, "COUNT_SECONDS", 0.5)
    usage = llm.Usage()
    _call(usage, 0.20, BIG)
    assert usage.count_requests == 1 and list(usage.counts.values()) == [None] and len(fake.message_bodies) == 1


def test_a_custom_base_url_is_never_asked(api):
    fake = api(Api(count=60_000, bill=60_000))
    s = Settings(api_key="sk-made-up", provider="anthropic", base_url="https://gateway.example.test")
    assert not llm.can_ask_count(HAIKU, s)
    usage = llm.Usage()
    with pytest.raises(CostCapExceeded):
        _call(usage, 0.03, BIG, settings=s)
    _call(usage, 0.20, BIG, settings=s)
    assert usage.count_requests == 0 and fake.count_bodies == [] and len(fake.message_bodies) == 1


def test_other_providers_are_never_asked():
    s = Settings(api_key="k")
    assert llm.can_ask_count(HAIKU, s)
    for model in ("gpt-6-luna", "gpt-6.1-sol", "ollama/some-model", "browser/some-model"):
        assert not llm.can_ask_count(model, s)
    assert not llm.can_ask_count(HAIKU, Settings(api_key="k", provider="openai", base_url="https://gateway.example.test/v1"))
    usage = llm.Usage()
    held = asyncio.run(llm.ask_count("gpt-6-luna", "sys", BIG, Out, usage, s))
    assert held == llm.prompt_tokens("gpt-6-luna", f"sys\n\n{BIG}", Out, s)
    assert usage.count_requests == 0 and usage.counts == {}


# ── a count that turns out lower than the bill ──

def test_a_count_below_the_bill_raises_the_warning_and_the_flag(api, caplog):
    api(Api(count=10_000, bill=60_000))
    usage = llm.Usage()
    with caplog.at_level(logging.WARNING, logger="section_anything.llm"):
        _call(usage, 0.50, BIG)
    assert usage.undercounted == 1 and usage.summary()["undercounted_calls"] == 1
    assert len([r for r in caplog.records if "prompt tokens" in r.getMessage()]) == 1


# ── windows read together ──

BODY = "Plain running text in the regular face, set at the body size, about nothing in particular."


def _long_doc() -> Extraction:
    rows = []
    for n in range(1, 2_301):
        page = 1 + (n - 1) // 12
        rows += [(f"{n} Topic number {n}", 12.0, True, page), (BODY, 10.0, False, page), (BODY, 10.0, False, page)]
    lines, cursor = [], 0
    for i, (text, size, bold, page) in enumerate(rows):
        y0 = 3100 - 20 * (i % 36) - 7 * page
        lines.append(Line(i=i, page=page, text=text, x0=72, y0=y0, x1=72 + 0.5 * size * len(text), y1=y0 + size,
                          size=size, bold=bold, start=cursor, end=cursor + len(text)))
        cursor += len(text) + 1
    pages = [Page(n=n, width=612, height=3150, origin_x=0, origin_y=0, rotation=0, has_text=True)
             for n in range(1, max(r[3] for r in rows) + 1)]
    return Extraction(pages, lines, "\n".join(r[0] for r in rows))


def _windows_run(fake: Api, cap: float = 0.50) -> tuple[llm.Usage, int]:
    ext = _long_doc()
    s = Settings(api_key="sk-ant-made-up", coverage_retry=False)
    usage = llm.Usage()
    ctx = Context(model=HAIKU, usage=usage, cost_cap_usd=cap, settings=s, parallel_windows=True)
    windows = llm_text._windows(ext, llm_text._tagged(ext), LlmTextStrategy.window_chars)
    asyncio.run(LlmTextStrategy().run(ext, ctx))
    assert len(fake.message_bodies) == len(windows) >= 4
    over = [llm.prompt_tokens(HAIKU, f'{body["system"]}\n\n{body["messages"][0]["content"]}', TextResult, s) > STEP
            for body in fake.message_bodies]
    assert sum(over) >= len(windows) - 1  # every full window's byte count is over the price step
    return usage, len(windows)


def test_full_windows_are_read_together_at_the_default_cap_when_their_real_size_is_known(api):
    fake = api(Api(count=0.46, bill=0.46, answer='{"sections": []}'))
    usage, n = _windows_run(fake)
    assert usage.count_requests == n == len(fake.count_bodies)  # one per window prompt, none twice
    asked = [b["messages"][0]["content"] for b in fake.count_bodies]
    assert sorted(asked) == sorted(b["messages"][0]["content"] for b in fake.message_bodies)
    # Window 1's size is asked for before it is read; the other windows' sizes before any of them is read.
    assert [p.rsplit("/", 1)[-1] for p in fake.paths] == (
        ["count_tokens", "messages"] + ["count_tokens"] * (n - 1) + ["messages"] * (n - 1))
    assert max(r["in_flight_peak"] for r in usage.window_previous) == n - 1
    assert usage.cost_usd <= 0.50 and usage.undercounted == 0


def test_full_windows_are_read_one_at_a_time_when_the_endpoint_is_missing(api):
    fake = api(Api(count="404", bill=0.46, answer='{"sections": []}'))
    usage, n = _windows_run(fake)
    assert usage.count_requests == n == len(fake.count_bodies)  # each asked once, none again inside its call
    # No two full windows together: at most one of them beside the short last window.
    assert max(r["in_flight_peak"] for r in usage.window_previous) <= 2 < n - 1
    assert usage.cost_usd <= 0.50


def test_windows_the_cap_cannot_hold_at_their_byte_count_are_not_asked_about(api):
    fake = api(Api(count=0.46, bill=0.46, answer='{"sections": []}'))
    ext = _long_doc()
    s = Settings(api_key="sk-ant-made-up", coverage_retry=False)
    usage = llm.Usage()
    ctx = Context(model=HAIKU, usage=usage, cost_cap_usd=0.05, settings=s, parallel_windows=True)
    with pytest.raises(CostCapExceeded):  # a full window needs about $0.15 at its byte count
        asyncio.run(LlmTextStrategy().run(ext, ctx))
    assert fake.paths == [] and usage.count_requests == 0


# ── the read-ahead beside a coverage re-read ──

class Rereads(Api):
    """A first reading lists no section; a coverage re-read lists every heading of its slice, so it is kept."""

    def handler(self, request):
        body = json.loads(request.content)
        if request.url.path.endswith("/messages"):
            user = body["messages"][0]["content"]
            if "NOTE: an earlier reading" in user:
                starts = [int(m) for m in re.findall(r"^(\d+)\| \S+ \d+ Topic number", user, flags=re.M)]
                self.answer = json.dumps({"sections": [
                    {"start_line": i, "level": 1, "title_from_text": True, "title": ""} for i in starts]})
            else:
                self.answer = '{"sections": []}'
        return super().handler(request)


def test_the_read_ahead_prompt_is_never_asked_about_and_every_asked_prompt_is_sent(api):
    # The endpoint counts one token per byte, so two full windows do not fit together under $0.25 even at their
    # real size, while each fits alone: the read-ahead does not start, the re-read's answer is kept, and the next
    # window is then read with PREVIOUS SECTIONS from that answer. Before, the read-ahead's prompt (built from the
    # first answer) was asked about here and never sent.
    fake = api(Rereads(count=1.0, bill=0.46))
    ext = _long_doc()
    s = Settings(api_key="sk-ant-made-up")
    records: list[dict] = []
    usage = llm.Usage(sink=_keep(records))
    ctx = Context(model=HAIKU, usage=usage, cost_cap_usd=0.25, settings=s)
    asyncio.run(LlmTextStrategy().run(ext, ctx))
    assert usage.coverage_retries and all(n["kept"] == "retry" for n in usage.coverage_retries)
    sent = [b["messages"][0]["content"] for b in fake.message_bodies]
    asked = [b["messages"][0]["content"] for b in fake.count_bodies]
    assert asked and set(asked) <= set(sent)
    assert usage.count_requests == len(asked) == len(set(asked))
    assert [r["status"] for r in records].count("counted") == len(asked)
