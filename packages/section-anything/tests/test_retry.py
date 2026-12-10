"""Retries of model calls: waits on rate limits and overload (the server's retry-after, else a capped
exponential backoff), at once failure when a retry cannot help, the optional stall cut on Claude streams,
the cost cap and the call's time limit. No network and no real waiting: Claude runs the real `anthropic`
client over a mocked transport (as in test_call_deadline), OpenAI-compatible calls use test_costs'
FakeClient, and every test runs on an event loop whose clock jumps ahead instead of sleeping, so
`asyncio.sleep`, deadlines and the stall watchdog take no real time. `llm._sleep` is wrapped to record the
retry waits and `llm._random` is fixed to make the jitter known."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest
from pydantic import BaseModel

import section_anything.llm as llm
from section_anything import CostCapExceeded, LlmCallFailed, Settings
from section_anything.strategies.llm_text import _cut_off
from test_call_deadline import PING, _events
from test_costs import FakeClient

try:
    import anthropic
    import httpx2
    import openai
except ImportError:  # the Claude tests skip without the extra
    anthropic = httpx2 = openai = None
needs_sdk = pytest.mark.skipif(anthropic is None, reason="needs the anthropic extra")

HAIKU = "claude-haiku-5-5"
FOREVER = object()  # a stream step: no data at all from here on
OVERLOADED = b'event: error\ndata: {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}\n\n'


class Out(BaseModel):
    answer: str


class VirtualLoop(asyncio.SelectorEventLoop):
    """An event loop whose clock jumps to the next timer instead of waiting for it. Nothing here does real I/O,
    so when nothing is ready the loop moves its clock forward; with no timer at all it is a hang and fails."""

    def __init__(self) -> None:
        super().__init__()
        self._virtual_now = 0.0
        real, loop = self._selector, self

        class Selector:
            def select(self, timeout=None):
                events = real.select(0)
                if events or timeout == 0:
                    return events
                if timeout is None:
                    events = real.select(5.0)  # only another thread could wake the loop now
                    if not events:
                        raise RuntimeError("test hung: nothing ready and no timer")
                    return events
                loop._virtual_now += timeout
                return []

            def __getattr__(self, name):
                return getattr(real, name)

        self._selector = Selector()

    def time(self) -> float:
        return self._virtual_now


def run(coro):
    """Run `coro` on a VirtualLoop; returns (result, virtual seconds). On an error, the error is raised and the
    virtual seconds are in `run.elapsed`."""

    async def timed():
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        try:
            return await coro
        finally:
            run.elapsed = loop.time() - t0

    with asyncio.Runner(loop_factory=VirtualLoop) as runner:
        out = runner.run(timed())
    return out, run.elapsed


@pytest.fixture
def waits(monkeypatch):
    """The retry waits, in order. Jitter fixed at its top (factor 1)."""
    seen: list[float] = []

    async def sleep(seconds):
        seen.append(round(seconds, 3))
        await asyncio.sleep(seconds)

    monkeypatch.setattr(llm, "_sleep", sleep)
    monkeypatch.setattr(llm, "_random", lambda: 0.0)
    return seen


def _sink(records: list[dict]):
    async def sink(entry):
        records.append(entry)

    return sink


def _call(settings: Settings, usage: llm.Usage, *, model: str = HAIKU, cap: float = 1.0):
    return run(llm.structured(model=model, system="sys", user="made-up text", schema=Out, usage=usage,
                              cost_cap_usd=cap, step="t", settings=settings))


# ── Fake Claude API ─────────────────────────────────────────────────────────


def _body(*steps):
    """A response body: bytes are sent, numbers are seconds of silence, FOREVER is silence to the end."""

    async def gen():
        for step in steps:
            if step is FOREVER:
                await asyncio.sleep(10**7)
            elif isinstance(step, int | float):
                await asyncio.sleep(step)
            else:
                yield step

    return gen()


def answer(*before, gap: float = 0.0, headers: dict | None = None):
    """A good streamed answer; `before`: steps sent after message_start and before the rest; `gap`: seconds
    before each event after the first."""
    first, *rest = _events('{"answer": "ok"}')
    steps: list = [first, *before]
    for event in rest:
        steps += [gap, event] if gap else [event]
    return lambda: httpx2.Response(200, headers={"content-type": "text/event-stream", **(headers or {})},
                                   content=_body(*steps))


def stream(*steps, headers: dict | None = None):
    return lambda: httpx2.Response(200, headers={"content-type": "text/event-stream", **(headers or {})},
                                   content=_body(*steps))


def error(status: int, kind: str, *, headers: dict | None = None, code: str | None = None,
          message: str = "made-up error"):
    body: dict = {"type": "error", "error": {"type": kind, "message": message}}
    if code:
        body["error"]["details"] = {"error_code": code}
    return lambda: httpx2.Response(status, headers=headers or {}, json=body)


@pytest.fixture
def claude(monkeypatch):
    """Install a fake Anthropic API answering each request with the next queued response; returns the list
    of request bodies."""
    real = anthropic._client.AsyncAnthropic
    platform = anthropic._base_client.get_platform()

    def install(*answers) -> list[dict]:
        queue, bodies = list(answers), []

        async def handler(request):
            bodies.append(json.loads(request.content))
            response = queue.pop(0)()
            return await response if asyncio.iscoroutine(response) else response

        def make(**kwargs):
            client = real(**kwargs, http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)))
            client._platform = platform  # else looked up on a worker thread, outside the virtual clock
            return client

        monkeypatch.setattr(anthropic, "AsyncAnthropic", make)
        return bodies

    return install


S = Settings(api_key="sk-ant-k")


# ── Rate limits and overload ────────────────────────────────────────────────


@needs_sdk
def test_success_on_the_first_attempt_waits_nothing_and_keeps_its_stats(claude, waits):
    rate = {"anthropic-ratelimit-input-tokens-limit": "400000", "anthropic-ratelimit-input-tokens-remaining": "390000",
            "anthropic-ratelimit-output-tokens-remaining": "79000", "request-id": "r"}
    bodies = claude(answer(headers=rate))
    records: list[dict] = []
    usage = llm.Usage(sink=_sink(records))
    out, elapsed = _call(S, usage)
    assert out.answer == "ok" and len(bodies) == 1 and waits == [] and elapsed < 1
    (stats,) = usage.attempt_stats
    assert stats["seq"] == records[0]["seq"] and stats["waited_s"] == 0.0 and "retry" not in stats
    assert stats["first_event_ms"] == 0 and stats["events"] >= 6 and not stats["stalled"]
    assert stats["ratelimit"] == {k: v for k, v in rate.items() if k != "request-id"}
    assert "first_event_ms" not in records[0]  # call records keep their columns


@needs_sdk
def test_429_with_retry_after_waits_that_long(claude, waits):
    bodies = claude(error(429, "rate_limit_error", headers={"retry-after": "7"}), answer())
    records: list[dict] = []
    usage = llm.Usage(sink=_sink(records))
    out, elapsed = _call(S, usage)
    assert out.answer == "ok" and len(bodies) == 2 and bodies[0] == bodies[1]
    assert waits == [7.0] and 7 <= elapsed < 8
    assert [r["status"] for r in records] == ["error", "ok"] and records[0]["error"] == "RateLimitError HTTP 429"
    assert usage.attempt_stats[0]["retry"] == "refused" and usage.attempt_stats[0]["retry_after_s"] == 7
    assert usage.attempt_stats[1]["waited_s"] == 7


@needs_sdk
def test_retry_after_ms_is_read_too(claude, waits):
    claude(error(429, "rate_limit_error", headers={"retry-after-ms": "2500"}), answer())
    _call(S, llm.Usage())
    assert waits == [2.5]


@needs_sdk
def test_429_without_retry_after_backs_off_and_does_not_use_up_attempts(claude, waits):
    bodies = claude(*[error(429, "rate_limit_error", code="ramp_limit_exceeded")] * 3, answer())
    out, _ = _call(S, llm.Usage())
    # Refused requests are not billed: three of them and the call still has its two attempts.
    assert out.answer == "ok" and len(bodies) == 4 and waits == [1.0, 2.0, 4.0]


@needs_sdk
def test_backoff_jitter_and_cap(claude, waits, monkeypatch):
    monkeypatch.setattr(llm, "_random", lambda: 1.0)  # the jitter's other end: factor 0.75
    bodies = claude(*[error(529, "overloaded_error")] * (llm.MAX_REFUSED + 1))
    with pytest.raises(LlmCallFailed, match=r"after 7 attempts: OverloadedError HTTP 529 \(turned away 7 times\)"):
        _call(S, llm.Usage())
    assert len(bodies) == llm.MAX_REFUSED + 1
    assert waits == [0.75, 1.5, 3.0, 6.0, 12.0, 22.5]  # 1 s doubling, capped at 30 s, times 0.75


@needs_sdk
def test_529_overload_waits_then_succeeds(claude, waits):
    claude(error(529, "overloaded_error"), answer())
    out, _ = _call(S, llm.Usage())
    assert out.answer == "ok" and waits == [1.0]


@needs_sdk
def test_overload_inside_the_stream_waits_and_uses_an_attempt(claude, waits):
    first = _events('{"answer": "ok"}')[0]
    claude(stream(first, 3, OVERLOADED), answer())
    records: list[dict] = []
    usage = llm.Usage(sink=_sink(records))
    out, _ = _call(S, usage)
    assert out.answer == "ok" and waits == [1.0]
    assert records[0]["error"] == "APIStatusError HTTP 200" and usage.attempt_stats[0]["retry"] == "wait"
    # It may have been billed, so it counts as one of the two attempts.
    claude(stream(first, OVERLOADED), stream(first, OVERLOADED))
    with pytest.raises(LlmCallFailed, match="after 2 attempts: APIStatusError HTTP 200"):
        _call(S, llm.Usage())


@needs_sdk
def test_do_not_retry_header_of_the_stream_does_not_make_a_midstream_error_final(claude, waits):
    # An `error` event inside a stream carries the 200 response's headers; they say nothing about the error.
    first = _events('{"answer": "ok"}')[0]
    bodies = claude(stream(first, OVERLOADED, headers={"x-should-retry": "false"}), answer())
    out, _ = _call(S, llm.Usage())
    assert out.answer == "ok" and len(bodies) == 2 and waits == [1.0]


@needs_sdk
def test_server_retry_after_gets_a_floor_and_jitter_on_top(claude, waits, monkeypatch):
    claude(error(429, "rate_limit_error", headers={"retry-after": "0"}), answer())
    _call(S, llm.Usage())
    assert waits == [1.0]  # never re-sent at once
    monkeypatch.setattr(llm, "_random", lambda: 1.0)  # the jitter's top: +25%, never sooner than asked
    claude(error(429, "rate_limit_error", headers={"retry-after": "0"}), answer())
    _call(S, llm.Usage())
    claude(error(429, "rate_limit_error", headers={"retry-after": "7"}), answer())
    _call(S, llm.Usage())
    claude(error(500, "api_error", headers={"retry-after": "7"}), answer())
    _call(S, llm.Usage())
    assert waits == [1.0, 1.25, 8.75, 8.75]


def test_http_date_without_a_zone_is_read_as_utc(monkeypatch):
    import email.utils
    import time

    monkeypatch.setenv("TZ", "Asia/Kolkata")  # 5:30 off UTC: a local-time reading would be off by hours
    time.tzset()
    try:
        date = email.utils.formatdate(time.time() + 30)  # "..., 09 Dec 2026 10:00:00 -0000"
        assert date.endswith("-0000")
        assert 28 <= llm._retry_after({"retry-after": date}) <= 31
    finally:
        monkeypatch.undo()
        time.tzset()


@needs_sdk
def test_server_error_and_dropped_connection_wait_then_retry(claude, waits, monkeypatch):
    claude(error(500, "api_error"), answer())
    assert _call(S, llm.Usage())[0].answer == "ok" and waits == [1.0]

    def drop():
        raise httpx2.ReadError("made-up drop")

    claude(drop, answer())
    records: list[dict] = []
    assert _call(S, llm.Usage(sink=_sink(records)))[0].answer == "ok"
    assert waits == [1.0, 1.0] and records[0]["error"] == "APIConnectionError"


# ── Failures a retry cannot fix ─────────────────────────────────────────────


@needs_sdk
@pytest.mark.parametrize(("status", "kind", "cls"), [
    (400, "invalid_request_error", "BadRequestError"), (401, "authentication_error", "AuthenticationError"),
    (403, "permission_error", "PermissionDeniedError"), (404, "not_found_error", "NotFoundError"),
])
def test_requests_that_cannot_succeed_are_sent_once(claude, waits, status, kind, cls):
    bodies = claude(error(status, kind), answer())
    records: list[dict] = []
    with pytest.raises(LlmCallFailed, match=rf"after 1 attempt: {cls} HTTP {status} \(not retried"):
        _call(S, llm.Usage(sink=_sink(records)))
    assert len(bodies) == 1 and waits == [] and [r["status"] for r in records] == ["error"]


@needs_sdk
def test_no_credit_or_spend_cap_is_not_retried(claude, waits):
    bodies = claude(error(400, "invalid_request_error",
                          message="Your credit balance is too low to access the Anthropic API."), answer())
    with pytest.raises(LlmCallFailed, match="after 1 attempt: BadRequestError HTTP 400"):
        _call(S, llm.Usage())
    assert len(bodies) == 1
    bodies = claude(error(429, "rate_limit_error", code="enforced_spend_limit_reached"), answer())
    with pytest.raises(LlmCallFailed, match=r"after 1 attempt: EnforcedSpendLimitReachedError HTTP 429 \(not retried"):
        _call(S, llm.Usage())
    assert len(bodies) == 1 and waits == []


@needs_sdk
def test_server_saying_do_not_retry_is_obeyed(claude, waits):
    bodies = claude(error(529, "overloaded_error", headers={"x-should-retry": "false"}), answer())
    with pytest.raises(LlmCallFailed, match="after 1 attempt"):
        _call(S, llm.Usage())
    assert len(bodies) == 1 and waits == []


# ── Stalled streams ─────────────────────────────────────────────────────────


@needs_sdk
def test_stall_cut_is_off_by_default_and_a_long_silence_completes(claude, waits):
    # 250 s with no data at all (under the 300 s per-read limit): a model thinking with its display omitted.
    assert Settings().llm_stall_seconds is None
    claude(answer(250))
    usage = llm.Usage()
    out, elapsed = _call(S, usage)
    assert out.answer == "ok" and 250 <= elapsed < 251
    stats = usage.attempt_stats[0]
    assert stats["longest_event_gap_ms"] >= 250_000 and 249_000 <= stats["longest_quiet_ms"] <= 251_000


@needs_sdk
def test_stalled_stream_is_cut_after_n_seconds_and_retried(claude, waits):
    first = _events('{"answer": "ok"}')[0]
    claude(stream(first, FOREVER), answer())
    records: list[dict] = []
    usage = llm.Usage(sink=_sink(records))
    out, elapsed = _call(Settings(api_key="sk-ant-k", llm_stall_seconds=20), usage)
    assert out.answer == "ok" and 20 <= elapsed <= 21.5 and waits == []  # cut within a poll, retried at once
    assert [r["status"] for r in records] == ["error", "ok"]
    assert records[0]["error"] == "StreamStalled: no data from the model for 20 s"
    assert usage.attempt_stats[0]["stalled"] and usage.attempt_stats[0]["retry"] == "again"
    assert usage.calls == 1  # the cut attempt reported no usage, as any failed attempt


@needs_sdk
def test_silence_before_the_response_headers_is_a_stall_too(claude, waits):
    async def no_headers():
        await asyncio.sleep(10**7)

    bodies = claude(no_headers, answer())
    records: list[dict] = []
    out, elapsed = _call(Settings(api_key="sk-ant-k", llm_stall_seconds=20), llm.Usage(sink=_sink(records)))
    assert out.answer == "ok" and len(bodies) == 2 and 20 <= elapsed <= 21.5
    assert records[0]["error"].startswith("StreamStalled")


@needs_sdk
def test_stall_on_every_attempt_fails_with_a_clear_error(claude, waits):
    first = _events('{"answer": "ok"}')[0]
    claude(stream(first, FOREVER), stream(first, FOREVER))
    with pytest.raises(LlmCallFailed,
                       match=r"after 2 attempts: StreamStalled: no data from the model for 20 s$"):
        _call(Settings(api_key="sk-ant-k", llm_stall_seconds=20), llm.Usage())
    assert 40 <= run.elapsed <= 43


@needs_sdk
def test_slow_stream_whose_events_keep_coming_is_not_cut(claude, waits):
    # Events 15 s apart, 75 s in all, under a 20 s stall limit.
    claude(answer(gap=15))
    usage = llm.Usage()
    out, elapsed = _call(Settings(api_key="sk-ant-k", llm_stall_seconds=20), usage)
    assert out.answer == "ok" and elapsed >= 75 and not usage.attempt_stats[0]["stalled"]


@needs_sdk
def test_pings_count_as_data(claude, waits):
    # 120 s with no event the caller sees (the SDK drops pings) but a ping every 10 s: not a stall.
    claude(answer(*[x for _ in range(12) for x in (10, PING)]))
    usage = llm.Usage()
    out, elapsed = _call(Settings(api_key="sk-ant-k", llm_stall_seconds=20), usage)
    stats = usage.attempt_stats[0]
    assert out.answer == "ok" and elapsed >= 120
    assert stats["longest_event_gap_ms"] >= 120_000 and stats["longest_quiet_ms"] <= 11_000


# ── Cost cap and the call's time limit ──────────────────────────────────────


@needs_sdk
def test_no_wait_or_retry_when_the_cap_cannot_pay(claude, waits):
    bodies = claude(error(429, "rate_limit_error", headers={"retry-after": "5"}), answer())
    usage = llm.Usage()

    async def sink(entry):
        usage.cost_usd = 1.0  # another call of the same document was counted meanwhile and spent the cap

    usage.sink = sink
    with pytest.raises(CostCapExceeded):
        _call(S, usage, cap=1.0)
    assert len(bodies) == 1 and waits == []


@needs_sdk
def test_no_wait_past_the_calls_time_limit(claude, waits):
    # Two attempts of 300 s: a call may take 600 s, and an attempt needs at least half of 300 s. Waiting 500 s
    # would leave 100 s: the call fails at once instead of waiting.
    bodies = claude(error(429, "rate_limit_error", headers={"retry-after": "500"}), answer())
    with pytest.raises(LlmCallFailed, match=r"after 1 attempt: RateLimitError HTTP 429 \(no retry: waiting 500.0 s "
                                            r"would leave 100.0 s of the call's 600 s limit, under the 150 s"):
        _call(S, llm.Usage())
    assert len(bodies) == 1 and waits == [] and run.elapsed < 1
    # Waits stop when the next one would leave less than 150 s.
    bodies = claude(*[error(429, "rate_limit_error", headers={"retry-after": "100"})] * 5)
    with pytest.raises(LlmCallFailed, match=r"after 5 attempts: .*no retry"):
        _call(S, llm.Usage())
    assert waits == [100.0] * 4 and len(bodies) == 5 and run.elapsed <= 600


@needs_sdk
def test_a_server_wait_that_does_not_fit_fails_at_once_for_any_status(claude, waits):
    # A 500 asking for an hour: no 300 s idle wait cut to fit (the rule is the same as for 429, 503 and 529).
    bodies = claude(error(500, "api_error", headers={"retry-after": "3600"}), answer())
    with pytest.raises(LlmCallFailed, match=r"after 1 attempt: InternalServerError HTTP 500 \(no retry: waiting 3600.0 s"):
        _call(S, llm.Usage())
    assert len(bodies) == 1 and waits == [] and run.elapsed < 1


@needs_sdk
def test_no_attempt_starts_with_too_little_time_left(claude, waits):
    # 290 s wait, then an attempt that runs into its 300 s deadline at 590 s: 10 s left, under the 150 s an
    # attempt needs, so no third request with a 10 s deadline.
    first = _events('{"answer": "ok"}')[0]
    pings = [x for _ in range(100) for x in (10, PING)]
    bodies = claude(error(429, "rate_limit_error", headers={"retry-after": "290"}), stream(first, *pings), answer())
    with pytest.raises(LlmCallFailed, match=r"after 2 attempts: APITimeoutError \(no retry: only 10.0 s of the call's"):
        _call(S, llm.Usage())
    assert len(bodies) == 2 and waits == [290.0] and 590 <= run.elapsed <= 590.01


@needs_sdk
def test_a_slow_sink_after_the_retry_decision_shortens_the_next_attempt(claude, waits):
    # From the independent check, as the `_Retries` docstring now says: the floor is checked when attempt 1 fails
    # at its 300 s deadline (300 s left), before its record goes to the sink. A 200 s sink then leaves attempt 2
    # only 100 s, under the 150 s floor; it still ends at the call's 600 s limit.
    sunk: list[int] = []

    async def slow(entry):
        sunk.append(entry["attempt"])
        if entry["attempt"] == 1:
            await asyncio.sleep(200)

    first = _events('{"answer": "ok"}')[0]
    pings = [x for _ in range(100) for x in (10, PING)]
    bodies = claude(stream(first, *pings), stream(first, *pings))
    with pytest.raises(LlmCallFailed, match="after 2 attempts: APITimeoutError"):
        _call(S, llm.Usage(sink=slow))
    assert len(bodies) == 2 and sunk == [1, 2] and waits == [] and 599.9 <= run.elapsed <= 600.01


@needs_sdk
def test_late_transient_failure_is_retried_at_once_within_the_limit(claude, waits):
    first = _events('{"answer": "ok"}')[0]
    claude(stream(first, 299.6, OVERLOADED), answer())
    out, elapsed = _call(S, llm.Usage())
    # 1 s backoff, then 299.4 s left: more than the 150 s an attempt needs, so it is made.
    assert out.answer == "ok" and waits == [1.0] and elapsed < 600


@needs_sdk
def test_worst_case_is_two_attempt_deadlines(claude, waits):
    pings = [x for _ in range(100) for x in (10, PING)]  # data every 10 s, never an answer
    first = _events('{"answer": "ok"}')[0]
    claude(stream(first, *pings), stream(first, *pings))
    with pytest.raises(LlmCallFailed, match="after 2 attempts: APITimeoutError"):
        _call(S, llm.Usage())
    assert 600 <= run.elapsed <= 600.01 and waits == []


# ── OpenAI-compatible path ──────────────────────────────────────────────────


class Scripted(FakeClient):
    """test_costs.FakeClient that raises the queued errors first (None: answer)."""

    def __init__(self, *outcomes) -> None:
        super().__init__()
        self.outcomes = list(outcomes)
        self.chat = SimpleNamespace(completions=SimpleNamespace(parse=self._scripted))

    async def _scripted(self, **kwargs):
        outcome = self.outcomes.pop(0) if self.outcomes else None
        if outcome is not None:
            self.requests.append(kwargs)
            raise outcome
        return await FakeClient._parse(self, **kwargs)  # records the request and answers


def openai_error(cls, status: int, *, headers: dict | None = None, body: dict | None = None):
    request = httpx2.Request("POST", "https://api.openai.com/v1/chat/completions")
    return cls("made-up error", response=httpx2.Response(status, headers=headers or {}, request=request), body=body)


@pytest.fixture
def openai_client(monkeypatch):
    def install(*outcomes) -> Scripted:
        fake = Scripted(*outcomes)
        monkeypatch.setattr(llm, "_client", lambda model, s: fake)
        return fake

    return install


@needs_sdk
def test_openai_429_waits_and_401_is_sent_once(openai_client, waits):
    s = Settings(api_key="k")
    fake = openai_client(openai_error(openai.RateLimitError, 429, headers={"retry-after": "3"}))
    out, _ = _call(s, llm.Usage(), model="gpt-6-luna")
    assert out.answer == "ok" and len(fake.requests) == 2 and waits == [3.0]
    assert fake.requests[0] == fake.requests[1]
    fake = openai_client(openai_error(openai.AuthenticationError, 401))
    with pytest.raises(LlmCallFailed, match="after 1 attempt: AuthenticationError HTTP 401"):
        _call(s, llm.Usage(), model="gpt-6-luna")
    assert len(fake.requests) == 1


@needs_sdk
def test_openai_out_of_quota_is_not_retried(openai_client, waits):
    body = {"message": "made-up", "type": "insufficient_quota", "code": "insufficient_quota"}
    fake = openai_client(openai_error(openai.RateLimitError, 429, body=body))
    with pytest.raises(LlmCallFailed, match="after 1 attempt: RateLimitError HTTP 429 insufficient_quota"):
        _call(Settings(api_key="k"), llm.Usage(), model="gpt-6-luna")
    assert len(fake.requests) == 1 and waits == []


@needs_sdk
def test_openai_server_error_waits_then_succeeds(openai_client, waits):
    fake = openai_client(openai_error(openai.InternalServerError, 502))
    out, _ = _call(Settings(api_key="k"), llm.Usage(), model="gpt-6-luna")
    assert out.answer == "ok" and len(fake.requests) == 2 and waits == [1.0]


class Hanging(Scripted):
    """Scripted, but once its queued errors are used up each request waits until cancelled."""

    async def _scripted(self, **kwargs):
        if not self.outcomes:
            self.requests.append(kwargs)
            await asyncio.sleep(10**6)
        return await Scripted._scripted(self, **kwargs)


@needs_sdk
@pytest.mark.parametrize("model", [HAIKU, "gpt-6-luna"])
def test_a_cancelled_attempt_is_recorded_as_cancelled(claude, monkeypatch, waits, model):
    # A cancel from the caller (for example a failed tuning job cancelling its later writer calls) used to leave
    # the record's error empty. It now says "cancelled" in the existing `error` field (no new key: the backend
    # stores each record as LlmCall(**entry)), status still "error". The real failure before it keeps its text.
    if model == HAIKU:
        settings, failed = S, "InternalServerError HTTP 500"
        bodies = claude(error(500, "api_error"), stream(_events('{"answer": "ok"}')[0], FOREVER))
    else:
        settings, failed = Settings(api_key="k"), "InternalServerError HTTP 502"
        fake = Hanging(openai_error(openai.InternalServerError, 502))
        monkeypatch.setattr(llm, "_client", lambda model, s: fake)
        bodies = fake.requests
    records: list[dict] = []
    usage = llm.Usage(sink=_sink(records))

    async def go():
        task = asyncio.ensure_future(llm.structured(model=model, system="sys", user="made-up text", schema=Out,
                                                    usage=usage, cost_cap_usd=1.0, step="t", settings=settings))
        await asyncio.sleep(5)  # past the 1 s wait after the server error, inside the second attempt
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    run(go())
    assert len(bodies) == 2 and waits == [1.0]
    assert [(r["status"], r["error"]) for r in records] == [("error", failed), ("error", llm.CANCELLED)]
    assert records[1].keys() == records[0].keys()
    assert usage.reserved_usd == 0 and usage.in_flight == 0


def _length_error():
    usage = SimpleNamespace(prompt_tokens=1000, completion_tokens=32_000, prompt_tokens_details=None,
                            completion_tokens_details=None)
    return openai.LengthFinishReasonError(completion=SimpleNamespace(usage=usage))


@needs_sdk
def test_openai_cut_off_answer_is_counted_and_reported_as_a_cut_off(openai_client, waits):
    # The SDK's parse raises LengthFinishReasonError itself; before, the answer was not counted against the cap
    # and Standard did not recognise the cut-off, so it never read the window as two halves.
    fake = openai_client(_length_error(), _length_error())
    records: list[dict] = []
    usage = llm.Usage(sink=_sink(records))
    s = Settings(api_key="k", prices={"m": {"input": 1.0, "output": 1.0}})
    with pytest.raises(LlmCallFailed, match="after 2 attempts: _BadOutput: answer cut off at max_tokens=32000") as err:
        _call(s, usage, model="m", cap=10.0)
    assert _cut_off(err.value) and len(fake.requests) == 2 and waits == []
    assert [r["status"] for r in records] == ["invalid", "invalid"]
    assert usage.output_tokens == 64_000 and usage.cost_usd == pytest.approx(2 * (1000 + 32_000) / 1e6)
    # A cut-off then a good answer: retried once at the same limit, as on the Claude path.
    fake = openai_client(_length_error())
    out, _ = _call(s, llm.Usage(), model="m", cap=10.0)
    assert out.answer == "ok" and fake.requests[0]["max_completion_tokens"] == fake.requests[1]["max_completion_tokens"]
