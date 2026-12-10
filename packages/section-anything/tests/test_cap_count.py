"""The cost cap's count of a prompt: a little more than one token per UTF-8 byte plus an allowance, the price step it falls in,
and the warning when a provider reports more prompt tokens than were counted."""

from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace

import pytest
from pydantic import BaseModel

import section_anything.llm as llm
from section_anything import CostCapExceeded, Settings
from section_anything.config import Price


class Out(BaseModel):
    answer: str


class Biller:
    """Stands in for AsyncOpenAI: bills `per_byte` prompt tokens for every UTF-8 byte of the prompt (and the
    answer format's bytes when `with_format`), and as many output tokens as the request allows, up to `answer`."""

    def __init__(self, per_byte: float, answer: int = 10**9, with_format: bool = False) -> None:
        self.per_byte, self.answer, self.with_format = per_byte, answer, with_format
        self.requests: list[dict] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(parse=self._parse))

    async def _parse(self, **kw):
        self.requests.append(kw)
        text = f'{kw["messages"][0]["content"]}\n\n{kw["messages"][1]["content"]}'
        size = len(text.encode("utf-8")) + (llm._format_bytes(Out, False) if self.with_format else 0)
        usage = SimpleNamespace(prompt_tokens=int(size * self.per_byte),
                                completion_tokens=min(self.answer, kw.get("max_completion_tokens") or kw["max_tokens"]),
                                prompt_tokens_details=None, completion_tokens_details=None)
        msg = SimpleNamespace(refusal=None, parsed=Out(answer="ok"))
        return SimpleNamespace(usage=usage, choices=[SimpleNamespace(message=msg, finish_reason="stop")])

    async def close(self) -> None:
        return None


def _call(monkeypatch, fake: Biller, s: Settings, usage: llm.Usage, cap: float, user: str):
    monkeypatch.setattr(llm, "_client", lambda model, settings: fake)
    return asyncio.run(llm.structured(model="m", system="s", user=user, schema=Out, usage=usage, cost_cap_usd=cap,
                                      step="t", settings=s))


# ── the count ──

def test_the_count_is_bytes_plus_the_answer_format_plus_the_allowance():
    s = Settings(api_key="k")
    assert llm.COUNT_ALLOWANCE_TOKENS == 1_024 and llm.COUNT_TOKENS_PER_BYTE == 1.13
    assert llm.prompt_tokens("m", "a" * 500, None, s) == 565 + 1_024  # 500 bytes at 1.13
    assert llm.prompt_tokens("m", "é" * 500, None, s) == 1_130 + 1_024  # two bytes each
    assert llm.prompt_tokens("m", "字" * 500, None, s) == 1_695 + 1_024  # three bytes each
    assert llm.prompt_tokens("m", "😀" * 500, None, s) == 2_260 + 1_024  # four bytes each
    assert llm.prompt_tokens("m", "a" * 501, None, s) == 567 + 1_024  # 566.13, rounded up
    assert llm.prompt_tokens("m", "", None, s) == 1_024
    fmt = llm._format_bytes(Out, False)
    assert fmt >= len('{"answer"')  # the schema as it is sent
    assert llm.prompt_tokens("m", "a" * 500, Out, s) == 565 + fmt + 1_024
    claude = llm.prompt_tokens("claude-haiku-5-5", "a" * 500, Out, Settings(api_key="k"))
    assert claude == 565 + llm._format_bytes(Out, True) + 1_024


def test_the_count_is_the_same_for_every_provider_s_text():
    s = Settings(api_key="k")
    text = "plain words, 12.5 | 13.75 | 0.001, and 字字字"
    assert llm.prompt_tokens("gpt-6-luna", text, None, s) == llm.prompt_tokens("claude-haiku-5-5", text, None, s)


def test_the_request_s_output_limit_comes_from_the_count(monkeypatch):
    fake = Biller(0.3)
    s = Settings(api_key="k", prices={"m": {"input": 10.0, "output": 100.0}})
    user = "字" * 5_000
    _call(monkeypatch, fake, s, llm.Usage(), 0.5, user)
    count = llm.prompt_tokens("m", f"s\n\n{user}", Out, s)
    assert count > 15_000
    assert fake.requests[0]["max_completion_tokens"] == int((0.5 - count * 10.0 / 1e6) * 1e6 / 100.0)


# ── the price step ──

STEP = Price(input=0.10, output=0.50, long_prompt_tokens=100_000, long_prompt=Price(input=0.50, output=2.50))


def test_a_count_over_the_price_step_is_held_at_the_long_prompt_price():
    usage = llm.Usage()
    assert llm._worst_cost(STEP, 100_000, usage, 32_000) == pytest.approx((100_000 * 0.10 + 32_000 * 0.50) / 1e6)
    assert llm._worst_cost(STEP, 100_001, usage, 32_000) == pytest.approx((100_001 * 0.50 + 32_000 * 2.50) / 1e6)
    # The output limit is what the cap leaves at the step's own output price.
    assert llm._affordable_output(STEP, 100_000, usage, 0.02, 32_000) == int((0.02 - 0.01) * 1e6 / 0.50)
    assert llm._affordable_output(STEP, 100_001, usage, 0.10, 32_000) == int((0.10 - 100_001 * 0.50 / 1e6) * 1e6 / 2.50)
    with pytest.raises(CostCapExceeded):
        llm._affordable_output(STEP, 100_001, usage, 0.05, 32_000)  # $0.05 does not pay the long prompt's input


def test_a_prompt_billed_over_the_step_stays_within_the_cap(monkeypatch):
    # 90,000 bytes: counted over the step (bytes plus the allowance), billed over it too (1.15 tokens per byte
    # would be 103,500), the answer using its whole limit. The spend stays within the cap.
    s = Settings(api_key="k", prices={"m": STEP})
    for cap in (0.08, 0.10, 0.15, 0.50):
        fake = Biller(1.0)
        usage = llm.Usage()
        user = "7" * 99_000
        _call(monkeypatch, fake, s, usage, cap, user)
        assert usage.input_tokens > 99_000 and usage.cost_usd <= cap
        assert usage.undercounted == 0


@pytest.mark.parametrize("per_byte", [0.2, 0.33, 0.5, 0.87, 1.0, 1.10, 1.13])
@pytest.mark.parametrize("cap", [0.01, 0.02, 0.05, 0.10, 0.50])
def test_calls_billed_up_to_the_count_s_tokens_per_byte_never_pass_the_cap(monkeypatch, per_byte, cap):
    s = Settings(api_key="k", prices={"m": STEP})
    usage = llm.Usage()
    fake = Biller(per_byte, with_format=True)
    made = 0
    try:
        for _ in range(60):
            _call(monkeypatch, fake, s, usage, cap, "0.5 | 字 | " * 2_500)
            made += 1
    except CostCapExceeded:
        pass
    assert made < 60  # the cap ended the run
    assert usage.cost_usd <= cap
    assert usage.undercounted == 0 and "undercounted_calls" not in usage.summary()


# ── the warning ──

def test_a_provider_counting_more_than_the_count_is_warned_about_once_and_flagged(monkeypatch, caplog):
    s = Settings(api_key="k", prices={"m": {"input": 1.0, "output": 1.0}})
    usage = llm.Usage()
    fake = Biller(1.5, answer=10)  # more than the count's 1.13 tokens per byte
    with caplog.at_level(logging.WARNING, logger="section_anything.llm"):
        for _ in range(3):
            _call(monkeypatch, fake, s, usage, 5.0, "x" * 50_000)
    warned = [r for r in caplog.records if "prompt tokens" in r.getMessage()]
    assert len(warned) == 1 and "cost cap" in warned[0].getMessage()
    assert "x" * 20 not in warned[0].getMessage()  # numbers only, no prompt text
    assert usage.undercounted == 3
    assert usage.summary()["undercounted_calls"] == 3


def test_no_warning_and_no_flag_when_the_count_holds(monkeypatch, caplog):
    s = Settings(api_key="k", prices={"m": {"input": 1.0, "output": 1.0}})
    usage = llm.Usage()
    with caplog.at_level(logging.WARNING, logger="section_anything.llm"):
        _call(monkeypatch, Biller(1.0, answer=10, with_format=True), s, usage, 5.0, "x" * 50_000)
    assert usage.undercounted == 0 and not caplog.records
    assert "undercounted_calls" not in usage.summary()


def test_models_without_a_cap_are_not_compared(monkeypatch, caplog):
    usage = llm.Usage()
    fake = Biller(3.0, answer=10)
    monkeypatch.setattr(llm, "_client", lambda model, settings: fake)
    with caplog.at_level(logging.WARNING, logger="section_anything.llm"):
        asyncio.run(llm.structured(model="ollama/some-model", system="s", user="x" * 5_000, schema=Out, usage=usage,
                                   cost_cap_usd=0.0001, step="t", settings=Settings()))
    assert usage.undercounted == 0 and not [r for r in caplog.records if "prompt tokens" in r.getMessage()]


def test_calls_that_fit_together_are_counted_as_each_attempt_is():
    s = Settings(api_key="k", prices={"m": STEP})
    usage = llm.Usage()
    counts = [llm.prompt_tokens("m", "a" * 120_000, Out, s)] * 2
    one = llm._worst_cost(STEP, counts[0], usage, llm.MAX_OUTPUT_TOKENS)
    assert one == pytest.approx((counts[0] * 0.50 + 32_000 * 2.50) / 1e6)  # over the step
    assert llm.fits_together(usage, 2 * one, "m", counts, s)
    assert not llm.fits_together(usage, 2 * one - 1e-9, "m", counts, s)
