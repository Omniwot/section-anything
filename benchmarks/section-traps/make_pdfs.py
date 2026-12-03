"""Write the eight trap PDFs and their answer key (gold.json).

    python make_pdfs.py           # rewrite pdfs/*.pdf and gold.json beside this script
    python make_pdfs.py --check   # write to a temporary folder and compare with the files kept here

Needs reportlab (see requirements.txt); nothing else in this folder does. The output has no dates and no random
ids, so the same reportlab version writes the same bytes every time.

Every file is the same made-up four-page pump manual with 11 numbered sections on three levels. Page: US Letter,
612 x 792 pt. Body 10 pt Helvetica; headings in bold at 16, 12 and 10 pt. No bookmarks, no contents page.

A page is a list of items, top to bottom:
    ("h1" | "h2" | "h3", text)   a heading
    ("p", n)                     n lines of body text
    ("fig", caption)             a drawn box with the caption under it (bold 11 pt)
    ("tab", caption)             a caption (bold 11 pt) over three rows of plain cells
    ("strand", kind, text)       body lines down to the bottom margin, then the heading as the page's last line

Answer key: one row per section with its title, level, parent path, first page and last page. The page span is the
section's own text: its heading up to the line before the next heading of any level. The spans are written by hand
below and checked against where the generator drew each heading and each body line.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas

HERE = Path(__file__).resolve().parent
W, H = 612, 792
LEFT, RIGHT, TOP = 72, 540, 86
SIZES = {"h1": 16, "h2": 12, "h3": 10}
BODY, LEAD = 10, 14
PLAIN, BOLD = "Helvetica", "Helvetica-Bold"

SENTENCES = [
    "The P-40 is a single stage centrifugal pump built for clean water at moderate pressure.",
    "Keep the area around the motor free of dust so that the cooling fins can shed heat.",
    "Check that the coupling guard is fitted before the pump is started after any work.",
    "A slow drip from the gland is normal and keeps the packing cool during long runs.",
    "Record the bearing temperature on the log sheet at the end of every shift.",
    "Use only the grease grade printed on the plate next to each grease point.",
    "Close the suction valve and let the casing drain before any cover is removed.",
    "Turn the shaft by hand after assembly to make sure that nothing rubs or binds.",
    "A drop in flow usually points to a blocked strainer or to air drawn in at the inlet.",
    "Worn bearings give a steady rumble that grows louder as the pump comes up to speed.",
]


def wrap_lines(n: int, seed: int) -> list[str]:
    """n lines of body text, each cut to the text width."""
    words = " ".join(SENTENCES[(seed + k) % len(SENTENCES)] for k in range(3 * n + 3)).split()
    lines: list[str] = []
    cur = ""
    for w in words:
        t = (cur + " " + w).strip()
        if stringWidth(t, PLAIN, BODY) > RIGHT - LEFT:
            lines.append(cur)
            cur = w
            if len(lines) == n:
                break
        else:
            cur = t
    lines[-1] = lines[-1].rstrip(",") + ("" if lines[-1].endswith(".") else ".")
    return lines


def build(path: Path, pages: list[list[tuple]], header: tuple | None = None, footer: bool = False,
          bottom: int = 72) -> dict[str, tuple[int, int]]:
    """Write one PDF. header: None, ("plain", text) or ("bold", [text per page]). Heights are measured from the top
    of the page, as in the layout notes above. Returns the pages each section's own text was drawn on."""
    pdf = Canvas(str(path), pagesize=(W, H), invariant=1, pageCompression=0)
    pdf.setTitle("Section trap set")
    drawn: dict[str, list[int]] = {}
    current: str | None = None

    def text(x: float, y: float, s: str, font: str, size: float, pno: int, own: bool = True) -> None:
        pdf.setFont(font, size)
        pdf.drawString(x, H - y, s)
        if own and current is not None:
            drawn[current].append(pno)

    def heading(kind: str, title: str, y: float, pno: int) -> None:
        nonlocal current
        assert title not in drawn, title
        current = title
        drawn[title] = []
        text(LEFT, y, title, BOLD, SIZES[kind], pno)

    seed = 0
    for pno, items in enumerate(pages, start=1):
        if header:
            if header[0] == "plain":
                text(LEFT, 54, header[1], PLAIN, 8, pno, own=False)
            else:
                text(LEFT, 54, header[1][pno - 1], BOLD, 11, pno, own=False)
        if footer:
            text(290, H - 40, f"Page {pno}", PLAIN, 8, pno, own=False)
        y = TOP
        for it in items:
            kind = it[0]
            if kind in SIZES:
                size = SIZES[kind]
                y += 10 if y > TOP else 0
                y += size
                heading(kind, it[1], y, pno)
                y += 8
            elif kind == "p":
                for ln in wrap_lines(it[1], seed):
                    y += LEAD
                    text(LEFT, y, ln, PLAIN, BODY, pno)
                seed += 3
                y += 6
            elif kind == "fig":
                y += 8
                pdf.setLineWidth(0.8)
                pdf.rect(LEFT + 60, H - (y + 70), 240, 70)
                y += 70 + 16
                text(LEFT, y, it[1], BOLD, 11, pno)
                y += 8
            elif kind == "tab":
                y += 8 + 11
                text(LEFT, y, it[1], BOLD, 11, pno)
                y += 6
                rows = [("Part", "Thread", "Setting"), ("Casing bolt", "M12", "70 N m"), ("Gland nut", "M10", "25 N m")]
                for r in rows:
                    y += LEAD
                    for c, cell in enumerate(r):
                        text(LEFT + 150 * c, y, cell, PLAIN, BODY, pno)
                y += 8
            elif kind == "strand":
                size = SIZES[it[1]]
                base = H - bottom  # baseline of the page's last line
                n = int((base - size - 14 - y) // LEAD)
                for ln in wrap_lines(n, seed):
                    y += LEAD
                    text(LEFT, y, ln, PLAIN, BODY, pno)
                seed += 3
                heading(it[1], it[2], base, pno)
                y = base
            assert y <= H - bottom + 0.1, (path.name, pno, y)
        pdf.showPage()
    pdf.save()
    return {title: (min(p), max(p)) for title, p in drawn.items()}


# Headings (the same in every file).
OV, S, N = "1 Overview", "1.1 Scope", "1.2 Safety notes"
M, D, L, G, R = "2 Routine maintenance", "2.1 Daily checks", "2.2 Lubrication", "2.2.1 Grease points", "2.3 Seal replacement"
T, F, V = "3 Troubleshooting", "3.1 Low flow", "3.2 Noise and vibration"
FIG, TAB = "Figure 1: Pump assembly", "Table 2.3 Torque settings"
FIG_OTHER, TAB_OTHER = "Diagram 1: Pump assembly", "Photo 2: Gland nut positions"

TREE = [(OV, 1, []), (S, 2, [OV]), (N, 2, [OV]), (M, 1, []), (D, 2, [M]), (L, 2, [M]), (G, 3, [M, L]), (R, 2, [M]),
        (T, 1, []), (F, 2, [T]), (V, 2, [T])]


def gold(spans: dict[str, tuple[int, int]]) -> list[dict]:
    """spans: {title: (first page, last page)} -> answer-key rows with level and parent path."""
    return [{"title": t, "level": lv, "parent_path": pp, "page_start": spans[t][0], "page_end": spans[t][1]}
            for t, lv, pp in TREE]


def plain_pages(fig: bool = False, tab: bool = False, other: bool = False) -> list[list[tuple]]:
    """Four pages, no stranded heading. 1.2 ends on page 1 and chapter 2 opens page 2; 2.2 runs from page 2 onto
    page 3; chapter 3 opens page 4."""
    p1 = [("h1", OV), ("p", 4), ("h2", S), ("p", 6)] + ([("fig", FIG)] if fig else []) + [("p", 5), ("h2", N), ("p", 9)]
    p2 = [("h1", M), ("p", 5), ("h2", D), ("p", 14), ("h2", L), ("p", 14)]
    p3 = [("p", 8), ("h3", G), ("p", 9), ("h2", R), ("p", 7)] + ([("tab", TAB)] if tab else []) + [("p", 5)]
    p4 = [("h1", T), ("p", 5), ("h2", F), ("p", 12), ("h2", V), ("p", 12)]
    if other:  # the same two places, with caption labels other than "Figure" and "Table", each under a drawn box
        p1 = [("h1", OV), ("p", 4), ("h2", S), ("p", 6), ("fig", FIG_OTHER), ("p", 5), ("h2", N), ("p", 9)]
        p3 = [("p", 8), ("h3", G), ("p", 9), ("h2", R), ("p", 7), ("fig", TAB_OTHER), ("p", 5)]
    return [p1, p2, p3, p4]


PLAIN_SPANS = {OV: (1, 1), S: (1, 1), N: (1, 1), M: (2, 2), D: (2, 2), L: (2, 3), G: (3, 3), R: (3, 3),
               T: (4, 4), F: (4, 4), V: (4, 4)}


def stranded_pages(fig: bool = False, tab: bool = False) -> list[list[tuple]]:
    """Two stranded headings: "1.2 Safety notes" (12 pt) is the last line of page 1 and "2.2.1 Grease points"
    (10 pt) the last line of page 2; each one's body starts on the next page."""
    p1 = [("h1", OV), ("p", 4), ("h2", S), ("p", 6)] + ([("fig", FIG)] if fig else []) + [("strand", "h2", N)]
    p2 = [("p", 7), ("h1", M), ("p", 5), ("h2", D), ("p", 9), ("h2", L), ("p", 4), ("strand", "h3", G)]
    p3 = [("p", 12), ("h2", R), ("p", 9)] + ([("tab", TAB)] if tab else []) + [("p", 5)]
    p4 = [("h1", T), ("p", 5), ("h2", F), ("p", 12), ("h2", V), ("p", 12)]
    return [p1, p2, p3, p4]


STRANDED_SPANS = {OV: (1, 1), S: (1, 1), N: (1, 2), M: (2, 2), D: (2, 2), L: (2, 2), G: (2, 3), R: (3, 3),
                  T: (4, 4), F: (4, 4), V: (4, 4)}

CHAPTER_HEADS = [OV, M, M, T]  # the running header of each page: its chapter's title

FILES = {
    "01_control": dict(pages=plain_pages(), spans=PLAIN_SPANS, trap="none"),
    "02_header_plain": dict(pages=plain_pages(), spans=PLAIN_SPANS, header=("plain", "P-40 Pump Maintenance Manual"),
                            footer=True, trap='plain 8 pt running header on every page, "Page n" footer'),
    "03_header_bold": dict(pages=plain_pages(), spans=PLAIN_SPANS, header=("bold", CHAPTER_HEADS), footer=True,
                           trap='running header that repeats the chapter title in bold 11 pt, "Page n" footer'),
    "04_captions": dict(pages=plain_pages(fig=True, tab=True), spans=PLAIN_SPANS,
                        trap='bold 11 pt captions "Figure 1: Pump assembly" and "Table 2.3 Torque settings"'),
    "05_stranded": dict(pages=stranded_pages(), spans=STRANDED_SPANS,
                        trap="a heading as the last line of pages 1 and 2, 72 pt bottom margin"),
    "06_stranded_low": dict(pages=stranded_pages(), spans=STRANDED_SPANS, bottom=36,
                            trap="as 05 with a 36 pt bottom margin (the headings sit in the bottom 6% of the page)"),
    "07_all_three": dict(pages=stranded_pages(fig=True, tab=True), spans=STRANDED_SPANS,
                         header=("bold", CHAPTER_HEADS), footer=True,
                         trap="bold chapter running header, Figure and Table captions, stranded headings (72 pt margin)"),
    "08_captions_other_labels": dict(pages=plain_pages(other=True), spans=PLAIN_SPANS,
                                     trap='bold 11 pt captions "Diagram 1: Pump assembly" and "Photo 2: Gland nut '
                                          'positions"'),
}


def write(out: Path) -> None:
    (out / "pdfs").mkdir(parents=True, exist_ok=True)
    key = {}
    for name, f in FILES.items():
        drawn = build(out / "pdfs" / f"{name}.pdf", f["pages"], header=f.get("header"), footer=f.get("footer", False),
                      bottom=f.get("bottom", 72))
        assert drawn == f["spans"], (name, drawn, f["spans"])  # the hand-written spans are where the text was drawn
        key[name] = {"trap": f["trap"], "pages": len(f["pages"]), "gold": gold(f["spans"])}
    (out / "gold.json").write_text(json.dumps(key, indent=1) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--check", action="store_true", help="compare a fresh build with the files kept in this folder")
    args = ap.parse_args()
    if not args.check:
        write(HERE)
        print(f"wrote {len(FILES)} PDFs and gold.json to {HERE}")
        return 0
    with tempfile.TemporaryDirectory() as tmp:
        write(Path(tmp))
        names = ["gold.json"] + [f"pdfs/{n}.pdf" for n in FILES]
        changed = [n for n in names if not (HERE / n).is_file() or (HERE / n).read_bytes() != (Path(tmp) / n).read_bytes()]
    print("differs: " + ", ".join(changed) if changed else f"all {len(names)} files match")
    return 1 if changed else 0


if __name__ == "__main__":
    sys.exit(main())
