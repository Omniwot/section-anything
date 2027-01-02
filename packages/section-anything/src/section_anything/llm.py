"""Model calls with schema-validated output, cost accounting and a call log.

- Any OpenAI-compatible endpoint (`chat.completions.parse` with a JSON schema), or Anthropic's own
  API for Claude models (the `anthropic` extra: `messages.stream` with a JSON-schema
  `output_config.format` and `output_config.effort`). The provider follows the model id unless
  `Settings.provider` names one; see `Settings.api_key_for` for which key goes where.
- The client always gets an explicit `base_url` and `api_key` from `Settings`, so ambient
  ``OPENAI_BASE_URL`` / ``ANTHROPIC_BASE_URL`` settings of a host application never redirect these
  calls. Nothing is written to ``os.environ``.
- No hidden retries (`max_retries=0`): retries are done here (`_Retries`). A failure that cannot succeed on a
  second try (invalid request, authentication, permission, unknown model, no credit or a spend cap) fails at
  once. Rate limits, overload, server errors and dropped connections wait first (the server's `retry-after`,
  else a capped exponential backoff with jitter); a request the provider turned away with 429, 503 or 529 is
  not billed, so it does not use up one of the call's attempts. Timeouts, refusals and unparsable answers are
  retried at once, as before. Attempts and waits never run longer than `attempts` full attempt deadlines (the
  last attempt's call-record sink and closing the client come on top, as before), and no attempt starts with less than half an
  attempt deadline left.
- Each attempt has a total wall-clock deadline (`llm_timeout_seconds`; `local_timeout_seconds` for local
  models), stream consumption included: the clients' own timeouts only limit each read, so a stream
  that keeps sending keep-alive pings could otherwise run forever. Claude streams can also be cut when no
  data at all has arrived for `llm_stall_seconds` (off by default). A watchdog task runs beside every Claude
  attempt, waking once a second, also when the cut is off: it measures the stream's quiet time.
- Each attempt's timings, waits and rate-limit headers go to `Usage.attempt_stats` (not to the call records,
  which hosts store as table rows, nor to the run's usage summary).
- Cost cap: checked before every attempt. The prompt is counted at a little more than one token per UTF-8
  byte plus an allowance for the answer format (`prompt_tokens`), and each call's output tokens are limited to what the
  remaining budget can pay for. A call in flight holds that amount (`Usage.reserved_usd`) until its
  cost is counted, so calls made at the same time each hold their own. For Claude models on Anthropic's own
  API, when that count would cost something (it is over the model's price step, or it would lower the call's
  output limit) and the call fits in the cap at that count, Anthropic's free token-count endpoint is asked once
  for the prompt's real size and that number plus a small margin is used instead (`ask_count`); if the endpoint
  cannot be reached the byte count stays. A call that does not fit at its byte count is refused without asking,
  so a count request is made only for a prompt that is then sent. Each count request is handed to the sink as a
  call record of its own (status `counted` or `count_failed`, cost 0). If the provider reports more prompt tokens
  than were counted, a warning is logged once and `Usage.undercounted` counts the call.
- The user's own function (`section(model_call=...)`, `_structured_own`) takes the place of a provider: same cap check,
  call records and retries. It runs on a thread of its own. Without token counts from it, the prompt is counted as the
  cap check counted it and the answer at `COUNT_TOKENS_PER_BYTE` (`Usage.estimated_calls`).
- Errors kept in logs and call records name the error type, HTTP status and error code, never
  prompt or response text (the prompt is the document). Prompt text is stored in call records
  only with `store_prompts`.
- Langfuse tracing only when `Settings.langfuse` is true and the `langfuse` extra is installed.
"""

from __future__ import annotations

import asyncio
import datetime
import email.utils
import functools
import hashlib
import json
import logging
import math
import random
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from section_anything.config import (
    ANTHROPIC_BASE_URL,
    ANTHROPIC_EXTRA,
    BROWSER_PREFIX,
    CLAUDE_PREFIX,
    LOCAL_PREFIX,
    Price,
    Settings,
)
from section_anything.errors import ConfigError, CostCapExceeded, LlmCallFailed, limit_hint
from section_anything.model_call import (
    ANSWER_CHARS_PER_TOKEN,
    BadAnswer,
    ModelPrompt,
    WrongReturn,
    format_note,
    in_thread,
    parse_answer,
    read_return,
    whole_number,
)

__all__ = ["BROWSER_PREFIX", "LOCAL_PREFIX", "CallSink", "CostCapExceeded", "LlmCallFailed", "Usage", "price_of",
           "structured"]

logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)

CallSink = Callable[[dict], Awaitable[None]]
# The cap check counts a prompt at a little more than one token per UTF-8 byte (`COUNT_TOKENS_PER_BYTE`), plus
# the bytes of the answer format's JSON schema, plus this many tokens for the message framing. See
# `prompt_tokens`. Ordinary text is billed at a fifth to a half of a token per byte.
COUNT_ALLOWANCE_TOKENS = 1_024
# Where 1.13 comes from: a measurement on 10 Dec 2026 of made-up strings against the provider's own token
# counter (Claude Haiku 5.5, 79 strings: plain text, digits, symbols, emoji, many scripts, marks and control
# characters). Nearly all counted fewer tokens than bytes, but not all: the densest text, made only of
# combining marks, counted 1.10 tokens per byte. 1.13 is that figure plus 0.03.
COUNT_TOKENS_PER_BYTE = 1.13
# Claude models on Anthropic's own API: the token-count endpoint's answer is held with this margin on top (the
# provider calls its count an estimate), and the request for it may take this long before the byte count stays.
COUNT_MARGIN_SHARE, COUNT_MARGIN_TOKENS = 0.01, 64
COUNT_SECONDS = 20.0
# The call record of a token-count request (`ask_count`) has one of these statuses (a model attempt's is "ok",
# "refused", "invalid" or "error"), attempt 0 and cost 0. It is not added to `Usage.by_step` or `Usage.calls`.
COUNT_STATUSES = ("counted", "count_failed")
# Claude's tokenizer counts many more tokens than OpenAI's on the line-numbered, tagged prompts: 1.86
# characters per token on READoc arXiv 0905.3502 (70,700 characters, 38,019 tokens; gpt-6-luna counted
# 29,612). Used by the up-front estimate only (`ESTIMATE_CHARS_PER_TOKEN`), not by the cap check.
CLAUDE_CHARS_PER_TOKEN = 1.5
MIN_OUTPUT_TOKENS = 256  # below this a structured answer cannot fit: stop instead of calling
MAX_OUTPUT_TOKENS = 32_000  # per call, thinking included; lowered further when the cap needs it

# Up-front estimates (`Strategy.estimate`, checked against the per-document cap before any call), in
# characters of document text per prompt token. OpenAI's 3.6 is unchanged. Claude counts many more tokens:
# on the 200 READoc development documents' Standard prompts, count_tokens gave 1.52 to 2.76 characters
# per token (median 2.24), so Claude's estimate uses 1.5.
ESTIMATE_CHARS_PER_TOKEN = {"openai": 3.6, "anthropic": CLAUDE_CHARS_PER_TOKEN}
# Thinking Claude may add to a call's output, as a share of the call's prompt tokens, by the effort Claude
# is sent. Measured at "medium": Claude Haiku 5.5 thought 17,239 tokens on a 38,019-token prompt (0.45;
# Claude Sonnet 5.5 did not think on the same prompt). The other levels are not measured, only assumed to
# think more at each step up. No effort sent means the model's default, as much as "high" (Sonnet's).
# The allowance never takes a call's output past MAX_OUTPUT_TOKENS.
CLAUDE_THINKING_SHARE = {"low": 0.25, "medium": 0.5, "high": 1.0, "xhigh": 2.0, "max": 2.0}


@dataclass(frozen=True)
class TokenProfile:
    """How a model's prompts are counted in tokens, for up-front cost estimates."""

    chars_per_token: float
    thinking_share: float = 0.0  # output tokens of thinking per prompt token (Claude)

    def tokens(self, chars: float) -> int:
        return int(chars / self.chars_per_token)

    def per_call(self, openai_tokens: int) -> int:
        """A fixed per-call prompt allowance, given in tokens at OpenAI's ratio, at this ratio."""
        return round(openai_tokens * ESTIMATE_CHARS_PER_TOKEN["openai"] / self.chars_per_token)

    def output(self, answer_tokens: int, input_tokens: int, calls: int) -> int:
        """Output tokens for `calls` calls: the answers, plus thinking within each call's output limit."""
        if not self.thinking_share:
            return answer_tokens
        return min(answer_tokens + int(self.thinking_share * input_tokens), max(1, calls) * MAX_OUTPUT_TOKENS)


def token_profile(model: str = "", settings: Settings | None = None, effort: str | None = "low") -> TokenProfile:
    """The estimate profile for `model` called at a strategy's `effort`: Claude's tokenizer ratio and a
    thinking allowance for Claude models, OpenAI's ratio for every other model (or none given)."""
    if not model or model.startswith((LOCAL_PREFIX, BROWSER_PREFIX)):
        return TokenProfile(ESTIMATE_CHARS_PER_TOKEN["openai"])
    provider = settings.provider_for(model) if settings is not None else (
        "anthropic" if model.startswith(CLAUDE_PREFIX) else "openai")
    if provider != "anthropic":
        return TokenProfile(ESTIMATE_CHARS_PER_TOKEN["openai"])
    level = _claude_effort(effort) or "high"
    share = CLAUDE_THINKING_SHARE.get(level, max(CLAUDE_THINKING_SHARE.values()))
    return TokenProfile(ESTIMATE_CHARS_PER_TOKEN["anthropic"], share)


def price_of(model: str, inp: int, cached: int, out: int, settings: Settings | None = None) -> float | None:
    """USD for one call, or None when the model has no known price."""
    price = (settings or Settings()).price_for(model)
    return None if price is None else price.cost(inp, out, cached)


@dataclass
class Usage:
    """Running totals for one document. Every attempt, and every token-count request (`ask_count`, a record of
    its own with a status in `COUNT_STATUSES` and cost 0), is also handed to `sink` (an audit log, for example) as
    soon as it finishes.

    Public use: ``usage = Usage(sink=record)``, then ``section(pdf, "quick", usage=usage)`` (or `write_guidance`).
    `sink` is an async callable, ``await sink(record)``, given one dict per model call; an error in it is logged and
    never fails the run. Afterwards `calls`, `input_tokens`, `output_tokens`, `cost_usd` (also when the run
    failed), `attempt_stats`, `undercounted`, `count_requests`, `estimated_calls` and `raised_calls` hold what happened; `summary()` is what
    `tree.usage` shows. This class and the record's keys may change in a minor release (see the Stability page).
    Pass a new `Usage` for each document: the cost cap counts what it already holds."""

    calls: int = 0
    input_tokens: int = 0
    cached_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0
    cost_usd: float = 0.0
    priced: bool = True
    sink: CallSink | None = None
    seq: int = 0
    bridge: Any | None = None  # BrowserBridge for "browser/<model>" runs
    by_step: dict[str, float] = field(default_factory=dict)
    # Standard's coverage check: one entry per window read again (see llm_text.LlmTextStrategy).
    coverage_retries: list[dict] = field(default_factory=list)
    # Standard: one entry per window read again as two halves after its answer was cut off.
    window_splits: list[dict] = field(default_factory=list)
    # Quick and Standard: strong Free headings the answer left out, and what became of each (`keep`).
    kept_strong: dict | None = None
    # Worst-case cost of the paid attempts in flight, not yet in `cost_usd` (see `structured`).
    reserved_usd: float = 0.0
    in_flight: int = 0
    # One entry per paid attempt, by its call-log `seq`: the wait before it, what was decided after it and, for
    # Claude streams, time to the first event, the longest gap between events, the longest time without any data
    # (pings included; measured every POLL_SECONDS) and the rate-limit headers (`_attempt_stats`). Kept out of
    # the call records and of `summary()`, so neither changes; read it from the `Usage` passed in.
    attempt_stats: list[dict] = field(default_factory=list)
    # Paid attempts for which the provider reported more prompt tokens than the cap check had counted
    # (`prompt_tokens`): 0 unless the check's count was too low, and then the cap may have been passed.
    undercounted: int = 0
    # Claude prompts whose real size was asked of the token-count endpoint: the count to hold (the answer plus
    # the margin), or None when the request failed, by `_count_key`. Asked at most once per prompt.
    counts: dict[str, int | None] = field(default_factory=dict)
    count_requests: int = 0  # requests sent to the token-count endpoint (kept out of `summary()`)
    # Standard: one entry per window answer kept, in window order: the PREVIOUS SECTIONS its prompt carried and
    # where they came from (`llm_text`). For analysis only; kept out of `summary()` and of the call records.
    window_previous: list[dict] = field(default_factory=list)
    # Calls of the user's own function (`model_call`) whose tokens, and so whose cost, are an estimate.
    estimated_calls: int = 0
    # Calls of the user's own function that ended in an exception: counted as not billed, and not in `calls`.
    raised_calls: int = 0

    def begin(self, step: str, reserve: float) -> int:
        """An attempt starts: its call-log number and its step's place in `by_step` are taken now, in
        start order, and its worst-case cost is held until `end`."""
        self.seq += 1
        self.by_step.setdefault(step, 0.0)
        self.reserved_usd += reserve
        self.in_flight += 1
        return self.seq

    def end(self, reserve: float) -> None:
        self.in_flight -= 1
        self.reserved_usd = self.reserved_usd - reserve if self.in_flight else 0.0

    def compare(self, counted: int | None, billed: int) -> None:
        """Note an attempt whose prompt the provider counted at more tokens than the cap check did (`counted`;
        None when no cap applied to the call). The first one is logged as a warning."""
        if counted is None or billed <= counted:
            return
        self.undercounted += 1
        if self.undercounted == 1:
            logger.warning(
                "the provider counted %d prompt tokens where the cost cap's check had counted %d: this run may "
                "pass its cost cap (usage.undercounted counts such calls)", billed, counted)

    def add(self, model: str, usage, price: Price | None = None) -> dict:
        tokens = {"input_tokens": 0, "cached_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0, "cost_usd": 0.0}
        if usage is None:
            return tokens
        cached = getattr(getattr(usage, "prompt_tokens_details", None), "cached_tokens", 0) or 0
        reasoning = getattr(getattr(usage, "completion_tokens_details", None), "reasoning_tokens", 0) or 0
        inp, out = usage.prompt_tokens or 0, usage.completion_tokens or 0
        cost = None if price is None else price.cost(inp, out, cached)
        return self._tally(inp, cached, out, reasoning, cost)

    def add_anthropic(self, model: str, usage, price: Price | None = None) -> dict:
        """`add` for an Anthropic `Usage`: the prompt counted here is uncached input plus cache reads
        and cache writes, each priced at its own rate."""
        if usage is None:
            return self.add(model, None, price)
        read = getattr(usage, "cache_read_input_tokens", 0) or 0
        write = getattr(usage, "cache_creation_input_tokens", 0) or 0
        write_1h = getattr(getattr(usage, "cache_creation", None), "ephemeral_1h_input_tokens", 0) or 0
        write_1h = min(write_1h, write)
        inp = (getattr(usage, "input_tokens", 0) or 0) + read + write
        out = getattr(usage, "output_tokens", 0) or 0
        reasoning = getattr(getattr(usage, "output_tokens_details", None), "thinking_tokens", 0) or 0
        cost = None if price is None else price.cost(inp, out, read, write - write_1h, write_1h)
        return self._tally(inp, read, out, reasoning, cost)

    def _add_own(self, inp: int, out: int, price: Price | None, *, estimated: bool) -> dict:
        """`add` for a call of the user's own function: `estimated` when a count is the library's, not the function's."""
        self.estimated_calls += estimated
        return self._tally(inp, 0, out, 0, None if price is None else price.cost(inp, out))

    def _tally(self, inp: int, cached: int, out: int, reasoning: int, cost: float | None) -> dict:
        if cost is None:
            self.priced = False
        self.calls += 1
        self.input_tokens += inp
        self.cached_tokens += cached
        self.output_tokens += out
        self.reasoning_tokens += reasoning
        self.cost_usd += cost or 0.0
        return {
            "input_tokens": inp, "cached_tokens": cached, "output_tokens": out,
            "reasoning_tokens": reasoning, "cost_usd": None if cost is None else round(cost, 6),
        }

    async def record(self, entry: dict) -> None:
        if "seq" not in entry:  # numbered at its start by `begin`, or here
            self.seq += 1
            entry["seq"] = self.seq
        if entry.get("status") not in COUNT_STATUSES:  # a token-count request is free and has no step cost
            step = entry.get("step", "")
            self.by_step[step] = self.by_step.get(step, 0.0) + (entry.get("cost_usd") or 0.0)
        if self.sink:
            try:
                await self.sink(entry)
            except Exception as exc:  # noqa: BLE001 — logging must never fail a run
                # Type only: database errors can echo the record, which may hold document text.
                logger.warning("could not record LLM call: %s", type(exc).__name__)

    def summary(self) -> dict:
        return {
            "calls": self.calls,
            "input_tokens": self.input_tokens,
            "cached_tokens": self.cached_tokens,
            "output_tokens": self.output_tokens,
            "reasoning_tokens": self.reasoning_tokens,
            "cost_usd": round(self.cost_usd, 4) if self.priced else None,
            "cost_by_step": {k: round(v, 4) for k, v in self.by_step.items()},
            **({"coverage_retries": self.coverage_retries} if self.coverage_retries else {}),
            **({"window_splits": self.window_splits} if self.window_splits else {}),
            **({"kept_strong": self.kept_strong} if self.kept_strong is not None else {}),
            **({"undercounted_calls": self.undercounted} if self.undercounted else {}),
            **({"estimated_calls": self.estimated_calls} if self.estimated_calls else {}),
            **({"raised_calls": self.raised_calls} if self.raised_calls else {}),
        }


class _BadOutput(Exception):
    """A response we reject. The message is ours and never quotes the response."""


class _WrongReturn(_BadOutput):
    """The user's own function returned something that is not an answer: another try cannot help."""


class StreamStalled(Exception):
    """A Claude stream sent no data at all (no event, no ping) for `llm_stall_seconds`. The message is ours."""


# The call record's `error` for an attempt stopped by the caller's cancel (status "error"); before, such
# records had no error text. A deadline or stall cut is a timeout error, not a cancel.
CANCELLED = "cancelled"


def describe_error(exc: BaseException) -> str:
    """Error text safe to log or store: type, HTTP status and error code, never prompt or output
    text (provider and validation messages can quote either)."""
    from section_anything.bridge import BridgeError

    if isinstance(exc, _BadOutput | StreamStalled | CostCapExceeded | ConfigError | BridgeError):
        return f"{type(exc).__name__}: {exc}"
    if isinstance(exc, ValidationError):
        return f"ValidationError: {exc.error_count()} error(s)"
    parts = [type(exc).__name__]
    status = getattr(exc, "status_code", None)
    if isinstance(status, int):
        parts.append(f"HTTP {status}")
    code = getattr(exc, "code", None)
    if isinstance(code, str) and code.replace("_", "").isalnum() and len(code) <= 64:
        parts.append(code)
    return " ".join(parts)


def _openai_sdk():
    import openai

    return openai


def _anthropic_sdk():
    import anthropic

    return anthropic


def _built_in_only(settings: Settings) -> None:
    """First line of every route to a built-in provider: a run with the user's own function (`model_call`) never takes one.
    `structured` sends such a run to `_structured_own` before any of them, so this raises only if the library is wrong."""
    if settings._model_call is not None:
        raise RuntimeError("a run with model_call tried to use a built-in provider; nothing was sent. This is a fault in "
                           "section_anything, not in your code: please report it")


def _is_anthropic(model: str, settings: Settings) -> bool:
    return not model.startswith((LOCAL_PREFIX, BROWSER_PREFIX)) and settings.provider_for(model) == "anthropic"


_langfuse_warned = False
CONNECT_SECONDS = 10.0  # opening a connection (TCP and TLS); the SDKs' own default is 5 s


def _anthropic_client(model: str, settings: Settings):
    global _langfuse_warned
    _built_in_only(settings)
    try:
        from anthropic import AsyncAnthropic
    except ImportError:
        raise ConfigError(ANTHROPIC_EXTRA) from None
    key = settings.api_key_for(model)
    if key is None:
        raise ConfigError("no API key for Claude models: set ANTHROPIC_API_KEY or SECTIONANY_API_KEY, or pass api_key=")
    if settings.langfuse and not _langfuse_warned:
        _langfuse_warned = True
        logger.warning("Langfuse tracing covers OpenAI-client calls only; Claude model calls are not traced")
    # max_retries=0: our own loop retries; the SDK's hidden retries would spend past the cap.
    return AsyncAnthropic(api_key=key.get_secret_value(), base_url=settings.base_url_for(model),
                          timeout=_timeout(_anthropic_sdk(), settings.llm_timeout_seconds), max_retries=0)


def _timeout(sdk: Any, seconds: float) -> Any:
    """The clients' httpx timeout: `seconds` for each read, write and pool wait, as before, but at most
    CONNECT_SECONDS to open a connection (a float set all four to `seconds`, so an unreachable host held an
    attempt for its whole deadline; the SDKs' own default connect limit is 5 s)."""
    timeout = getattr(sdk, "Timeout", None)
    return seconds if timeout is None else timeout(seconds, connect=min(CONNECT_SECONDS, seconds))


def _client(model: str, settings: Settings):
    _built_in_only(settings)
    if model.startswith(LOCAL_PREFIX):
        # Local models through Ollama's OpenAI-compatible endpoint: free, slower.
        from openai import AsyncOpenAI

        return AsyncOpenAI(base_url=settings.ollama_base_url, api_key="ollama",
                           timeout=_timeout(_openai_sdk(), settings.local_timeout_seconds), max_retries=0)
    if _is_anthropic(model, settings):
        return _anthropic_client(model, settings)
    if settings.langfuse:
        try:
            from langfuse.openai import AsyncOpenAI
        except ImportError:
            raise ConfigError("langfuse=True needs the extra: pip install 'section-anything[langfuse]'") from None
    else:
        from openai import AsyncOpenAI
    key = settings.api_key_for(model)
    if key is None:
        raise ConfigError("no API key: set SECTIONANY_API_KEY or pass api_key=")
    # max_retries=0: our own loop retries; the SDK's hidden retries would spend past the cap.
    return AsyncOpenAI(api_key=key.get_secret_value(), base_url=settings.base_url,
                       timeout=_timeout(_openai_sdk(), settings.llm_timeout_seconds), max_retries=0)


def _deadline_seconds(model: str, settings: Settings) -> float:
    """Total time one attempt may take: `local_timeout_seconds` for local models (slow generation on a
    laptop), `llm_timeout_seconds` for every other model."""
    return settings.local_timeout_seconds if model.startswith(LOCAL_PREFIX) else settings.llm_timeout_seconds


@asynccontextmanager
async def _deadline(seconds: float, sdk: Any, url: str, watch: _StreamWatch | None = None) -> AsyncIterator[None]:
    """A total wall-clock limit on one attempt, response streaming included. The SDK clients' `timeout`
    is an httpx per-operation limit (connect, each read, ...): a streamed answer that keeps sending
    events or pings never trips it. Past the deadline the request is cancelled (the stream's `async
    with` closes the connection) and `sdk.APITimeoutError` is raised, the error a client timeout
    raises, so the attempt is logged, counted and retried as one. With `watch` (Claude streams), a watchdog
    measures the stream and, when `watch.stall` is set and no data has arrived for that long, ends the attempt
    the same way with `StreamStalled`."""
    limit = asyncio.timeout(seconds)
    try:
        async with limit:
            dog = None if watch is None else asyncio.ensure_future(_watchdog(watch, limit))
            try:
                yield
            finally:
                if dog is not None:
                    dog.cancel()
    except TimeoutError:
        if not limit.expired():
            raise
        if watch is not None and watch.stalled:
            raise StreamStalled(f"no data from the model for {watch.stall:g} s") from None
        raise sdk.APITimeoutError(request=_http_lib(sdk).Request("POST", url)) from None


# ── Retries ─────────────────────────────────────────────────────────────────
# Waits between attempts. With a server retry-after: that value, at least MIN_WAIT_SECONDS, plus up to 25% jitter on
# top (calls refused together do not all come back in the same instant, and never sooner than the server asked).
# Without: RETRY_BASE_SECONDS doubling per wait up to RETRY_CAP_SECONDS, times a jitter factor in (0.75, 1].
# One rule for every status: a next attempt is made only if, after its wait, at least MIN_ATTEMPT_SHARE of an
# attempt deadline would be left within the call's limit (`attempts` x the attempt deadline, the worst case before
# waits existed), as counted when the failed attempt ends; otherwise the call fails at once, without waiting.
RETRY_BASE_SECONDS = 1.0
RETRY_CAP_SECONDS = 30.0
MIN_WAIT_SECONDS = 1.0
# Half the attempt deadline: 150 s by default. Saved Claude Haiku 5.5 Standard window calls on long documents
# (394 successful calls of 13k-53k-token prompts): p99 115 s, only 2 above 150 s (167 s, 240 s); answers
# cut off at the 32,000-token limit took 106-127 s. An attempt with less time left would likely be cut, and a cut
# attempt may still be billed.
MIN_ATTEMPT_SHARE = 0.5
# Requests turned away with 429 (rate limit), 503 or 529 (overload) before any work are not billed and do not use up
# an attempt; at most this many per call.
MAX_REFUSED = 6
# Statuses that cannot succeed on a second try: invalid request, authentication, billing, permission, unknown model
# or endpoint, request too large, unprocessable.
_FINAL_STATUSES = frozenset({400, 401, 402, 403, 404, 413, 422})
# Error codes or types meaning no credit or a spend cap reached (Anthropic: `error.details.error_code` of a 429;
# OpenAI: `code` / `type` of a 429).
_FINAL_CODES = frozenset({"enforced_spend_limit_reached", "contract_spend_limit_reached", "insufficient_quota",
                          "billing_error"})
_REFUSED_STATUSES = frozenset({429, 503, 529})
# Error types an SSE `error` event can carry mid-stream (HTTP status 200) that a later try can get past.
_TRANSIENT_TYPES = frozenset({"overloaded_error", "rate_limit_error", "api_error", "timeout_error"})
POLL_SECONDS = 1.0  # how often the stream watchdog looks for new data (finer when llm_stall_seconds is small)

# Injected in tests: the clock is the event loop's (virtual in tests), the sleep is used for retry waits only.
_sleep = asyncio.sleep
_random = random.random


def _now() -> float:
    return asyncio.get_running_loop().time()


def _retry_after(headers: Any) -> float | None:
    """Seconds from `retry-after-ms` or `retry-after` (seconds or an HTTP date), or None."""
    if headers is None:
        return None
    for name, scale in (("retry-after-ms", 1000.0), ("retry-after", 1.0)):
        value = headers.get(name)
        if value is None:
            continue
        try:
            seconds = float(value) / scale
        except ValueError:
            if name != "retry-after":
                continue
            try:
                when = email.utils.parsedate_to_datetime(value)
                if when.tzinfo is None:  # "-0000" or no zone: HTTP dates are GMT (RFC 9110), not local time
                    when = when.replace(tzinfo=datetime.UTC)
                seconds = when.timestamp() - time.time()
            except (TypeError, ValueError, OverflowError):
                continue
        if math.isfinite(seconds):
            return max(seconds, 0.0)
    return None


def _rate_headers(headers: Any) -> dict[str, str]:
    """The provider's rate-limit headers (Anthropic `anthropic-ratelimit-*`, OpenAI `x-ratelimit-*`), if any."""
    if headers is None:
        return {}
    try:
        return {k.lower(): v for k, v in headers.items()
                if k.lower().startswith(("anthropic-ratelimit-", "x-ratelimit-")) or k.lower() == "retry-after"}
    except Exception:  # noqa: BLE001 — statistics only
        return {}


def _retry_kind(exc: BaseException, sdk: Any) -> tuple[str, float | None, Any]:
    """What to do after a failed attempt: ("final", ...) cannot succeed on another try; ("refused", ...) the
    provider turned the request away before any work (not billed): wait, and it does not use up an attempt;
    ("wait", ...) transient: wait, then the next attempt; ("again", ...) the next attempt at once, as before
    (timeouts, stalls, refusals, unparsable or cut-off answers, anything not recognised). Also the server's
    retry-after (seconds) and the response headers. `sdk` None: the error is from the user's own function."""
    if sdk is None:
        return _own_retry_kind(exc)
    if isinstance(exc, StreamStalled):
        return "again", None, None
    timeout_error = getattr(sdk, "APITimeoutError", None)
    if timeout_error is not None and isinstance(exc, timeout_error):
        return "again", None, None
    connection_error = getattr(sdk, "APIConnectionError", None)
    if connection_error is not None and isinstance(exc, connection_error):
        return "wait", None, None
    status_error = getattr(sdk, "APIStatusError", None)
    if status_error is None or not isinstance(exc, status_error):
        return "again", None, None
    return _status_kind(exc, getattr(exc, "status_code", None), getattr(getattr(exc, "response", None), "headers", None))


def _own_retry_kind(exc: BaseException) -> tuple[str, float | None, Any]:
    """`_retry_kind` for an error from the user's own function, which can use any client: an error that carries an HTTP
    status (its `status_code`, its response's `status_code`, its `status` or its `code`, in this order, when that is a
    whole number from 400 to 599) is treated as that status is; a dropped connection waits; a wrong return type is
    final; anything else gets the next attempt at once. So does an error that cannot be read (a property that raises, a
    header of an odd type): reading the user's error must never hide it behind one of the library's."""
    if isinstance(exc, _WrongReturn):
        return "final", None, None
    try:
        response = getattr(exc, "response", None)
        for holder, name in ((exc, "status_code"), (response, "status_code"), (exc, "status"), (exc, "code")):
            status = whole_number(getattr(holder, name, None))
            if status is not None and 400 <= status < 600:
                return _status_kind(exc, status, _own_headers(exc, response))
    except Exception:  # noqa: BLE001 - see above
        return "again", None, None
    return ("wait" if isinstance(exc, ConnectionError) else "again"), None, None


def _own_headers(*holders: Any) -> dict[str, Any] | None:
    """The HTTP headers an error of the user's own function carries, on itself (as urllib's) or on its response (which
    wins), with their names in lower case."""
    out: dict[str, Any] = {}
    for holder in holders:
        headers = getattr(holder, "headers", None)
        if hasattr(headers, "items"):
            out.update((str(name).lower(), value) for name, value in headers.items())
    return out or None


def _status_kind(exc: BaseException, status: Any, headers: Any) -> tuple[str, float | None, Any]:
    """`_retry_kind` for an error that came with an HTTP status."""
    codes = {c for c in (getattr(exc, "error_code", None), getattr(exc, "code", None), getattr(exc, "type", None))
             if isinstance(c, str)}
    if status in _FINAL_STATUSES or codes & _FINAL_CODES:
        return "final", None, headers
    # A mid-stream `error` event carries the 200 response's headers, which speak for the stream, not the error.
    if status != 200 and headers is not None and headers.get("x-should-retry") == "false":
        return "final", None, headers
    after = _retry_after(headers)
    if status in _REFUSED_STATUSES:
        return "refused", after, headers
    if status == 200 and codes & _TRANSIENT_TYPES:  # an `error` event inside a stream
        return "wait", after, headers
    if isinstance(status, int) and (status >= 500 or status in (408, 409)):
        return "wait", after, headers
    return "again", None, headers


class _Retries:
    """Attempt bookkeeping for one call: whether a failed attempt is tried again, after how long, and each
    attempt's deadline, all within the call's limit of `attempts` full attempt deadlines (the worst case before
    waits existed, when every failure was retried at once). The limit counts attempts and waits from the first
    attempt's start; the call-record sink between attempts is inside it (a slow sink shortens later attempts),
    the last attempt's sink and closing the client are not. An attempt after waits may get less than a full deadline.
    Whether to try again is decided when an attempt fails, before its call record goes to the sink: another attempt
    is made only if, after its wait, at least MIN_ATTEMPT_SHARE of a deadline would be left. A slow sink after that
    decision is not counted in it, so it can leave the next attempt less than that share (the attempt still ends
    at the call's limit)."""

    def __init__(self, attempts: int, per_attempt: float) -> None:
        self.attempts = attempts
        self.per_attempt = per_attempt
        self.limit = attempts * per_attempt
        self.start = _now()
        self.made = 0  # attempts sent
        self.counted = 0  # attempts that use up `attempts` (all but refused ones)
        self.refused = 0
        self.waits = 0
        self.wait = 0.0  # before the next attempt
        self.reason = ""  # why the call stopped early

    def seconds(self) -> float:
        """This attempt's deadline: the full one unless the call's limit is nearer."""
        return max(0.0, min(self.per_attempt, self.limit - (_now() - self.start)))

    def after(self, exc: BaseException, sdk: Any, stats: dict) -> bool:
        """Record a failed attempt; True when another attempt should be made (after `self.wait` seconds)."""
        kind, retry_after, headers = _retry_kind(exc, sdk)
        stats["retry"] = kind
        if retry_after is not None:
            stats["retry_after_s"] = round(retry_after, 3)
        if headers is not None and (rate := _rate_headers(headers)):
            stats["ratelimit"] = rate
        if kind == "refused":
            self.refused += 1
        else:
            self.counted += 1
        if kind == "final":
            self.reason = "not retried: it cannot succeed on another try"
            return False
        if self.refused > MAX_REFUSED:
            self.reason = f"turned away {self.refused} times"
            return False
        if self.counted >= self.attempts:
            return False
        if kind == "again":
            wait = 0.0
        elif retry_after is not None:
            wait = max(retry_after, MIN_WAIT_SECONDS) * (1 + 0.25 * _random())
        else:
            wait = min(RETRY_CAP_SECONDS, RETRY_BASE_SECONDS * 2 ** self.waits) * (1 - 0.25 * _random())
        least = MIN_ATTEMPT_SHARE * self.per_attempt
        left = self.limit - (_now() - self.start) - wait
        if left < least:
            waiting = f"waiting {wait:.1f} s would leave" if wait else "only"
            self.reason = (f"no retry: {waiting} {max(left, 0.0):.1f} s of the call's {self.limit:g} s limit, "
                           f"under the {least:g} s an attempt needs")
            return False
        if wait:
            self.waits += 1
        self.wait = wait
        return True

    def failed(self, last: BaseException | None, text: str | None = None) -> LlmCallFailed:
        """The call's final error. `text`: what to say of `last` in place of `describe_error` (the user's own function)."""
        n = self.made
        why = f" ({self.reason})" if self.reason else ""
        return LlmCallFailed(f"model call failed after {n} attempt{'' if n == 1 else 's'}: "
                             f"{text or (describe_error(last) if last else 'unknown')}{why}")


def _attempt_stats(entry: dict, retries: _Retries) -> dict:
    """The `Usage.attempt_stats` entry of one attempt, joined to its call record by `seq`."""
    return {"seq": entry["seq"], "step": entry["step"], "attempt": entry["attempt"],
            "waited_s": round(retries.wait, 3) if entry["attempt"] > 1 else 0.0}


async def _pause(retries: _Retries, usage: Usage, cap: float, price: Price | None, prompt_tokens: int,
                 max_output_tokens: int) -> None:
    """Wait before a retry, but only when the cap can still pay for it (else raise CostCapExceeded now)."""
    if retries.wait <= 0:
        return
    if _over_cap(usage, cap, price):
        raise _cap_reached(usage, cap)
    _affordable_output(price, prompt_tokens, usage, cap, max_output_tokens)
    await _sleep(retries.wait)


class _StreamWatch:
    """Timings of one Claude stream: time to the first event, the longest gap between events (`ping` events are
    hidden by the SDK, so a model thinking with its thinking display omitted shows as one long gap), and the
    longest time with no data at all, pings included (read from the response's byte count every poll, so to
    within a poll). With `stall` set, the attempt is ended when no data has arrived for that long. The quiet clock
    starts before the request is sent, so uploading a large prompt and waiting for the response headers count
    as quiet. The watchdog polls even when `stall` is None, to measure the quiet time."""

    def __init__(self, stall: float | None) -> None:
        self.stall = stall
        self.poll = POLL_SECONDS if stall is None else min(POLL_SECONDS, stall / 4)
        self.started = self.last_event = self.last_data = _now()
        self.first_event: float | None = None
        self.longest_gap = 0.0
        self.longest_quiet = 0.0
        self.events = 0
        self.response: Any = None
        self.bytes = 0
        self.stalled = False

    def _data(self, now: float) -> None:
        self.longest_quiet = max(self.longest_quiet, now - self.last_data)
        self.last_data = now

    def _byte_count(self) -> int:
        n = getattr(self.response, "num_bytes_downloaded", 0)
        return n if isinstance(n, int) else 0

    def opened(self, response: Any) -> None:
        """The response headers arrived."""
        self.response = response
        self._data(_now())

    def event(self) -> None:
        now = _now()
        if self.first_event is None:
            self.first_event = now - self.started
        self.longest_gap = max(self.longest_gap, now - self.last_event)
        self.last_event = now
        self.events += 1
        self.bytes = self._byte_count()
        self._data(now)

    def quiet(self) -> float:
        """Seconds since data last arrived, as seen now."""
        now = _now()
        n = self._byte_count()
        if n != self.bytes:
            self.bytes = n
            self._data(now)
        return now - self.last_data

    def stats(self) -> dict:
        self.longest_quiet = max(self.longest_quiet, self.quiet())
        ms = lambda s: None if s is None else int(s * 1000)  # noqa: E731
        return {"first_event_ms": ms(self.first_event), "longest_event_gap_ms": ms(self.longest_gap),
                "longest_quiet_ms": ms(self.longest_quiet), "events": self.events, "stalled": self.stalled}


async def _watchdog(watch: _StreamWatch, limit: asyncio.Timeout) -> None:
    while True:
        await asyncio.sleep(watch.poll)
        if limit.expired():  # the attempt's own deadline came first: it ends as a timeout, not as a stall
            return
        if watch.quiet() >= (watch.stall if watch.stall is not None else math.inf):
            try:
                limit.reschedule(asyncio.get_running_loop().time())  # ends the attempt now, as its deadline would
            except RuntimeError:  # the limit is no longer entered: the attempt has ended already
                return
            watch.stalled = True
            return


def _http_lib(sdk: Any) -> Any:
    """The HTTP library `sdk` is built on: httpx for openai 1 and 2, httpx2 for openai 3 and anthropic 2,
    which no longer install httpx (a plain `import httpx` here raised ModuleNotFoundError in place of the
    timeout error on a fresh install). Read from the SDK's own HTTP client class;
    the SDK errors only keep the request for reference."""
    import importlib

    for base in getattr(sdk, "DefaultAsyncHttpxClient", object).__mro__[1:]:
        root = base.__module__.partition(".")[0]
        if root.startswith("httpx"):
            return importlib.import_module(root)
    for name in ("httpx2", "httpx"):
        try:
            return importlib.import_module(name)
        except ImportError:
            continue
    raise ImportError("neither httpx2 nor httpx is installed")


def _is_free(price: Price | None) -> bool:
    """Whether no cap applies as nothing can cost anything: a price of 0, and no price step for long prompts that is not 0."""
    return (price is not None and price.input == 0 and price.output == 0 and not price.cached
            and (price.long_prompt is None or _is_free(price.long_prompt)))


def _over_cap(usage: Usage, cap: float, price: Price | None) -> bool:
    return usage.priced and usage.cost_usd + usage.reserved_usd >= cap and not _is_free(price)


def _cap_reached(usage: Usage, cap: float) -> CostCapExceeded:
    more = f"{max(cap * 2, 0.5):.2f}"
    notes = ["an estimate: model_call did not give every call's token counts"] if usage.estimated_calls else []
    if usage.raised_calls:
        notes.append(f"calls of model_call that raised an error, counted as not billed: {usage.raised_calls}")
    note = f" ({'; '.join(notes)})" if notes else ""
    return CostCapExceeded(
        f"Run stopped at ${usage.cost_usd:.2f}{note}: the next call would pass the ${cap:.2f} per-document cap "
        + limit_hint("SECTIONANY_MAX_USD_PER_DOC", more, flag="--max-usd", python=f"max_usd={more}")
    )


@functools.lru_cache(maxsize=64)
def _format_bytes(schema: type[BaseModel], anthropic: bool) -> int:
    """UTF-8 bytes of the answer format's JSON schema as it is sent to the provider (the model's own JSON schema
    when the SDK's converter is not there)."""
    sent: Any = None
    try:
        if anthropic:
            from anthropic import transform_schema
            sent = transform_schema(schema)
        else:
            from openai.lib._parsing._completions import type_to_response_format_param
            sent = type_to_response_format_param(schema)
    except Exception:  # noqa: BLE001 - an SDK without the converter: the plain schema is close in size
        sent = None
    if not isinstance(sent, dict):
        sent = schema.model_json_schema()
    return len(json.dumps(sent, ensure_ascii=False).encode("utf-8"))


def _text_tokens(text: str) -> int:
    return math.ceil(len(text.encode("utf-8", "replace")) * COUNT_TOKENS_PER_BYTE)


def prompt_tokens(model: str, prompt: str, schema: type[BaseModel] | None = None,
                  settings: Settings | None = None) -> int:
    """The prompt tokens the cost cap's check counts for a call: `COUNT_TOKENS_PER_BYTE` tokens (a little more
    than one) for every UTF-8 byte of `prompt` (the instructions, a blank line and the user text, as `structured`
    joins them), rounded up, plus the bytes of the answer format's JSON schema, plus `COUNT_ALLOWANCE_TOKENS`. It
    is meant as an upper limit on what a provider bills, whatever the text (other scripts, tables of numbers,
    combining marks); ordinary text is billed at well under half of it. Images are not counted. For the user's own
    function, which gets the answer format in the prompt's text too, that text is counted as well."""
    s = settings or Settings()
    extra = _format_bytes(schema, _is_anthropic(model, s)) if schema is not None else 0
    if schema is not None and s._model_call is not None:
        extra += _text_tokens(format_note(schema))
    return math.ceil(len(prompt.encode("utf-8")) * COUNT_TOKENS_PER_BYTE) + extra + COUNT_ALLOWANCE_TOKENS


def _count_key(model: str, prompt: str, schema: type[BaseModel] | None) -> str:
    name = "" if schema is None else f"{schema.__module__}.{schema.__qualname__}"
    return hashlib.sha256(f"{model}\0{name}\0{prompt}".encode()).hexdigest()


def held_tokens(model: str, prompt: str, schema: type[BaseModel] | None, usage: Usage,
                settings: Settings | None = None) -> int:
    """The prompt tokens the cap check holds for a call: the token-count endpoint's answer with its margin when
    this prompt was asked about (`ask_count`), else the byte count (`prompt_tokens`). Never above the byte count."""
    worst = prompt_tokens(model, prompt, schema, settings)
    exact = usage.counts.get(_count_key(model, prompt, schema))
    return worst if exact is None else min(worst, exact)


def can_ask_count(model: str, settings: Settings | None = None) -> bool:
    """Whether `model` is a Claude model reached on Anthropic's own API, where the token-count endpoint exists."""
    s = settings or Settings()
    return (s._model_call is None and _is_anthropic(model, s)
            and s.base_url_for(model).rstrip("/") == ANTHROPIC_BASE_URL)


def over_price_step(model: str, tokens: int, settings: Settings | None = None) -> bool:
    """Whether a prompt of `tokens` tokens is priced at the model's long-prompt rate."""
    price = (settings or Settings()).price_for(model)
    return price is not None and price.for_prompt(tokens) is not price


def fits_at(model: str, tokens: int, usage: Usage, cap: float, settings: Settings | None = None, *,
            spent_only: bool = False, wanted: int = MAX_OUTPUT_TOKENS) -> bool:
    """Whether a call holding `tokens` prompt tokens fits in the cap now (the cap check would not refuse it), counting
    what has been spent and, unless `spent_only`, what the calls in flight hold. Spending only grows, so a call that
    does not fit with `spent_only` never will. True when no cap applies."""
    price = (settings or Settings()).price_for(model)
    if price is None or not usage.priced or _is_free(price):
        return True
    held = usage.reserved_usd
    try:
        if spent_only:
            usage.reserved_usd = 0.0
        if _over_cap(usage, cap, price):
            return False
        _affordable_output(price, tokens, usage, cap, wanted)
        return True
    except CostCapExceeded:
        return False
    finally:
        usage.reserved_usd = held


def _costs_something(price: Price | None, tokens: int, usage: Usage, cap: float, wanted: int) -> bool:
    """Whether holding `tokens` prompt tokens costs this call something that a token-count request could save: the
    count is over the model's price step, or it lowers the call's output limit. False when no cap applies, and when
    the call does not fit in the cap at that count (it is refused without asking, so no request is made for a
    prompt that is not then sent)."""
    if price is None or not usage.priced or _is_free(price) or _over_cap(usage, cap, price):
        return False
    try:
        lowered = _affordable_output(price, tokens, usage, cap, wanted) < wanted
    except CostCapExceeded:
        return False
    return lowered or price.for_prompt(tokens) is not price


async def ask_count(model: str, system: str, user: str, schema: type[BaseModel], usage: Usage,
                    settings: Settings | None = None, *, effort: str | None = "low", client: Any = None,
                    step: str = "") -> int:
    """Ask Anthropic's token-count endpoint for the real size of this call's prompt (free: no model runs), keep
    the answer plus the margin in `usage.counts`, and return the prompt tokens to hold (`held_tokens`). The request
    carries what the model call would send except the output limit: the model id, the instructions (`system`), the
    user text (`user`, the document text of the call), the answer format and the effort. At most one request per
    prompt: a prompt already asked about is not asked again, whatever the first answer was. For any model but a
    Claude model on Anthropic's own API nothing is sent. If the request fails, times out (`COUNT_SECONDS`) or
    returns nothing usable, the byte count stays. Callers ask only for a prompt they then send (see
    `_costs_something`). Each request made is handed to `usage`'s sink as its own call record, under `step`: status
    `counted` (the endpoint's count in `response`) or `count_failed` (the error, type and status only), attempt 0,
    no tokens, cost 0."""
    s = settings or Settings()
    prompt = f"{system}\n\n{user}"
    key = _count_key(model, prompt, schema)
    if key in usage.counts or not can_ask_count(model, s):
        return held_tokens(model, prompt, schema, usage, s)
    _built_in_only(s)
    usage.counts[key] = None  # asked: whatever happens next, not again
    own = client is None
    claude_effort = _claude_effort(effort)
    entry: dict[str, Any] | None = None
    t0 = time.monotonic()
    try:
        from anthropic import transform_schema
        output_config: dict[str, Any] = {"format": {"type": "json_schema", "schema": transform_schema(schema)}}
        if claude_effort:
            output_config["effort"] = claude_effort
        if own:
            client = _client(model, s)
        usage.count_requests += 1
        entry = {"step": step, "model": model, "reasoning_effort": claude_effort,
                 "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(), "prompt_chars": len(prompt),
                 "images": 0, "prompt_text": prompt if s.store_prompts else None, "attempt": 0,
                 "status": COUNT_STATUSES[1], "error": None, "response": None, "input_tokens": 0,
                 "cached_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0, "cost_usd": 0.0}
        async with asyncio.timeout(COUNT_SECONDS):
            answer = await client.messages.count_tokens(
                model=model, system=system, messages=[{"role": "user", "content": user}], output_config=output_config)
        tokens = getattr(answer, "input_tokens", None)
        if isinstance(tokens, int) and not isinstance(tokens, bool) and tokens > 0:
            usage.counts[key] = math.ceil(tokens * (1 + COUNT_MARGIN_SHARE)) + COUNT_MARGIN_TOKENS
            entry["status"], entry["response"] = COUNT_STATUSES[0], {"input_tokens": tokens}
        else:
            entry["error"] = "no usable count in the answer"
    except Exception as exc:  # noqa: BLE001 - the byte count stays
        # Type and status only: an error can echo the request, which holds document text.
        logger.info("token count request failed, the byte count is used: %s", describe_error(exc))
        if entry is not None:
            entry["error"] = describe_error(exc)
    except asyncio.CancelledError:
        if entry is not None:
            entry["error"] = CANCELLED
        raise
    finally:
        if own and client is not None:
            try:
                await client.close()
            except Exception:  # noqa: BLE001 - closing must never fail a run
                pass
        if entry is not None:
            entry["latency_ms"] = int((time.monotonic() - t0) * 1000)
            await usage.record(entry)
    return held_tokens(model, prompt, schema, usage, s)


def _affordable_output(price: Price | None, prompt_tokens: int, usage: Usage, cap: float, wanted: int) -> int:
    """Output tokens this call may use so that its worst case (`prompt_tokens` prompt tokens, priced at the
    price step that count falls in) stays within the cap."""
    if price is None or not usage.priced or _is_free(price):
        return wanted
    price = price.for_prompt(prompt_tokens)
    left = cap - usage.cost_usd - usage.reserved_usd  # calls in flight hold their worst case
    input_cost = prompt_tokens * price.input / 1e6
    if price.output <= 0:
        if left - input_cost < 0:
            raise _cap_reached(usage, cap)
        return wanted
    afford = int((left - input_cost) * 1e6 / price.output)
    if afford < MIN_OUTPUT_TOKENS:
        raise _cap_reached(usage, cap)
    return min(wanted, afford)


def _worst_cost(price: Price | None, prompt_tokens: int, usage: Usage, output_tokens: int) -> float:
    """The most one attempt can cost (`prompt_tokens` prompt tokens, all `output_tokens` used), as
    `_affordable_output` counts it; 0 when the cap does not apply."""
    if price is None or not usage.priced or _is_free(price):
        return 0.0
    price = price.for_prompt(prompt_tokens)
    return (prompt_tokens * price.input + output_tokens * max(price.output, 0.0)) / 1e6


def _counted(price: Price | None, usage: Usage, tokens: int) -> int | None:
    """`tokens` when the cap applies to the call (for `Usage.compare`), else None."""
    return None if price is None or not usage.priced or _is_free(price) else tokens


def fits_together(usage: Usage, cap: float, model: str, prompts_tokens: list[int],
                  settings: Settings | None = None) -> bool:
    """Whether calls with these prompts (each counted by `prompt_tokens`) could all run at the same
    time at their full output limit within the cap: then holding each one's worst case never lowers
    another's output limit. Always true for an unpriced or free model."""
    s = settings or Settings()
    price = s.price_for(model)
    worst = sum(_worst_cost(price, n, usage, MAX_OUTPUT_TOKENS) for n in prompts_tokens)
    return not usage.priced or _is_free(price) or price is None or (
        usage.cost_usd + usage.reserved_usd + worst <= cap)


async def structured(
    *,
    model: str,
    system: str,
    user: str,
    schema: type[T],
    usage: Usage,
    cost_cap_usd: float,
    step: str,
    effort: str | None = "low",
    max_output_tokens: int = MAX_OUTPUT_TOKENS,
    attempts: int = 2,
    images: list[str] | None = None,
    settings: Settings | None = None,
) -> T:
    """One schema-constrained completion. Retries once on refusal or an unparsable response;
    raises CostCapExceeded when the call, counted at its largest (`prompt_tokens`), does not fit in the cap."""
    s = settings or Settings()
    if model.startswith(BROWSER_PREFIX):
        return await _structured_browser(model=model, system=system, user=user, schema=schema, usage=usage,
                                         step=step, max_output_tokens=max_output_tokens, attempts=attempts,
                                         settings=s)
    price = s.price_for(model)
    if _over_cap(usage, cost_cap_usd, price):
        raise _cap_reached(usage, cost_cap_usd)
    if s._model_call is not None:
        return await _structured_own(model=model, system=system, user=user, schema=schema, usage=usage,
                                     cost_cap_usd=cost_cap_usd, step=step, max_output_tokens=max_output_tokens,
                                     attempts=attempts, images=images, settings=s, price=price)
    if _is_anthropic(model, s):
        return await _structured_anthropic(model=model, system=system, user=user, schema=schema, usage=usage,
                                           cost_cap_usd=cost_cap_usd, step=step, effort=effort,
                                           max_output_tokens=max_output_tokens, attempts=attempts, images=images,
                                           settings=s, price=price)
    content: list[dict] | str = user
    if images:
        content = [{"type": "text", "text": user}] + [
            {"type": "image_url", "image_url": {"url": url, "detail": "high"}} for url in images
        ]
    local = model.startswith(LOCAL_PREFIX)
    max_key = "max_tokens" if local else "max_completion_tokens"
    kwargs: dict[str, Any] = {
        "model": model.removeprefix(LOCAL_PREFIX),
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}],
        "response_format": schema,
    }
    if local:
        # Local models think by default on Ollama's OpenAI endpoint; that costs minutes per call on a laptop.
        kwargs["temperature"] = 0
        kwargs["reasoning_effort"] = "none"
    elif effort:
        kwargs["reasoning_effort"] = effort
    prompt = f"{system}\n\n{user}"
    base = {
        "step": step,
        "model": model,
        "reasoning_effort": effort,
        "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
        "prompt_chars": len(prompt),
        "images": len(images or []),
        "prompt_text": prompt if s.store_prompts else None,
    }
    client = _client(model, s)
    last: BaseException | None = None
    retries = _Retries(attempts, _deadline_seconds(model, s))
    count = prompt_tokens(model, prompt, schema, s)
    counted = _counted(price, usage, count)
    try:
        while True:
            await _pause(retries, usage, cost_cap_usd, price, count, max_output_tokens)
            if _over_cap(usage, cost_cap_usd, price):  # re-checked before every paid attempt
                raise _cap_reached(usage, cost_cap_usd)
            kwargs[max_key] = _affordable_output(price, count, usage, cost_cap_usd, max_output_tokens)
            hold = _worst_cost(price, count, usage, kwargs[max_key])
            t0 = time.monotonic()
            retries.made += 1
            attempt = retries.made
            entry = {**base, "attempt": attempt, "status": "error", "error": None, "response": None,
                     "seq": usage.begin(step, hold)}
            stats = _attempt_stats(entry, retries)
            again = False
            try:
                try:
                    async with _deadline(retries.seconds(), _openai_sdk(), "chat/completions"):
                        resp = await client.chat.completions.parse(**kwargs)
                except getattr(_openai_sdk(), "LengthFinishReasonError", ()) as cut:
                    # `parse` raises this itself when the answer hit the output limit, before the finish check
                    # below can see it: count the billed answer and report a cut-off as the Claude path does, so
                    # Standard reads the window as two halves (`llm_text._cut_off`).
                    entry.update(usage.add(model, getattr(getattr(cut, "completion", None), "usage", None), price))
                    usage.compare(counted, entry["input_tokens"])
                    entry["status"] = "invalid"
                    raise _BadOutput(f"answer cut off at max_tokens={kwargs[max_key]}") from None
                entry.update(usage.add(model, resp.usage, price))
                usage.compare(counted, entry["input_tokens"])
                msg = resp.choices[0].message
                if msg.refusal:
                    entry["status"] = "refused"
                    if s.store_prompts:
                        entry["response"] = {"refusal": msg.refusal[:500]}
                    raise _BadOutput("model refused")
                if msg.parsed is None:
                    entry["status"] = "invalid"
                    raise _BadOutput(f"unparsable response (finish={resp.choices[0].finish_reason})")
                entry["status"], entry["response"] = "ok", msg.parsed.model_dump()
                return msg.parsed
            except Exception as exc:  # noqa: BLE001 — retried, then surfaced
                last = exc
                entry["error"] = describe_error(exc)
                logger.warning("sectioning model call attempt %s failed: %s", attempt, entry["error"])
                again = retries.after(exc, _openai_sdk(), stats)
            except asyncio.CancelledError:  # stopped by the caller (for example a failed job's later calls)
                entry["error"] = CANCELLED
                raise
            finally:
                usage.end(hold)
                entry["latency_ms"] = int((time.monotonic() - t0) * 1000)
                await usage.record(entry)
                usage.attempt_stats.append(stats)
            if not again:
                break
    finally:
        await client.close()
    raise retries.failed(last)


# The strategies ask for OpenAI's "low", which still reasons (gpt-6-luna: 416 reasoning tokens on READoc
# arXiv 0905.3502, 21 of 21 headings). Claude Haiku 5.5 at "low" did not think at all on the same prompt
# and returned only the title (1 of 21, two runs); at "medium", its default, 20 of 21. So Claude gets
# "medium" for the OpenAI levels at or below "low"; higher levels pass through.
_CLAUDE_EFFORT = {"none": "medium", "minimal": "medium", "low": "medium"}


def _claude_effort(effort: str | None) -> str | None:
    """The `output_config.effort` sent to Claude for a strategy's (OpenAI-style) effort."""
    return _CLAUDE_EFFORT.get(effort, effort) if effort else None


def _claude_image(url: str) -> dict:
    if url.startswith("data:"):
        header, _, data = url.partition(",")
        return {"type": "image", "source": {"type": "base64", "media_type": header[5:].split(";")[0], "data": data}}
    return {"type": "image", "source": {"type": "url", "url": url}}


async def _structured_anthropic(
    *, model: str, system: str, user: str, schema: type[T], usage: Usage, cost_cap_usd: float, step: str,
    effort: str | None, max_output_tokens: int, attempts: int, images: list[str] | None, settings: Settings,
    price: Price | None,
) -> T:
    """`structured` for a Claude model on Anthropic's own API.

    The request streams (`messages.stream` + `get_final_message`), so large `max_tokens` values do not
    hit HTTP timeouts. The schema goes in `output_config.format` as a JSON schema prepared by the
    SDK's `transform_schema` (constraints the API does not support move into descriptions) and the
    answer is validated here against the full Pydantic model, after `stop_reason` and `usage` are
    read: a refused or cut-off answer is still counted against the cap. No `temperature`, `top_p`,
    `top_k` or `thinking` is sent; `effort` maps to `output_config.effort`."""
    try:
        from anthropic import transform_schema
    except ImportError:
        raise ConfigError(ANTHROPIC_EXTRA) from None

    content: list[dict] | str = user
    if images:
        content = [_claude_image(url) for url in images] + [{"type": "text", "text": user}]
    output_config: dict[str, Any] = {"format": {"type": "json_schema", "schema": transform_schema(schema)}}
    claude_effort = _claude_effort(effort)
    if claude_effort:
        output_config["effort"] = claude_effort
    kwargs: dict[str, Any] = {
        "model": model,
        "system": system,
        "messages": [{"role": "user", "content": content}],
        "output_config": output_config,
    }
    prompt = f"{system}\n\n{user}"
    base = {
        "step": step,
        "model": model,
        "reasoning_effort": claude_effort,
        "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
        "prompt_chars": len(prompt),
        "images": len(images or []),
        "prompt_text": prompt if settings.store_prompts else None,
    }
    client = _client(model, settings)
    last: BaseException | None = None
    retries = _Retries(attempts, settings.llm_timeout_seconds)
    count = held_tokens(model, prompt, schema, usage, settings)
    asked = _count_key(model, prompt, schema) in usage.counts or images or not can_ask_count(model, settings)
    try:
        while True:
            if not asked and _costs_something(price, count, usage, cost_cap_usd, max_output_tokens):
                # The byte count costs this call something, and the call fits at it: ask for the prompt's real
                # size, once. A call that does not fit at its byte count is refused below without asking.
                asked = True
                count = await ask_count(model, system, user, schema, usage, settings, effort=effort, client=client,
                                        step=step)
            counted = _counted(price, usage, count)
            await _pause(retries, usage, cost_cap_usd, price, count, max_output_tokens)
            if _over_cap(usage, cost_cap_usd, price):  # re-checked before every paid attempt
                raise _cap_reached(usage, cost_cap_usd)
            kwargs["max_tokens"] = _affordable_output(price, count, usage, cost_cap_usd, max_output_tokens)
            hold = _worst_cost(price, count, usage, kwargs["max_tokens"])
            t0 = time.monotonic()
            retries.made += 1
            attempt = retries.made
            entry = {**base, "attempt": attempt, "status": "error", "error": None, "response": None,
                     "seq": usage.begin(step, hold)}
            stats = _attempt_stats(entry, retries)
            watch = _StreamWatch(settings.llm_stall_seconds)
            again = False
            try:
                async with _deadline(retries.seconds(), _anthropic_sdk(), "v1/messages", watch), \
                        client.messages.stream(**kwargs) as stream:
                    watch.opened(getattr(stream, "response", None))
                    async for _event in stream:  # read here, not in get_final_message, to time the events
                        watch.event()
                    msg = await stream.get_final_message()  # the stream is read: the accumulated message
                if rate := _rate_headers(getattr(watch.response, "headers", None)):
                    stats["ratelimit"] = rate
                entry.update(usage.add_anthropic(model, msg.usage, price))
                usage.compare(counted, entry["input_tokens"])
                if msg.stop_reason == "refusal":
                    entry["status"] = "refused"
                    if settings.store_prompts:
                        details = getattr(msg, "stop_details", None)
                        entry["response"] = {"refusal": str(getattr(details, "category", None) or "")[:500]}
                    raise _BadOutput("model refused")
                if msg.stop_reason != "end_turn":
                    entry["status"] = "invalid"
                    if msg.stop_reason == "max_tokens":
                        raise _BadOutput(f"answer cut off at max_tokens={kwargs['max_tokens']}")
                    raise _BadOutput(f"unparsable response (stop_reason={msg.stop_reason})")
                text = "".join(b.text for b in msg.content if b.type == "text")
                try:
                    parsed = schema.model_validate_json(text)
                except ValidationError:
                    entry["status"] = "invalid"
                    raise _BadOutput("unparsable response (stop_reason=end_turn)") from None
                entry["status"], entry["response"] = "ok", parsed.model_dump()
                return parsed
            except Exception as exc:  # noqa: BLE001 — retried, then surfaced
                last = exc
                entry["error"] = describe_error(exc)
                logger.warning("sectioning model call attempt %s failed: %s", attempt, entry["error"])
                again = retries.after(exc, _anthropic_sdk(), stats)
            except asyncio.CancelledError:  # stopped by the caller (for example a failed job's later calls)
                entry["error"] = CANCELLED
                raise
            finally:
                usage.end(hold)
                entry["latency_ms"] = int((time.monotonic() - t0) * 1000)
                await usage.record(entry)
                stats.update(watch.stats())
                usage.attempt_stats.append(stats)
            if not again:
                break
    finally:
        await client.close()
    raise retries.failed(last)


async def _structured_own(
    *, model: str, system: str, user: str, schema: type[T], usage: Usage, cost_cap_usd: float, step: str,
    max_output_tokens: int, attempts: int, images: list[str] | None, settings: Settings, price: Price | None,
) -> T:
    """`structured` for the user's own function (`Settings._model_call`; its contract is docs/MODEL-CALL.md).

    What is counted: the tokens it reports; for a count it does not report, the prompt as the cap check counted it and
    the answer by its bytes, or at no less than its output limit when it is empty or cut off; for a call given up at its time limit or cancelled (it goes on in its thread and will be
    billed) or one that returned no answer at all, the whole amount held. A call that raised is counted as not
    billed, as a provider's error is, but it is noted (`Usage.raised_calls`): the provider may have answered before. Whatever the function raises, but KeyboardInterrupt and SystemExit, is the cause of the
    final error, itself and not in a wrapper."""
    if images:
        raise ConfigError("model_call takes text only, no images")
    count = prompt_tokens(model, f"{system}\n\n{user}", schema, settings)
    counted = _counted(price, usage, count)
    system += format_note(schema)
    text = f"{system}\n\n{user}"
    base = {
        "step": step,
        "model": model,
        "reasoning_effort": None,
        "prompt_sha256": hashlib.sha256(text.encode("utf-8", "replace")).hexdigest(),
        "prompt_chars": len(text),
        "images": 0,
        "prompt_text": text if settings.store_prompts else None,
    }
    retries = _Retries(attempts, settings.llm_timeout_seconds)
    while True:
        await _pause(retries, usage, cost_cap_usd, price, count, max_output_tokens)
        if _over_cap(usage, cost_cap_usd, price):  # re-checked before every paid attempt
            raise _cap_reached(usage, cost_cap_usd)
        limit = _affordable_output(price, count, usage, cost_cap_usd, max_output_tokens)
        hold = _worst_cost(price, count, usage, limit)
        t0 = time.monotonic()
        retries.made += 1
        attempt = retries.made
        entry = {**base, "attempt": attempt, "status": "error", "error": None, "response": None,
                 "seq": usage.begin(step, hold)}
        stats = _attempt_stats(entry, retries)
        again = False
        error: BaseException | None = None  # what the function raised
        try:
            seconds = retries.seconds()
            try:
                async with asyncio.timeout(seconds):
                    answer, error = await in_thread(settings._model_call,
                                                    ModelPrompt(system, user, schema.model_json_schema(), limit))
            except TimeoutError:  # the library's: the function's own errors are handed over, not raised here
                entry.update(usage._add_own(count, limit, price, estimated=True))
                raise _BadOutput(f"model_call gave no answer within {seconds:.1f} s") from None
            if error is not None:
                usage.raised_calls += 1
            if isinstance(error, Exception | KeyboardInterrupt | SystemExit):
                raise error
            if error is not None:  # a CancelledError of its own is not a cancel of this run; GeneratorExit
                raise _BadOutput(f"model_call raised {type(error).__name__}")
            try:
                reply, inp, out = read_return(answer)
            except WrongReturn as exc:
                entry.update(usage._add_own(count, limit, price, estimated=True))
                entry["status"] = "invalid"
                raise _WrongReturn(str(exc)) from None
            longest = ANSWER_CHARS_PER_TOKEN * limit
            too_long = len(reply) > longest
            at_limit = not too_long and out is not None and out >= limit  # a text that is too long was not cut off
            written = _text_tokens(reply) if out is None else out
            try:
                if too_long:  # before any reading of it
                    raise BadAnswer(f"it is longer than {longest:,} characters, {ANSWER_CHARS_PER_TOKEN} for each output token "
                                    "the call was allowed")
                parsed = parse_answer(reply, schema, at_limit=at_limit)
            except BadAnswer as exc:
                entry["status"] = "invalid"
                if out is None and not too_long and (exc.cut or not reply.strip()):  # it probably used its whole limit, more than is seen
                    written = max(limit, written)
                if exc.cut or at_limit:  # worded so that Standard reads the window as halves
                    raise _BadOutput(f"answer cut off at max_tokens={limit}, or at a lower limit that model_call "
                                     "sets") from None
                raise _BadOutput(f"unusable answer from model_call: {exc}") from None
            finally:  # counted whatever the answer is worth
                entry.update(usage._add_own(count if inp is None else inp, written, price,
                                            estimated=inp is None or out is None))
                if inp is not None:
                    usage.compare(counted, inp)
            entry["status"], entry["response"] = "ok", parsed.model_dump()
            return parsed
        except Exception as exc:  # noqa: BLE001 - retried, then surfaced
            cause = exc if error is None else error
            try:
                entry["error"] = describe_error(exc)
            except Exception:  # noqa: BLE001 - a property of the function's error raises
                entry["error"] = type(exc).__name__
            logger.warning("sectioning model call attempt %s failed: %s", attempt, entry["error"])
            again = retries.after(exc, None, stats)
        except asyncio.CancelledError:
            # Stopped by the caller. Nothing above waits but for the function's answer, so its thread has been started, and
            # a thread cannot be stopped: the call goes on and will be billed. (Before its start, nothing is counted.)
            entry.update(usage._add_own(count, limit, price, estimated=True))
            entry["error"] = CANCELLED
            raise
        finally:
            usage.end(hold)
            entry["latency_ms"] = int((time.monotonic() - t0) * 1000)
            await usage.record(entry)
            usage.attempt_stats.append(stats)
        if not again:
            break
    raise retries.failed(cause, entry["error"]) from cause


async def _structured_browser(
    *, model: str, system: str, user: str, schema: type[T], usage: Usage, step: str, max_output_tokens: int,
    attempts: int, settings: Settings,
) -> T:
    """A model reached through a BrowserBridge (see bridge.py). Free; validated like any output."""
    _built_in_only(settings)
    if usage.bridge is None:
        raise ConfigError("browser model used without a browser bridge")
    payload = {"model": model.removeprefix(BROWSER_PREFIX), "system": system, "user": user,
               "schema": schema.model_json_schema(), "max_output_tokens": max_output_tokens}
    prompt = f"{system}\n\n{user}"
    base = {"step": step, "model": model, "reasoning_effort": None,
            "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(), "prompt_chars": len(prompt), "images": 0,
            "prompt_text": prompt if settings.store_prompts else None}
    last: BaseException | None = None
    for attempt in range(1, attempts + 1):
        t0 = time.monotonic()
        entry = {**base, "attempt": attempt, "status": "error", "error": None, "response": None,
                 "input_tokens": 0, "cached_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0, "cost_usd": 0.0}
        try:
            text = await usage.bridge.call(payload)
            usage.calls += 1
            text = text.strip()
            if text.startswith("```"):  # some local models wrap JSON in a code fence
                text = text.strip("`").removeprefix("json").strip()
            parsed = schema.model_validate_json(text)
            entry["status"], entry["response"] = "ok", parsed.model_dump()
            return parsed
        except Exception as exc:  # noqa: BLE001 - retried, then surfaced
            last = exc
            entry["error"] = describe_error(exc)
            logger.warning("browser model attempt %s failed: %s", attempt, entry["error"])
        except asyncio.CancelledError:
            entry["error"] = CANCELLED
            raise
        finally:
            entry["latency_ms"] = int((time.monotonic() - t0) * 1000)
            await usage.record(entry)
    raise LlmCallFailed(f"local model call failed after {attempts} attempts: {describe_error(last) if last else 'unknown'}")
