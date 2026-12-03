"""Exceptions raised by Section Anything.

Messages never quote document text, so they are safe to log.
"""

from __future__ import annotations


class SectionAnythingError(Exception):
    """Base class for every error this library raises on purpose."""


class ConfigError(SectionAnythingError, ValueError):
    """Bad or missing configuration: unknown mode, no API key, no local model."""


class UnpricedModelError(ConfigError):
    """A cloud model has no known price, so no cost cap could be enforced."""


class CostCapExceeded(SectionAnythingError, RuntimeError):
    """A run would spend, or has spent, up to its per-document cost cap."""


class LlmCallFailed(SectionAnythingError, RuntimeError):
    """A model call failed after its retries."""


class PdfError(SectionAnythingError, ValueError):
    """The PDF cannot be read: damaged, encrypted, empty, or without a text layer."""


class PdfTooLarge(PdfError):
    """The PDF is over a size, page or character cap."""


class ExtractionTimeout(SectionAnythingError, TimeoutError):
    """Text extraction took longer than its time limit and was stopped."""


class ExtractionFailed(SectionAnythingError, RuntimeError):
    """The extraction worker crashed or stopped without a result."""


def limit_hint(env: str, value: object, *, flag: str | None = None, python: str | None = None) -> str:
    """The end of a cap's error message: says it is a safety limit and how to raise it, from the
    command line (`flag`), Python (`python`: a keyword of `section` or a `Settings` field) and the
    environment (`env`), each set to `value`."""
    ways = [f"{flag} {value}"] if flag else []
    if python:
        ways.append(f"{python} in Python")
    ways.append(f"{env}={value}")
    head = ", ".join(ways[:-1])
    return f"(a safety limit; to allow more, use {head + ', or ' if head else ''}{ways[-1]})"


# The input limits in the order they are checked: file size, pages, characters of text, extraction
# time. Each as (command-line flag, `section` keyword, environment variable, what it counts).
INPUT_LIMITS = {
    "size": ("--max-mb", "max_mb", "SECTIONANY_MAX_MB", "file size in MB"),
    "pages": ("--max-pages", "max_pages", "SECTIONANY_MAX_PAGES", "pages"),
    "chars": ("--max-chars", "max_chars", "SECTIONANY_MAX_CHARS", "characters of text"),
    "time": ("--timeout", "extract_timeout", "SECTIONANY_EXTRACT_TIMEOUT_SECONDS", "seconds of extraction"),
}


def _and(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def later_limits(*names: str) -> str:
    """A sentence for the end of a refusal: the limits checked after the one just hit (keys of
    `INPUT_LIMITS`), which a large PDF usually passes too, so that one run can raise them all
    instead of meeting them one refusal at a time. "" with no names."""
    if not names:
        return ""
    rows = [INPUT_LIMITS[n] for n in names]
    one = len(rows) == 1
    return (f" A large PDF usually needs the limit{'' if one else 's'} checked after this one raised too: "
            f"{_and([f'{flag} ({what})' for flag, _, _, what in rows])}; in Python "
            f"{_and([kw for _, kw, _, _ in rows])}; or {_and([env for _, _, env, _ in rows])}.")


def file_too_large(name: str, mb: float, limit_mb: float, needed: int, *, exact: bool = True) -> PdfTooLarge:
    """`mb`: the file's size, or with `exact` False how far a stream was read before it passed the
    limit. `needed`: a limit in MB that should fit the file."""
    return PdfTooLarge(
        f"{name} is {'' if exact else 'more than '}{mb:.1f} MB; the limit is {limit_mb:g} MB "
        + limit_hint("SECTIONANY_MAX_MB", needed, flag="--max-mb", python=f"max_mb={needed}")
        + "." + later_limits("pages", "chars", "time")
    )


def too_many_pages(n: int, limit: int, *, later: tuple[str, ...] = ("chars", "time")) -> PdfTooLarge:
    return PdfTooLarge(
        f"PDF has {n} pages; the limit is {limit} "
        + limit_hint("SECTIONANY_MAX_PAGES", n, flag="--max-pages", python=f"max_pages={n}")
        + "." + later_limits(*later)
    )


def too_much_text(limit: int, needed: int, *, later: tuple[str, ...] = ("time",)) -> PdfTooLarge:
    """`needed`: a cap that should fit the whole text, estimated from the pages read so far."""
    return PdfTooLarge(
        f"PDF has more than {limit:,} characters of text "
        + limit_hint("SECTIONANY_MAX_CHARS", needed, flag="--max-chars", python=f"max_chars={needed}")
        + "." + later_limits(*later)
    )
