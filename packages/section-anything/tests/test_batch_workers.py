"""Batch with several documents in flight (`section_many(..., workers=N)`). Fake clients and made-up documents
only; extractions are made once in-process and handed out as copies, except where a test says otherwise."""

from __future__ import annotations

import asyncio
import copy
import gc
import json
import logging
import re
import threading
import time
from pathlib import Path

import pytest
from conftest import body, write_pdf
from test_modes import FakeModel

import section_anything.api as api
import section_anything.batch as batch
import section_anything.isolate as isolate
import section_anything.llm as llm
from section_anything import (
    ConfigError,
    LlmCallFailed,
    PdfError,
    Settings,
    asection_many,
    section,
    section_many,
)
from section_anything.cli import main
from section_anything.extract import extract

NAMES = ("Alpha", "Beta", "Gamma", "Delta", "Epsilon", "Zeta", "Theta", "Kappa")


def make_docs(folder: Path, n: int = 4) -> list[Path]:
    """`n` made-up PDFs, each with its own title word and a different outline."""
    out = []
    for k, name in enumerate(NAMES[:n]):
        heads = [(f"{j + 1} {w}", 14, True) for j, w in enumerate(("Overview", "Method", "Notes", "Close")[:2 + k % 3])]
        page: list = [(f"{name} Field Report", 20, True)]
        for h in heads:
            page += [h, *body(2 + k % 2)]
        if k % 2:
            page.insert(3, ("1.1 Scope", 12, True))
        out.append(write_pdf(folder / f"{name.lower()}.pdf", [page]))
    return out


def doc_of(text: str) -> str:
    return next(name for name in NAMES if f"{name} Field Report" in text)


@pytest.fixture
def docs(tmp_path):
    return make_docs(tmp_path)


@pytest.fixture
def quick_extract(monkeypatch):
    """Extraction from a cache (each PDF parsed once, in-process), with the number running at once recorded."""
    cache: dict[Path, object] = {}
    state = {"running": 0, "peak": 0, "calls": 0}
    lock, parsing = threading.Lock(), threading.Lock()

    def fake(path, *, settings=None, on_page=None):
        with lock:
            state["running"] += 1
            state["calls"] += 1
            state["peak"] = max(state["peak"], state["running"])
        try:
            time.sleep(0.003)  # long enough for a second extraction to start beside it, if allowed
            key = Path(path)
            with parsing:  # pdfminer itself one at a time
                if key not in cache:
                    cache[key] = extract(key)
            if on_page:
                on_page(1, 1)
            return copy.deepcopy(cache[key])
        finally:
            with lock:
                state["running"] -= 1

    def warm(paths):  # parse ahead, so that each extraction then takes its few milliseconds only
        for path in paths:
            cache[Path(path)] = extract(Path(path))

    monkeypatch.setattr(api, "extract_pdf", fake)
    state["warm"] = warm
    return state


class Tracking(FakeModel):
    """FakeModel that records which document each request belongs to, how many documents are waiting at once,
    and closes; `delay(doc)` gives each document's calls their own (few-millisecond) duration."""

    def __init__(self, delay=lambda doc: 0.0) -> None:
        super().__init__()
        self.delay = delay
        self.by_doc: dict[str, list[dict]] = {}
        self.waiting: set[str] = set()
        self.peak = 0
        self.together = 0  # most different documents waiting at once
        self.closed = 0
        self.opened = 0
        self.answered: list[str] = []  # documents in the order their calls were answered

    async def _parse(self, **kwargs):
        doc = doc_of(kwargs["messages"][1]["content"])
        self.by_doc.setdefault(doc, []).append(kwargs)
        self.waiting.add(doc)
        self.together = max(self.together, len(self.waiting))
        try:
            await asyncio.sleep(self.delay(doc))
            out = await super()._parse(**kwargs)
            self.answered.append(doc)
            return out
        finally:
            self.waiting.discard(doc)

    async def close(self) -> None:
        self.closed += 1


def install(monkeypatch, fake):
    def client(model, settings):
        fake.opened += 1
        return fake

    monkeypatch.setattr(llm, "_client", client)
    return fake


def plain(r) -> dict:
    """A result as data, without the run's wall time."""
    if r.tree is None:
        return {"path": r.path.name, "error": f"{type(r.error).__name__}: {r.error}", "cost": r.cost_usd,
                "max_usd": r.max_usd}
    tree = r.tree.to_dict()
    tree.pop("seconds")
    return {"path": r.path.name, "tree": tree, "cost": r.cost_usd, "max_usd": r.max_usd}


def requests_json(reqs: list[dict]) -> str:
    return json.dumps(reqs, default=lambda o: o.__name__, sort_keys=True)


# Same results, in order, really overlapping


@pytest.mark.parametrize("mode", ["quick", "standard"])
def test_four_workers_give_each_document_its_one_at_a_time_requests_and_result(mode, docs, quick_extract,
                                                                               monkeypatch):
    serial = install(monkeypatch, Tracking())
    one = [plain(r) for r in section_many(docs, mode, api_key="sk-test")]
    # Later documents answer first (40, 30, 20, 10 ms), so they finish out of order.
    fast = install(monkeypatch, Tracking(delay=lambda doc: 0.01 * (len(docs) - NAMES.index(doc))))
    four = [plain(r) for r in section_many(docs, mode, api_key="sk-test", workers=4)]
    assert fast.answered[0] != "Alpha" and fast.answered[-1] == "Alpha"  # finished out of order
    assert four == one  # every tree, cost and cap, in input order
    assert sorted(fast.by_doc) == sorted(serial.by_doc) == sorted(NAMES[:4])
    for doc in serial.by_doc:
        assert requests_json(fast.by_doc[doc]) == requests_json(serial.by_doc[doc])
    assert serial.together == 1 and fast.together >= 2  # documents really waited at the same time
    assert fast.opened == fast.closed == serial.opened
    assert quick_extract["peak"] == 1  # extraction never overlapped


def test_workers_one_is_todays_path(docs, quick_extract, monkeypatch):
    monkeypatch.setattr(batch, "_Overlap", None)  # any use of the new path would fail
    fake = install(monkeypatch, Tracking())
    results = [plain(r) for r in section_many(docs, "quick", api_key="sk-test", workers=1)]
    alone = install(monkeypatch, Tracking())
    expected = []
    for path in docs:
        tree = section(path, "quick", api_key="sk-test").to_dict()
        tree.pop("seconds")
        expected.append(tree)
    assert [r["tree"] for r in results] == expected
    assert requests_json(fake.requests) == requests_json(alone.requests)  # same requests, same order


class Held(Tracking):
    """Calls wait until `release` is set."""

    def __init__(self) -> None:
        super().__init__()
        self.release = asyncio.Event()

    async def _parse(self, **kwargs):
        doc = doc_of(kwargs["messages"][1]["content"])
        self.waiting.add(doc)
        self.together = max(self.together, len(self.waiting))
        await self.release.wait()
        self.waiting.discard(doc)
        return await FakeModel._parse(self, **kwargs)


def test_in_flight_bound_and_extraction_bound(tmp_path, quick_extract, monkeypatch):
    paths = make_docs(tmp_path, 8)
    quick_extract["warm"](paths)
    fake = install(monkeypatch, Held())
    out: list = []

    async def go():
        task = asyncio.ensure_future(_consume(paths, out, workers=3))
        for _ in range(1000):
            if len(fake.waiting) == 3:
                break
            await asyncio.sleep(0.002)
        await asyncio.sleep(0.03)  # time for a fourth document to start, extract and call, were it allowed
        held = (len(fake.waiting), quick_extract["calls"])
        fake.release.set()
        await task
        return held

    assert asyncio.run(go()) == (3, 3)  # three documents in flight, the fourth not even extracted
    assert [r.path for r in out] == paths and all(r.ok for r in out)
    assert fake.together == 3 and quick_extract["peak"] == 1
    quick_extract["peak"] = 0
    install(monkeypatch, Tracking(delay=lambda doc: 0.01))
    list(section_many(paths, "quick", api_key="sk-test", workers=3, extract_workers=2))
    assert quick_extract["peak"] == 2  # raised on purpose: two extractions at once


def test_free_mode_trees_are_byte_identical(tmp_path):
    # Real isolated extraction here: three small PDFs, one worker process each.
    paths = make_docs(tmp_path, 3)
    one = [r.tree.to_json() for r in section_many(paths)]
    three = [r.tree.to_json() for r in section_many(paths, workers=3)]
    strip = lambda s: re.sub(r'"seconds": [0-9.]+', "", s)  # noqa: E731 - the run's wall time
    assert [strip(t) for t in three] == [strip(t) for t in one]


# Failures


def test_one_failure_is_recorded_as_today(docs, quick_extract, monkeypatch, tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"not a pdf at all")
    real = api.extract_pdf

    def failing(path, **kw):
        if Path(path) == bad:
            raise PdfError("PDF could not be opened (made-up)")
        return real(path, **kw)

    monkeypatch.setattr(api, "extract_pdf", failing)
    paths = [docs[0], bad, *docs[1:]]
    install(monkeypatch, Tracking())
    one = [plain(r) for r in section_many(paths, "quick", api_key="sk-test")]
    install(monkeypatch, Tracking(delay=lambda doc: 0.002))
    four = [plain(r) for r in section_many(paths, "quick", api_key="sk-test", workers=4)]
    assert four == one and one[1]["error"].startswith("PdfError")


class Usages:
    """Every `Usage` the batch makes, to check that nothing stays reserved."""

    def __init__(self, monkeypatch) -> None:
        self.made: list[llm.Usage] = []

        def make() -> llm.Usage:
            u = llm.Usage()
            self.made.append(u)
            return u

        monkeypatch.setattr(batch, "Usage", make)

    def clean(self) -> bool:
        return all(u.reserved_usd == 0 and u.in_flight == 0 for u in self.made)


@pytest.fixture
def never_retrieved(caplog):
    """Fails the test if asyncio logs an exception nobody retrieved or a task destroyed while pending."""
    caplog.set_level(logging.ERROR, logger="asyncio")
    yield
    gc.collect()
    records = caplog.get_records("setup") + caplog.get_records("call") + caplog.get_records("teardown")
    bad = [r.getMessage() for r in records if r.name == "asyncio"]
    assert not [m for m in bad if "never retrieved" in m or "destroyed but it is pending" in m], bad


def test_on_error_raise_gives_the_same_error_and_cancels_later_documents(docs, quick_extract, monkeypatch,
                                                                         never_retrieved):
    usages = Usages(monkeypatch)
    release = {}

    class Failing(Tracking):
        async def _parse(self, **kwargs):
            doc = doc_of(kwargs["messages"][1]["content"])
            if doc == "Beta":
                self.by_doc.setdefault(doc, []).append(kwargs)
                raise ValueError("made-up refusal")  # every attempt fails: LlmCallFailed
            if doc in ("Gamma", "Delta"):
                release.setdefault(doc, asyncio.Event())
                self.by_doc.setdefault(doc, []).append(kwargs)
                await release[doc].wait()  # still running when Beta fails
            return await super()._parse(**kwargs)

    fake = install(monkeypatch, Failing())
    it = section_many(docs, "quick", api_key="sk-test", on_error="raise", workers=4)
    assert next(it).ok
    with pytest.raises(LlmCallFailed, match="after 2 attempts") as caught:
        next(it)
    assert list(it) == []
    one = install(monkeypatch, Failing())  # one at a time, Gamma and Delta never start
    with pytest.raises(LlmCallFailed) as serial:
        list(section_many(docs, "quick", api_key="sk-test", on_error="raise"))
    assert str(caught.value) == str(serial.value) and sorted(one.by_doc) == ["Alpha", "Beta"]
    assert fake.opened == fake.closed and usages.clean()  # Gamma and Delta were cancelled and cleaned up
    assert not [t for t in threading.enumerate() if t.name == "section-anything-batch"]


def test_a_429_on_one_document_waits_and_the_batch_completes(docs, quick_extract, monkeypatch):
    openai = pytest.importorskip("openai")
    httpx2 = pytest.importorskip("httpx2")
    waits: list[float] = []

    async def sleep(seconds):
        waits.append(seconds)  # no real wait

    monkeypatch.setattr(llm, "_sleep", sleep)
    request = httpx2.Request("POST", "https://api.openai.com/v1/chat/completions")
    refused = {"Gamma": 1}

    class Limited(Tracking):
        async def _parse(self, **kwargs):
            doc = doc_of(kwargs["messages"][1]["content"])
            if refused.get(doc):
                refused[doc] -= 1
                self.by_doc.setdefault(doc, []).append(kwargs)
                raise openai.RateLimitError("made-up", response=httpx2.Response(
                    429, headers={"retry-after": "2"}, request=request), body=None)
            return await super()._parse(**kwargs)

    install(monkeypatch, Tracking())
    one = [plain(r) for r in section_many(docs, "quick", api_key="sk-test")]
    fake = install(monkeypatch, Limited(delay=lambda doc: 0.002))
    four = [plain(r) for r in section_many(docs, "quick", api_key="sk-test", workers=4)]
    assert all("tree" in r for r in four) and len(waits) == 1 and waits[0] >= 2
    assert [r["tree"]["sections"] for r in four] == [r["tree"]["sections"] for r in one]
    assert len(fake.by_doc["Gamma"]) == 2 and requests_json(fake.by_doc["Gamma"][:1]) == requests_json(
        fake.by_doc["Gamma"][1:])


# Cancel and cleanup


class Hanging(Tracking):
    """Calls that never answer; `close` can be made to hang too."""

    def __init__(self, stuck_close: bool = False) -> None:
        super().__init__()
        self.stuck_close = stuck_close
        self.started = asyncio.Event()

    async def _parse(self, **kwargs):
        doc = doc_of(kwargs["messages"][1]["content"])
        self.by_doc.setdefault(doc, []).append(kwargs)
        self.waiting.add(doc)
        self.together = max(self.together, len(self.waiting))
        if len(self.waiting) >= 3:
            self.started.set()
        await asyncio.Event().wait()

    async def close(self) -> None:
        if self.stuck_close:
            await asyncio.Event().wait()
        self.closed += 1


async def _consume(paths, out, mode="quick", **kw):
    async for r in asection_many(paths, mode, api_key="sk-test", **kw):
        out.append(r)


def test_caller_cancel_stops_the_batch_and_cleans_up(docs, quick_extract, monkeypatch, never_retrieved):
    usages = Usages(monkeypatch)
    fake = install(monkeypatch, Hanging())

    async def go():
        task = asyncio.ensure_future(_consume(docs, [], workers=3))
        await asyncio.wait_for(fake.started.wait(), 5)
        task.cancel()
        t0 = time.monotonic()
        with pytest.raises(asyncio.CancelledError):
            await task
        return time.monotonic() - t0, [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]

    took, left = asyncio.run(go())
    assert took < 1 and left == []
    assert fake.together == 3 and fake.opened == fake.closed == 3 and usages.clean()


def test_caller_timeout_with_a_stuck_cleanup_returns_after_the_bound(docs, quick_extract, monkeypatch,
                                                                     never_retrieved):
    monkeypatch.setattr(batch, "CLEANUP_S", 0.05)
    fake = install(monkeypatch, Hanging(stuck_close=True))

    async def go():
        held = {}

        async def consumer():
            async with asyncio.timeout(None) as cm:
                held["cm"] = cm
                await _consume(docs, [], workers=3)

        task = asyncio.ensure_future(consumer())
        await asyncio.wait_for(fake.started.wait(), 5)
        held["cm"].reschedule(asyncio.get_running_loop().time())  # the caller's timeout expires now
        t0 = time.monotonic()
        with pytest.raises(TimeoutError):
            await task
        return time.monotonic() - t0

    took = asyncio.run(go())  # asyncio.run cancels the stuck leftovers at its end
    assert took < 1 and fake.together == 3 and fake.closed == 0


def test_second_cancel_is_raised_at_once(docs, quick_extract, monkeypatch, never_retrieved):
    monkeypatch.setattr(batch, "CLEANUP_S", 30.0)  # the first cancel would wait this long for the stuck closes
    fake = install(monkeypatch, Hanging(stuck_close=True))

    async def go():
        task = asyncio.ensure_future(_consume(docs, [], workers=3))
        await asyncio.wait_for(fake.started.wait(), 5)
        task.cancel()
        await asyncio.sleep(0.01)
        assert not task.done()  # waiting for the cleanup, within its bound
        task.cancel()
        t0 = time.monotonic()
        with pytest.raises(asyncio.CancelledError):
            await task
        return time.monotonic() - t0

    assert asyncio.run(go()) < 0.5


def test_a_cancelled_documents_cleanup_is_not_cut_short_by_another_failure(docs, quick_extract, monkeypatch,
                                                                           never_retrieved):
    """Cancel once: Delta is cancelled when Beta fails; Alpha failing later must not cancel it again while it
    closes its client (a slow close, a few milliseconds)."""
    usages = Usages(monkeypatch)
    order: list[str] = []

    class Slow(Tracking):
        async def _parse(self, **kwargs):
            doc = doc_of(kwargs["messages"][1]["content"])
            self.by_doc.setdefault(doc, []).append(kwargs)
            if doc == "Beta":
                raise ValueError("made-up")
            if doc == "Alpha":
                await asyncio.sleep(0.01)
                raise ValueError("made-up")
            await asyncio.Event().wait()

        async def close(self) -> None:
            await asyncio.sleep(0.02)  # still closing when Alpha fails
            self.closed += 1
            order.append("closed")

    fake = install(monkeypatch, Slow())
    with pytest.raises(LlmCallFailed):
        list(section_many(docs, "quick", api_key="sk-test", on_error="raise", workers=4))
    assert fake.opened == fake.closed and usages.clean()


def test_closing_the_iterator_stops_the_documents_in_flight(docs, quick_extract, monkeypatch, never_retrieved):
    usages = Usages(monkeypatch)

    class FirstFast(Hanging):
        async def _parse(self, **kwargs):
            if doc_of(kwargs["messages"][1]["content"]) == "Alpha":
                return await Tracking._parse(self, **kwargs)
            return await super()._parse(**kwargs)

    fake = install(monkeypatch, FirstFast())
    it = section_many(docs, "quick", api_key="sk-test", workers=3)
    first = next(it)
    assert first.ok and first.path == docs[0]
    t0 = time.monotonic()
    it.close()
    assert time.monotonic() - t0 < 1 and fake.opened == fake.closed and usages.clean()
    for _ in range(100):
        if not [t for t in threading.enumerate() if t.name == "section-anything-batch"]:
            break
        time.sleep(0.005)
    assert not [t for t in threading.enumerate() if t.name == "section-anything-batch"]


def test_a_cleanup_that_fails_after_the_bound_is_not_logged_as_never_retrieved(docs, quick_extract, monkeypatch,
                                                                              never_retrieved):
    monkeypatch.setattr(batch, "CLEANUP_S", 0.02)
    release = asyncio.Event()

    class LateFailure(Hanging):
        async def close(self) -> None:
            await release.wait()
            raise OSError("made-up close failure")

    fake = install(monkeypatch, LateFailure())

    async def go():
        task = asyncio.ensure_future(_consume(docs, [], workers=3))
        await asyncio.wait_for(fake.started.wait(), 5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task  # returns after the bound, the three closes still waiting
        release.set()
        for _ in range(3):
            await asyncio.sleep(0)
        await asyncio.sleep(0.01)  # the leftovers end with OSError
        return [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]

    assert asyncio.run(go()) == []


def test_cancel_during_extraction_kills_the_worker(tmp_path, monkeypatch, never_retrieved):
    import subprocess
    import sys

    monkeypatch.setattr(isolate, "_worker_argv", lambda: [sys.executable, "-c", "import time; time.sleep(60)"])
    spawned: list = []
    real = subprocess.Popen

    def popen(*a, **k):
        spawned.append(real(*a, **k))
        return spawned[-1]

    monkeypatch.setattr(isolate.subprocess, "Popen", popen)
    paths = make_docs(tmp_path, 3)

    async def go():
        task = asyncio.ensure_future(_consume(paths, [], mode="free", workers=3))
        for _ in range(2000):
            if spawned:
                break
            await asyncio.sleep(0.005)
        await asyncio.sleep(0.05)
        task.cancel()
        t0 = time.monotonic()
        with pytest.raises(asyncio.CancelledError):
            await task
        return time.monotonic() - t0

    took = asyncio.run(go())
    assert took < 2 and len(spawned) == 1  # one extraction at a time; its worker was stopped
    assert spawned[0].poll() is not None


def test_a_stopped_extraction_kills_its_worker(paper_pdf, monkeypatch):
    import sys

    monkeypatch.setattr(isolate, "_worker_argv", lambda: [sys.executable, "-c", "import time; time.sleep(60)"])
    stop = threading.Event()
    threading.Timer(0.05, stop.set).start()
    t0 = time.monotonic()
    with pytest.raises(isolate.ExtractionStopped):
        isolate.extract_pdf(paper_pdf, stop=stop)
    assert time.monotonic() - t0 < 5


# When the batch runs one at a time anyway


@pytest.mark.parametrize(("mode", "kw", "why"), [
    ("quick", {"max_usd_total": 1.0}, "max_usd_total"),
    ("local:made-up", {}, "local or browser model"),
    ("quick", {"base_url": "http://localhost:8000/v1"}, "custom base_url"),
    ("quick", {"settings": Settings(llm_stall_seconds=30)}, "llm_stall_seconds"),
])
def test_falls_back_to_one_at_a_time(mode, kw, why, docs, quick_extract, monkeypatch):
    b = batch._Batch(docs, mode, kw.pop("max_usd_total", None), "record", None, {"api_key": "sk-test", **kw})
    assert why in batch._one_at_a_time(b, 4)
    assert batch._one_at_a_time(batch._Batch(docs, "quick", None, "record", None, {"api_key": "sk-test"}), 4) is None
    assert batch._one_at_a_time(batch._Batch(docs, "free", None, "record", None, {}), 4) is None


def test_with_a_total_the_requests_and_caps_are_todays(docs, quick_extract, monkeypatch):
    monkeypatch.setattr(batch, "_Overlap", None)
    install(monkeypatch, Tracking())
    one = [plain(r) for r in section_many(docs, "quick", api_key="sk-test", max_usd_total=0.0003)]
    install(monkeypatch, Tracking())
    four = [plain(r) for r in section_many(docs, "quick", api_key="sk-test", max_usd_total=0.0003, workers=4)]
    assert four == one


def test_bad_worker_counts_are_refused(docs):
    for kw in ({"workers": 0}, {"extract_workers": 0}, {"workers": 1.5}, {"workers": 17}, {"extract_workers": 5},
               {"workers": True}):
        with pytest.raises(ConfigError, match="workers"):
            section_many(docs, **kw)


# Progress and the command line


def test_progress_names_each_document_and_ends_at_one(docs, quick_extract, monkeypatch):
    install(monkeypatch, Tracking(delay=lambda doc: 0.002))
    seen: list[tuple[float, str]] = []
    list(section_many(docs, "quick", api_key="sk-test", workers=4, progress=lambda f, m: seen.append((f, m))))
    assert all(0 <= f <= 1 for f, _ in seen)
    for k, path in enumerate(docs):
        assert any(m.startswith(f"{path.name} ({k + 1} of 4): ") for _, m in seen)


def test_cli_workers(docs, quick_extract, tmp_path, monkeypatch, capsys, caplog):
    out1, out4 = tmp_path / "o1", tmp_path / "o4"
    assert main([*map(str, docs), "-o", str(out1), "-q"]) == 0
    assert main([*map(str, docs), "-o", str(out4), "--workers", "4", "-q"]) == 0
    assert sorted(p.name for p in out4.iterdir()) == sorted(p.name for p in out1.iterdir())
    for p in out1.iterdir():
        assert (out4 / p.name).read_text() == p.read_text()
    assert main([str(docs[0]), "--workers", "2"]) == 2  # folder mode only
    assert main([*map(str, docs), "-o", str(out4), "--workers", "0"]) == 2
    assert main([*map(str, docs), "-o", str(out4), "--workers", "99999999999999"]) == 2
    assert main([*map(str, docs), "-o", str(out4), "--extract-workers", "5"]) == 2
    assert main([*map(str, docs), "-o", str(out4), "--workers", "4", "--max-usd-total", "1"]) == 0
    err = capsys.readouterr().err
    assert "only for a folder" in err and "from 1 to 16" in err and "from 1 to 4" in err
    said = [r.getMessage() for r in caplog.records if r.name == "section_anything.batch"]
    assert said == ["workers=4: the documents run one at a time, because max_usd_total is set: each document's cap "
                    "is what the documents before it left, known only when they finish"]


class Dense(Tracking):
    """The provider counts far more prompt tokens than the library's estimate (30,000 for a short prompt)."""

    async def _parse(self, **kwargs):
        out = await super()._parse(**kwargs)
        out.usage.prompt_tokens = 30_000
        return out


@pytest.mark.parametrize("mode", ["quick", "standard"])
def test_per_document_caps_decide_alike_when_the_provider_counts_more_tokens(mode, docs, quick_extract, monkeypatch):
    # Each document has its own Usage and cap, so an under-estimate in one cannot move another's decisions.
    kw = {"api_key": "sk-test", "max_usd": 0.0035, "over_budget": "fail"}
    serial = install(monkeypatch, Dense())
    one = [plain(r) for r in section_many(docs, mode, **kw)]
    fast = install(monkeypatch, Dense(delay=lambda doc: 0.002 * (4 - NAMES.index(doc))))
    four = [plain(r) for r in section_many(docs, mode, workers=4, **kw)]
    assert four == one
    for doc in serial.by_doc:
        assert requests_json(fast.by_doc[doc]) == requests_json(serial.by_doc[doc])


def test_called_from_inside_a_running_loop(docs, quick_extract, monkeypatch):
    install(monkeypatch, Tracking())
    one = [plain(r) for r in section_many(docs, "quick", api_key="sk-test")]

    async def inside():
        return [plain(r) for r in section_many(docs, "quick", api_key="sk-test", workers=3)]

    assert asyncio.run(inside()) == one


def test_configuration_error_is_raised_before_any_pdf_is_read(docs, monkeypatch):
    monkeypatch.setattr(api, "extract_pdf", lambda *_a, **_k: pytest.fail("a PDF was read"))
    with pytest.raises(ConfigError, match="needs an API key"):
        list(section_many(docs, "quick", workers=4))


# Corrections after the independent check (9 Dec)


def test_ignored_workers_are_reported_once_as_a_warning(docs, quick_extract, monkeypatch, caplog):
    install(monkeypatch, Tracking())
    list(section_many(docs, "quick", api_key="sk-test", workers=4, max_usd_total=1.0))
    list(section_many(docs, "quick", api_key="sk-test", workers=4, base_url="http://localhost:8000/v1"))
    list(section_many(docs, "quick", api_key="sk-test", workers=4))  # overlaps: nothing to say
    list(section_many(docs, "quick", api_key="sk-test"))  # workers 1: nothing to say
    said = [(r.levelname, r.getMessage()) for r in caplog.records if r.name == "section_anything.batch"]
    assert [lvl for lvl, _ in said] == ["WARNING", "WARNING"]
    assert "max_usd_total is set" in said[0][1] and "custom base_url" in said[1][1]


def test_parallel_windows_with_workers_reads_each_document_s_windows_in_series(docs, quick_extract, monkeypatch,
                                                                              caplog):
    """Documents and windows read at the same time have not been measured together: with `workers` above 1 every
    document runs with `parallel_windows` off, and one warning says so; with `workers` 1 the option reaches each
    document as given."""
    from section_anything import pipeline

    install(monkeypatch, Tracking())
    seen: list[bool] = []
    real = pipeline.run

    async def spy(*a, **k):
        seen.append(k.get("parallel_windows", False))
        return await real(*a, **k)

    monkeypatch.setattr(pipeline, "run", spy)

    def said() -> list[tuple[str, str]]:
        return [(r.levelname, r.getMessage()) for r in caplog.records
                if r.name == "section_anything.batch" and "parallel_windows" in r.getMessage()]

    list(section_many(docs, "standard", api_key="sk-test", workers=4, parallel_windows=True))
    assert seen == [False] * len(docs)
    assert said() == [("WARNING", "parallel_windows: each document's windows are read one after another, because "
                                  "workers=4 reads several documents at once")]

    async def collect():
        return [r async for r in asection_many(docs, "standard", api_key="sk-test", workers=2, parallel_windows=True)]

    seen.clear()
    caplog.clear()
    asyncio.run(collect())
    assert seen == [False] * len(docs) and len(said()) == 1
    for kw in ({}, {"workers": 1}):
        seen.clear()
        caplog.clear()
        list(section_many(docs, "standard", api_key="sk-test", parallel_windows=True, **kw))
        assert seen == [True] * len(docs) and said() == []
    seen.clear()
    list(section_many(docs, "standard", api_key="sk-test", workers=4))  # option not given: nothing to say
    assert seen == [False] * len(docs) and said() == []


def test_parallel_windows_stays_when_the_documents_run_one_at_a_time_anyway(docs, quick_extract, monkeypatch,
                                                                            caplog):
    """`workers` above 1 turns `parallel_windows` off only when documents really run at the same time: with one
    path, `max_usd_total` or a custom `base_url` they run one at a time, so the option reaches each document as
    given and no warning about windows is logged."""
    from section_anything import pipeline

    install(monkeypatch, Tracking())
    seen: list[bool] = []
    real = pipeline.run

    async def spy(*a, **k):
        seen.append(k.get("parallel_windows", False))
        return await real(*a, **k)

    monkeypatch.setattr(pipeline, "run", spy)

    def windows_said() -> list[str]:
        return [r.getMessage() for r in caplog.records
                if r.name == "section_anything.batch" and r.getMessage().startswith("parallel_windows")]

    cases = ((docs[:1], {}), (docs, {"max_usd_total": 5.0}), (docs, {"base_url": "http://localhost:8000/v1"}))
    for paths, kw in cases:
        seen.clear()
        caplog.clear()
        list(section_many(paths, "standard", api_key="sk-test", workers=4, parallel_windows=True, **kw))
        assert seen == [True] * len(paths) and windows_said() == [], kw

        async def collect(paths=paths, kw=kw):
            return [r async for r in asection_many(paths, "standard", api_key="sk-test", workers=2,
                                                   parallel_windows=True, **kw)]

        seen.clear()
        caplog.clear()
        asyncio.run(collect())
        assert seen == [True] * len(paths) and windows_said() == [], kw


def _outcome_in_a_thread(fn, wait_s: float = 5.0):
    box: dict = {}

    def go():
        try:
            box["n"] = fn()
        except BaseException as exc:  # noqa: BLE001 - SystemExit and KeyboardInterrupt are what is checked
            box["exc"] = repr(exc)

    t = threading.Thread(target=go, daemon=True)
    t.start()
    t.join(wait_s)
    return "still waiting" if t.is_alive() else box


@pytest.mark.parametrize(("escape", "where"), [(SystemExit(3), "stage"), (KeyboardInterrupt(), "stage"),
                                               (KeyboardInterrupt(), "page"), (SystemExit(4), "page")])
def test_system_exit_or_keyboard_interrupt_inside_a_document_reaches_the_caller_in_order(
        escape, where, docs, quick_extract, monkeypatch, never_retrieved):
    """One at a time, a progress callback that raises SystemExit (sys.exit) or KeyboardInterrupt for the second
    document gets that exception to the caller after the first result. With workers the same, not a hang, even
    when it happens while the first document is still waiting on its call."""
    install(monkeypatch, Tracking(delay=lambda doc: 0.05 if doc == "Alpha" else 0.0))

    def cb(f, m):
        if m.startswith("beta.pdf") and (("Reading page" in m) == (where == "page")):
            raise escape

    def run(workers):
        got = []
        for r in section_many(docs, "quick", api_key="sk-test", workers=workers, progress=cb):
            got.append(r.path.name)
        return got

    def collect(workers):
        seen: list = []

        def fn():
            for r in section_many(docs, "quick", api_key="sk-test", workers=workers, progress=cb):
                seen.append(r.path.name)

        return _outcome_in_a_thread(fn), seen

    one, four = collect(1), collect(4)
    assert one == ({"exc": repr(escape)}, ["alpha.pdf"])
    assert four == one
    assert not [t for t in threading.enumerate() if t.name == "section-anything-batch" and t.is_alive()
                and not t.daemon]


def test_system_exit_inside_a_document_on_the_async_path(docs, quick_extract, monkeypatch):
    install(monkeypatch, Tracking())

    def cb(f, m):
        if m.startswith("beta.pdf") and "Reading page" not in m:
            raise SystemExit(5)

    def collect(workers):
        seen: list = []

        async def go():
            async for r in asection_many(docs, "quick", api_key="sk-test", workers=workers, progress=cb):
                seen.append(r.path.name)

        try:
            asyncio.run(go())
        except SystemExit as exc:
            return exc.code, seen
        return None, seen

    assert collect(4) == collect(1) == (5, ["alpha.pdf"])


def test_the_caller_never_waits_on_a_dead_loop_thread(docs, quick_extract, monkeypatch):
    """Whatever ends the batch's loop thread (here a document that stops the loop), the waiting caller gets an
    error at once."""
    class Stopper(Tracking):
        async def _parse(self, **kwargs):
            if doc_of(kwargs["messages"][1]["content"]) == "Beta":
                asyncio.get_running_loop().stop()
                await asyncio.Event().wait()
            return await super()._parse(**kwargs)

    install(monkeypatch, Stopper())
    t0 = time.monotonic()
    out = _outcome_in_a_thread(lambda: len(list(section_many(docs, "quick", api_key="sk-test", workers=4))))
    assert out == {"exc": "_LoopDied(\"section_many: the batch's event loop stopped unexpectedly\")"}
    assert time.monotonic() - t0 < 2

    # The same with a loop thread that ends abruptly, cleaning nothing up: the caller's fetch is never resolved,
    # and only the caller's own watch on the thread gets it out.
    loops = []

    def abrupt(loop, died):
        loops.append(loop)
        asyncio.set_event_loop(loop)
        loop.run_forever()

    monkeypatch.setattr(batch, "_serve", abrupt)
    t0 = time.monotonic()
    out = _outcome_in_a_thread(lambda: len(list(section_many(docs, "quick", api_key="sk-test", workers=4))))
    assert out == {"exc": "_LoopDied(\"section_many: the batch's event loop stopped unexpectedly\")"}
    assert time.monotonic() - t0 < 2
    left = [t for t in asyncio.all_tasks(loops[0]) if not t.done()]  # tidy up what the abrupt end left
    for t in left:
        t.cancel()
    loops[0].run_until_complete(asyncio.wait(left, timeout=1))
    loops[0].close()


def test_the_callers_context_reaches_each_document(docs, quick_extract, monkeypatch):
    import contextvars

    var = contextvars.ContextVar("made_up_trace", default="none")
    seen: dict[int, set] = {1: set(), 3: set()}

    class Reading(Tracking):
        async def _parse(self, **kwargs):
            seen[self.workers].add(var.get())
            return await super()._parse(**kwargs)

    for workers in (1, 3):
        fake = install(monkeypatch, Reading())
        fake.workers = workers
        var.set(f"trace-{workers}")
        list(section_many(docs, "quick", api_key="sk-test", workers=workers))
    assert seen == {1: {"trace-1"}, 3: {"trace-3"}}


@pytest.mark.parametrize(("block_s", "expect"), [(0.55, "extra attempt"), (0.75, "fails")])
def test_one_documents_rule_work_can_cut_anothers_call_near_its_time_limit(block_s, expect, docs, quick_extract,
                                                                           monkeypatch):
    """The documented limit (`section_many`, the command line's --workers help), after the independent check:
    the documents share one loop, and Alpha's rule work (here `resolve`, held for `block_s`) stops Beta's answer
    from being read while Beta's time limit keeps counting. llm_timeout_seconds=0.4 stands in for 300 s and
    Beta's call takes 0.2 s. Alone Beta needs one attempt; beside Alpha it is cut at its limit and sent again
    (an extra attempt, which a provider may bill), or, with too little of its time left, it fails."""
    import section_anything.pipeline as pipeline

    real = pipeline.resolve
    s = Settings(llm_timeout_seconds=0.4)

    def run(workers):
        held: dict = {}

        def resolve(raw, ext, *a, **k):
            if "Alpha Field Report" in ext.text and not held:
                held["once"] = True
                time.sleep(block_s)  # Alpha's rules, synchronous, on the loop
            return real(raw, ext, *a, **k)

        monkeypatch.setattr(pipeline, "resolve", resolve)

        class Model(Tracking):
            async def _parse(self, **kwargs):
                doc = doc_of(kwargs["messages"][1]["content"])
                if doc == "Alpha":  # answers once Beta's call is in flight (one at a time it never is)
                    for _ in range(30):
                        if "Beta" in self.waiting:
                            break
                        await asyncio.sleep(0.01)
                return await super()._parse(**kwargs)

        fake = install(monkeypatch, Model(delay=lambda doc: 0.2 if doc == "Beta" else 0.0))
        return list(section_many(docs[:2], "quick", api_key="sk-test", settings=s, workers=workers)), fake

    one, f1 = run(1)
    two, f2 = run(2)
    assert all(r.ok for r in one) and len(f1.by_doc["Beta"]) == 1
    if expect == "extra attempt":
        assert two[1].ok and len(f2.by_doc["Beta"]) == 2
    else:
        assert not two[1].ok and isinstance(two[1].error, LlmCallFailed) and "APITimeoutError" in str(two[1].error)


def test_a_slow_progress_callback_does_not_hold_up_a_finishing_document(docs):
    """The caller's progress callback, called from an extraction thread, may be slow: a document finishing on the
    loop meanwhile (`_finished`) must not wait for it. Calls to the callback stay one at a time."""
    inside, release = threading.Event(), threading.Event()
    calls: list[float] = []

    def report(f: float, msg: str) -> None:
        calls.append(f)
        if len(calls) == 1:
            inside.set()
            release.wait(5)

    overlap = batch._Overlap(batch._Batch(docs[:2], "free", None, "record", report, {}), 2, 1)
    try:
        slow = threading.Thread(target=overlap._progress(0), args=(0.5, "reading"))
        slow.start()
        assert inside.wait(5)

        class Done:
            def cancelled(self) -> bool:
                return True

        finished = threading.Thread(target=overlap._finished, args=(1, Done()))
        finished.start()
        finished.join(2)
        done_in_time = not finished.is_alive()
        release.set()
        slow.join(5)
        finished.join(5)
        assert done_in_time and overlap.shares == [0.5, 1.0]
        overlap._progress(1)(1.0, "done")
        assert calls == [0.25, 0.75]
    finally:
        release.set()
        overlap.extract.close()
