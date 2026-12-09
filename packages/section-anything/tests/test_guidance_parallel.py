"""`write_guidance` runs its writer calls at the same time (and reads samples two at a time when asked).
The real `llm.structured` runs against a fake OpenAI-style client, so the cost cap, the reservation of each
call's worst case and the call log are the library's own. The samples are made-up extractions (no PDF is
read) except in the last test. Calls overlap through events, never through long sleeps."""

from __future__ import annotations

import asyncio
import inspect
import random
import re
import threading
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
    one = llm._worst_cost(s.price_for("m"), len(g.WRITER_SYSTEM) + 2 + 3_000, usage, llm.MAX_OUTPUT_TOKENS)
    assert g._writer_pool("m", s, usage, one * 8 + 1e-9, prompts, None) == 4
    assert g._writer_pool("m", s, usage, one * 8 - 1e-6, prompts, None) == 1  # 4 calls fit once, not twice
    assert g._writer_pool("m", s, usage, 100.0, prompts, 2) == 2
    assert g._writer_pool("m", s, usage, 100.0, prompts * 3, None) == g.WRITERS_MAX
    assert g._writer_pool("m", s, usage, 100.0, prompts[:1], None) == 1
    assert g._writer_pool("ollama/some-model", s, usage, 100.0, prompts, 4) == 1  # one request at a time there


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
