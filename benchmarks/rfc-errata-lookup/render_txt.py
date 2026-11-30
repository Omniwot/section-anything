"""F225 family 1b: render an official RFC .txt to PDF without changing its text.

usage: python -I render_txt.py <in.txt> <out.pdf>      (env sa-rfc-errata, reportlab 5.1.2)

The method, fixed before any tree was built or any lookup ran:
- Bytes are decoded as UTF-8 (Latin-1 if that fails); CR LF and lone CR line ends become LF.
- The RFC's own pages are kept: every form feed (\f) ends a PDF page. Text before a form feed on its line stays on the
  current page, text after it starts the next page; a line that holds only a form feed adds no line. A page longer
  than 66 lines (only in files without regular form feeds) continues on a new PDF page after line 66.
- Each line is drawn as it is, leading spaces included, in the base-14 Courier font (not embedded) at 10 pt on a US
  Letter page, 11 pt from one baseline to the next, first baseline 750 pt from the bottom, left edge 54 pt. Tabs are
  expanded to 8-column stops (a layout step; the count is printed). Empty lines are not drawn but keep their place.
- reportlab's invariant mode makes the output byte-identical for the same input and reportlab version (no time stamp,
  fixed document id).
Nothing is added, removed, reordered or reworded: page headers, footers and blank lines stay where the .txt has them.
"""
import sys

FONT, SIZE, LEADING, TOP, LEFT, MAX_LINES = "Courier", 10, 11, 750, 54, 66


def pages_of(text: str) -> list[list[str]]:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    pages, cur = [], []
    for line in lines:
        parts = line.split("\f")
        for k, part in enumerate(parts):
            if k > 0:  # a form feed closes the page
                pages.append(cur)
                cur = []
            if part != "" or len(parts) == 1:
                cur.append(part)
    pages.append(cur)
    while len(pages) > 1 and all(line == "" for line in pages[-1]):  # nothing after a final form feed
        pages.pop()
    out = []
    for p in pages:
        for i in range(0, max(1, len(p)), MAX_LINES):
            out.append(p[i:i + MAX_LINES])
    return out


def render(src: str, dst: str) -> dict:
    from reportlab import Version as RL_VERSION  # imported here so that pages_of can be used without reportlab
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas

    raw = open(src, "rb").read()
    try:
        text, enc = raw.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        text, enc = raw.decode("latin-1"), "latin-1"
    tabs = text.count("\t")
    non_ascii = sum(1 for ch in text if ord(ch) > 126)
    pages = pages_of(text.expandtabs(8))
    c = canvas.Canvas(dst, pagesize=letter, invariant=1)
    longest = 0
    for p in pages:
        c.setFont(FONT, SIZE)
        for k, line in enumerate(p):
            longest = max(longest, len(line))
            if line.strip():
                c.drawString(LEFT, TOP - k * LEADING, line)
        c.showPage()
    c.save()
    return {"pages": len(pages), "encoding": enc, "tabs": tabs, "non_ascii_chars": non_ascii, "longest_line": longest,
            "reportlab": RL_VERSION}


if __name__ == "__main__":
    info = render(sys.argv[1], sys.argv[2])
    print(" ".join(f"{k}={v}" for k, v in info.items()))
