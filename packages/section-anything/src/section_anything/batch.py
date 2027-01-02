"""Many PDFs: `section_many(pdfs, mode)` -> one `DocumentResult` per PDF, with a total budget.

By default documents run one at a time. Extraction already runs in a worker process, and one document
at a time keeps a laptop usable and the total budget exact: each document's cap is what is left after
the documents before it.

Opt-in, `workers` above 1: several documents wait on their model calls at the same time, as tasks on
one event loop (`_Overlap`). Only that waiting overlaps. Extraction, the memory-heavy step, still runs
for one document at a time unless `extract_workers` is raised, and the rules run on the loop one
document at a time. Each document starts as it would alone (its own `Usage`, its own cap, its
options), so its requests are the same unless a call nears its time limit while another document's
rule work holds the loop (see `section_many`), and results come back in input order. Where overlap
could change a result or swamp a server, the batch runs one at a time anyway (`_one_at_a_time`).
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextvars
import functools
import logging
import os
import threading
from collections.abc import AsyncIterator, Callable, Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from section_anything import isolate
from section_anything.api import Progress, SectionTree, _settings_for, asection, resolve_mode, section
from section_anything.config import ANTHROPIC_BASE_URL, BROWSER_PREFIX, LOCAL_PREFIX, OPENAI_BASE_URL
from section_anything.errors import ConfigError, CostCapExceeded, SectionAnythingError
from section_anything.llm import Usage

ON_ERROR = ("record", "raise")
# Longest wait for the documents in flight to clean up after a caller's cancel, an error or a closed
# iterator: each cancelled call releases its reservation, writes its call record and closes its client,
# and a stopped extraction's worker process is killed. A healthy cleanup takes milliseconds; a stuck one
# (an audit sink with no timeout, a dead connection) must not hold the batch. As guidance.CLEANUP_S.
CLEANUP_S = 5.0
# Upper bounds. `workers`: 16 documents keep at most about 32 calls in flight (Standard reads at most two windows
# of a document at once), about 1.4 million uncached input tokens if all start within a minute: under the
# 2,000,000 a minute of Claude's lowest published tier (Start), and more than that gains little but 429s.
# `extract_workers`: each extraction worker process may use up to `extract_memory_mb` (4,096 MB by default), so
# 4 at once can already take 16 GB, a whole laptop. The same 4 bounds `extract_workers` times `page_workers`
# (`_page_workers_in_budget`).
WORKERS_MAX = 16
EXTRACT_WORKERS_MAX = 4

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class DocumentResult:
    """One PDF of a `section_many` run: its tree, or the error that stopped it."""

    path: Path
    tree: SectionTree | None
    error: SectionAnythingError | None  # the exception: type(error).__name__ and str(error)
    cost_usd: float  # what this document's model calls cost, including those of a run that failed
    max_usd: float  # the per-document cap it ran with, after the total budget lowered it

    @property
    def ok(self) -> bool:
        return self.error is None


class _Batch:
    """Budget and error bookkeeping shared by `section_many` and `asection_many`."""

    def __init__(self, pdfs: Iterable[str | os.PathLike[str]], mode: str, max_usd_total: float | None,
                 on_error: str, progress: Progress | None, kwargs: dict[str, Any]) -> None:
        if isinstance(pdfs, str | bytes | os.PathLike):
            raise TypeError("pdfs is a list of paths; for a folder, pass sorted(Path(folder).glob('*.pdf'))")
        if on_error not in ON_ERROR:
            raise ConfigError(f"on_error must be 'record' or 'raise', not {on_error!r}")
        if max_usd_total is not None and not max_usd_total >= 0:  # also refuses NaN
            raise ConfigError(f"max_usd_total must be 0 or more, not {max_usd_total!r}")
        if kwargs.get("docling") is not None:
            raise ConfigError("docling= is Docling's output of one PDF: call section() on each PDF with its own")
        if kwargs.get("usage") is not None:
            raise ConfigError("usage= counts one run: section_many keeps a Usage for each document (see each result's "
                              "cost_usd); for call records, call section() on each PDF with its own Usage")
        if not isinstance(kwargs.get("separate_footnotes", False), bool):
            raise ConfigError(f"separate_footnotes must be True or False, not {kwargs['separate_footnotes']!r}")
        self.paths = [Path(p) for p in pdfs]
        self.mode, self.total, self.on_error, self.progress, self.kwargs = mode, max_usd_total, on_error, progress, kwargs
        s = _settings_for(kwargs.get("settings"), max_usd_per_doc=kwargs.get("max_usd"),
                          prices=kwargs.get("prices"), over_budget=kwargs.get("over_budget"))
        self.base_cap = s.max_usd_per_doc
        _mode, model = resolve_mode(mode, s, kwargs.get("model"))  # an unknown mode is refused here
        price = s.price_for(model) if model else None
        # A paid run that would be refused rather than downgraded once the total is spent.
        self.refuses = s.over_budget == "fail" and price is not None and (price.input > 0 or price.output > 0)
        self.spent = 0.0
        self.cap = self.base_cap
        self._unread = False

    def options(self, k: int, usage: Usage) -> dict[str, Any] | None:
        """`section` options for document `k`, or None when the total budget is spent and the run
        would be refused anyway: then the PDF is not read for nothing."""
        opts = {**self.kwargs, "_usage": usage}
        self.cap, self._unread = self.base_cap, False
        if self.total is not None:
            left = self.total - self.spent
            self.cap = opts["max_usd"] = min(self.base_cap, max(0.0, left))
            if left <= 0 and self.refuses:
                self._unread = True
                return None
        if self.progress is not None:
            report, n, name = self.progress, len(self.paths), self.paths[k].name
            opts["progress"] = lambda f, msg: report((k + f) / n, f"{name} ({k + 1} of {n}): {msg}")
        return opts

    def _more(self) -> str:
        return f"{max((self.total or 0.0) * 2, 0.5):.2f}"

    def spent_out(self) -> CostCapExceeded:
        more = self._more()
        return CostCapExceeded(
            f"the ${self.total:.2f} total budget is spent (${self.spent:.4f} so far), so the PDF was not read "
            f"(a safety limit; to allow more, use --max-usd-total {more}, or max_usd_total={more} in Python)")

    def success(self, path: Path, tree: SectionTree, usage: Usage) -> DocumentResult:
        self.spent += usage.cost_usd
        return DocumentResult(path, tree, None, usage.cost_usd, self.cap)

    def failure(self, path: Path, exc: SectionAnythingError, usage: Usage) -> DocumentResult:
        """Record `exc`, or raise it: a configuration error is about the setup, not the document, and
        would fail every document the same way, so it is always raised."""
        self.spent += usage.cost_usd
        err = exc
        if isinstance(exc, CostCapExceeded) and self.total is not None and self.cap < self.base_cap and not self._unread:
            more = self._more()
            err = CostCapExceeded(
                f"{exc} This document's cap was ${self.cap:.4f}, what was left of the ${self.total:.2f} total "
                f"budget (to allow more, use --max-usd-total {more}, or max_usd_total={more} in Python)")
        if isinstance(exc, ConfigError) or self.on_error == "raise":
            if err is exc:
                raise exc
            raise err from exc
        return DocumentResult(path, None, err, usage.cost_usd, self.cap)


def section_many(
    pdfs: Iterable[str | os.PathLike[str]],
    mode: str = "free",
    *,
    max_usd_total: float | None = None,
    on_error: str = "record",
    progress: Progress | None = None,
    workers: int = 1,
    extract_workers: int = 1,
    **section_kwargs: Any,
) -> Iterator[DocumentResult]:
    """Section many PDFs, one at a time (or, opt-in, `workers` at a time), in the order given.

    Returns an iterator: each document is read when you ask for its result, so results (and files
    you write from them) arrive as the run goes, only the current document is in memory unless you
    keep the trees, and stopping the loop stops the run. ``list(section_many(...))`` collects them.

    `section_kwargs` go to `section` (`model`, `max_usd`, `over_budget`, `settings`, `api_key`,
    `separate_footnotes`, ...). The paths can be Docling documents saved as JSON; then
    ``separate_footnotes=True`` sets their notes apart (see `section`). That option is experimental:
    it, its field names and where a note is placed may change.
    `max_usd_total` caps the whole run: each document's cap is the smaller of its own (`max_usd` or
    the configured one) and what is left of the total, so a paid mode is downgraded (standard ->
    quick -> free) or, with ``over_budget="fail"``, refused with `CostCapExceeded` as the budget runs
    out. What is spent counts every model call, including those of a document that then failed.
    Free and local modes never spend.

    `on_error="record"` keeps going: a document that fails with a `SectionAnythingError` gets a
    result with `error` set and `tree` None. ``"raise"`` raises the first such error. A
    `ConfigError` (unknown mode, no API key, a model with no price) is always raised, before any PDF
    is read. Other exceptions are not caught.

    `progress(fraction, message)` reports on the whole run: fraction of all documents, and a message
    naming the document. With `workers` 1 documents run one after another; extraction already runs in a
    worker process. With `workers` above 1, see below.

    `workers` (default 1: one document at a time, exactly as above; at most `WORKERS_MAX`, 16). Above 1,
    each document's windows are read one after another even if `parallel_windows` is set (see the end of
    this docstring), and up to that many documents are in flight at once, so their model calls wait
    together: a batch of quick or standard documents takes about 1/`workers` of the time, as far as the
    provider's rate limits allow (a refused call waits and retries; see `structured`). Each document
    starts with its own budget, cap and options, as it would alone, so its requests, sections and cost
    are the same as one at a time AS LONG AS NONE OF ITS CALLS COMES NEAR ITS TIME LIMIT
    (`llm_timeout_seconds`, 300 s by default). The documents share one event loop, and a document's rule
    work (Free's pass, resolving the sections) runs on it without pause, for seconds on a long PDF (up
    to tens of seconds at the size limit, and the rule work of several documents can follow one
    another); meanwhile no other document's answer is read, but that call's time limit keeps counting. A
    call that would have finished close to its limit can then be cut and sent again: an extra attempt,
    which the provider may bill and which is not in `cost_usd`, and with a short `llm_timeout_seconds`
    (or a call cut with too little of its time left for another try) the document can fail where it
    succeeds alone. Results come in input order, each when you ask for it; at most `workers` documents
    are between their start and your loop (so at most that many trees and extracted texts are held), and
    while you hold the iterator without asking, up to `workers` - 1 documents after the last one handed
    out keep running (and spending). Errors are handled as above, the first in input order (including a
    SystemExit or KeyboardInterrupt raised inside a document, by a progress callback for example): with
    ``on_error="raise"``, a `ConfigError` or another exception, the documents after the failing one that
    had already started are cancelled (calls already sent may be billed) and the earlier ones are
    returned first. Stopping the loop (``break``, closing the iterator, Ctrl-C) cancels the documents in
    flight and waits at most `CLEANUP_S` seconds for them to close their clients; their work is lost (a
    document that is closing its client at that moment can have the close cut: the client is then closed
    by the garbage collector; nothing is billed or held for it). Progress messages of several documents
    interleave, the fraction counts documents done plus the share of those in flight, and the callback
    may be called from another thread (never two calls at once). The caller's context variables reach
    every document as they were when the first result was asked for (one at a time, each document gets
    them as they are when it starts).

    Only the waiting overlaps. Extraction (the step that takes memory: a worker process per PDF) runs
    for at most `extract_workers` documents at a time (default 1, at most `EXTRACT_WORKERS_MAX`, 4;
    raise it only with memory to spare; with ``isolate_extraction=False`` it stays 1; it counts only
    with `workers` above 1; with `page_workers` set too, at most 4 extraction worker processes run at
    once: `page_workers` is lowered to 4 // `extract_workers`, with a warning), and the rules run one
    document at a time, so in free mode `workers`
    gains little: the next PDF's extraction runs while the rules work on the one before. Documents
    still run one at a time, whatever `workers` says (a warning is logged once, saying why), when
    `max_usd_total` is set (each document's cap is what the documents before it left, known only once
    they finish), for local and browser models and a custom `base_url` (such servers often answer one
    request at a time), and with `llm_stall_seconds` set (one document's rule work pauses the reading
    of another's stream, which that limit would take for a stall).

    `parallel_windows` (a `section` option, off by default) is turned off when documents run at the same time
    (`workers` above 1 and none of the reasons above): each document's windows are then read one after another,
    and a warning says so once. When the documents run one at a time, the option stays as given.
    """
    batch = _Batch(pdfs, mode, max_usd_total, on_error, progress, section_kwargs)
    _check_workers(workers, extract_workers)
    if _plan(batch, workers):
        _windows_in_series(batch, workers)
        limit = _extract_limit(batch, extract_workers)
        _page_workers_in_budget(batch, limit)
        return _threaded(batch, workers, limit)

    def run() -> Iterator[DocumentResult]:
        for k, path in enumerate(batch.paths):
            usage = Usage()
            opts = batch.options(k, usage)
            try:
                if opts is None:
                    raise batch.spent_out()
                tree = section(path, mode, **opts)
            except SectionAnythingError as exc:
                result = batch.failure(path, exc, usage)
            else:
                result = batch.success(path, tree, usage)
            yield result

    return run()


def asection_many(
    pdfs: Iterable[str | os.PathLike[str]],
    mode: str = "free",
    *,
    max_usd_total: float | None = None,
    on_error: str = "record",
    progress: Progress | None = None,
    workers: int = 1,
    extract_workers: int = 1,
    **section_kwargs: Any,
) -> AsyncIterator[DocumentResult]:
    """Async form of `section_many`: ``async for result in asection_many(pdfs): ...``. Documents
    still run one at a time, or with `workers` above 1 as `section_many` says, as tasks on the
    caller's event loop (their rule work then holds your loop too, as `asection`'s does). To stop
    early, close the iterator (``contextlib.aclosing``) or cancel the task: both cancel the documents
    in flight."""
    batch = _Batch(pdfs, mode, max_usd_total, on_error, progress, section_kwargs)
    _check_workers(workers, extract_workers)
    if _plan(batch, workers):
        _windows_in_series(batch, workers)
        limit = _extract_limit(batch, extract_workers)
        _page_workers_in_budget(batch, limit)
        return _overlapped(batch, workers, limit)

    async def run() -> AsyncIterator[DocumentResult]:
        for k, path in enumerate(batch.paths):
            usage = Usage()
            opts = batch.options(k, usage)
            try:
                if opts is None:
                    raise batch.spent_out()
                tree = await asection(path, mode, **opts)
            except SectionAnythingError as exc:
                result = batch.failure(path, exc, usage)
            else:
                result = batch.success(path, tree, usage)
            yield result

    return run()


# ── several documents in flight (workers above 1) ──


def _check_workers(workers: object, extract_workers: object) -> None:
    for name, value, top in (("workers", workers, WORKERS_MAX), ("extract_workers", extract_workers,
                                                                 EXTRACT_WORKERS_MAX)):
        if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= top:
            raise ConfigError(f"{name} must be a whole number from 1 to {top}, not {value!r}")


def _plan(batch: _Batch, workers: int) -> bool:
    """Whether the batch's documents overlap. When `workers` asks for more but they cannot, say why once, as
    a warning (the way the library reports what it does not do: see `api._extraction_warnings`)."""
    why = _one_at_a_time(batch, workers)
    if why:
        logger.warning("workers=%d: the documents run one at a time, because %s", workers, why)
    return why is None


def _windows_in_series(batch: _Batch, workers: int) -> None:
    """When documents run at the same time (called only once `_plan` has said they do), each document's windows are
    read one after another (`parallel_windows` is turned off for every document): documents and windows read at the
    same time have not been measured together. Said once, as a warning, as `_plan` says why documents run one at a
    time. A value other than True or False is left for `asection` to refuse."""
    if workers > 1 and batch.kwargs.get("parallel_windows") is True:
        logger.warning("parallel_windows: each document's windows are read one after another, because workers=%d "
                       "reads several documents at once", workers)
        batch.kwargs["parallel_windows"] = False


def _official(url: str) -> bool:
    return url.rstrip("/") in (OPENAI_BASE_URL, ANTHROPIC_BASE_URL)


def _one_at_a_time(batch: _Batch, workers: int) -> str | None:
    """Why `batch` runs one document at a time although `workers` asks for more, or None when its documents
    may overlap. "" when there is nothing to explain (`workers` 1, or at most one document)."""
    if workers <= 1 or len(batch.paths) <= 1:
        return ""
    if batch.total is not None:
        return ("max_usd_total is set: each document's cap is what the documents before it left, known only "
                "when they finish")
    kw = batch.kwargs
    try:
        s = _settings_for(kw.get("settings"), base_url=kw.get("base_url"), provider=kw.get("provider"))
        mode, model = resolve_mode(batch.mode, s, kw.get("model"))
        # A standard run over its cap goes on in quick (`api._next_mode`), with the same explicit model.
        models = [m for m in (model, resolve_mode("quick", s, kw.get("model"))[1] if mode == "standard" else None)
                  if m]
    except Exception:  # noqa: BLE001 - the first document raises it, as it does one at a time
        return "the settings are refused"
    if kw.get("model_call") is not None:  # the user's own function: no server of ours to spare, no stream to stall
        return None
    for m in models:
        if m.startswith((LOCAL_PREFIX, BROWSER_PREFIX)):
            return "a local or browser model often answers one request at a time"
        if not _official(s.base_url_for(m)):
            return "a custom base_url (a gateway or a self-hosted server) often answers one request at a time"
    if models and s.llm_stall_seconds is not None:
        return ("llm_stall_seconds is set: one document's rule work pauses the reading of another's stream, "
                "which the stall limit could cut")
    return None


def _extract_limit(batch: _Batch, extract_workers: int) -> int:
    """How many extractions may run at once: `extract_workers`, but 1 when extraction runs in this process
    (``isolate_extraction=False``: pdfminer in several threads has not been checked)."""
    try:
        isolated = _settings_for(batch.kwargs.get("settings")).isolate_extraction
    except Exception:  # noqa: BLE001 - the documents raise it themselves
        isolated = False
    return extract_workers if isolated else 1


def _page_workers_in_budget(batch: _Batch, extract_limit: int) -> None:
    """At most `EXTRACT_WORKERS_MAX` (4) extraction worker processes run at once in a batch: with `extract_limit`
    documents extracted at the same time, each document's `page_workers` is lowered to `EXTRACT_WORKERS_MAX` //
    `extract_limit` (2 with 2, 1 with 3 or 4) and a warning says so once. Called only once `_plan` has said the
    documents overlap; one at a time, `page_workers` stays as given. A value `Settings` refuses is left for the
    documents to refuse."""
    if extract_limit <= 1:
        return
    try:
        asked = _settings_for(batch.kwargs.get("settings"), page_workers=batch.kwargs.get("page_workers")).page_workers
    except Exception:  # noqa: BLE001 - the documents raise it themselves
        return
    allowed = max(1, EXTRACT_WORKERS_MAX // extract_limit)
    if asked > allowed:
        logger.warning("page_workers=%d: each PDF is read by %d worker process%s, because extract_workers=%d reads "
                       "%d PDFs at once and at most %d extraction worker processes run at a time", asked, allowed,
                       "" if allowed == 1 else "es", extract_limit, extract_limit, EXTRACT_WORKERS_MAX)
        batch.kwargs["page_workers"] = allowed


def _cancel_once(task: asyncio.Future) -> None:
    """Cancel `task` unless it is done or already being cancelled: a second cancel would cut short the
    cleanup the first one started (a call's client close and its call record)."""
    if not task.done() and not (isinstance(task, asyncio.Task) and task.cancelling()):
        task.cancel()


def _retrieve(task: asyncio.Future) -> None:
    """Mark a finished task's exception as seen, so asyncio never logs it as never retrieved."""
    if not task.cancelled():
        task.exception()


class _Extractions:
    """The extraction step of the documents in flight (`asection`'s `_extract`): at most `limit` at a time,
    in threads of its own. A cancelled extraction is stopped (its worker process killed) and waited for, at
    most `CLEANUP_S`, before the cancel goes on."""

    def __init__(self, limit: int) -> None:
        self.slots = asyncio.Semaphore(limit)
        self.pool = concurrent.futures.ThreadPoolExecutor(max_workers=limit,
                                                          thread_name_prefix="section-anything-extract")

    async def __call__(self, fn: Callable[..., Any], /, *args: Any, **kwargs: Any) -> Any:
        async with self.slots:
            stop = threading.Event()
            if fn is isolate.extract_pdf:
                kwargs["stop"] = stop
            ctx = contextvars.copy_context()  # as asyncio.to_thread does
            job = asyncio.get_running_loop().run_in_executor(self.pool, functools.partial(ctx.run, fn, *args, **kwargs))
            try:
                return await asyncio.shield(job)
            except asyncio.CancelledError:
                stop.set()
                try:
                    await asyncio.wait({job}, timeout=CLEANUP_S)
                finally:
                    job.add_done_callback(_retrieve)
                raise

    def close(self) -> None:
        self.pool.shutdown(wait=False, cancel_futures=True)


class _Overlap:
    """The documents of a batch in flight on one event loop.

    Document k starts when fewer than `workers` documents are between their start and their hand-out (so k
    waits for k - workers to be handed out), each with its own `Usage` and the options `_Batch.options`
    gives it one at a time (no total budget on this path, so its cap is the per-document one). `next`
    hands out results in input order, through `_Batch.success` and `_Batch.failure` as the one-at-a-time
    loop does, so a recorded or raised error is the same. When a document fails with an error that will
    be raised, no later document starts and the later ones running are cancelled. `close` cancels what is
    left, each task once, and waits for its cleanup at most `CLEANUP_S`."""

    def __init__(self, batch: _Batch, workers: int, extract_limit: int,
                 context: contextvars.Context | None = None) -> None:
        self.batch, self.workers = batch, workers
        self.context = context  # the sync caller's contextvars, copied into each document (asyncio.run does)
        self.extract = _Extractions(extract_limit)
        n = len(batch.paths)
        self.tasks: dict[int, asyncio.Task] = {}
        self.usages: dict[int, Usage] = {}
        self.handed = 0  # documents handed to the caller
        self.started = 0
        self.stop_at = n  # no document from here on starts: one before it will raise
        self.shares = [0.0] * n  # each document's progress, 1 once it is done
        self.lock = threading.Lock()  # progress comes from the loop and from extraction threads
        # The caller's progress callback runs under this one, not under `lock`: a slow callback in an extraction
        # thread then never holds up `_finished` on the loop. Calls stay one at a time, in the order of their totals.
        self.report_lock = threading.Lock()
        self.leftover: list[asyncio.Task] = []  # still cleaning up after `close` gave up waiting
        self.closed = asyncio.Event()

    def _raises(self, exc: BaseException) -> bool:
        """Whether handing out a document that failed with `exc` raises it (`_Batch.failure`)."""
        return (not isinstance(exc, SectionAnythingError) or isinstance(exc, ConfigError)
                or self.batch.on_error == "raise")

    def _start(self) -> None:
        b = self.batch
        for j, t in list(self.tasks.items()):  # a failure whose done-callback has not run yet still counts
            if t.done():
                self._finished(j, t)
        while self.started < self.stop_at and self.started - self.handed < self.workers:
            k = self.started
            self.started += 1
            usage = self.usages[k] = Usage()
            opts = b.options(k, usage)
            assert opts is not None  # only a total budget refuses a document unread
            if b.progress is not None:
                opts["progress"] = self._progress(k)
            doc = _escaping(asection(b.paths[k], b.mode, **opts, _extract=self.extract))
            loop = asyncio.get_running_loop()
            task = loop.create_task(doc) if self.context is None else loop.create_task(doc, context=self.context.copy())
            task.add_done_callback(functools.partial(self._finished, k))
            self.tasks[k] = task

    def _progress(self, k: int) -> Progress:
        report, n, name = self.batch.progress, len(self.batch.paths), self.batch.paths[k].name
        assert report is not None

        def say(f: float, msg: str) -> None:
            with self.report_lock:
                with self.lock:
                    self.shares[k] = f
                    total = sum(self.shares) / n
                report(total, f"{name} ({k + 1} of {n}): {msg}")

        return say

    def _finished(self, k: int, task: asyncio.Task) -> None:
        with self.lock:
            self.shares[k] = 1.0
        if task.cancelled():
            return
        exc = task.exception()
        if exc is not None and self._raises(exc) and k + 1 < self.stop_at:
            self.stop_at = k + 1  # one at a time, nothing after k would have started
            for j, t in self.tasks.items():
                if j > k:
                    _cancel_once(t)

    async def next(self) -> DocumentResult | None:
        """The next document's result in input order, or None after the last; raises what the
        one-at-a-time loop would raise for it."""
        b, k = self.batch, self.handed
        if k >= len(b.paths):
            return None
        self._start()
        task = self.tasks[k]
        if not task.done():
            await asyncio.wait({task})  # a cancel of the caller does not reach the task here
        del self.tasks[k]
        usage = self.usages.pop(k)
        self.handed += 1
        if task.cancelled():  # never: only documents after one that raises are cancelled
            raise asyncio.CancelledError
        exc = task.exception()
        if exc is None:
            return b.success(b.paths[k], task.result(), usage)
        if isinstance(exc, SectionAnythingError):
            return b.failure(b.paths[k], exc, usage)
        raise exc  # an `_Escaped` SystemExit or KeyboardInterrupt is unwrapped by the caller's side

    async def close(self) -> None:
        """Cancel the documents still in flight (each once) and wait for their cleanup, at most `CLEANUP_S`.
        A further cancel of the caller while waiting cancels what is left once more and is raised at once."""
        tasks = list(self.tasks.values())
        self.tasks.clear()
        self.stop_at = 0
        for t in tasks:
            _cancel_once(t)
        try:
            pending = [t for t in tasks if not t.done()]
            if pending:
                await asyncio.wait(pending, timeout=CLEANUP_S)
        except asyncio.CancelledError:
            for t in tasks:
                if not t.done():
                    t.cancel()  # the caller insists: cut the cleanup short
            raise
        finally:
            for t in tasks:  # every exception retrieved, now or when a late cleanup ends
                t.add_done_callback(_retrieve)
            self.leftover = [t for t in tasks if not t.done()]
            self.extract.close()
            self.closed.set()


class _Escaped(Exception):
    """A SystemExit or KeyboardInterrupt raised inside a document (a progress callback calling sys.exit, for
    example), carried as an ordinary exception: asyncio would otherwise re-raise it out of the event loop at
    once, which on the sync path ends the batch's loop thread under a waiting caller. It is unwrapped and
    raised to the caller at that document's turn, as one at a time."""

    def __init__(self, exc: BaseException) -> None:
        super().__init__(exc)
        self.exc = exc


async def _escaping(doc: Any) -> SectionTree:
    try:
        return await doc
    except (SystemExit, KeyboardInterrupt) as exc:
        raise _Escaped(exc) from None


class _LoopDied(RuntimeError):
    """The sync batch's event loop thread ended while the caller waited on it."""


async def _overlapped(batch: _Batch, workers: int, extract_limit: int) -> AsyncIterator[DocumentResult]:
    """`asection_many` with documents in flight on the caller's loop."""
    engine = _Overlap(batch, workers, extract_limit)
    try:
        while True:
            try:
                result = await engine.next()
            except _Escaped as wrapped:
                escaped = wrapped.exc
            else:
                if result is None:
                    return
                yield result
                continue
            raise escaped  # outside the except block: no context added, as one at a time
    finally:
        await engine.close()


def _serve(loop: asyncio.AbstractEventLoop, died: dict[str, BaseException]) -> None:
    """The sync batch's loop thread. It normally stops through `_stop_when_settled`, with nothing pending. Should
    it stop otherwise (anything that escapes the loop is kept in `died` for the caller), the tasks left are
    cancelled and given at most `CLEANUP_S` to clean up before the loop closes."""
    asyncio.set_event_loop(loop)
    try:
        loop.run_forever()
    except BaseException as exc:  # noqa: BLE001 - handed to the waiting caller
        died["exc"] = exc
    try:
        left = [t for t in asyncio.all_tasks(loop) if not t.done()]
        for t in left:
            t.cancel()
        if left:
            loop.run_until_complete(asyncio.wait(left, timeout=CLEANUP_S))
        for t in left:
            t.add_done_callback(_retrieve)
            if t.done():
                _retrieve(t)
        loop.run_until_complete(loop.shutdown_asyncgens())
    except BaseException:  # noqa: BLE001, S110 - best effort; the caller already has its error
        pass
    finally:
        asyncio.set_event_loop(None)
        loop.close()


async def _stop_when_settled(engine: _Overlap | None) -> None:
    """Stop the batch's loop once `close` has run and the cleanups it left behind have ended."""
    if engine is not None:
        await engine.closed.wait()
        if engine.leftover:
            await asyncio.wait(engine.leftover)
    asyncio.get_running_loop().stop()


def _threaded(batch: _Batch, workers: int, extract_limit: int) -> Iterator[DocumentResult]:
    """`section_many` with documents in flight: an event loop on a thread of its own runs them (so the
    caller's own loop, if any, is not needed and the documents go on while the caller handles a result);
    each result is fetched from it when the caller asks for one."""
    context = contextvars.copy_context()  # the caller's, as `section`'s asyncio.run would carry it
    loop = asyncio.new_event_loop()
    died: dict[str, BaseException] = {}
    thread = threading.Thread(target=_serve, args=(loop, died), name="section-anything-batch", daemon=True)
    thread.start()

    def gone() -> BaseException:
        return died.get("exc") or _LoopDied("section_many: the batch's event loop stopped unexpectedly")

    def call(coro: Any) -> Any:
        """Run `coro` on the batch's loop and wait for it; never waits on a loop thread that has ended."""
        if not thread.is_alive():
            coro.close()
            raise gone()
        job = asyncio.run_coroutine_threadsafe(coro, loop)
        try:
            while not job.done():
                concurrent.futures.wait([job], timeout=0.1)  # Ctrl-C still reaches the caller here
                if not job.done() and not thread.is_alive():
                    coro.close()  # never started, or left suspended by the dead loop: no "never awaited" warning
                    raise gone()
            if job.cancelled():  # not by this code: the loop stopped and cancelled what was left
                raise gone()
            return job.result()
        except _Escaped as wrapped:
            escaped = wrapped.exc
        except BaseException:
            job.cancel()  # Ctrl-C or a closed iterator: cancels the coroutine on the loop
            raise
        raise escaped  # outside the except block: no context added, as one at a time

    async def make() -> _Overlap:
        return _Overlap(batch, workers, extract_limit, context)

    engine: _Overlap | None = None
    try:
        engine = call(make())
        while (result := call(engine.next())) is not None:
            yield result
    finally:
        try:
            if engine is not None and thread.is_alive() and loop.is_running():
                call(engine.close())
        except _LoopDied:
            pass  # nothing left to close; the error that ended the run is the one raised
        finally:
            if thread.is_alive() and loop.is_running():
                try:  # the coroutine is made on the loop, so a loop that stops first leaves none unawaited
                    loop.call_soon_threadsafe(lambda: asyncio.ensure_future(_stop_when_settled(engine)))
                except RuntimeError:  # the loop closed meanwhile
                    pass
