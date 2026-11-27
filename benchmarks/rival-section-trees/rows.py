"""Build or check rows/<doc>.json from the PDFs: Section Anything's text extraction (extractor version 7, the same
in 0.1.10 and 0.1.12) and the printed rows the answer keys are anchored to. No text is written, only numbers.

    python rows.py --pdfs PDF_DIR            # check the committed rows/ against your own extraction
    python rows.py --pdfs PDF_DIR --write    # (re)write rows/

Needs `section-anything==0.1.12` (requirements/section-anything.txt). One document at a time.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # this folder, also under python -I
import common as C  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pdfs", type=Path, required=True, help="folder with <doc id>.pdf (from fetch.py)")
    ap.add_argument("--rows", type=Path, default=C.HERE / "rows")
    ap.add_argument("--write", action="store_true", help="write the rows files instead of checking them")
    ap.add_argument("--docs", nargs="*", help="only these document ids")
    a = ap.parse_args()
    from section_anything.isolate import extract_pdf

    bad = 0
    for d in C.documents():
        if a.docs and d["id"] not in a.docs:
            continue
        ext = extract_pdf(a.pdfs / f"{d['id']}.pdf")
        rec = C.rows_record(ext)
        p = a.rows / f"{d['id']}.json"
        if a.write:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(rec, separators=(",", ":")) + "\n")
            print(d["id"], "written", len(rec["line_starts"]), "lines", len(rec["row_page"]), "rows")
        else:
            same = json.loads(p.read_text()) == rec
            bad += not same
            print(d["id"], "same" if same else "DIFFERENT", len(rec["line_starts"]), "lines")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
