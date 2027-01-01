"""The user's own model call (`section(..., model_call=...)`): what the function is given, what it may return, and how
its answer is read. `llm.structured` makes the calls, with the cost cap and the retries of every other model call.

The rules in full, for users: docs/MODEL-CALL.md in the repository. A model call is a plain function: it gets the prompt and returns the answer's text, or ``(text, input_tokens,
output_tokens)``. The prompt is a `ModelPrompt`: a `str` that also carries its parts."""

from __future__ import annotations

import asyncio
import contextvars
import functools
import inspect
import json
import operator
import re
import threading
from collections.abc import Callable
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

__all__ = ["ModelCall", "ModelPrompt"]

T = TypeVar("T", bound=BaseModel)


class ModelPrompt(str):
    """What a `model_call` function gets: the whole prompt as a `str`, and its parts as attributes.

    - ``system``: the instructions, with the answer format written out;
    - ``user``: the document text of this call (the prompt itself is ``system``, a blank line, ``user``);
    - ``schema``: the JSON schema the answer must fit, as a dict, for a provider that takes one (it is the plain schema:
      a provider's strict mode can ask for changes to it);
    - ``max_output_tokens``: the most output tokens the cost cap allows this call. Pass it on to the model."""

    system: str
    user: str
    schema: dict[str, Any]
    max_output_tokens: int

    def __new__(cls, system: str, user: str, schema: dict[str, Any], max_output_tokens: int) -> ModelPrompt:
        self = super().__new__(cls, f"{system}\n\n{user}")
        self.system, self.user, self.schema, self.max_output_tokens = system, user, schema, max_output_tokens
        return self

    def __getnewargs__(self) -> tuple[Any, ...]:  # type: ignore[override]  # copies and pickles keep the parts
        return self.system, self.user, self.schema, self.max_output_tokens


ModelCall = Callable[[ModelPrompt], "str | tuple[str, int | None, int | None]"]


class WrongReturn(Exception):
    """The function returned something that is not an answer. The message never quotes it."""


class BadAnswer(Exception):
    """An answer that cannot be used. The message never quotes it. `cut`: its JSON stops before its end."""

    def __init__(self, message: str, *, cut: bool = False) -> None:
        super().__init__(message)
        self.cut = cut


def is_async(call: Any) -> bool:
    return inspect.iscoroutinefunction(call) or inspect.iscoroutinefunction(type(call).__call__)


@functools.lru_cache(maxsize=64)
def format_note(schema: type[BaseModel]) -> str:
    """The end of the instructions: the answer format in words, as a plain function has no other way to pass it on."""
    return ("\n\nANSWER FORMAT: answer with one JSON object that fits this JSON schema, and with nothing else (no text "
            f"before or after it, no code fence):\n{json.dumps(schema.model_json_schema(), ensure_ascii=False)}")


async def in_thread(call: ModelCall, prompt: ModelPrompt) -> tuple[Any, BaseException | None]:
    """Run `call(prompt)` on a thread of its own and wait for it: (what it returned, None), or (None, what it raised).

    The exception is handed over as a value because a future refuses a StopIteration. A daemon thread and not a pool:
    a call given up at its time limit goes on in its thread, and must not hold up the end of the run or of the program."""
    loop = asyncio.get_running_loop()
    done: asyncio.Future[tuple[Any, BaseException | None]] = loop.create_future()
    context = contextvars.copy_context()  # as asyncio.to_thread does

    def settle(result: tuple[Any, BaseException | None]) -> None:
        if not done.done():  # given up meanwhile
            done.set_result(result)

    def work() -> None:
        result: tuple[Any, BaseException | None]
        try:
            result = context.run(call, prompt), None
        except BaseException as exc:  # noqa: BLE001 - raised again by the caller
            result = None, exc
        try:
            loop.call_soon_threadsafe(settle, result)
        except RuntimeError:  # given up, and the run has ended since
            pass

    threading.Thread(target=work, name="section-anything-model-call", daemon=True).start()
    return await done


def whole_number(n: Any) -> int | None:
    """`n` as an int when it is of an integer type (some clients have their own), else None: True and False are not
    numbers here, and neither is a float or a text."""
    if isinstance(n, bool):
        return None
    try:
        return operator.index(n)
    except Exception:  # noqa: BLE001 - not a whole number, whatever it says
        return None


COUNT_MAX = 10**12  # far over any real call; a larger count could not be priced


def read_return(answer: Any) -> tuple[str, int | None, int | None]:
    """The text and the token counts (None: not given) of what the function returned, or `WrongReturn`. A count of 0 for
    text that is not empty (the prompt never is) is a client's way to say that it does not know: not given."""
    text, counts = answer, (None, None)
    if isinstance(answer, tuple) and len(answer) == 3:
        text, counts = answer[0], answer[1:]
    inp, out = (whole_number(n) for n in counts)
    if isinstance(text, str) and all(given is None or n is not None and 0 <= n <= COUNT_MAX
                                     for given, n in zip(counts, (inp, out), strict=True)):
        return text, inp or None, None if out == 0 and text else out
    if inspect.iscoroutine(answer):
        answer.close()  # no "never awaited" warning on top of the error
    got = type(answer).__name__
    if isinstance(answer, tuple):
        got = f"a tuple ({', '.join(type(x).__name__ for x in answer[:4])}{', ...' if len(answer) > 4 else ''})"
    raise WrongReturn(f"model_call returned {got}: it must return the answer's text as a str, or (text, input_tokens, "
                      "output_tokens) with whole numbers (up to 10**12) or None as the counts")


# The longest answer that is read, in characters for each output token the call was allowed: about four times what
# a model writes in a token on average. A longer one is not from a model that kept to its limit, and reading it could take much memory and time.
ANSWER_CHARS_PER_TOKEN = 16
STARTS_MAX = 50  # broken "{" tried in one answer before the scan ends, so that a text full of them costs no time
# Where a text stops inside a value, the decoder's error is not at the end of the text. For a word or a lone minus sign
# ("Expecting value") it is at the start of the value, so what is left is the start of one of these. For a number it is
# after the last part that is a number of its own ("Expecting ',' delimiter" after the 1 of "1." or the 2 of "2e-").
CUT_VALUES = ("true", "false", "null", "-Infinity")
CUT_NUMBER = re.compile(r"\.|[eE][-+]?")


def _stops_inside(text: str, exc: json.JSONDecodeError) -> bool:
    """Whether the object that `exc` is about is unfinished: the text stops before the object does."""
    rest = text[exc.pos:]
    return (not rest or exc.msg.startswith("Unterminated string")
            or exc.msg == "Expecting value" and any(value.startswith(rest) for value in CUT_VALUES)
            or exc.msg == "Expecting ',' delimiter" and text[exc.pos - 1].isdigit() and bool(CUT_NUMBER.fullmatch(rest))
            or "uXXXX" in exc.msg and len(rest) < 6)


def parse_answer(text: str, schema: type[T], *, at_limit: bool = False) -> T:
    """The answer in `text`. The text must hold one JSON object that fits `schema`, and no other opening brace outside it; a
    code fence, or words without braces before and after it, do no harm. The same object twice is one object, and what
    lies inside an object does not count. `BadAnswer`, which names the problem, when

    - the text ends inside a JSON object that was never closed (`cut`), wherever that object began: a draft can stand before
      the answer or inside it. One stray "{" at the very end is such an end too. An object broken off earlier, with words
      or the answer after it that cannot belong to it, is no cut-off but a "{" outside the answer (below);
    - the answer used up its whole output limit (`at_limit`) and the text is not the object alone (`cut` too): it may have
      stopped after a draft, before the answer's own brace;
    - there are two different objects, also when one of them does not fit: a draft or an example cannot be told from the
      answer (an empty list fits every answer format), and the one that does not fit can be the answer;
    - a "{" outside the answer starts no JSON object: it can be the answer itself, written in broken JSON;
    - no object that fits was found and a "{" is left unread after `STARTS_MAX` broken ones;
    - there is no object, or it does not fit."""
    text = text.strip()
    if not text:
        raise BadAnswer("the answer is empty")
    try:
        return schema.model_validate_json(text)
    except ValidationError:
        pass
    if at_limit:
        raise BadAnswer("it stops at the output limit", cut=True)
    found: T | None = None
    first: Any = None  # the first object that fits, as decoded
    several = False
    misfit: ValidationError | None = None
    broken = 0
    decoder = json.JSONDecoder()
    at = text.find("{")
    while at >= 0 and broken < STARTS_MAX:
        try:
            value, end = decoder.raw_decode(text, at)
        except (ValueError, RecursionError) as exc:  # ValueError: also a number with too many digits
            if isinstance(exc, json.JSONDecodeError) and _stops_inside(text, exc):
                raise BadAnswer("its JSON stops before its end", cut=True) from None
            broken += 1
            at = text.find("{", at + 1)
            continue
        try:
            fits = schema.model_validate_json(text[at:end])
        except ValidationError as exc:
            misfit = misfit or exc
        else:
            if found is None:
                found, first = fits, value
            several = several or value != first  # told at the end: a cut-off comes first
        at = text.find("{", end)
    if several:
        raise BadAnswer("more than one JSON object in it fits the schema, and they differ")
    if found is not None and misfit is not None:
        raise BadAnswer("there is more than one JSON object in it, and one of them does not fit the schema")
    if found is not None and broken:
        raise BadAnswer("there is a '{' outside the answer that starts no JSON object")
    if at >= 0:
        raise BadAnswer("there are too many open braces in it that start no JSON object")
    if found is not None:
        return found
    if misfit is not None:
        first = misfit.errors(include_url=False, include_context=False, include_input=False)[0]
        where = ".".join(str(part) for part in first["loc"]) or "the whole object"
        raise BadAnswer(f"its JSON does not fit the schema (at {where}: {first['type']})")
    raise BadAnswer("there is no JSON object in it" if not broken else "its JSON cannot be read")
