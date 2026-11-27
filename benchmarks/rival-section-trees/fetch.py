"""Download the benchmark's PDFs from their publishers and check each one's SHA-256 against documents.tsv.

    python fetch.py PDF_DIR                  # all 40 documents
    python fetch.py PDF_DIR --docs std-rfc8747 gnu-rcs

No login and no token. A file already in PDF_DIR with the right hash is kept. A download whose hash differs is kept
as <id>.pdf.mismatch and reported: the publisher has changed the file, and scores on it would not be comparable.
arXiv serves the latest version of a paper; on a mismatch the script also tries versions v1 to v5.
The PDFs are not stored in this repository; each keeps its publisher's licence (documents.tsv).
"""
from __future__ import annotations

import argparse
import hashlib
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # this folder, also under python -I
import common as C  # noqa: E402

UA = "Mozilla/5.0 (benchmark fetch script; section-anything rival-section-trees)"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def download(url: str, dest: Path) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=120) as r, open(dest, "wb") as f:
        while True:
            block = r.read(1 << 20)
            if not block:
                break
            f.write(block)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dest", type=Path, help="folder to put <doc id>.pdf in (created if missing)")
    ap.add_argument("--docs", nargs="*", help="only these document ids")
    a = ap.parse_args()
    a.dest.mkdir(parents=True, exist_ok=True)
    bad = []
    for d in C.documents():
        if a.docs and d["id"] not in a.docs:
            continue
        out = a.dest / f"{d['id']}.pdf"
        if out.exists() and sha256(out) == d["sha256"]:
            print(d["id"], "ok (already there)")
            continue
        urls = [d["source_url"]]
        if "arxiv.org/pdf/" in d["source_url"]:
            urls += [f"{d['source_url']}v{n}" for n in range(1, 6)]
        tmp = out.with_suffix(".part")
        got = None
        for url in urls:
            try:
                download(url, tmp)
            except Exception as e:  # noqa: BLE001 - report and go on with the next document
                print(d["id"], "download failed:", url, type(e).__name__, e)
                continue
            finally:
                time.sleep(1)  # be gentle with the publishers
            if sha256(tmp) == d["sha256"]:
                tmp.replace(out)
                got = url
                break
        if got:
            print(d["id"], "ok", got)
        else:
            if tmp.exists():
                tmp.replace(out.with_suffix(".pdf.mismatch"))
            print(d["id"], "HASH MISMATCH or download failed")
            bad.append(d["id"])
    if bad:
        print(f"{len(bad)} document(s) not verified: {' '.join(bad)}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
