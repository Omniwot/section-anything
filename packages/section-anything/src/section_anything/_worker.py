"""Extraction worker: ``python -m section_anything._worker PDF OUT MAX_PAGES MAX_CHARS MEMORY_MB [PAGES FIRST TOTAL]``.

Started by `section_anything.isolate`. Writes the extraction to OUT as JSON and reports progress
and the outcome as JSON lines on its original stdout. Error messages carry only text written by
this package or an exception's type name, never document text.

With PAGES (page runs such as ``1-8,33-40``) and FIRST (1 for the part that also counts the whole
document's characters first and reads its bookmarks, else 0) it reads only those pages, for
`section_anything.extract.join_parts`, and writes that part's records to OUT; an error that stops
the part is written there too, with the page it happened on, and the worker still reports done.
TOTAL is the page count the split was made from; when pdfminer counts the pages differently the
worker reports ``{"done": true, "mismatch": true}`` before reading any page, and the caller reads
the PDF with one worker instead.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def _limit_memory(mb: int) -> None:
    """Cap the address space on Linux. macOS does not enforce RLIMIT_AS, so it is skipped there."""
    if mb <= 0 or not sys.platform.startswith("linux"):
        return
    try:
        import resource

        limit = mb * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
    except (ImportError, ValueError, OSError):
        pass


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    pdf, out, max_pages, max_chars, memory_mb = args[0], args[1], int(args[2]), int(args[3]), int(args[4])
    # Keep the protocol on the original stdout; anything else that prints goes to stderr.
    proto = os.fdopen(os.dup(1), "w", buffering=1, encoding="utf-8")
    os.dup2(2, 1)
    sys.stdout = sys.stderr

    def emit(msg: dict) -> None:
        proto.write(json.dumps(msg) + "\n")
        proto.flush()

    _limit_memory(memory_mb)
    from section_anything.extract import extract, extract_part

    def progress(n: int, total: int) -> None:
        emit({"page": n, "total": total})

    try:
        if len(args) > 5:
            data, exc, page = extract_part(Path(pdf), parse_pages(args[5]), progress, max_pages=max_pages,
                                           max_chars=max_chars, first=args[6] == "1",
                                           total=int(args[7]) if len(args) > 7 else None)
            if exc is not None:
                kind, message, _code = describe(exc, memory_mb)
                data["error"] = {"kind": kind, "message": message, "page": page}
            Path(out).write_text(json.dumps(data, separators=(",", ":")))
            if data.get("mismatch"):
                emit({"done": True, "mismatch": True})
                return 0
            if exc is not None and page == 0:
                emit({"done": True, "early": True})
                return 0
        else:
            ext = extract(Path(pdf), progress, max_pages=max_pages, max_chars=max_chars)
            ext.save(Path(out))
    except Exception as exc:  # noqa: BLE001 — reported by kind; messages are this package's own or a type name
        kind, message, code = describe(exc, memory_mb)
        emit({"error": kind, "message": message})
        return code
    emit({"done": True})
    return 0


def describe(exc: BaseException, memory_mb: int) -> tuple[str, str, int]:
    """(kind, message, exit code) of an exception that stopped the extraction. Messages are this package's own or
    the exception's type name: other messages may quote the PDF."""
    from section_anything.errors import PdfError, PdfTooLarge, limit_hint

    if isinstance(exc, PdfTooLarge):
        return "too_large", str(exc), 2
    if isinstance(exc, PdfError):
        return "pdf", str(exc), 2
    if isinstance(exc, MemoryError):
        need = memory_mb * 2
        message = ("out of memory" if not memory_mb else f"out of memory: the extraction worker's limit is {memory_mb} MB "
                   + limit_hint("SECTIONANY_EXTRACT_MEMORY_MB", need, python=f"Settings(extract_memory_mb={need})"))
        return "memory", message, 3
    return "internal", type(exc).__name__, 1


def parse_pages(spec: str) -> list[int]:
    """``1-8,33-40`` -> [1, ..., 8, 33, ..., 40]."""
    out: list[int] = []
    for run in spec.split(","):
        a, _, b = run.partition("-")
        out.extend(range(int(a), int(b or a) + 1))
    return out


def format_pages(pages: list[int]) -> str:
    """[1, 2, 3, 7] -> ``1-3,7-7``: the page runs of an ascending list, for the command line."""
    runs: list[str] = []
    start = prev = None
    for p in pages:
        if start is None:
            start = prev = p
        elif p == prev + 1:
            prev = p
        else:
            runs.append(f"{start}-{prev}")
            start = prev = p
    if start is not None:
        runs.append(f"{start}-{prev}")
    return ",".join(runs)


if __name__ == "__main__":
    sys.exit(main())
