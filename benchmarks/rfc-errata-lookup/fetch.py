"""Download the benchmark's RFCs from rfc-editor.org, check each file's SHA-256 against documents.tsv, and render the
family-1b PDFs from the official .txt with render_txt.py (the rendered PDF's SHA-256 is checked too).

    python fetch.py RFC_DIR                 # all 641 RFCs (884 downloads, about 30 minutes at one request per 1.5 s)
    python fetch.py RFC_DIR --rfcs 9110 793 # only these

Needs reportlab 5.1.2 for the rendering (requirements/render-and-haiku-arms.txt). No login and no token; one request
at a time.
RFC_DIR gets txt/rfcN.txt, pdf/rfcN.pdf (family 1a, official) and render/rfcN.pdf (family 1b, rendered). A download
whose hash differs is kept as <name>.mismatch and reported: scores on a changed file would not be comparable (RFCs do
not change once published, so a mismatch most likely means a damaged download). The RFCs are not stored in this
repository; they keep the IETF Trust's licence (documents.tsv)."""
from __future__ import annotations

import argparse
import hashlib
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))  # render_txt.py, also under python -I
UA = "Mozilla/5.0 (benchmark fetch script; section-anything rfc-errata-lookup)"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def documents():
    lines = (HERE / "documents.tsv").read_text(encoding="utf-8").splitlines()
    head = lines[0].split("\t")
    return [dict(zip(head, line.split("\t"))) for line in lines[1:] if line.strip()]


def get(url: str, dest: Path) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=180) as r, open(dest, "wb") as f:
        f.write(r.read())


def fetch_one(url: str, dest: Path, want: str, bad: list) -> bool:
    if dest.exists() and sha256(dest) == want:
        return False
    get(url, dest)
    if sha256(dest) != want:
        dest.rename(dest.with_name(dest.name + ".mismatch"))
        bad.append(str(dest))
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dest", type=Path)
    ap.add_argument("--rfcs", nargs="*", type=int)
    a = ap.parse_args()
    for sub in ("txt", "pdf", "render"):
        (a.dest / sub).mkdir(parents=True, exist_ok=True)
    import render_txt
    bad = []
    for d in documents():
        rfc = int(d["rfc"])
        if a.rfcs and rfc not in a.rfcs:
            continue
        txt = a.dest / "txt" / f"rfc{rfc}.txt"
        if fetch_one(d["txt_url"], txt, d["txt_sha256"], bad):
            time.sleep(1.5)
        if d["family"] == "1a":
            if fetch_one(d["pdf_url"], a.dest / "pdf" / f"rfc{rfc}.pdf", d["pdf_sha256"], bad):
                time.sleep(1.5)
        elif txt.exists():
            out = a.dest / "render" / f"rfc{rfc}.pdf"
            render_txt.render(str(txt), str(out))
            if sha256(out) != d["pdf_sha256"]:
                bad.append(f"{out} (rendered; check reportlab {d.get('reportlab', '5.1.2')})")
        print(f"rfc{rfc} {d['family']} ok", flush=True)
    for b in bad:
        print("MISMATCH", b)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
