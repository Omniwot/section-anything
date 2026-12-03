"""Run Free mode (no model, no API key) on the trap PDFs and score each one against gold.json.

    python score.py                         # print the table
    python score.py --out results/x.json    # also save every row and every false section
    python score.py --label "main at 1a2b3c4" --out results/x.json    # name the code when it is not a release

Uses the installed `section-anything`. The scorer is `section_anything.evaluate.score_sections`; a release that
does not have it yet (0.1.15 and earlier) is scored with the copy in this repository, loaded from its file.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path

import section_anything

HERE = Path(__file__).resolve().parent
ORDER = ["01_control", "02_header_plain", "03_header_bold", "04_captions", "08_captions_other_labels", "05_stranded",
         "06_stranded_low", "07_all_three"]


def scorer():
    try:
        from section_anything.evaluate import score_sections
    except ImportError:
        path = HERE.parents[1] / "packages" / "section-anything" / "src" / "section_anything" / "evaluate.py"
        spec = importlib.util.spec_from_file_location("_trap_set_evaluate", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        score_sections = module.score_sections
    return score_sections


def run(label: str | None = None) -> dict:
    score_sections = scorer()
    key = json.loads((HERE / "gold.json").read_text(encoding="utf-8"))
    files = {}
    for name in ORDER:
        tree = section_anything.section(HERE / "pdfs" / f"{name}.pdf", mode="free")
        files[name] = {"trap": key[name]["trap"], **score_sections(key[name]["gold"], tree.sections)}
    return {"section_anything": label or section_anything.__version__, "mode": "free", "files": files}


def table(result: dict) -> str:
    rows = ["| PDF | Gold sections | Found | Parent path right | Page span right | False sections |",
            "|---|---|---|---|---|---|"]
    for name, r in result["files"].items():
        rows.append(f"| {name} | {r['gold_sections']} | {r['found']} | {r['parent_path_right']} | "
                    f"{r['page_span_right']} | {len(r['false_sections'])} |")
    return "\n".join(rows)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--out", type=Path, help="write the full result as JSON to this file")
    ap.add_argument("--label", help="what to call the code scored, when it is not the release its version names")
    args = ap.parse_args()
    result = run(args.label)
    print(f"section-anything {result['section_anything']} ({Path(section_anything.__file__).parent}), mode free")
    print(table(result))
    for name, r in result["files"].items():
        for row in r["sections"]:
            if not (row["found"] and row["parent_path_right"] and row["page_span_right"]):
                print(f"  {name}: {row['title']!r} gold not met, predicted {row['predicted']}")
        for f in r["false_sections"]:
            print(f"  {name}: false section {f['title']!r} (level {f['level']}, pages {f['page_start']}-{f['page_end']})")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
