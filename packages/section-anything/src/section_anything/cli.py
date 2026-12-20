"""Command line: ``section-anything FILE.pdf --mode quick --format md``.

Docling's output works too: ``section-anything FILE.pdf --docling FILE.json`` uses it as hints for
the PDF's own lines, and ``section-anything FILE.json`` sections the Docling document itself (of a
scanned PDF, or of a Word, HTML, Markdown or plain-text file).

The result goes to stdout (or ``--output``); a one-line cost summary goes to stderr.
Exit codes: 0 done, 2 bad arguments or configuration, 3 refused by a cost cap, 4 the PDF could not
be read, 1 anything else.

Guidance sheet (``section-anything guidance A.pdf B.pdf -o sheet.md``): a model reads the sample PDFs
and writes a sheet on what the sections of that type of document look like, for ``standard``
(``SECTIONANY_HEADING_GUIDANCE``). Same exit codes as for one PDF.

Folder mode (``section-anything DIR -o OUT``, or several PDFs): one output per PDF in ``OUT``, one
line per PDF and a total on stderr. Exit codes: 0 every PDF done or skipped, 4 one or more failed
(each failure is on its line; the others are written), 2 bad arguments or configuration (before any
PDF is read), 1 anything else (for example an output that cannot be written).
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

from section_anything.errors import (
    ConfigError,
    CostCapExceeded,
    ExtractionFailed,
    ExtractionTimeout,
    LlmCallFailed,
    PdfError,
)


# Newer second names of existing flags. A shortened flag never matches them, so every shortened flag that
# 0.1.22 accepted still means the same flag ("--extract 2" is --extract-workers 2, as before); the full
# name works as usual.
_NOT_ABBREVIATED = frozenset({"--extract-timeout"})


class _Parser(argparse.ArgumentParser):
    """`argparse.ArgumentParser`, with the names in `_NOT_ABBREVIATED` left out of the shortened-flag matching."""

    def _get_option_tuples(self, option_string: str) -> list:
        # Each tuple is (action, option string, ...) on every supported Python version.
        return [t for t in super()._get_option_tuples(option_string) if t[1] not in _NOT_ABBREVIATED]


def build_parser() -> argparse.ArgumentParser:
    from section_anything import __version__
    from section_anything.config import Settings

    p = _Parser(
        prog="section-anything",
        description="Find the sections (headings, levels, page and character spans) of a PDF.",
        epilog="Guidance sheet for standard mode: section-anything guidance SAMPLE.pdf ... -o sheet.md "
               "(see section-anything guidance --help).",
    )
    p.add_argument("pdf", type=Path, nargs="+",
                   help="PDF file, or a Docling document's JSON (of a PDF, or of a Word, HTML, Markdown or plain-text "
                        "file); a folder or several PDFs run in folder mode (needs -o DIR)")
    p.add_argument("--mode", default="free",
                   help="free (default), quick, standard, auto (free, then quick only where free is unsure), "
                        "or local:<ollama model>")
    p.add_argument("--format", choices=("md", "json"), default="md", help="output format (default md)")
    p.add_argument("--body", action="store_true",
                   help="include each section's text: md reflowed under its heading; json as `text`, "
                        "exactly tree.text[start:end]")
    p.add_argument("--references", action="store_true",
                   help="print the internal cross-references (\"see Section 4.2\", \"Sections 3 to 5\") as JSON instead of "
                        "the sections: each with its page, character span, words, kind, status and target sections")
    p.add_argument("--max-usd", type=float, default=None, help="per-document cost cap in USD (default 0.50)")
    p.add_argument("--over-budget", choices=("downgrade", "fail"), default=None,
                   help="over the cap: downgrade standard -> quick -> free (default), or fail")
    defaults = Settings.model_fields
    p.add_argument("--model", default=None,
                   help="model for quick/standard, overriding the configured one (defaults: quick "
                        f"{defaults['quick_model'].default}, standard {defaults['standard_model'].default})")
    p.add_argument("--provider", choices=("openai", "anthropic"), default=None,
                   help="API for --model (default: anthropic for claude-* models, otherwise openai)")
    p.add_argument("--base-url", default=None,
                   help="endpoint for the provider (default OpenAI's; Anthropic's for Claude models)")
    p.add_argument("--parallel-windows", action="store_true",
                   help="standard only, off by default: read window 1 of a long document alone, then the other "
                        "windows (about 120,000 characters each) at the same time, each told window 1's sections, "
                        "so the document takes less time. Applies only to documents of three or more windows read "
                        "by a hosted model: windows are read one after another as usual for shorter documents, "
                        "local and browser models, a custom --base-url, and when --workers above 1 reads several "
                        "documents at once. A window waits "
                        "while the cap could not pay for it beside the others, so under a tight --max-usd they go "
                        "one at a time. Measured on one model only (Claude Haiku 5.5)")
    p.add_argument("--docling", type=Path, default=None, metavar="JSON",
                   help="Docling's output of the same PDF (saved as JSON) as hints: its section headers, page "
                        "headers and footers (one PDF only)")
    p.add_argument("--separate-footnotes", action="store_true",
                   help="experimental, may change; with Docling's JSON as the input: take the notes Docling labels footnote out of the text "
                        "(--body), so sentences over page breaks read whole, and list each note under the section "
                        "that refers to it (json: `footnotes`); only Docling's labels count: notes it did not label "
                        "footnote stay in the text, and text it wrongly labels footnote (body text, a definition, a "
                        "licence line) is moved out and listed as a note; with a PDF it changes nothing but a warning")
    p.add_argument("--max-mb", type=float, default=None, metavar="MB",
                   help=f"refuse larger files, before anything is parsed (default {defaults['max_mb'].default:g})")
    p.add_argument("--max-pages", type=int, default=None, metavar="N",
                   help=f"refuse PDFs with more pages (default {defaults['max_pages'].default})")
    p.add_argument("--max-chars", type=int, default=None, metavar="N",
                   help=f"refuse PDFs with more characters of text (default {defaults['max_chars'].default:,})")
    p.add_argument("--timeout", "--extract-timeout", dest="timeout", type=float, default=None, metavar="SECONDS",
                   help=f"extraction time limit in seconds (default {defaults['extract_timeout_seconds'].default:g}); "
                        "a large PDF usually needs all four limits raised. --extract-timeout is the same flag, "
                        "named as the Python argument extract_timeout")
    p.add_argument("--page-workers", type=int, default=None, metavar="N",
                   help="read the pages of a PDF of 32 pages or more in N worker processes at once (1-4, default 1), "
                        "joined into the same text one worker gives; each can take as much memory as one worker, so "
                        "raise it only with memory to spare. With --extract-workers, at most 4 worker processes run "
                        "at once (N is lowered, with a warning)")
    p.add_argument("-o", "--output", type=Path, default=None,
                   help="write the result to this file; in folder mode, the folder for one output per PDF")
    p.add_argument("-q", "--quiet", action="store_true", help="no summary on stderr")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    g = p.add_argument_group("folder mode", "a folder or several PDFs: one <name>.md or <name>.json per PDF in -o DIR")
    g.add_argument("--recursive", action="store_true", help="also PDFs in subfolders (kept as subfolders of DIR)")
    g.add_argument("--skip-existing", action="store_true",
                   help="skip PDFs whose output file exists, to resume a stopped run")
    g.add_argument("--max-usd-total", type=float, default=None,
                   help="cost cap in USD for the whole run; each PDF's cap is lowered to what is left")
    g.add_argument("--workers", type=int, default=None, metavar="N",
                   help="quick and standard: up to N PDFs at once (1-16, default 1), so their model calls wait "
                        "together; results in the same order and the same as one at a time unless a call nears its "
                        "time limit: one PDF's rule work pauses the others' calls, which can then be cut and sent "
                        "again (an extra attempt, possibly billed) or, with a short time limit, fail; one at a time "
                        "anyway (with a warning) with --max-usd-total, local or browser models or a custom "
                        "--base-url. Above 1, each PDF's windows are read one after another even with --parallel-windows")
    g.add_argument("--extract-workers", type=int, default=None, metavar="N",
                   help="PDFs read at once with --workers (1-4, default 1); each runs a worker process that can take "
                        "a lot of memory on a large PDF: raise only with memory to spare")
    return p


def build_guidance_parser() -> argparse.ArgumentParser:
    from section_anything.config import Settings

    p = argparse.ArgumentParser(
        prog="section-anything guidance",
        description="Write a guidance sheet for standard mode from 2-5 sample PDFs of one type of long document. "
                    "The samples must represent the documents the sheet will be used on. Use the sheet with "
                    "SECTIONANY_HEADING_GUIDANCE=\"$(cat sheet.md)\" section-anything doc.pdf --mode standard.",
    )
    p.add_argument("samples", type=Path, nargs="+", help="sample PDFs of one type (two to five)")
    p.add_argument("-o", "--output", type=Path, default=None, help="write the sheet to this file (default stdout)")
    p.add_argument("--model", default=None,
                   help=f"model that writes the sheet (default the standard model, "
                        f"{Settings.model_fields['standard_model'].default}; use the model you will run standard on)")
    p.add_argument("--provider", choices=("openai", "anthropic"), default=None,
                   help="API for --model (default: anthropic for claude-* models, otherwise openai)")
    p.add_argument("--base-url", default=None,
                   help="endpoint for the provider (default OpenAI's; Anthropic's for Claude models)")
    p.add_argument("--max-usd", type=float, default=None,
                   help="cost cap in USD for the whole sheet (default 0.50); refused up front when the estimate is over")
    p.add_argument("--max-mb", type=float, default=None, metavar="MB",
                   help="refuse larger sample files, before anything is parsed (default 100)")
    p.add_argument("--max-pages", type=int, default=None, help="refuse sample PDFs with more pages (default 500)")
    p.add_argument("--max-chars", type=int, default=None, metavar="N",
                   help="refuse sample PDFs with more characters of text (default 5,000,000)")
    p.add_argument("-q", "--quiet", action="store_true", help="no summary on stderr")
    return p


def guidance_main(argv: list[str]) -> int:
    import asyncio

    from section_anything.guidance import awrite_guidance
    from section_anything.llm import Usage

    args = build_guidance_parser().parse_args(argv)
    usage = Usage()
    t0 = time.monotonic()
    try:
        sheet = asyncio.run(awrite_guidance(
            args.samples, model=args.model, provider=args.provider, base_url=args.base_url, max_usd=args.max_usd,
            max_mb=args.max_mb, max_pages=args.max_pages, max_chars=args.max_chars, _usage=usage))
    except (PdfError, ExtractionTimeout, ExtractionFailed) as exc:
        print(f"section-anything guidance: {exc}", file=sys.stderr)
        return 4
    except CostCapExceeded as exc:
        print(f"section-anything guidance: {exc}", file=sys.stderr)
        return 3
    except (ConfigError, ValueError) as exc:
        print(f"section-anything guidance: {exc}", file=sys.stderr)
        return 2
    except LlmCallFailed as exc:  # exit 1 as before ("anything else"), with the message in place of a traceback
        print(f"section-anything guidance: {exc}", file=sys.stderr)
        return 1
    if args.output:
        args.output.write_text(sheet, encoding="utf-8")
    else:
        sys.stdout.write(sheet)
    if not args.quiet:
        cost = "unpriced" if not usage.priced else f"${usage.cost_usd:.4f}"
        print(f"sheet: {len(sheet.split())} words from {len(args.samples)} samples, {usage.calls} model calls, "
              f"{cost}, {time.monotonic() - t0:.1f} s", file=sys.stderr)
    return 0


def _options(args: argparse.Namespace) -> dict:
    opts = {"model": args.model, "provider": args.provider, "base_url": args.base_url, "max_usd": args.max_usd,
            "over_budget": args.over_budget, "max_mb": args.max_mb, "max_pages": args.max_pages,
            "max_chars": args.max_chars, "extract_timeout": args.timeout,
            "separate_footnotes": args.separate_footnotes}
    if args.parallel_windows:  # passed only when given, so that without it the call is exactly as before
        opts["parallel_windows"] = True
    if args.page_workers is not None:  # the same
        opts["page_workers"] = args.page_workers
    return opts


def _render(tree, args: argparse.Namespace) -> str:
    if args.references:
        import json

        from section_anything import __version__
        from section_anything.references import reference_records

        return json.dumps({"section_anything": __version__, "mode": tree.mode, "pages": tree.pages,
                           "sections": len(tree.sections), "references": reference_records(tree)},
                          ensure_ascii=False, indent=2) + "\n"
    return tree.to_json(text=args.body) + "\n" if args.format == "json" else tree.to_markdown(body=args.body)


def _summary(tree) -> str:
    s = tree.summary()
    cost = "unpriced" if tree.usage.get("cost_usd") is None else f"${s['cost_usd']:.4f}"
    note = f"; downgraded: {' | '.join(s['downgraded'])}" if s["downgraded"] else ""
    pages = f"{s['pages']} pages" if s["pages"] else "no pages"  # 0: a Docling document without pages
    return (f"{s['sections']} sections, {pages}, mode {s['mode']}"
            f"{' (' + s['model'] + ')' if s['model'] else ''}, {s['calls']} model calls, {cost}, "
            f"{s['seconds']:.1f} s{note}")


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv and argv[0] == "guidance" and not Path("guidance").is_file():
        return guidance_main(argv[1:])
    args = build_parser().parse_args(argv)
    if len(args.pdf) > 1 or args.pdf[0].is_dir():
        if args.docling is not None:
            print("section-anything: --docling: only for a single PDF", file=sys.stderr)
            return 2
        return _folder_mode(args)
    batch_only = [flag for flag, on in (("--recursive", args.recursive), ("--skip-existing", args.skip_existing),
                                        ("--max-usd-total", args.max_usd_total is not None),
                                        ("--workers", args.workers is not None),
                                        ("--extract-workers", args.extract_workers is not None)) if on]
    if batch_only:
        print(f"section-anything: {', '.join(batch_only)}: only for a folder or several PDFs (with -o DIR)",
              file=sys.stderr)
        return 2
    from section_anything.api import section

    try:
        tree = section(args.pdf[0], args.mode, docling=args.docling, **_options(args))
    except (PdfError, ExtractionTimeout, ExtractionFailed) as exc:
        print(f"section-anything: {exc}", file=sys.stderr)
        return 4
    except CostCapExceeded as exc:
        print(f"section-anything: {exc}", file=sys.stderr)
        return 3
    except (ConfigError, ValueError) as exc:  # includes invalid settings values
        print(f"section-anything: {exc}", file=sys.stderr)
        return 2
    except LlmCallFailed as exc:  # exit 1 as before ("anything else"), with the message in place of a traceback
        print(f"section-anything: {exc}", file=sys.stderr)
        return 1

    out = _render(tree, args)
    if args.output:
        args.output.write_text(out, encoding="utf-8")
    else:
        sys.stdout.write(out)
    if not args.quiet:
        print(_summary(tree), file=sys.stderr)
    return 0


def _pdfs_in(folder: Path, recursive: bool) -> list[Path]:
    """The folder's PDFs (any case of ``.pdf``), sorted; hidden files and folders are left out."""
    def wanted(name: str) -> bool:
        return name.lower().endswith(".pdf") and not name.startswith(".")

    if not recursive:
        return sorted(p for p in folder.iterdir() if wanted(p.name) and p.is_file())
    found: list[Path] = []
    for root, dirs, files in os.walk(folder):  # does not follow symlinked folders
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        found += [Path(root, f) for f in sorted(files) if wanted(f)]
    return found


def plan_outputs(inputs: list[Path], out_dir: Path, fmt: str, recursive: bool = False) -> list[tuple[Path, Path]]:
    """(pdf, output file) for each PDF to run, each PDF once. A folder's PDFs keep their place below it
    (``docs/a/x.pdf`` -> ``OUT/a/x.md``); a PDF named on its own goes straight into ``OUT``. Names that
    would clash (ignoring case) get ``-2``, ``-3``, ...: ``x.md``, ``x-2.md``."""
    found: list[tuple[Path, Path]] = []
    seen: set[Path] = set()
    for src in inputs:
        pairs = ([(p, p.relative_to(src)) for p in _pdfs_in(src, recursive)] if src.is_dir()
                 else [(src, Path(src.name))])
        for pdf, rel in pairs:
            if (key := pdf.resolve()) not in seen:
                seen.add(key)
                found.append((pdf, rel.with_suffix("." + fmt)))
    natural = {str(rel).casefold() for _, rel in found}
    used: set[str] = set()
    jobs = []
    for pdf, rel in found:
        target, n = rel, 2
        while str(target).casefold() in used or (target != rel and str(target).casefold() in natural):
            target, n = rel.with_name(f"{rel.stem}-{n}{rel.suffix}"), n + 1
        used.add(str(target).casefold())
        jobs.append((pdf, out_dir / target))
    return jobs


def _write(target: Path, text: str) -> None:
    """Write via a temporary file, so a stopped run never leaves a half-written output for
    --skip-existing to take as done."""
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(f".{target.name}.part")
    part.write_text(text, encoding="utf-8")
    os.replace(part, target)


def _folder_mode(args: argparse.Namespace) -> int:
    def say(msg: str) -> None:
        if not args.quiet:
            print(msg, file=sys.stderr)

    if args.output is None:
        print("section-anything: a folder or several PDFs need -o/--output DIR for the results", file=sys.stderr)
        return 2
    if args.output.exists() and not args.output.is_dir():
        print(f"section-anything: -o {args.output}: not a folder", file=sys.stderr)
        return 2
    from section_anything.batch import section_many

    t0 = time.monotonic()
    jobs = plan_outputs(args.pdf, args.output, "json" if args.references else args.format, args.recursive)
    todo = []
    for pdf, target in jobs:
        if args.skip_existing and target.exists():
            say(f"{pdf}: skipped, {target} exists")
        else:
            todo.append((pdf, target))
    done = failed = calls = 0
    spent = 0.0
    # Passed only when given, so that without them the call is exactly as before.
    overlap = {k: v for k, v in (("workers", args.workers), ("extract_workers", args.extract_workers)) if v is not None}
    try:
        results = section_many([pdf for pdf, _ in todo], args.mode, max_usd_total=args.max_usd_total, **overlap,
                               **_options(args))
        for k, r in enumerate(results):
            pdf, target = todo[k]
            spent += r.cost_usd
            if r.tree is None:
                failed += 1
                say(f"[{k + 1}/{len(todo)}] {pdf}: failed, {type(r.error).__name__}: {r.error}")
                continue
            calls += r.tree.usage.get("calls", 0)
            try:
                _write(target, _render(r.tree, args))
            except OSError as exc:
                print(f"section-anything: cannot write {target}: {exc.strerror or exc}", file=sys.stderr)
                return 1
            done += 1
            say(f"[{k + 1}/{len(todo)}] {pdf}: {_summary(r.tree)} -> {target}")
    except (ConfigError, ValueError) as exc:  # raised before the first PDF is read
        print(f"section-anything: {exc}", file=sys.stderr)
        return 2
    total = f" of the ${args.max_usd_total:.2f} total cap" if args.max_usd_total is not None else ""
    say(f"{len(jobs)} PDFs: {done} done, {failed} failed, {len(jobs) - len(todo)} skipped; {calls} model calls, "
        f"${spent:.4f}{total}, {time.monotonic() - t0:.1f} s")
    return 4 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
