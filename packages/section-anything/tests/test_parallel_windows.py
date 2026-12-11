"""Standard with `parallel_windows` (off by default): window 1 read alone, then windows 2 to n at the same time,
each with PREVIOUS SECTIONS chosen from window 1's accepted sections. The real `structured` runs with a fake
OpenAI-style client whose answers depend only on the slice in the request; calls can be held until the test lets
them finish (no sleeping), so the tests choose the order calls end in."""

from __future__ import annotations

import asyncio
import dataclasses
import inspect
import logging
import math
import random
import re
from types import SimpleNamespace

import openai
import pytest

import section_anything.llm as llm
from section_anything import api, keep, pipeline
from section_anything.config import Settings
from section_anything.errors import ConfigError, CostCapExceeded, LlmCallFailed
from section_anything.extract import Extraction, Line, Page
from section_anything.strategies import llm_text
from section_anything.strategies.base import Context
from section_anything.strategies.llm_text import LlmTextStrategy, TextResult, TextSection

BODY = "Plain running text in the regular face, set at the body size, about nothing in particular."
PER_PAGE = 50
L = 3 * PER_PAGE  # lines per page of `_doc`
PRICE = {"m": {"input": 0.10, "output": 0.50}}
SLICE = re.compile(r"DOCUMENT SLICE \(lines (\d+)–(\d+) of")
HEADING = re.compile(r"^(\d+)\| ⟨H\+2⟩⟨B⟩ (\d+) ", re.M)
FREE_SECTIONS = pipeline.free_sections


def _lines(rows: list[tuple[str, float, bool, int]], per_page: int) -> Extraction:
    lines, cursor = [], 0
    for i, (text, size, bold, page) in enumerate(rows):
        y0 = 3100 - 20 * (i % per_page) - 7 * page  # shifted per page: never read as running headers
        lines.append(Line(i=i, page=page, text=text, x0=72, y0=y0, x1=72 + 0.5 * size * len(text), y1=y0 + size,
                          size=size, bold=bold, start=cursor, end=cursor + len(text)))
        cursor += len(text) + 1
    pages = max(r[3] for r in rows)
    pg = [Page(n=n, width=612, height=3150, origin_x=0, origin_y=0, rotation=0, has_text=True)
          for n in range(1, pages + 1)]
    return Extraction(pg, lines, "\n".join(r[0] for r in rows))


def _doc(pages: int) -> Extraction:
    """`pages` pages of numbered headings (12 pt bold), each followed by two body lines (10 pt); one page per window
    at `window_chars = 10_000`."""
    rows = []
    for p in range(1, pages + 1):
        for j in range(PER_PAGE):
            n = (p - 1) * PER_PAGE + j + 1
            rows += [(f"{n} Topic number {n}", 12.0, True, p), (BODY, 10.0, False, p), (BODY, 10.0, False, p)]
    return _lines(rows, L)


def _book(chapters: int) -> Extraction:
    """Chapters (16 pt bold, "N Part N") with numbered subsections (12 pt bold, "N.M Item N.M"), one chapter a
    page: Free reads two levels."""
    rows = []
    for c in range(1, chapters + 1):
        rows += [(f"{c} Part {c}", 16.0, True, c), (BODY, 10.0, False, c), (BODY, 10.0, False, c)]
        for m in range(1, 13):
            rows += [(f"{c}.{m} Item {c}.{m}", 12.0, True, c), (BODY, 10.0, False, c), (BODY, 10.0, False, c)]
    return _lines(rows, 39)


class Model:
    """Answers from the slice alone. `plan(window, reread, lines)`: None to list every heading of the slice, a
    number to list that many, "cut" for an answer cut off at the output limit, or an exception to raise. `answer`,
    when given, replaces the heading list: `answer(a, b) -> [(line, level)]`. With `held`, every call waits until
    `release(...)` lets it finish."""

    def __init__(self, plan=None, *, held: bool = False, answer=None) -> None:
        self.plan = plan or (lambda win, reread, n: None)
        self.held, self.answer = held, answer
        self.waiting: dict[tuple, asyncio.Event] = {}  # (first line, reread, attempt) -> event
        self.log: list[dict] = []
        self.requests: list[dict] = []
        self.in_flight = self.peak = 0

    def client(self, _model, _settings):
        model = self

        async def parse(**kw):
            user = kw["messages"][1]["content"]
            if SLICE.search(user) is None:  # keep_strong's ask call: no decision, so the headings go back
                model.requests.append(kw)
                usage = SimpleNamespace(prompt_tokens=100, completion_tokens=10, prompt_tokens_details=None,
                                        completion_tokens_details=None)
                msg = SimpleNamespace(refusal=None, parsed=keep.AskResult(items=[]))
                return SimpleNamespace(usage=usage, choices=[SimpleNamespace(message=msg, finish_reason="stop")])
            a, b = (int(x) for x in SLICE.search(user).groups())
            reread = "NOTE: an earlier reading" in user
            rec = {"window": (a, b), "reread": reread, "max": kw.get("max_completion_tokens"), "cancelled": False,
                   "done": False, "attempt": sum(1 for r in model.log if (r["window"], r["reread"]) == ((a, b), reread))}
            model.log.append(rec)
            model.requests.append(kw)
            model.in_flight += 1
            model.peak = max(model.peak, model.in_flight)
            try:
                if model.held:
                    ev = model.waiting[(a, reread, rec["attempt"])] = asyncio.Event()
                    await ev.wait()
                else:
                    for _ in range(3):
                        await asyncio.sleep(0)
            except asyncio.CancelledError:
                rec["cancelled"] = True
                raise
            finally:
                model.in_flight -= 1
            rec["done"] = True
            what = model.plan((a, b), reread, b - a + 1)
            if isinstance(what, BaseException):
                raise what
            usage = SimpleNamespace(prompt_tokens=1000, completion_tokens=500, prompt_tokens_details=None,
                                    completion_tokens_details=None)
            if what == "cut":
                msg = SimpleNamespace(refusal=None, parsed=None)
                return SimpleNamespace(usage=usage, choices=[SimpleNamespace(message=msg, finish_reason="length")])
            if model.answer is not None:
                heads = model.answer(a, b + 1)
            else:
                heads = [(int(m.group(1)), 1 + (int(m.group(2)) % 7 == 0)) for m in HEADING.finditer(user)]
            if isinstance(what, int):
                heads = heads[:what]
            secs = [TextSection(start_line=i, level=lv, title_from_text=True, title="") for i, lv in heads]
            msg = SimpleNamespace(refusal=None, parsed=TextResult(sections=secs))
            return SimpleNamespace(usage=usage, choices=[SimpleNamespace(message=msg, finish_reason="stop")])

        async def close():
            return None

        return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(parse=parse)), close=close)

    async def release(self, key: tuple) -> None:
        """Let the call `key` finish, once it has started."""
        for _ in range(10_000):
            if key in self.waiting:
                self.waiting.pop(key).set()
                return
            await asyncio.sleep(0)
        raise AssertionError(f"call {key} never started; waiting: {sorted(self.waiting)}")

    async def until(self, n: int) -> None:
        """Wait until `n` calls are held at once."""
        for _ in range(10_000):
            if len(self.waiting) >= n:
                return
            await asyncio.sleep(0)
        raise AssertionError(f"{n} calls never in flight together; waiting: {sorted(self.waiting)}")




def _strategy(in_flight: int = 8, window_chars: int = 10_000) -> LlmTextStrategy:
    st = LlmTextStrategy()
    st.window_chars = window_chars
    st._windows_in_flight = in_flight
    return st


def _context(cap: float = 1.0, prices=PRICE, parallel: bool = False, **settings):
    entries: list[dict] = []
    progress: list[tuple[float, str]] = []

    async def sink(entry: dict) -> None:
        entries.append(entry)

    usage = llm.Usage(sink=sink)
    ctx = Context(model="m", usage=usage, cost_cap_usd=cap, settings=Settings(api_key="k", prices=prices, **settings),
                  progress=lambda f, m: progress.append((f, m)), parallel_windows=parallel)
    return ctx, entries, progress


def _run(monkeypatch, model: Model, ext: Extraction, *, parallel: bool, drive=None, in_flight: int = 8,
         cap: float = 1.0, prices=PRICE, window_chars: int = 10_000, **settings):
    """Run Standard's strategy; `drive(model, task)` (a coroutine) runs beside it to release held calls."""
    monkeypatch.setattr(llm, "_client", model.client)
    st = _strategy(in_flight, window_chars)
    ctx, entries, progress = _context(cap, prices, parallel, **settings)

    async def go():
        task = asyncio.ensure_future(st.run(ext, ctx))
        if drive is not None:
            await drive(model, task)
        return await task

    found = asyncio.run(go())
    return found, ctx.usage, entries, progress


def _tree(found) -> list[tuple]:
    return [(s.start_line, s.level, s.number, s.title, s.title_from_text) for s in found]


# ── The option: off by default, passed per run, and the only design left ─────


def test_the_option_is_off_by_default_and_not_a_setting():
    assert Context(model="m", usage=llm.Usage(), cost_cap_usd=1.0).parallel_windows is False
    assert inspect.signature(api.asection).parameters["parallel_windows"].default is False
    assert inspect.signature(pipeline.run).parameters["parallel_windows"].default is False
    assert "parallel" not in " ".join(Settings.model_fields)


def test_no_path_reads_every_window_at_once_with_free_s_sections(monkeypatch):
    # The design that read all windows at once with PREVIOUS SECTIONS from Free's sections is gone: no switch on the
    # class, no Free-derived block, no Free hook on the context; the option's True reads window 1 alone first.
    assert not hasattr(LlmTextStrategy, "_parallel_windows")
    assert not hasattr(llm_text, "_free_previous")
    assert "free" not in {f.name for f in dataclasses.fields(Context)}
    assert "first" not in inspect.signature(LlmTextStrategy._run_parallel).parameters
    seen: dict = {}

    async def drive(model, task):
        await model.until(1)
        for _ in range(20):
            await asyncio.sleep(0)
        seen["alone"] = sorted(model.waiting)
        await model.release((0, False, 0))
        await model.until(3)
        seen["then"] = len(model.waiting)
        for a in (L, 2 * L, 3 * L):
            await model.release((a, False, 0))

    _found, usage, _, _ = _run(monkeypatch, Model(held=True), _doc(4), parallel=True, drive=drive)
    assert seen == {"alone": [(0, False, 0)], "then": 3}
    assert [r["from"] for r in usage.window_previous] == ["model", "window 1", "window 1", "window 1"]


@pytest.mark.parametrize("value", ["first", 1, None])
def test_a_value_other_than_true_or_false_is_refused_before_the_pdf_is_read(monkeypatch, value):
    def never(*_a, **_k):
        raise AssertionError("the PDF was read")

    monkeypatch.setattr(api, "extract_pdf", never)
    with pytest.raises(ConfigError, match="parallel_windows must be True or False"):
        asyncio.run(api.asection("made-up.pdf", "standard", api_key="k", parallel_windows=value))


class _Stop(Exception):
    pass


@pytest.mark.parametrize("given", [None, False, True])
def test_section_passes_the_option_to_the_run_only_when_it_is_on(monkeypatch, given):
    monkeypatch.setattr(api, "extract_pdf", lambda *_a, **_k: _doc(1))
    seen: list[dict] = []

    async def spy(*_a, **k):
        seen.append(k)
        raise _Stop

    monkeypatch.setattr(pipeline, "run", spy)
    opts = {} if given is None else {"parallel_windows": given}
    with pytest.raises(_Stop):
        asyncio.run(api.asection("made-up.pdf", "standard", api_key="k", **opts))
    assert len(seen) == 1
    assert seen[0].get("parallel_windows", "absent") == (True if given else "absent")


def test_the_command_line_flag(monkeypatch, tmp_path):
    from section_anything import batch
    from section_anything.cli import main

    got: list[dict] = []

    def one(_pdf, _mode, **opts):
        got.append(opts)
        raise ConfigError("made up")

    def many(_pdfs, _mode, **opts):
        got.append(opts)
        return iter([])

    monkeypatch.setattr(api, "section", one)
    monkeypatch.setattr(batch, "section_many", many)
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF-1.4 made up")
    assert main([str(pdf), "--mode", "standard"]) == 2
    assert main([str(pdf), "--mode", "standard", "--parallel-windows"]) == 2
    assert main([str(tmp_path), "-o", str(tmp_path / "out"), "--parallel-windows", "--workers", "2"]) == 0
    assert "parallel_windows" not in got[0]
    assert got[1]["parallel_windows"] is True and got[2]["parallel_windows"] is True and got[2]["workers"] == 2


# ── Option off: the serial path ─────────────────────────────────────────────


def test_option_off_records_the_model_s_own_previous_sections(monkeypatch):
    found, usage, _, _ = _run(monkeypatch, Model(), _doc(3), parallel=False)
    assert [r["from"] for r in usage.window_previous] == ["model"] * 3
    assert usage.window_previous[0]["previous"] == []
    # Window 3 was read with the last 8 sections of windows 1 and 2, as the model listed them.
    assert [p["line"] for p in usage.window_previous[2]["previous"]] == [s.start_line for s in found[:2 * PER_PAGE]][-8:]
    assert "window_previous" not in usage.summary()


# ── Option on: window 1 alone, then the others with window 1's scheme ───────


def test_scheme_previous_shows_the_latest_section_at_each_level_then_the_most_recent():
    mk = lambda i, lv: llm_text.RawSection(title=f"t{i}", level=lv, number=str(i), start_line=i)  # noqa: E731
    found = [mk(0, 1), mk(1, 2), mk(2, 3), mk(3, 3), mk(4, 4), mk(5, 3), mk(6, 2), mk(7, 3), mk(8, 3), mk(9, 3),
             mk(10, 3), mk(11, 3), mk(12, 3)]
    picked = [s.start_line for s in llm_text._scheme_previous(found)]
    # Latest at levels 1, 2, 3, 4 (0, 6, 12, 4), then the most recent others (11, 10, 9, 8), in document order.
    assert picked == [0, 4, 6, 8, 9, 10, 11, 12]
    assert [s.start_line for s in llm_text._scheme_previous(found[:3])] == [0, 1, 2]
    assert llm_text._scheme_previous([]) == []


def test_same_tree_as_the_serial_path_when_answers_depend_only_on_the_slice(monkeypatch):
    serial = _run(monkeypatch, Model(), _doc(4), parallel=False)
    par = _run(monkeypatch, Model(), _doc(4), parallel=True)
    assert _tree(par[0]) == _tree(serial[0]) and len(par[0]) == 4 * PER_PAGE
    assert par[1].calls == serial[1].calls == 4
    assert list(par[1].by_step) == list(serial[1].by_step)
    assert [r["from"] for r in par[1].window_previous] == ["model", "window 1", "window 1", "window 1"]


def test_window_1_is_read_alone_then_the_others_together(monkeypatch):
    def plan(win, reread, n):
        return 2 if (win[0] == 0 and not reread) else None  # window 1: short answer, read again

    seen: dict = {}

    async def drive(model, task):
        await model.until(1)
        seen["first"] = sorted(model.waiting)
        await model.release((0, False, 0))
        await model.until(1)
        seen["reread"] = sorted(model.waiting)  # window 1's re-read, still alone
        await asyncio.sleep(0)
        seen["still alone"] = len(model.waiting)
        await model.release((0, True, 0))
        await model.until(3)  # windows 2, 3 and 4 together
        seen["then"] = sorted(model.waiting)
        for a in (3 * L, 2 * L, L):
            await model.release((a, False, 0))

    model = Model(plan, held=True)
    found, usage, entries, _ = _run(monkeypatch, model, _doc(4), parallel=True, drive=drive)
    assert seen == {"first": [(0, False, 0)], "reread": [(0, True, 0)], "still alone": 1,
                    "then": [(L, False, 0), (2 * L, False, 0), (3 * L, False, 0)]}
    serial = _run(monkeypatch, Model(plan), _doc(4), parallel=False)
    assert _tree(found) == _tree(serial[0])
    assert [r["from"] for r in usage.window_previous] == ["model", "window 1", "window 1", "window 1"]


def test_window_1_prompts_are_the_serial_ones_and_later_blocks_come_only_from_window_1(monkeypatch):
    def plan(win, reread, n):
        return 3 if (win[0] == 0 and not reread) else None

    m_serial, m_par = Model(plan), Model(plan)
    serial = _run(monkeypatch, m_serial, _doc(4), parallel=False)
    par = _run(monkeypatch, m_par, _doc(4), parallel=True)
    win1 = lambda m: [kw for kw in m.requests if "lines 0–" in kw["messages"][1]["content"]]  # noqa: E731
    assert win1(m_par) == win1(m_serial) and len(win1(m_par)) == 2  # first reading and re-read, byte for byte
    w1 = [s for s in par[0] if s.start_line < L]
    expected = llm_text._prev_block(llm_text._scheme_previous(w1))
    later = [kw["messages"][1]["content"] for kw in m_par.requests if "lines 0–" not in kw["messages"][1]["content"]]
    assert len(later) == 3
    for user in later:
        assert user.startswith(f"PREVIOUS SECTIONS (most recent last):\n{expected}\n\nDOCUMENT SLICE")
    # Window 1's levels (1 and 2 on this made-up text) are both shown, whatever came last.
    assert {s.level for s in llm_text._scheme_previous(w1)} == {s.level for s in w1} == {1, 2}
    assert _tree(par[0]) == _tree(serial[0])


def test_windows_2_to_n_are_in_flight_at_once_and_merge_in_window_order(monkeypatch):
    serial = _run(monkeypatch, Model(), _doc(5), parallel=False)

    async def drive(model, task):
        await model.release((0, False, 0))  # window 1 alone
        await model.until(4)  # every later first reading started before any ended
        for a in (4 * L, 3 * L, 2 * L, L):  # last window first
            await model.release((a, False, 0))

    model = Model(held=True)
    found, usage, entries, progress = _run(monkeypatch, model, _doc(5), parallel=True, drive=drive)
    assert model.peak == 4
    assert _tree(found) == _tree(serial[0])
    assert [f for f, _ in progress] == sorted(f for f, _ in progress)
    assert usage.reserved_usd == 0.0 and usage.in_flight == 0


def test_the_bound_on_calls_in_flight_holds(monkeypatch):
    serial = _run(monkeypatch, Model(), _doc(6), parallel=False)
    seen: list[int] = []

    async def drive(model, task):
        await model.release((0, False, 0))
        left = [k * L for k in range(1, 6)]
        while left:
            await model.until(min(2, len(left)))
            seen.append(len(model.waiting))
            a = max(a for a, _, _ in model.waiting)  # the later window first
            await model.release((a, False, 0))
            left.remove(a)

    model = Model(held=True)
    found, *_ = _run(monkeypatch, model, _doc(6), parallel=True, drive=drive, in_flight=2)
    assert model.peak == 2 and max(seen) == 2
    assert _tree(found) == _tree(serial[0])


@pytest.mark.parametrize("seed", range(10))
def test_any_finishing_order_gives_the_serial_tree(monkeypatch, seed):
    rng = random.Random(100 + seed)
    table: dict = {}

    def plan(win, reread, n):
        key = (win, reread)
        if key not in table:
            if n < L:
                table[key] = None
            elif reread:
                table[key] = rng.choice([None, None, 1, "cut"])
            else:
                table[key] = rng.choice([None, None, 0, 2, 25, "cut"])
        return table[key]

    pages = rng.choice([3, 4, 6])
    serial = _run(monkeypatch, Model(plan), _doc(pages), parallel=False)

    async def drive(model, task):
        while not task.done():
            for _ in range(rng.randrange(6)):
                await asyncio.sleep(0)
            if model.waiting:
                model.waiting.pop(rng.choice(sorted(model.waiting))).set()
            await asyncio.sleep(0)

    par = _run(monkeypatch, Model(plan, held=True), _doc(pages), parallel=True, drive=drive,
               in_flight=rng.choice([1, 2, 8]))
    assert _tree(par[0]) == _tree(serial[0])
    assert par[1].window_splits == serial[1].window_splits
    assert par[1].calls == serial[1].calls


# ── Coverage re-read and the cut-off path inside a window's task ────────────


def test_coverage_re_read_and_halving_happen_inside_the_window_s_task(monkeypatch):
    def plan(win, reread, n):
        if n < L:
            return None  # halves: full answers
        if win[0] == 0:
            return None if reread else 2  # window 1: short first answer, read again
        if win[0] == L:
            return "cut"  # window 2: cut off twice, read as halves
        if win[0] == 2 * L:
            return "cut" if reread else 1  # window 3: short answer, re-read cut off: halves
        return None

    serial = _run(monkeypatch, Model(plan), _doc(4), parallel=False)
    found, usage, entries, _ = _run(monkeypatch, Model(plan), _doc(4), parallel=True)
    assert _tree(found) == _tree(serial[0]) and len(found) == 4 * PER_PAGE
    half = L // 2
    assert usage.window_splits == [
        {"lines": [L, 2 * L - 1], "halves": [[L, L + half - 1], [L + half, 2 * L - 1]]},
        {"lines": [2 * L, 3 * L - 1], "halves": [[2 * L, 2 * L + half - 1], [2 * L + half, 3 * L - 1]]}]
    assert [(n["window"], n["kept"]) for n in usage.coverage_retries] == [(1, "retry"), (3, "halves")]
    assert list(usage.by_step) == [
        "read window 1/4", "re-read window 1/4 (coverage)", "read window 2/4", "read window 2.1/4",
        "read window 2.2/4", "read window 3/4", "re-read window 3/4 (coverage)", "read window 3.1/4",
        "read window 3.2/4", "read window 4/4"]
    # Each half of a later window is read with window 1's scheme, as the whole window would be.
    later = [r for r in usage.window_previous if r["window"] > 1]
    assert [r["lines"][0] for r in later if r["window"] == 2] == [L, L + half]
    assert all(r["previous"] == later[0]["previous"] for r in later) and later[0]["previous"]


# ── Refusals, errors, the cap ───────────────────────────────────────────────


def _rate_limited():
    import httpx2
    request = httpx2.Request("POST", "https://api.openai.com/v1/chat/completions")
    return openai.RateLimitError("made-up error", response=httpx2.Response(429, headers={"retry-after": "2"},
                                                                           request=request), body=None)


def test_a_refused_request_on_one_window_waits_and_the_run_completes(monkeypatch):
    waits: list[float] = []

    async def sleep(seconds):
        waits.append(seconds)

    monkeypatch.setattr(llm, "_sleep", sleep)
    monkeypatch.setattr(llm, "_random", lambda: 0.0)  # no jitter on the server's retry-after
    refused = {"left": 2}

    def plan(win, reread, n):
        if win[0] == 2 * L and refused["left"]:
            refused["left"] -= 1
            return _rate_limited()
        return None

    serial = _run(monkeypatch, Model(), _doc(4), parallel=False)
    found, usage, entries, _ = _run(monkeypatch, Model(plan), _doc(4), parallel=True)
    assert _tree(found) == _tree(serial[0])
    assert waits == [2.0, 2.0]
    assert [e["status"] for e in entries if e["step"] == "read window 3/4"] == ["error", "error", "ok"]
    assert [s.get("retry") for s in usage.attempt_stats if s["step"] == "read window 3/4"] == ["refused", "refused",
                                                                                                None]


class FailEarly(Exception):
    pass


class FailLate(Exception):
    pass


def test_an_error_in_window_1_starts_no_other_window(monkeypatch):
    model = Model(lambda win, reread, n: FailEarly("made up") if win[0] == 0 else None)
    with pytest.raises(LlmCallFailed, match="FailEarly"):
        _run(monkeypatch, model, _doc(4), parallel=True)
    assert {r["window"][0] for r in model.log} == {0}


def test_an_error_in_one_window_stops_the_windows_after_it(monkeypatch):
    def plan(win, reread, n):
        return FailLate("made up") if win[0] == 2 * L else None

    seen: dict = {}

    async def drive(model, task):
        await model.release((0, False, 0))
        await model.until(4)
        for attempt in (0, 1):  # window 3 fails on both attempts
            await model.release((2 * L, False, attempt))
        later = lambda: [r for r in model.log if r["window"][0] in (3 * L, 4 * L)]  # noqa: E731
        for _ in range(1000):
            if all(r["cancelled"] for r in later()):
                break
            await asyncio.sleep(0)
        # Windows 4 and 5 are stopped at once; window 2, before the failed one, is still waited for.
        seen["later cancelled"] = [r["cancelled"] for r in later()]
        seen["window 2 still in flight"] = (L, False, 0) in model.waiting and not task.done()
        await model.release((L, False, 0))

    model = Model(plan, held=True)
    with pytest.raises(LlmCallFailed, match="after 2 attempts: FailLate"):
        _run(monkeypatch, model, _doc(5), parallel=True, drive=drive)
    assert seen == {"later cancelled": [True, True], "window 2 still in flight": True}
    assert next(r for r in model.log if r["window"][0] == L)["done"]


def test_the_error_raised_is_the_first_failing_window_s_in_window_order(monkeypatch):
    def plan(win, reread, n):
        return FailEarly("made up") if win[0] == L else FailLate("made up") if win[0] == 2 * L else None

    async def drive(model, task):
        await model.release((0, False, 0))
        await model.until(3)
        for attempt in (0, 1):  # window 3 fails first in time
            await model.release((2 * L, False, attempt))
        for attempt in (0, 1):  # then window 2 fails
            await model.release((L, False, attempt))

    model = Model(plan, held=True)
    with pytest.raises(LlmCallFailed, match="FailEarly"):
        _run(monkeypatch, model, _doc(4), parallel=True, drive=drive)


def test_the_serial_path_raises_the_same_error_type(monkeypatch):
    def plan(win, reread, n):
        return FailEarly("made up") if win[0] == 2 * L else None

    with pytest.raises(LlmCallFailed, match="FailEarly"):
        _run(monkeypatch, Model(plan), _doc(4), parallel=False)
    with pytest.raises(LlmCallFailed, match="FailEarly"):
        _run(monkeypatch, Model(plan), _doc(4), parallel=True)


def _holds(monkeypatch, ext, prices) -> tuple[float, list[float]]:
    """Window 1's cost and each later window's hold (most one call can spend), from the prompts the option sends."""
    model = Model()
    _found, usage, _, _ = _run(monkeypatch, model, ext, parallel=True, cap=100.0, prices=prices, coverage_retry=False)
    ctx, _, _ = _context(100.0, prices)
    reqs = sorted(model.requests, key=lambda kw: int(SLICE.search(kw["messages"][1]["content"]).group(1)))
    holds = [llm_text._call_hold(ctx, f'{kw["messages"][0]["content"]}\n\n{kw["messages"][1]["content"]}')
             for kw in reqs]
    return usage.by_step[next(iter(usage.by_step))], holds[1:]


@pytest.mark.parametrize(("slack", "peak"), [(0.0, 3), (-1e-9, 2)])
def test_tight_cap_at_the_boundary(monkeypatch, slack, peak):
    # Output at $10 per 1M tokens: a call holds about 2 x $0.32. Windows 2 to 4 go in together only while what is
    # spent (window 1) plus every held call fits the cap; at exactly that sum all three run at once.
    prices = {"m": {"input": 0.10, "output": 10.0}}
    first, holds = _holds(monkeypatch, _doc(4), prices)
    assert len(holds) == 3
    assert all(h == pytest.approx(2 * (llm.MAX_OUTPUT_TOKENS * 10.0 / 1e6), rel=0.01) for h in holds)
    held = 0.0
    for h in holds[:-1]:  # added left to right as the gate adds them
        held += h
    cap = (first + held + holds[-1]) * (1 + slack)
    model = Model()
    found, usage, _, _ = _run(monkeypatch, model, _doc(4), parallel=True, cap=cap, prices=prices,
                              coverage_retry=False)
    assert model.peak == peak and len(found) == 4 * PER_PAGE
    assert all(r["max"] == llm.MAX_OUTPUT_TOKENS for r in model.log)  # no call's output limit was lowered
    assert usage.cost_usd <= cap and usage.reserved_usd == 0.0


def test_a_cap_that_cannot_hold_the_calls_together_reads_one_at_a_time_as_in_series(monkeypatch):
    # The cap holds less than one call at its full output: every call runs alone, after the call before it, and
    # its output limit is lowered as the serial path lowers it.
    prices = {"m": {"input": 0.10, "output": 10.0}}
    m_serial, m_par = Model(), Model()
    serial = _run(monkeypatch, m_serial, _doc(4), parallel=False, cap=0.30, prices=prices, coverage_retry=False)
    par = _run(monkeypatch, m_par, _doc(4), parallel=True, cap=0.30, prices=prices, coverage_retry=False)
    assert m_par.peak == 1
    assert [r["max"] for r in m_par.log] == [r["max"] for r in m_serial.log]
    assert all(r["max"] < llm.MAX_OUTPUT_TOKENS for r in m_par.log)
    assert _tree(par[0]) == _tree(serial[0])
    assert par[1].cost_usd == pytest.approx(serial[1].cost_usd)


def test_the_cap_stops_the_run_as_in_series(monkeypatch):
    prices = {"m": {"input": 0.10, "output": 10.0}}
    with pytest.raises(CostCapExceeded):
        _run(monkeypatch, Model(), _doc(4), parallel=False, cap=0.011, prices=prices, coverage_retry=False)
    model = Model()
    with pytest.raises(CostCapExceeded):
        _run(monkeypatch, model, _doc(4), parallel=True, cap=0.011, prices=prices, coverage_retry=False)
    assert model.peak == 1


# ── Read in series anyway ───────────────────────────────────────────────────


def _pipeline(monkeypatch, model: Model, ext: Extraction, parallel: bool):
    monkeypatch.setattr(llm, "_client", model.client)
    monkeypatch.setattr(pipeline.BY_ID["llm_text"], "window_chars", 10_000)
    calls: list[str] = []

    async def counted(*a, **k):
        calls.append(f"free after {len(model.requests)} model calls")
        return await FREE_SECTIONS(*a, **k)

    monkeypatch.setattr(pipeline, "free_sections", counted)
    usage = llm.Usage()
    raw, sections, metrics = asyncio.run(pipeline.run(ext, "llm_text", "m", 1.0, usage=usage,
                                                      settings=Settings(api_key="k", prices=PRICE),
                                                      parallel_windows=parallel))
    return sections, metrics, calls, usage


@pytest.mark.parametrize("pages", [1, 2])
def test_documents_of_one_or_two_windows_are_read_as_today(monkeypatch, pages):
    def plan(win, reread, n):
        return 3 if not reread else None

    m_serial, m_par = Model(plan), Model(plan)
    serial = _run(monkeypatch, m_serial, _doc(pages), parallel=False)
    par = _run(monkeypatch, m_par, _doc(pages), parallel=True)
    assert m_par.requests == m_serial.requests
    assert _tree(par[0]) == _tree(serial[0])
    assert [r["from"] for r in par[1].window_previous] == ["model"] * pages


def test_one_window_documents_through_the_pipeline_are_read_as_today(monkeypatch):
    model = Model(plan=lambda win, reread, n: None if reread else 3)
    sections, metrics, calls, usage = _pipeline(monkeypatch, model, _doc(1), parallel=True)
    base = Model(plan=lambda win, reread, n: None if reread else 3)
    sections0, metrics0, calls0, usage0 = _pipeline(monkeypatch, base, _doc(1), parallel=False)
    assert model.requests == base.requests and len(model.requests) == 2  # first reading and re-read
    assert sections == sections0 and calls == calls0 == ["free after 2 model calls"]
    assert [r["from"] for r in usage.window_previous] == ["model"]


def test_free_is_computed_after_the_windows_as_today(monkeypatch):
    model = Model(plan=lambda win, reread, n: None if win[0] else 10)
    _s, _m, calls, usage = _pipeline(monkeypatch, model, _doc(3), parallel=True)
    assert calls == ["free after 4 model calls"]  # 3 readings + window 1's re-read, as in series
    assert usage.kept_strong is not None
    assert [r["from"] for r in usage.window_previous] == ["model", "window 1", "window 1"]


@pytest.mark.parametrize(("model_id", "pages", "settings"), [
    ("ollama/made-up", 12, {}),  # local models read 30,000-character windows, in series
    ("m", 4, {"base_url": "https://gateway.example/v1"}),
    ("m", 4, {"base_url": "http://localhost:8000/v1/"}),
])
def test_local_models_and_a_custom_base_url_read_in_series(monkeypatch, model_id, pages, settings):
    async def never(*_a, **_k):
        raise AssertionError("windows read at the same time")

    got = {}
    for parallel in (False, True):
        model = Model()
        monkeypatch.setattr(llm, "_client", model.client)
        if parallel:
            monkeypatch.setattr(LlmTextStrategy, "_run_parallel", never)
        ctx, _, _ = _context(parallel=parallel, **settings)
        ctx.model = model_id
        found = asyncio.run(_strategy().run(_doc(pages), ctx))
        got[parallel] = (model.requests, _tree(found), [r["from"] for r in ctx.usage.window_previous])
    assert got[True] == got[False]
    assert len(got[True][0]) >= 3 and set(got[True][2]) == {"model"}


@pytest.mark.parametrize("url", ["https://api.openai.com/v1", "https://api.openai.com/v1/"])
def test_the_provider_s_own_endpoint_reads_at_the_same_time(monkeypatch, url):
    found, usage, _, _ = _run(monkeypatch, Model(), _doc(3), parallel=True, base_url=url)
    assert [r["from"] for r in usage.window_previous] == ["model", "window 1", "window 1"]


# ── A provider that counts more prompt tokens than the estimate (checker's probe) ──


class Dense:
    """OpenAI-style fake that bills `cpt` characters per prompt token (the cap check assumes 3.0; gpt-6-luna was
    measured at 2.39) and uses every output token it is allowed: each call's first attempt is cut off at its limit,
    the second answers at its limit."""

    def __init__(self, cpt: float) -> None:
        self.cpt, self.attempts, self.peak, self.in_flight = cpt, {}, 0, 0
        self.max: list[int] = []

    def client(self, _model, _settings):
        fake = self

        async def parse(**kw):
            system, user = kw["messages"][0]["content"], kw["messages"][1]["content"]
            key = int(SLICE.search(user).group(1))
            fake.attempts[key] = fake.attempts.get(key, 0) + 1
            fake.max.append(kw["max_completion_tokens"])
            fake.in_flight += 1
            fake.peak = max(fake.peak, fake.in_flight)
            try:
                for _ in range(3):
                    await asyncio.sleep(0)
            finally:
                fake.in_flight -= 1
            usage = SimpleNamespace(prompt_tokens=math.ceil(len(f"{system}\n\n{user}") / fake.cpt),
                                    completion_tokens=kw["max_completion_tokens"], prompt_tokens_details=None,
                                    completion_tokens_details=None)
            if fake.attempts[key] == 1:
                msg = SimpleNamespace(refusal=None, parsed=None)
                return SimpleNamespace(usage=usage, choices=[SimpleNamespace(message=msg, finish_reason="length")])
            heads = [int(m.group(1)) for m in HEADING.finditer(user)]
            secs = [TextSection(start_line=i, level=1, title_from_text=True, title="") for i in heads]
            msg = SimpleNamespace(refusal=None, parsed=TextResult(sections=secs))
            return SimpleNamespace(usage=usage, choices=[SimpleNamespace(message=msg, finish_reason="stop")])

        async def close():
            return None

        return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(parse=parse)), close=close)


def _dense_run(monkeypatch, parallel: bool, cap: float, prices) -> tuple[float, Dense]:
    fake = Dense(2.39)
    monkeypatch.setattr(llm, "_client", fake.client)
    ctx, _, _ = _context(cap, prices, parallel, coverage_retry=False)
    with pytest.raises(CostCapExceeded):  # the cap is set to end the run
        asyncio.run(_strategy().run(_doc(9), ctx))
    return ctx.usage.cost_usd, fake


def test_a_provider_counting_more_prompt_tokens_cannot_make_the_option_spend_more_than_series(monkeypatch):
    # The checker's probe: input-heavy made-up price, 9 windows (window 1, then up to 8 at once), the cap set to the
    # calls' cost with prompts at 3.0 characters per token. Every attempt bills 2.39 characters per token and its
    # whole output limit. The cap check and the gate both count 1.13 tokens per byte, more than the provider bills,
    # so neither path passes the cap. (Under a tight cap the two paths may stop at different calls, so within the
    # cap either may spend a little more than the other.)
    prices = {"m": {"input": 2.0, "output": 0.05}}
    model = Model()
    _run(monkeypatch, model, _doc(9), parallel=True, cap=100.0, prices=prices, coverage_retry=False)
    ctx, _, _ = _context(100.0, prices)
    price = ctx.settings.price_for("m")
    cap = sum(2 * llm._worst_cost(price, len(f'{kw["messages"][0]["content"]}\n\n{kw["messages"][1]["content"]}') / 3.0,
                                  ctx.usage, llm.MAX_OUTPUT_TOKENS) for kw in model.requests)
    serial, _ = _dense_run(monkeypatch, False, cap, prices)
    parallel, fake = _dense_run(monkeypatch, True, cap, prices)
    assert parallel <= cap and serial <= cap
    assert fake.peak >= 2  # windows were read together


def test_the_hold_counts_bytes_as_the_cap_check_does():
    ctx, _, _ = _context(1.0, {"m": {"input": 1.0, "output": 0.0}})
    one = lambda text: llm_text._call_hold(ctx, text) / llm_text.CALL_ATTEMPTS  # noqa: E731
    extra = llm.prompt_tokens("m", "", TextResult, ctx.settings)  # the answer format and the allowance
    assert extra == llm._format_bytes(TextResult, False) + llm.COUNT_ALLOWANCE_TOKENS
    assert one("a" * 2000) == pytest.approx((2260 + extra) / 1e6)  # 1.13 tokens per byte
    assert one("⟨" * 2000) == pytest.approx((6780 + extra) / 1e6)  # three bytes each
    claude, _, _ = _context(1.0, {"claude-x": {"input": 1.0, "output": 0.0}})
    claude.model = "claude-x"
    count = llm.prompt_tokens("claude-x", "a" * 1300, TextResult, claude.settings)
    assert count == 1469 + llm._format_bytes(TextResult, True) + llm.COUNT_ALLOWANCE_TOKENS  # 1,300 bytes at 1.13
    assert llm_text._call_hold(claude, "a" * 1300) / 2 == pytest.approx(count / 1e6)


@pytest.mark.parametrize(("cap", "together"), [(0.50, 1), (2.50, 8)])
def test_full_claude_windows_are_held_at_the_long_prompt_price(cap, together):
    # Made-up document of 120,000-character windows, Claude Haiku 5.5's own price table: counted at one token per
    # byte a full window is over the 100,000-token price step, so its hold is priced at the long-prompt rate
    # (about $0.29 for a call's two attempts). At the default $0.50 cap the gate lets one such call in at a time;
    # at $2.50, eight.
    s = Settings(api_key="sk-ant-made-up")
    rows = []  # pages of about 3,000 characters, as the real documents' (a window ends at a page break)
    for n in range(1, 4501):
        page = 1 + (n - 1) // 12
        rows += [(f"{n} Topic number {n}", 12.0, True, page), (BODY, 10.0, False, page), (BODY, 10.0, False, page)]
    ext = _lines(rows, 36)
    rows = llm_text._tagged(ext)
    windows = llm_text._windows(ext, rows, LlmTextStrategy.window_chars)[:8]
    assert len(windows) == 8
    system = llm_text._system(llm_text.TEXT_SYSTEM, s)
    prev = "PREVIOUS SECTIONS (most recent last):\n" + "L1 12 Topic number 12\n" * 8
    prompts = [f"{system}\n\n{prev}\nDOCUMENT SLICE (lines {a}–{b - 1} of {len(rows)}):\n" + "\n".join(rows[a:b])
               for a, b in windows]
    assert min(map(len, prompts)) >= 120_000
    price = s.price_for("claude-haiku-5-5")
    assert price.long_prompt_tokens == 100_000
    usage = llm.Usage()
    ctx = Context(model="claude-haiku-5-5", usage=usage, cost_cap_usd=cap, settings=s)
    for p in prompts:
        tokens = llm.prompt_tokens("claude-haiku-5-5", p, TextResult, s)
        assert tokens > price.long_prompt_tokens
        assert llm_text._call_hold(ctx, p) == pytest.approx(2 * llm._worst_cost(price, tokens, usage,
                                                                                llm.MAX_OUTPUT_TOKENS))
        assert 0.26 < llm_text._call_hold(ctx, p) < 0.32  # the long-prompt price; the short-prompt one is under $0.06

    async def admitted() -> int:
        gate = llm_text._Gate(8, usage, cap)
        release = asyncio.Event()

        async def call(k: int, p: str) -> None:
            async with gate.slot((k, 1), llm_text._call_hold(ctx, p)):
                await release.wait()

        tasks = [asyncio.ensure_future(call(k, p)) for k, p in enumerate(prompts)]
        for _ in range(5):
            await asyncio.sleep(0)
        n = gate.running
        release.set()
        await asyncio.gather(*tasks)
        return n

    assert asyncio.run(admitted()) == together


# ── Cancelling and cleanup ──────────────────────────────────────────────────


class _AsyncioLog(logging.Handler):
    def __init__(self):
        super().__init__()
        self.msgs: list[str] = []

    def emit(self, record):
        self.msgs.append(record.getMessage())


@pytest.fixture
def asyncio_log():
    import gc
    h = _AsyncioLog()
    logging.getLogger("asyncio").addHandler(h)
    yield h.msgs
    gc.collect()
    logging.getLogger("asyncio").removeHandler(h)
    assert [m for m in h.msgs if "never retrieved" in m or "destroyed but it is pending" in m] == []



def _stuck_cleanup_context(**kw):
    """A call-record sink that never returns for a cancelled call (its record's error is llm.CANCELLED), as a dead
    database connection would; every other record is written. The option is on."""
    ctx, entries, _ = _context(parallel=True, **kw)

    async def sink(entry):
        if entry["status"] == "error" and entry["error"] == llm.CANCELLED:
            await asyncio.Event().wait()
        entries.append(entry)

    ctx.usage.sink = sink
    return ctx


def test_a_stuck_sink_needs_no_more_cancels_than_in_series(monkeypatch, asyncio_log):
    def cancels(parallel: bool) -> int:
        model = Model(held=True)
        monkeypatch.setattr(llm, "_client", model.client)
        ctx, _, _ = _context(parallel=parallel)
        armed = {"on": False}

        async def sink(_entry):
            if armed["on"]:  # from now on no record is ever written
                await asyncio.Event().wait()

        ctx.usage.sink = sink

        async def go():
            t = asyncio.ensure_future(_strategy().run(_doc(5), ctx))
            if parallel:
                await model.release((0, False, 0))  # window 1, then windows 2 to 5 in flight
            await model.until(4 if parallel else 1)
            armed["on"] = True
            n = 0
            while not t.done() and n < 10:
                t.cancel()
                n += 1
                await asyncio.wait({t}, timeout=0.02)
            return n

        return asyncio.run(go())

    assert cancels(True) <= cancels(False) == 2


@pytest.mark.parametrize("later", [False, True])
def test_one_cancel_during_window_1_or_the_others_ends_the_run_within_the_cleanup_limit(monkeypatch, asyncio_log,
                                                                                         later):
    monkeypatch.setattr(llm_text, "CLEANUP_S", 0.05)
    model = Model(held=True)
    monkeypatch.setattr(llm, "_client", model.client)
    ctx = _stuck_cleanup_context()

    async def go():
        t = asyncio.ensure_future(_strategy().run(_doc(5), ctx))
        if later:
            await model.release((0, False, 0))
            await model.until(4)
        else:
            await model.until(1)
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        t.cancel()
        with pytest.raises(asyncio.CancelledError):
            await t
        return loop.time() - t0

    assert asyncio.run(go()) < 1.0
    assert ctx.usage.reserved_usd == 0.0 and ctx.usage.in_flight == 0


def test_a_caller_timeout_with_a_cleanup_that_never_finishes(monkeypatch, asyncio_log):
    monkeypatch.setattr(llm_text, "CLEANUP_S", 0.05)
    model = Model(held=True)
    monkeypatch.setattr(llm, "_client", model.client)
    ctx = _stuck_cleanup_context()

    async def go():
        async with asyncio.timeout(0.3):
            t = asyncio.ensure_future(_strategy().run(_doc(4), ctx))
            await model.release((0, False, 0))
            await model.until(3)
            await t

    with pytest.raises(TimeoutError):
        asyncio.run(go())


def test_a_second_cancel_is_raised_at_once(monkeypatch, asyncio_log):
    monkeypatch.setattr(llm_text, "CLEANUP_S", 60.0)  # the first cancel would wait a minute for the stuck cleanup
    model = Model(held=True)
    monkeypatch.setattr(llm, "_client", model.client)
    ctx = _stuck_cleanup_context()

    async def go():
        t = asyncio.ensure_future(_strategy().run(_doc(5), ctx))
        await model.release((0, False, 0))
        await model.until(4)
        t.cancel()
        done, _ = await asyncio.wait({t}, timeout=0.05)
        assert not done  # still waiting for the cleanup
        t.cancel()
        done, _ = await asyncio.wait({t}, timeout=0.5)
        assert done and t.cancelled()

    asyncio.run(go())


def test_a_later_failure_while_a_cancelled_call_cleans_up_keeps_the_first_window_s_error(monkeypatch, asyncio_log):
    monkeypatch.setattr(llm_text, "CLEANUP_S", 0.05)

    def plan(win, reread, n):
        return FailEarly("made up") if win[0] == 2 * L else FailLate("made up") if win[0] == 3 * L else None

    async def drive(model, task):
        await model.release((0, False, 0))
        await model.until(4)
        for attempt in (0, 1):  # window 4 fails first; window 5 is cancelled and its cleanup never ends
            await model.release((3 * L, False, attempt))
        await model.release((L, False, 0))
        for attempt in (0, 1):  # then window 3 fails, while window 5 is still cleaning up
            await model.release((2 * L, False, attempt))

    model = Model(plan, held=True)
    monkeypatch.setattr(llm, "_client", model.client)
    ctx = _stuck_cleanup_context()

    async def go():
        task = asyncio.ensure_future(_strategy().run(_doc(5), ctx))
        await drive(model, task)
        return await task

    with pytest.raises(LlmCallFailed, match="FailEarly"):  # not a timeout, not window 4's
        asyncio.run(go())
    assert next(r for r in model.log if r["window"][0] == 4 * L)["cancelled"]


@pytest.mark.parametrize("offset", [-0.002, 0.0, 0.002])
def test_a_cancel_as_the_cleanup_deadline_expires(monkeypatch, asyncio_log, offset):
    monkeypatch.setattr(llm_text, "CLEANUP_S", 0.03)

    def plan(win, reread, n):
        return FailEarly("made up") if win[0] == 2 * L else None

    model = Model(plan, held=True)
    monkeypatch.setattr(llm, "_client", model.client)
    ctx = _stuck_cleanup_context()

    async def go():
        task = asyncio.ensure_future(_strategy().run(_doc(4), ctx))
        await model.release((0, False, 0))
        await model.until(3)
        await model.release((L, False, 0))
        for attempt in (0, 1):
            await model.release((2 * L, False, attempt))
        loop = asyncio.get_running_loop()
        loop.call_later(llm_text.CLEANUP_S + offset, task.cancel)
        done, _ = await asyncio.wait({task}, timeout=1.0)
        assert done
        return task

    task = asyncio.run(go())
    # Either outcome is a clean end: the window's error, or the caller's cancel; never a timeout error.
    assert task.cancelled() or isinstance(task.exception(), LlmCallFailed)


def test_an_error_in_a_later_window_with_a_stuck_cleanup_is_raised_within_the_bound(monkeypatch, asyncio_log):
    monkeypatch.setattr(llm_text, "CLEANUP_S", 0.05)

    def plan(win, reread, n):
        return FailLate("made up") if win[0] == 2 * L else None

    async def drive(model, task):
        await model.release((0, False, 0))
        await model.until(3)
        for attempt in (0, 1):
            await model.release((2 * L, False, attempt))
        await model.release((L, False, 0))

    model = Model(plan, held=True)
    monkeypatch.setattr(llm, "_client", model.client)
    ctx = _stuck_cleanup_context()

    async def go():
        task = asyncio.ensure_future(_strategy().run(_doc(4), ctx))
        await drive(model, task)
        return await task

    with pytest.raises(LlmCallFailed, match="FailLate"):
        asyncio.run(go())
    assert next(r for r in model.log if r["window"][0] == 3 * L)["cancelled"]
