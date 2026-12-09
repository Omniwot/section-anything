"""`write_guidance` runs its writer calls at the same time (and reads samples two at a time when asked).
The real `llm.structured` runs against a fake OpenAI-style client, so the cost cap, the reservation of each
call's worst case and the call log are the library's own. The samples are made-up extractions (no PDF is
read) except in the last test. Calls overlap through events, never through long sleeps."""

from __future__ import annotations

import asyncio
import gc
import inspect
import io
import math
import random
import re
import threading
import time
from types import SimpleNamespace

import pytest
from conftest import body, write_pdf

import section_anything.guidance as g
import section_anything.llm as llm
from section_anything import ConfigError, CostCapExceeded, LlmCallFailed, Settings
from section_anything.extract import Extraction, Line, Page

BODY = "Plain made-up body text that fills a line at the regular size of the page for this test."
PART = re.compile(r"This is part (\d+) of (\d+)")
PRICE = {"m": {"input": 1.0, "output": 100.0}}


def _doc(pages: int, per_page: int = 12) -> Extraction:
    rows = []
    for p in range(1, pages + 1):
        rows.append((f"{p} Heading number {p}", 14.0, True, p))
        rows += [(BODY, 10.0, False, p)] * (per_page - 1)
    lines, cur = [], 0
    for i, (text, size, bold, page) in enumerate(rows):
        y0 = 700 - 20 * (i % per_page) - 3 * page
        lines.append(Line(i=i, page=page, text=text, x0=72, y0=y0, x1=72 + 0.5 * size * len(text), y1=y0 + size,
                          size=size, bold=bold, start=cur, end=cur + len(text)))
        cur += len(text) + 1
    pg = [Page(n=n, width=612, height=792, origin_x=0, origin_y=0, rotation=0, has_text=True)
          for n in range(1, pages + 1)]
    return Extraction(pg, lines, "\n".join(r[0] for r in rows))


@pytest.fixture
def samples(monkeypatch):
    """Two made-up samples of 6 pages; parts of three pages, so the writer makes four calls."""
    docs = {"a": _doc(6), "b": _doc(6)}
    monkeypatch.setattr(g, "extract_pdf", lambda pdf, settings=None: docs[pdf])

    async def no_titles(ext, settings):
        return set()

    monkeypatch.setattr(g, "_sample_titles", no_titles)
    monkeypatch.setattr(g, "BUDGET_CHARS", 4_000)
    return ["a", "b"]


class Model:
    """A fake OpenAI-style client. A writer call answers "- rule from part <c>"; the merge call lists the partial
    rules it was given in the order it got them. `hold(part)` returns an awaitable the call waits on before it
    answers; `fail(part, attempt)` an exception to raise. Every request and its start and end are recorded."""

    def __init__(self, hold=None, fail=None, completion=None) -> None:
        self.hold, self.fail = hold, fail
        self.completion = completion or (lambda part: 500)
        self.requests: list[dict] = []
        self.started: list[int] = []
        self.finished: list[int] = []
        self.cancelled: list[int] = []
        self.attempts: dict[int, int] = {}
        self.in_flight = self.max_in_flight = 0

    def client(self, _model, _settings):
        async def parse(**kw):
            user = kw["messages"][1]["content"]
            m = PART.search(user)
            part = int(m.group(1)) if m else 0  # 0: the merge (or another single call)
            self.requests.append(kw)
            self.started.append(part)
            self.attempts[part] = self.attempts.get(part, 0) + 1
            self.in_flight += 1
            self.max_in_flight = max(self.max_in_flight, self.in_flight)
            try:
                if self.hold is not None and part:
                    await self.hold(part)
                else:
                    await asyncio.sleep(0)
                err = self.fail(part, self.attempts[part]) if self.fail is not None else None
                if err is not None:
                    raise err
            except asyncio.CancelledError:
                self.cancelled.append(part)
                raise
            finally:
                self.in_flight -= 1
            self.finished.append(part)
            if part:
                answer = f"- rule from part {part}"
            else:
                answer = "\n".join(re.findall(r"^- rule from part \d+$", user, re.M)) or "- one sheet"
            usage = SimpleNamespace(prompt_tokens=1000, completion_tokens=self.completion(part),
                                    prompt_tokens_details=None, completion_tokens_details=None)
            msg = SimpleNamespace(refusal=None, parsed=g.Sheet(sheet=answer))
            return SimpleNamespace(usage=usage, choices=[SimpleNamespace(message=msg, finish_reason="stop")])

        async def close():
            return None

        return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(parse=parse)), close=close)


def _run(monkeypatch, fake: Model, samples, *, writers=None, usage=None, **opts):
    monkeypatch.setattr(llm, "_client", fake.client)
    opts = {"api_key": "sk-test", "model": "m", "prices": PRICE, "max_usd": 100.0, **opts}
    progress: list[tuple[float, str]] = []
    sheet = g.write_guidance(samples, _writers=writers, _usage=usage, progress=lambda f, m: progress.append((f, m)),
                             **opts)
    return sheet, progress


def _writes(model: Model) -> int:
    return len({p for p in model.started if p})


def test_parallel_sends_the_same_requests_and_writes_the_same_sheet(monkeypatch, samples):
    serial, parallel = Model(), Model()
    s_sheet, s_progress = _run(monkeypatch, serial, samples, writers=1)
    p_sheet, p_progress = _run(monkeypatch, parallel, samples)
    assert _writes(serial) == 4 and serial.max_in_flight == 1
    assert parallel.max_in_flight == 4  # default pool: the number of writer calls, at most 4
    assert parallel.requests == serial.requests  # every call's keyword arguments, the output limit included
    assert all(r["max_completion_tokens"] == llm.MAX_OUTPUT_TOKENS for r in parallel.requests)
    assert p_sheet == s_sheet == "\n".join(f"- rule from part {c}" for c in range(1, 5)) + "\n"
    assert p_progress == s_progress


def test_results_keep_sample_order_when_calls_finish_out_of_order(monkeypatch, samples):
    done: dict[int, asyncio.Event] = {}

    async def hold(part):
        # Part c answers only after every later part has answered: they finish 4, 3, 2, 1.
        for later in range(part + 1, 5):
            await asyncio.wait_for(done.setdefault(later, asyncio.Event()).wait(), 5)
        done.setdefault(part, asyncio.Event()).set()

    serial, parallel = Model(), Model(hold=hold)
    s_sheet, _ = _run(monkeypatch, serial, samples, writers=1)
    p_sheet, _ = _run(monkeypatch, parallel, samples)
    assert [p for p in parallel.finished if p] == [4, 3, 2, 1]
    assert parallel.requests[-1] == serial.requests[-1]  # the merge gets exactly the serial input
    assert "PARTIAL SHEET 1 (from sample document(s) 1) ===\n- rule from part 1" in parallel.requests[-1]["messages"][1]["content"]
    assert p_sheet == s_sheet


def test_a_tight_cap_refuses_the_same_calls_as_serial(monkeypatch, samples):
    """A cap that pays for only three of the four writer calls: the overlap gate sees that the calls cannot all
    run at their full output limit, so the writer calls run one at a time, exactly as in the serial path."""
    s = Settings(api_key="k", prices=PRICE)
    est = g.estimate_usd([_doc(6), _doc(6)], "m", s)
    cap = est * 1.05
    per_call = cap * 0.4  # spent: 0.4, 0.8, 1.2 of the cap: the third call runs with a lower limit, the fourth is refused
    completion = lambda part: int((per_call - 1000 * 1.0 / 1e6) * 1e6 / 100.0)  # noqa: E731
    outcomes = []
    for writers in (1, None, 4):
        model = Model(completion=completion)
        with pytest.raises(CostCapExceeded) as err:
            _run(monkeypatch, model, samples, writers=writers, max_usd=cap)
        outcomes.append((str(err.value), model.requests, model.max_in_flight))
    (s_err, s_req, _), *others = outcomes
    assert [PART.search(r["messages"][1]["content"]).group(1) for r in s_req] == ["1", "2", "3"]
    assert s_req[2]["max_completion_tokens"] < llm.MAX_OUTPUT_TOKENS
    for err, req, most in others:
        assert err == s_err and req == s_req and most == 1


def test_the_overlap_gate_counts_every_attempt():
    assert g.ATTEMPTS == inspect.signature(llm.structured).parameters["attempts"].default
    s = Settings(api_key="k", prices=PRICE)
    usage = llm.Usage()
    prompts = ["x" * 3_000] * 4
    cpt = g.GATE_CHARS_PER_TOKEN["openai"]
    one = llm._worst_cost(s.price_for("m"), g._gate_chars(f"{g.WRITER_SYSTEM}\n\n{prompts[0]}", cpt), usage,
                          llm.MAX_OUTPUT_TOKENS, cpt)
    assert g._writer_pool("m", s, usage, one * 8 + 1e-9, prompts, None) == 4
    assert g._writer_pool("m", s, usage, one * 8 - 1e-6, prompts, None) == 1  # 4 calls fit once, not twice
    assert g._writer_pool("m", s, usage, 100.0, prompts, 2) == 2
    assert g._writer_pool("m", s, usage, 100.0, prompts * 3, None) == g.WRITERS_MAX
    assert g._writer_pool("m", s, usage, 100.0, prompts[:1], None) == 1
    assert g._writer_pool("ollama/some-model", s, usage, 100.0, prompts, 4) == 1  # one request at a time there
    own = Settings(api_key="k", prices=PRICE, base_url="http://localhost:8000/v1")
    assert g._writer_pool("m", own, usage, 100.0, prompts, 4) == 1  # a self-hosted server: the same
    # The gate counts prompts denser than the cap check does (llm.CHARS_PER_TOKEN, CLAUDE_CHARS_PER_TOKEN).
    assert g.GATE_CHARS_PER_TOKEN["openai"] < llm.CHARS_PER_TOKEN
    assert g.GATE_CHARS_PER_TOKEN["anthropic"] < llm.CLAUDE_CHARS_PER_TOKEN


def test_a_failed_writer_call_raises_the_serial_error_and_stops_later_calls(monkeypatch, samples):
    gate = asyncio.Event

    def fail(part, attempt):
        return RuntimeError("made-up failure") if part == 2 else None

    released: dict[str, asyncio.Event] = {}

    async def hold(part):
        if part == 2:
            for _ in range(3):  # let parts 3 and 4 start first
                await asyncio.sleep(0)
        if part >= 3:  # still running when part 2 fails
            await asyncio.wait_for(released.setdefault("never", gate()).wait(), 5)
        elif part == 1:
            await asyncio.sleep(0.005)  # finishes after part 2 has failed

    serial, parallel = Model(fail=fail), Model(fail=fail, hold=hold)
    with pytest.raises(LlmCallFailed) as s_err:
        _run(monkeypatch, serial, samples, writers=1)
    with pytest.raises(LlmCallFailed) as p_err:
        _run(monkeypatch, parallel, samples)
    assert str(p_err.value) == str(s_err.value) == "model call failed after 2 attempts: RuntimeError"
    assert serial.started == [1, 2, 2]
    assert sorted(parallel.cancelled) == [3, 4]  # running calls after the failed one are cancelled
    assert 1 in parallel.finished  # a call before it is left to finish, as the serial path would have run it
    assert 0 not in parallel.started  # no merge


def test_the_earliest_failing_call_decides_the_error(monkeypatch, samples):
    """Part 3 fails at once, part 1 fails later: the serial path would have stopped at part 1, so its error wins."""
    errors = {1: ValueError("made-up"), 3: KeyError("made-up")}

    def fail(part, attempt):
        return errors.get(part)

    async def hold(part):
        if part == 1:
            await asyncio.sleep(0.005)

    serial, parallel = Model(fail=fail), Model(fail=fail, hold=hold)
    with pytest.raises(LlmCallFailed) as s_err:
        _run(monkeypatch, serial, samples, writers=1)
    with pytest.raises(LlmCallFailed) as p_err:
        _run(monkeypatch, parallel, samples)
    assert str(p_err.value) == str(s_err.value) == "model call failed after 2 attempts: ValueError"
    assert serial.started == [1, 1]
    assert parallel.attempts[3] == 2 and parallel.attempts[1] == 2


def test_cost_is_counted_exactly_under_many_overlapping_calls(monkeypatch, samples):
    monkeypatch.setattr(g, "BUDGET_CHARS", 1_500)  # about one page a part: 12 writer calls
    rng = random.Random(7)
    order = list(range(1, 13))
    rng.shuffle(order)
    turn: dict[int, asyncio.Event] = {p: asyncio.Event() for p in order}

    async def hold(part):
        await asyncio.sleep(0)
        if order.index(part):
            await asyncio.wait_for(turn[order[order.index(part) - 1]].wait(), 5)
        turn[part].set()

    entries: list[dict] = []

    async def sink(entry):
        entries.append(entry)

    usage = llm.Usage(sink=sink)
    model = Model(hold=hold, completion=lambda part: 100 + 7 * part)
    _run(monkeypatch, model, samples, writers=12, usage=usage, max_usd=200.0)
    writes = [p for p in model.started if p]
    assert len(writes) == 12 and model.max_in_flight == 12
    assert [p for p in model.finished if p] == order  # finished in a shuffled order
    expected = sum((1000 * 1.0 + (100 + 7 * p) * 100.0) / 1e6 for p in range(1, 13)) + (1000 + 100 * 100.0) / 1e6
    assert usage.cost_usd == pytest.approx(expected, rel=1e-12)
    assert usage.calls == 13 and usage.output_tokens == sum(100 + 7 * p for p in range(1, 13)) + 100
    assert usage.reserved_usd == 0.0 and usage.in_flight == 0
    assert sorted(e["seq"] for e in entries) == list(range(1, 14))
    assert sum(usage.by_step.values()) == pytest.approx(expected, rel=1e-12)


def test_a_pool_of_one_is_todays_path(monkeypatch, samples):
    """Pool 1 awaits each call in the caller's own task, one after another: no task, no semaphore."""
    outer: list[asyncio.Task | None] = []

    async def hold(part):
        outer.append(asyncio.current_task())

    def no_semaphore(*_a, **_k):
        raise AssertionError("a semaphore was made")

    monkeypatch.setattr(g.asyncio, "Semaphore", no_semaphore)
    model = Model(hold=hold)
    _run(monkeypatch, model, samples, writers=1)
    assert model.max_in_flight == 1 and len(outer) == 4 and len(set(outer)) == 1


def test_local_models_write_one_call_at_a_time(monkeypatch, samples):
    model = Model()
    _run(monkeypatch, model, samples, model="ollama/some-model", writers=4)
    assert _writes(model) == 4 and model.max_in_flight == 1


def test_a_custom_base_url_writes_one_call_at_a_time(monkeypatch, samples):
    model = Model()
    _run(monkeypatch, model, samples, base_url="http://localhost:8000/v1")
    assert _writes(model) == 4 and model.max_in_flight == 1


class CapModel:
    """Bills each prompt's ASCII characters at `ratio` characters per token (denser than the cap check's 3.0) and
    each other character as one token (with `wide`, else at `ratio` too), and every answer at the full output
    limit it was sent; a writer call's first attempt is cut off at that limit, its second answers. Records
    (part, attempt, output limit) per request."""

    def __init__(self, ratio: float, wide: bool = False) -> None:
        self.ratio, self.wide, self.sent, self.tries = ratio, wide, [], {}
        self.in_flight = self.max_in_flight = 0

    def client(self, _model, _settings):
        async def parse(**kw):
            system, user = kw["messages"][0]["content"], kw["messages"][1]["content"]
            m = PART.search(user)
            part = int(m.group(1)) if m else 0
            self.tries[part] = self.tries.get(part, 0) + 1
            self.sent.append((part, self.tries[part], kw["max_completion_tokens"]))
            self.in_flight += 1
            self.max_in_flight = max(self.max_in_flight, self.in_flight)
            try:
                for _ in range(5 - part if part else 0):  # later parts answer first
                    await asyncio.sleep(0)
            finally:
                self.in_flight -= 1
            cut = part > 0 and self.tries[part] == 1
            text = f"{system}\n\n{user}"
            n_wide = len(text) - len(text.encode("ascii", "ignore")) if self.wide else 0
            usage = SimpleNamespace(prompt_tokens=math.ceil((len(text) - n_wide) / self.ratio + n_wide),
                                    completion_tokens=kw["max_completion_tokens"], prompt_tokens_details=None,
                                    completion_tokens_details=None)
            msg = SimpleNamespace(refusal=None, parsed=None if cut else g.Sheet(sheet=f"- rule from part {part}"))
            return SimpleNamespace(usage=usage, choices=[SimpleNamespace(message=msg,
                                                                         finish_reason="length" if cut else "stop")])

        async def close():
            return None

        return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(parse=parse)), close=close)


def _cap_run(monkeypatch, samples, cap: float, writers, ratio: float = 2.39, wide: bool = False):
    model = CapModel(ratio, wide)  # default: gpt-6-luna's measured ratio on these prompts (llm.py 47-48)
    monkeypatch.setattr(llm, "_client", model.client)
    usage = llm.Usage()
    try:
        g.write_guidance(samples, api_key="sk-test", max_usd=cap, _usage=usage, _writers=writers)
        out = "sheet"
    except (CostCapExceeded, LlmCallFailed) as exc:
        out = type(exc).__name__
    return sorted(model.sent), out, usage.cost_usd, model.max_in_flight


def _boundary(samples_exts, cpt: float, model: str | None = None) -> float:
    """The cap at which the gate starts to allow overlap, prompts counted at `cpt` as the gate counts them."""
    s = Settings(api_key="sk-test")
    prompts = g._write_prompts(g._calls(samples_exts), len(samples_exts))
    price = s.price_for(model or s.standard_model)
    chars = [g._gate_chars(f"{g.WRITER_SYSTEM}\n\n{u}", cpt) for u in prompts] * g.ATTEMPTS
    return sum(llm._worst_cost(price, n, llm.Usage(), llm.MAX_OUTPUT_TOKENS, cpt) for n in chars)


def test_a_provider_counting_more_tokens_cannot_make_the_paths_differ(monkeypatch, samples):
    """The independent check's counterexample on the default model: prompts billed at 2.39 characters per token
    and every attempt using its full output limit. With the gate at the cap check's own 3.0 the overlapping
    calls get other output limits than one at a time near the gate; at the gate's denser ratio they match."""
    exts = [_doc(6), _doc(6)]

    def compare(cap):
        serial = _cap_run(monkeypatch, samples, cap, 1)
        parallel = _cap_run(monkeypatch, samples, cap, None)
        return serial, parallel

    old = _boundary(exts, llm.CHARS_PER_TOKEN)
    gate = g.GATE_CHARS_PER_TOKEN
    g.GATE_CHARS_PER_TOKEN = {"openai": llm.CHARS_PER_TOKEN, "anthropic": llm.CLAUDE_CHARS_PER_TOKEN}
    try:
        serial, parallel = compare(old)
    finally:
        g.GATE_CHARS_PER_TOKEN = gate
    assert parallel[3] > 1 and serial[0] != parallel[0]  # the flaw, reproduced with the old gate

    new = _boundary(exts, g.GATE_CHARS_PER_TOKEN["openai"])
    assert new > old
    for cap in (old, old * 1.03, new, new * 1.001, new * 1.01, new * 1.03, new * 1.1):
        serial, parallel = compare(cap)
        assert parallel[0] == serial[0] and parallel[1] == serial[1], cap
        assert parallel[2] == pytest.approx(serial[2], rel=1e-12, abs=1e-15)
        assert (parallel[3] > 1) == (cap >= new)  # they overlap from the gate up


# ── reading the samples ──

def _counting_reader(monkeypatch, docs: dict, barrier: threading.Barrier | None = None):
    lock = threading.Lock()
    state = {"now": 0, "most": 0, "order": []}

    def read(pdf, settings=None):
        with lock:
            state["now"] += 1
            state["most"] = max(state["most"], state["now"])
        try:
            if barrier is not None:
                barrier.wait()  # two reads must be in flight together, or this times out
            with lock:
                state["order"].append(pdf)
            return docs[pdf]
        finally:
            with lock:
                state["now"] -= 1

    monkeypatch.setattr(g, "extract_pdf", read)
    return state


def test_samples_are_read_one_at_a_time_by_default(monkeypatch, samples):
    docs = {k: _doc(2) for k in "abcd"}
    state = _counting_reader(monkeypatch, docs)
    _run(monkeypatch, Model(), list("abcd"))
    assert state["most"] == 1 and state["order"] == list("abcd")


def test_parallel_reads_read_two_at_a_time_and_keep_their_order(monkeypatch, samples):
    docs = {k: _doc(2, per_page=6 + i) for i, k in enumerate("abcd")}
    state = _counting_reader(monkeypatch, docs, threading.Barrier(2, timeout=5))
    seen: list[Extraction] = []
    real = g._calls

    def calls(exts):
        seen.extend(exts)
        return real(exts)

    monkeypatch.setattr(g, "_calls", calls)
    _run(monkeypatch, Model(), list("abcd"), parallel_reads=True)
    assert state["most"] == 2
    assert all(a is docs[k] for a, k in zip(seen[:4], "abcd", strict=True))


def test_parallel_reads_raise_the_serial_error(monkeypatch, samples):
    empty = Extraction([], [], "")
    docs = {"a": _doc(2), "b": empty, "c": empty, "d": _doc(2)}
    for parallel in (False, True):
        state = _counting_reader(monkeypatch, docs)
        model = Model()
        with pytest.raises(ConfigError, match="sample 2 has no text layer"):
            _run(monkeypatch, model, list("abcd"), parallel_reads=parallel)
        assert not model.requests
        if not parallel:
            assert state["order"] == ["a", "b"]


def test_parallel_reads_on_real_pdfs(tmp_path, monkeypatch):
    """The real extraction path (a worker process per PDF), two small PDFs at once."""
    paths = [write_pdf(tmp_path / f"{n}.pdf", [[(f"{p + 1} Part number {p + 1}", 14, True), *body(4)]
                                                for p in range(2)]) for n in "ab"]
    model = Model()
    sheet, _ = _run(monkeypatch, model, paths, parallel_reads=True)
    assert sheet == "- one sheet\n" and len(model.requests) == 1
    assert "=== DOCUMENT 2 of 2: every line, pages 1-2 of 2 ===" in model.requests[0]["messages"][1]["content"]


# ── a call cancelled once is never cancelled again (its cleanup must finish) ──

class ClosingModel:
    """A fake whose `behave(part, attempt)` is awaited inside each request and whose `on_close(part)` is
    awaited inside `client.close()`; records closes that started and closes that finished."""

    def __init__(self, behave, on_close=None) -> None:
        self.behave, self.on_close = behave, on_close
        self.tries: dict[int, int] = {}
        self.started: list[int] = []
        self.close_started: list[int] = []
        self.closed: list[int] = []

    def client(self, _model, _settings):
        holder: dict[str, int] = {}

        async def parse(**kw):
            m = PART.search(kw["messages"][1]["content"])
            part = holder["part"] = int(m.group(1)) if m else 0
            self.tries[part] = self.tries.get(part, 0) + 1
            self.started.append(part)
            await self.behave(part, self.tries[part])
            usage = SimpleNamespace(prompt_tokens=100, completion_tokens=100, prompt_tokens_details=None,
                                    completion_tokens_details=None)
            msg = SimpleNamespace(refusal=None, parsed=g.Sheet(sheet=f"- rule from part {part}"))
            return SimpleNamespace(usage=usage, choices=[SimpleNamespace(message=msg, finish_reason="stop")])

        async def close():
            part = holder.get("part")
            self.close_started.append(part)
            if self.on_close is not None:
                await self.on_close(part)
            self.closed.append(part)

        return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(parse=parse)), close=close)


def _opts(**kw):
    return {"api_key": "sk-test", "model": "m", "prices": PRICE, "max_usd": 100.0, **kw}


def test_a_later_failure_does_not_cut_short_a_cancelled_calls_close(monkeypatch, samples):
    """Part 3 fails, so part 4 (running) is cancelled. While part 4 is still closing its client, part 1 fails
    too: part 4 must not be cancelled a second time, and its close must finish before the error is raised."""
    state: dict[str, asyncio.Event] = {}

    async def behave(part, attempt):
        if part == 3:
            await asyncio.sleep(0.005)  # after part 4 has started
            raise RuntimeError("made-up failure 3")
        if part == 1:
            if attempt == 1:
                await asyncio.wait_for(state["in_close"].wait(), 5)  # fail once part 4 is inside close()
            raise KeyError("made-up failure 1")
        await asyncio.wait_for(asyncio.Event().wait(), 5)  # parts 2 and 4 wait until cancelled

    async def on_close(part):
        if part == 4:
            state["in_close"].set()
            await asyncio.sleep(0.02)  # a real client's close awaits its transport

    model = ClosingModel(behave, on_close)
    monkeypatch.setattr(llm, "_client", model.client)

    async def main():
        state["in_close"] = asyncio.Event()
        usage = llm.Usage()
        with pytest.raises(LlmCallFailed, match="KeyError"):
            await g.awrite_guidance(samples, _usage=usage, **_opts())
        return usage

    usage = asyncio.run(main())
    assert usage.reserved_usd == 0 and usage.in_flight == 0
    assert sorted(model.closed) == sorted(model.close_started) == [1, 2, 3, 4]


def test_a_later_failure_does_not_drop_a_cancelled_calls_log_entry(monkeypatch, samples):
    """As above, but part 1 fails while part 4's call-log entry is being written."""
    state: dict[str, asyncio.Event] = {}

    async def behave(part, attempt):
        if part == 3:
            await asyncio.sleep(0.005)
            raise RuntimeError("made-up failure 3")
        if part == 1:
            if attempt == 1:
                await asyncio.wait_for(state["in_record"].wait(), 5)
            raise KeyError("made-up failure 1")
        await asyncio.wait_for(asyncio.Event().wait(), 5)

    model = ClosingModel(behave)
    monkeypatch.setattr(llm, "_client", model.client)
    log: list[tuple[str, int, str]] = []

    async def sink(entry):
        if entry["step"].startswith("write sheet 4/") and entry["status"] == "error" and entry["error"] == llm.CANCELLED:
            state["in_record"].set()
            await asyncio.sleep(0.02)  # an audit log written to a database
        log.append((entry["step"], entry["attempt"], entry["status"]))

    async def main():
        state["in_record"] = asyncio.Event()
        usage = llm.Usage(sink=sink)
        with pytest.raises(LlmCallFailed, match="KeyError"):
            await g.awrite_guidance(samples, _usage=usage, **_opts())
        return usage

    usage = asyncio.run(main())
    assert usage.reserved_usd == 0 and usage.in_flight == 0
    assert any(step.startswith("write sheet 4/") for step, *_ in log)
    assert 4 in model.closed


def test_the_callers_cancel_waits_for_every_calls_cleanup(monkeypatch, samples):
    """The caller cancels once with four calls in flight; one of them takes a while to close its client: every
    close finishes before the cancel is raised."""
    async def behave(part, attempt):
        await asyncio.wait_for(asyncio.Event().wait(), 5)

    async def on_close(part):
        if part == 2:
            await asyncio.sleep(0.02)

    model = ClosingModel(behave, on_close)
    monkeypatch.setattr(llm, "_client", model.client)

    async def main():
        usage = llm.Usage()
        task = asyncio.ensure_future(g.awrite_guidance(samples, _usage=usage, **_opts()))
        for _ in range(200):
            await asyncio.sleep(0)
            if len(model.started) == 4:
                break
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return usage

    usage = asyncio.run(main())
    assert sorted(model.closed) == [1, 2, 3, 4]
    assert usage.reserved_usd == 0 and usage.in_flight == 0


def _stuck(monkeypatch, *, earlier_hang: bool):
    """Part 3 fails; part 4 is then cancelled and its client close never returns (a dead connection, or an
    audit sink with no timeout). Parts 1 and 2 hang (`earlier_hang`) or answer."""
    release: dict[str, asyncio.Event] = {}

    async def behave(part, attempt):
        if part == 3:
            await asyncio.sleep(0.005)
            raise RuntimeError("made-up failure 3")
        if part == 4 or earlier_hang:
            await asyncio.wait_for(asyncio.Event().wait(), 30)

    async def on_close(part):
        if part == 4:
            await release["close"].wait()  # set only when the test ends

    model = ClosingModel(behave, on_close)
    monkeypatch.setattr(llm, "_client", model.client)
    return model, release


def test_caller_timeout_still_works_when_a_cancelled_calls_cleanup_never_finishes(monkeypatch, samples):
    """From the independent check: the caller's own timeout must end the job even when a cancelled call's
    cleanup never finishes; the wait for that cleanup is capped at `CLEANUP_S` (shortened here)."""
    monkeypatch.setattr(g, "CLEANUP_S", 0.05)
    model, release = _stuck(monkeypatch, earlier_hang=True)
    out: dict[str, object] = {}

    async def main():
        release["close"] = asyncio.Event()
        loop = asyncio.get_running_loop()

        async def job():
            async with asyncio.timeout(0.05):
                await g.awrite_guidance(samples, _usage=llm.Usage(), **_opts())

        t0 = loop.time()
        task = asyncio.ensure_future(job())
        done, _ = await asyncio.wait([task], timeout=1.0)
        out["done"], out["seconds"] = bool(done), loop.time() - t0
        out["closed"] = sorted(model.closed)  # when the job returned
        release["close"].set()
        try:
            await task
        except BaseException as exc:  # noqa: BLE001
            out["error"] = type(exc).__name__

    asyncio.run(main())
    assert out["done"] and out["error"] == "TimeoutError", out
    assert 4 in model.close_started and 4 not in out["closed"]  # left cancelled, not waited for


def test_a_second_cancel_gets_out_at_once_while_a_cleanup_never_finishes(monkeypatch, samples):
    """At the default cap the first cancel waits for cleanup; a second cancel from the caller cuts it short."""
    model, release = _stuck(monkeypatch, earlier_hang=True)
    out: dict[str, object] = {}

    async def main():
        release["close"] = asyncio.Event()
        usage = llm.Usage()
        task = asyncio.ensure_future(g.awrite_guidance(samples, _usage=usage, **_opts()))
        for _ in range(500):
            await asyncio.sleep(0.001)
            if 4 in model.close_started:
                break
        task.cancel()
        done, _ = await asyncio.wait([task], timeout=0.05)
        out["after_first"] = bool(done)  # still waiting for part 4's cleanup (up to CLEANUP_S)
        task.cancel()
        done, _ = await asyncio.wait([task], timeout=0.5)
        out["after_second"] = bool(done)
        release["close"].set()
        with pytest.raises(asyncio.CancelledError):
            await task
        out["usage"] = (usage.reserved_usd, usage.in_flight)

    asyncio.run(main())
    assert out == {"after_first": False, "after_second": True, "usage": (0.0, 0)}


def test_a_failed_job_raises_after_the_cleanup_time_cap(monkeypatch, samples):
    """Without any cancel from the caller: part 3 fails, part 4's cleanup never finishes, parts 1 and 2 answer.
    The error is raised once `CLEANUP_S` (shortened here) has passed, not never."""
    monkeypatch.setattr(g, "CLEANUP_S", 0.05)
    model, release = _stuck(monkeypatch, earlier_hang=False)
    out: dict[str, object] = {}

    async def main():
        release["close"] = asyncio.Event()
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        task = asyncio.ensure_future(g.awrite_guidance(samples, _usage=llm.Usage(), **_opts()))
        done, _ = await asyncio.wait([task], timeout=1.0)
        out["done"], out["seconds"] = bool(done), loop.time() - t0
        out["closed"] = sorted(model.closed)  # when the job returned
        release["close"].set()
        with pytest.raises(LlmCallFailed, match="RuntimeError") as err:
            await task
        out["error"] = str(err.value)

    asyncio.run(main())
    assert out["done"] and out["seconds"] >= 0.05, out
    assert out["closed"] == [1, 2, 3]  # part 4 left cancelled after the cap


@pytest.mark.parametrize("caller_timeout", [False, True], ids=["failure", "caller-timeout"])
def test_a_stuck_call_that_later_fails_is_not_logged_as_never_retrieved(monkeypatch, samples, caller_timeout):
    """From the independent check: a call still cleaning up after `CLEANUP_S` is left cancelled; when its
    cleanup later raises, its exception is still retrieved, so asyncio logs no "Task exception was never
    retrieved". Either part 3 fails (the failure path) or the caller's timeout ends the job (`_settle`); part
    4's client close is stuck past the cap and then raises."""
    monkeypatch.setattr(g, "CLEANUP_S", 0.05)
    release: dict[str, asyncio.Event] = {}

    async def behave(part, attempt):
        if part == 3 and not caller_timeout:
            await asyncio.sleep(0.005)
            raise RuntimeError("made-up failure 3")
        if part == 4 or caller_timeout:
            await asyncio.wait_for(asyncio.Event().wait(), 30)

    async def on_close(part):
        if part == 4:
            await release["close"].wait()
            raise OSError("made-up close failure")

    model = ClosingModel(behave, on_close)
    monkeypatch.setattr(llm, "_client", model.client)
    logged: list[str | None] = []

    async def main():
        asyncio.get_running_loop().set_exception_handler(lambda _loop, ctx: logged.append(ctx.get("message")))
        release["close"] = asyncio.Event()

        async def job():
            if caller_timeout:
                async with asyncio.timeout(0.05):
                    await g.awrite_guidance(samples, _usage=llm.Usage(), **_opts())
            else:
                await g.awrite_guidance(samples, _usage=llm.Usage(), **_opts())

        with pytest.raises(TimeoutError if caller_timeout else LlmCallFailed):
            await job()
        assert 4 in model.close_started and 4 not in model.closed  # left behind, still closing
        release["close"].set()
        for _ in range(5):
            await asyncio.sleep(0.01)
            gc.collect()

    asyncio.run(main())
    gc.collect()
    assert logged == []


def test_a_call_stuck_before_releasing_its_reservation_holds_it_until_it_ends(monkeypatch, samples):
    """As documented in `_in_order`: part 3 fails and part 4, once cancelled, is stuck inside the request (before
    llm.py's `usage.end(hold)`). The job raises after `CLEANUP_S` with part 4's worst case still reserved and
    one call in flight; both are released when part 4 ends. Nothing is spent by it."""
    monkeypatch.setattr(g, "CLEANUP_S", 0.05)
    release: dict[str, asyncio.Event] = {}

    async def behave(part, attempt):
        if part == 3:
            await asyncio.sleep(0.005)
            raise RuntimeError("made-up failure 3")
        if part == 4:
            try:
                await asyncio.wait_for(asyncio.Event().wait(), 30)
            except asyncio.CancelledError:
                await release["request"].wait()  # closing the response on a dead connection
                raise

    model = ClosingModel(behave)
    monkeypatch.setattr(llm, "_client", model.client)
    out: dict[str, object] = {}

    async def main():
        release["request"] = asyncio.Event()
        usage = llm.Usage()
        with pytest.raises(LlmCallFailed, match="RuntimeError"):
            await g.awrite_guidance(samples, _usage=usage, **_opts())
        out["at_raise"] = (usage.reserved_usd > 0, usage.in_flight, usage.cost_usd)
        release["request"].set()
        for _ in range(5):
            await asyncio.sleep(0.01)
        out["later"] = (usage.reserved_usd, usage.in_flight, usage.cost_usd)

    asyncio.run(main())
    held, in_flight, spent = out["at_raise"]
    assert held and in_flight == 1
    assert out["later"] == (0.0, 0, spent)  # released when the call ends; it adds no cost


# ── streams are read one at a time ──

class SlowStream(io.RawIOBase):
    """One non-seekable stream with slow reads."""

    def __init__(self, data: bytes) -> None:
        self.buf = io.BytesIO(data)
        self.lock = threading.Lock()

    def readable(self):
        return True

    def read(self, n=-1):
        time.sleep(0.002)
        with self.lock:
            return self.buf.read(n)


def test_the_same_stream_twice_is_read_as_one_at_a_time(monkeypatch, samples):
    """The same stream passed as two samples (a caller mistake): with `parallel_reads` the two reads must not
    split its bytes; the outcome is the one-at-a-time outcome."""
    from section_anything import isolate

    pdf = b"%PDF-1.4\n" + b"0" * (3 * 1024 * 1024) + b"\n%%EOF\n"
    out = {}
    for parallel in (False, True):
        reads: list = []

        def extract(src, settings=None, reads=reads):
            try:
                data = isolate._pdf_bytes(src, settings or Settings())  # the real stream read and header check
            except Exception as exc:
                reads.append(type(exc).__name__)
                raise
            reads.append(len(data))
            return _doc(2)

        monkeypatch.setattr(g, "extract_pdf", extract)
        stream = SlowStream(pdf)
        try:
            g.write_guidance([stream, stream], parallel_reads=parallel, **_opts(max_usd=0.0))
            result = "no error"
        except Exception as exc:  # noqa: BLE001
            result = f"{type(exc).__name__}: {exc}"
        out[parallel] = (result, reads)
    assert out[True] == out[False]
    assert out[False][1][0] == len(pdf)  # the first sample got every byte


# ── text in other scripts: the gate counts each non-ASCII character as a token ──

HAN = "示例文本资料内容说明"  # made-up filler in Chinese characters ("sample text, material, content, notes")


def _han_doc(pages: int, per_page: int = 12) -> Extraction:
    ext = _doc(pages, per_page)
    lines = [Line(i=ln.i, page=ln.page, text=ln.text if ln.bold else (HAN * 9)[:len(ln.text)], x0=ln.x0, y0=ln.y0,
                  x1=ln.x1, y1=ln.y1, size=ln.size, bold=ln.bold, start=ln.start, end=ln.end) for ln in ext.lines]
    return Extraction(ext.pages, lines, "\n".join(ln.text for ln in lines))


def test_non_latin_prompts_fall_back_to_one_at_a_time_where_the_old_gate_overlapped(monkeypatch, samples):
    """Made-up samples whose body lines are Chinese characters, each billed as one token (ASCII at 2.39). Just above
    where a gate counting 2.0 characters per token for every character would let the calls overlap, the gate
    that counts each non-ASCII character as a token keeps them one at a time, and both paths match."""
    docs = {"a": _han_doc(6), "b": _han_doc(6)}
    monkeypatch.setattr(g, "extract_pdf", lambda pdf, settings=None: docs[pdf])
    exts = list(docs.values())
    s = Settings(api_key="sk-test")
    prompts = g._write_prompts(g._calls(exts), len(exts))
    cpt = g.GATE_CHARS_PER_TOKEN["openai"]
    price = s.price_for(s.standard_model)
    plain = sum(llm._worst_cost(price, len(g.WRITER_SYSTEM) + 2 + len(u), llm.Usage(), llm.MAX_OUTPUT_TOKENS, cpt)
                for u in prompts) * g.ATTEMPTS  # every character at 2.0 per token, as at 69f07be
    gate = _boundary(exts, cpt)
    assert len(prompts) == 4 and gate > plain
    cap = (plain + gate) / 2
    # Counted as at 69f07be, the calls would overlap here and get other output limits than one at a time.
    counted = g._gate_chars
    g._gate_chars = lambda text, cpt: len(text)
    try:
        assert g._writer_pool(s.standard_model, s, llm.Usage(), cap, prompts, None) == 4
        old = (_cap_run(monkeypatch, samples, cap, 1, wide=True), _cap_run(monkeypatch, samples, cap, None, wide=True))
    finally:
        g._gate_chars = counted
    assert old[1][3] > 1 and old[0][0] != old[1][0]
    assert g._writer_pool(s.standard_model, s, llm.Usage(), cap, prompts, None) == 1
    serial = _cap_run(monkeypatch, samples, cap, 1, wide=True)
    parallel = _cap_run(monkeypatch, samples, cap, None, wide=True)
    assert parallel[3] == 1 and parallel[:2] == serial[:2]
    assert parallel[2] == pytest.approx(serial[2], rel=1e-12, abs=1e-15)
    # From the gate up they overlap, and still match with every non-ASCII character billed as one token.
    for cap in (gate, gate * 1.01):
        serial = _cap_run(monkeypatch, samples, cap, 1, wide=True)
        parallel = _cap_run(monkeypatch, samples, cap, None, wide=True)
        assert parallel[3] > 1 and parallel[:2] == serial[:2], cap
        assert parallel[2] == pytest.approx(serial[2], rel=1e-12, abs=1e-15)


# ── with the retry waits (speed/retry): a rate limit inside an overlapped burst ──

# The sample reads use asyncio.to_thread; on the jumping clock the runner's executor shutdown "times out" at once.
@pytest.mark.filterwarnings("ignore:The executor did not finish:RuntimeWarning")
def test_a_rate_limited_writer_call_waits_and_the_job_sends_what_one_at_a_time_sends(monkeypatch, samples):
    """Four writer calls overlap and part 2 is refused with a 429 carrying retry-after 7. The call waits 7 s
    (the jitter fixed at its bottom), does not use up an attempt, and is sent again; the job completes with the
    sheet, the requests and the cost of the one-at-a-time path, which meets the same refusal. No real sleeping:
    the event loop's clock jumps (test_retry.VirtualLoop) and the waits are recorded."""
    openai = pytest.importorskip("openai")
    from test_retry import openai_error, run

    waits: list[float] = []

    async def sleep(seconds):
        waits.append(round(seconds, 3))
        await asyncio.sleep(seconds)

    monkeypatch.setattr(llm, "_sleep", sleep)
    monkeypatch.setattr(llm, "_random", lambda: 0.0)

    async def hold(part):
        await asyncio.sleep(1.0)  # a call takes 1 s of the loop's clock

    def fail(part, attempt):
        if part == 2 and attempt == 1:
            return openai_error(openai.RateLimitError, 429, headers={"retry-after": "7"})
        return None

    def job(writers):
        model = Model(hold=hold, fail=fail)
        monkeypatch.setattr(llm, "_client", model.client)
        records: list[dict] = []

        async def sink(entry):
            records.append(entry)

        usage = llm.Usage(sink=sink)
        waits.clear()
        sheet, seconds = run(g.awrite_guidance(samples, _writers=writers, _usage=usage, **_opts()))
        return model, sheet, seconds, usage, records, list(waits)

    s_model, s_sheet, s_seconds, s_usage, s_records, s_waits = job(1)
    p_model, p_sheet, p_seconds, p_usage, p_records, p_waits = job(None)
    assert s_model.max_in_flight == 1 and p_model.max_in_flight == 4
    assert s_waits == p_waits == [7.0]
    assert s_model.attempts == p_model.attempts == {1: 1, 2: 2, 3: 1, 4: 1, 0: 1}  # 0: the merge
    key = lambda kw: repr(sorted(kw.items()))  # noqa: E731
    assert sorted(map(key, p_model.requests)) == sorted(map(key, s_model.requests))
    assert p_model.requests[-1] == s_model.requests[-1]  # the merge, last in both
    assert all(r["max_completion_tokens"] == llm.MAX_OUTPUT_TOKENS for r in p_model.requests)
    assert p_sheet == s_sheet == "\n".join(f"- rule from part {c}" for c in range(1, 5)) + "\n"
    assert (p_usage.cost_usd, p_usage.calls) == (s_usage.cost_usd, s_usage.calls)
    assert p_usage.reserved_usd == s_usage.reserved_usd == 0 and p_usage.in_flight == 0
    status = lambda rs: sorted((r["step"], r["attempt"], r["status"], r["error"]) for r in rs)  # noqa: E731
    assert status(p_records) == status(s_records)
    assert ("write sheet 2/4", 1, "error", "RateLimitError HTTP 429") in status(p_records)
    # One at a time: four 1 s writer calls, the 7 s wait and the 1 s retry (the merge answers at once): 12 s.
    # Overlapped: all four in the first second, then part 2's wait and retry: 9 s.
    assert s_seconds == pytest.approx(12.0, abs=0.01) and p_seconds == pytest.approx(9.0, abs=0.01)
