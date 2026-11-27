"""Count the tokens an agent receives when it reads a PDF's outline plus one section, against the
whole extracted text. Section Anything Free mode only: no model, no API key, $0.

    python -I measure.py run DOCS_DIR                  # every document in documents.tsv
    python -I measure.py run DOCS_DIR --id docbench-0  # one document (repeat --id for more)
    python -I measure.py summarise                     # results/results.csv and results/summary.md

`run` writes one JSON record per document to results/json/<id>.json. Token counts use tiktoken's
cl100k_base encoding, an approximation: Claude's tokenizer is not public. Per document:

- full_text: `tree.text`, the whole extracted text (what an agent would read without an outline)
- full_markdown: `tree.to_markdown(body=True)`, the CLI's `--body` export
- outline_compact: one line per section, "## 2.3 Title (p. 4-6)": title, level and pages
- outline_mcp: the MCP server's `outline_pdf` result (the compact outline with section indexes
  and a first line naming mode, pages and sections)
- outline_cli: `tree.to_markdown()`, what `section-anything file.pdf` prints
- outline_mcp_json: the MCP server's `section_pdf` result, `json.dumps(tree.to_dict())`
- each section's body as the MCP `read_sections` tool returns it (heading to the next heading of
  any level, reflowed, running headers and footers removed); median and largest

Front-matter sections are left out of the outline and of the section statistics. The records keep
numbers and the largest section's heading (cut to 120 characters); no document body text.

Needs `pip install section-anything tiktoken`. The PDFs are untrusted third-party files: run with -I.
"""

from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
TITLE_CHARS = 120


def measure(pdf: Path) -> dict:
    import tiktoken

    from section_anything import __version__, section
    from section_anything.export import heading_text, markdown_hashes
    # The MCP server's own helpers, so the counts match what an agent gets from the tools.
    # _bodies is internal (not public API); it is what read_sections returns.
    from section_anything.mcp_server import _bodies, compact_outline

    enc = tiktoken.get_encoding("cl100k_base")

    def toks(s: str) -> int:
        return len(enc.encode(s, disallowed_special=()))

    t0 = time.perf_counter()
    tree = section(str(pdf), "free")
    wall = time.perf_counter() - t0

    bodies = _bodies(tree)
    lines: list[str] = []
    per_section: list[dict] = []
    for i, sec in enumerate(tree.sections):
        if "front_matter" in sec["flags"]:
            continue
        ps, pe = sec["page_start"], sec["page_end"]
        pages = f"p. {ps}" if ps == pe else f"p. {ps}-{pe}"
        heading = heading_text(sec)
        lines.append(f"{markdown_hashes(sec)} {heading} ({pages})")
        per_section.append({"index": i, "level": sec["level"], "page_start": ps, "page_end": pe,
                            "body_tokens": toks(bodies[i]), "_heading": heading})
    outline_compact = "\n".join(lines) + ("\n" if lines else "")

    body = [s["body_tokens"] for s in per_section]
    nonempty = [t for t in body if t > 0]
    largest = max(per_section, key=lambda s: s["body_tokens"]) if per_section else None
    largest_heading = largest["_heading"][:TITLE_CHARS] if largest else None
    for s in per_section:
        s.pop("_heading")
    return {
        "pdf": pdf.name,
        "section_anything": __version__,
        "tiktoken_encoding": "cl100k_base",
        "mode": tree.mode,
        "pages": tree.pages,
        "sections_total": len(tree.sections),
        "sections_front_matter": len(tree.sections) - len(per_section),
        "sections": len(per_section),
        "sections_empty_body": len(body) - len(nonempty),
        "seconds_wall": round(wall, 2),
        "full_text_chars": len(tree.text),
        "full_text_tokens": toks(tree.text),
        "full_markdown_tokens": toks(tree.to_markdown(body=True)),
        "outline_compact_tokens": toks(outline_compact),
        "outline_mcp_tokens": toks(compact_outline(tree.sections, tree.mode, tree.pages)),
        "outline_cli_tokens": toks(tree.to_markdown()),
        "outline_mcp_json_tokens": toks(json.dumps(tree.to_dict(), ensure_ascii=False)),
        "section_median_tokens": int(statistics.median(body)) if body else None,
        "section_median_nonempty_tokens": int(statistics.median(nonempty)) if nonempty else None,
        "section_max_tokens": largest["body_tokens"] if largest else None,
        "section_max_heading": largest_heading,
        "section_max_pages": f"{largest['page_start']}-{largest['page_end']}" if largest else None,
        "per_section": per_section,
    }


def load_documents(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def cmd_run(args: argparse.Namespace) -> int:
    docs = load_documents(args.documents)
    if args.id:
        unknown = set(args.id) - {d["id"] for d in docs}
        if unknown:
            sys.exit(f"unknown id(s): {', '.join(sorted(unknown))}")
        docs = [d for d in docs if d["id"] in args.id]
    out = args.results / "json"
    out.mkdir(parents=True, exist_ok=True)
    for d in docs:
        pdf = args.docs_dir / f"{d['id']}.pdf"
        if not pdf.is_file():
            print(f"{d['id']}: missing {pdf} (run fetch.py first)", file=sys.stderr)
            return 1
        rec = measure(pdf)
        rec = {"id": d["id"], **rec}
        (out / f"{d['id']}.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(json.dumps({k: v for k, v in rec.items() if k != "per_section"}, ensure_ascii=False), flush=True)
    return 0


def ratio(num: int, den: int) -> float:
    return round(num / den, 1)


def cmd_summarise(args: argparse.Namespace) -> int:
    docs = load_documents(args.documents)
    rows = []
    for d in docs:
        p = args.results / "json" / f"{d['id']}.json"
        if not p.is_file():
            rows.append({"id": d["id"], "status": "not run"})
            continue
        r = json.loads(p.read_text(encoding="utf-8"))
        r.pop("per_section", None)
        r.update(id=d["id"], dataset=d["dataset"], doc_type=d["doc_type"], status="ok")
        med, big, full = r["section_median_tokens"], r["section_max_tokens"], r["full_text_tokens"]
        has = r["sections"] > 0
        r["outline_pct_of_full"] = round(100 * r["outline_compact_tokens"] / full, 1) if has else None
        r["ratio_median"] = ratio(full, r["outline_compact_tokens"] + med) if has else None
        r["ratio_largest"] = ratio(full, r["outline_compact_tokens"] + big) if has else None
        r["ratio_mcp_outline_median"] = ratio(full, r["outline_mcp_tokens"] + med) if has else None
        r["ratio_mcp_json_median"] = ratio(full, r["outline_mcp_json_tokens"] + med) if has else None
        rows.append(r)

    cols = ["id", "status", "dataset", "doc_type", "section_anything", "pages", "sections", "sections_empty_body",
            "seconds_wall", "full_text_tokens", "full_markdown_tokens", "outline_compact_tokens", "outline_mcp_tokens",
            "outline_cli_tokens", "outline_mcp_json_tokens", "outline_pct_of_full", "section_median_tokens",
            "section_median_nonempty_tokens", "section_max_tokens", "section_max_heading", "section_max_pages",
            "ratio_median", "ratio_largest", "ratio_mcp_outline_median", "ratio_mcp_json_median"]
    with (args.results / "results.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)

    n = lambda v: "-" if v is None else f"{v:,}"  # noqa: E731
    x = lambda v: "-" if v is None else f"{v}x"  # noqa: E731
    ran = [r for r in rows if r["status"] == "ok"]
    used = [r for r in ran if r["sections"] > 0]
    versions = sorted({r["section_anything"] for r in ran})
    md = [f"# Results: section-anything {', '.join(versions)}, Free mode, cl100k_base tokens", "",
          "| Document | Type | Pages | Sections | Free s | Full text tok | Outline tok (compact / MCP outline_pdf / CLI / MCP section_pdf JSON) "
          "| Median section tok | Largest section tok | Full / (outline + median) | Full / (outline + largest) |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        if r["status"] != "ok":
            md.append(f"| {r['id']} | | | not run | | | | | | | |")
            continue
        md.append(f"| {r['id']} | {r['doc_type']} | {r['pages']} | {r['sections']} | {r['seconds_wall']} | "
                  f"{n(r['full_text_tokens'])} | {n(r['outline_compact_tokens'])} / {n(r['outline_mcp_tokens'])} / "
                  f"{n(r['outline_cli_tokens'])} / {n(r['outline_mcp_json_tokens'])} | {n(r['section_median_tokens'])} | "
                  f"{n(r['section_max_tokens'])} | {x(r['ratio_median'])} | {x(r['ratio_largest'])} |")

    def stat(key: str) -> tuple:
        vals = [r[key] for r in used if r.get(key) is not None]
        return (statistics.median(vals), min(vals), max(vals)) if vals else (None, None, None)

    md += ["", f"Documents run: {len(ran)} of {len(rows)}. Documents with an outline (at least one section): {len(used)}.",
           "Medians (min, max) over the documents with an outline:", "",
           "| Quantity | Median | Min | Max |", "|---|---|---|---|"]
    for key in ["pages", "sections", "seconds_wall", "full_text_tokens", "full_markdown_tokens", "outline_compact_tokens",
                "outline_mcp_tokens", "outline_cli_tokens", "outline_mcp_json_tokens", "outline_pct_of_full",
                "section_median_tokens", "section_median_nonempty_tokens", "section_max_tokens", "ratio_median",
                "ratio_largest", "ratio_mcp_outline_median", "ratio_mcp_json_median"]:
        med, lo, hi = stat(key)
        md.append(f"| {key} | {med} | {lo} | {hi} |")
    ten = [r for r in used if r["ratio_median"] >= 10]
    md += ["", f"ratio_median >= 10x: {len(ten)} of {len(used)}",
           f"outline_compact_tokens <= 1,000: {sum(r['outline_compact_tokens'] <= 1000 for r in used)} of {len(used)}; "
           f"<= 2,000: {sum(r['outline_compact_tokens'] <= 2000 for r in used)} of {len(used)}"]
    few = [f"{r['id']} ({r['sections']})" for r in ran if r["sections"] <= 5]
    md.append(f"documents with 5 sections or fewer: {', '.join(few) if few else 'none'}")
    text = "\n".join(md) + "\n"
    (args.results / "summary.md").write_text(text, encoding="utf-8")
    print(text)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Outline-first token budget of Section Anything Free mode.")
    ap.add_argument("--documents", type=Path, default=HERE / "documents.tsv")
    ap.add_argument("--results", type=Path, default=HERE / "results")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="measure documents, one JSON record each")
    r.add_argument("docs_dir", type=Path, help="folder holding <id>.pdf files (from fetch.py)")
    r.add_argument("--id", action="append", help="only this document (repeatable)")
    sub.add_parser("summarise", help="write results.csv and summary.md from the JSON records")
    args = ap.parse_args(argv)
    return cmd_run(args) if args.cmd == "run" else cmd_summarise(args)


if __name__ == "__main__":
    sys.exit(main())
