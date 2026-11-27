"""Download the benchmark's PDFs into a folder you choose and check each one's SHA-256.

    python -I fetch.py DOCS_DIR            # download what is missing, then verify all
    python -I fetch.py DOCS_DIR --verify   # only verify what is already there, download nothing

Each file is saved as DOCS_DIR/<id>.pdf (ids from documents.tsv). Files already present with the
right SHA-256 are not downloaded again. Standard library only; no login, no token.

- DocBench PDFs: anonymous download from DocBench's public Google Drive folder, by file id.
- LongDocURL PDFs: the public Hugging Face dataset dengchao/LongDocURL ships its PDFs in one
  2.6 GB `pdf_files.tar.gz`. This script streams it and stops as soon as every listed file has
  been found (all of them are in the first 380 MB or so). Nothing else from the archive is kept.

The PDFs are third-party documents: treat them as untrusted data. Keep DOCS_DIR apart from code and
run Python with -I (as above). Files are written only by name from documents.tsv; archive paths are
never used as file paths.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
DRIVE_URL = "https://drive.google.com/uc?export=download&id={id}"
# Pinned to the dataset revision the hashes in documents.tsv were taken from.
LONGDOCURL_URL = ("https://huggingface.co/datasets/dengchao/LongDocURL/resolve/"
                  "5c96dbe9055f0382f207228d0f84b77206b6bcb6/pdf_files.tar.gz")
USER_AGENT = "Mozilla/5.0 (section-anything benchmark fetch)"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def load_documents(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def ok(dest: Path, doc: dict[str, str]) -> bool:
    return dest.is_file() and sha256(dest) == doc["sha256"]


def open_url(url: str, use_curl: bool):
    """A readable stream for `url`. curl helps where Python's certificate store is not the system's."""
    if use_curl:
        proc = subprocess.Popen(["curl", "-sSL", "--fail", "-A", USER_AGENT, url], stdout=subprocess.PIPE)
        return proc.stdout, proc
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    return urllib.request.urlopen(req, timeout=120), None  # noqa: S310 - fixed https URLs


def fetch_drive(doc: dict[str, str], dest: Path, use_curl: bool) -> None:
    file_id = doc["obtain"].removeprefix("drive:")
    stream, proc = open_url(DRIVE_URL.format(id=file_id), use_curl)
    data = stream.read()
    stream.close()
    if proc is not None and proc.wait() != 0:
        raise RuntimeError(f"curl failed for {doc['id']}")
    if not data.startswith(b"%PDF"):
        raise RuntimeError(f"{doc['id']}: the download is not a PDF ({len(data)} bytes)")
    tmp = dest.with_suffix(".part")
    tmp.write_bytes(data)
    tmp.replace(dest)


def fetch_longdocurl(docs: list[dict[str, str]], out: Path, use_curl: bool) -> None:
    wanted = {d["obtain"].removeprefix("tar:"): d for d in docs}
    print(f"streaming {LONGDOCURL_URL} until {len(wanted)} files are found", flush=True)
    stream, proc = open_url(LONGDOCURL_URL, use_curl)
    seen = 0
    try:
        with tarfile.open(fileobj=stream, mode="r|gz") as tar:
            for member in tar:
                seen += 1
                name = member.name.rsplit("/", 1)[-1]
                if not member.isfile() or name not in wanted:
                    continue
                doc = wanted.pop(name)
                dest = out / f"{doc['id']}.pdf"
                tmp = dest.with_suffix(".part")
                src = tar.extractfile(member)
                with tmp.open("wb") as f:
                    shutil.copyfileobj(src, f)
                tmp.replace(dest)
                print(f"  {doc['id']}: found after {seen} archive entries", flush=True)
                if not wanted:
                    break
    finally:
        stream.close()
        if proc is not None:
            proc.terminate()
            proc.wait()
    if wanted:
        raise RuntimeError(f"not found in the archive: {', '.join(sorted(wanted))}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("docs_dir", type=Path, help="folder for the PDFs (created if missing)")
    ap.add_argument("--documents", type=Path, default=HERE / "documents.tsv")
    ap.add_argument("--verify", action="store_true", help="only check files already there; download nothing")
    ap.add_argument("--curl", action="store_true", help="download with curl instead of urllib")
    args = ap.parse_args(argv)

    docs = load_documents(args.documents)
    out = args.docs_dir
    out.mkdir(parents=True, exist_ok=True)

    if not args.verify:
        missing = [d for d in docs if not ok(out / f"{d['id']}.pdf", d)]
        for d in missing:
            if d["obtain"].startswith("drive:"):
                print(f"{d['id']}: downloading from Google Drive", flush=True)
                fetch_drive(d, out / f"{d['id']}.pdf", args.curl)
        tar_docs = [d for d in missing if d["obtain"].startswith("tar:")]
        if tar_docs:
            fetch_longdocurl(tar_docs, out, args.curl)

    bad = 0
    for d in docs:
        p = out / f"{d['id']}.pdf"
        if not p.is_file():
            status = "MISSING"
        elif sha256(p) != d["sha256"]:
            status = "SHA-256 MISMATCH"
        else:
            status = "ok"
        bad += status != "ok"
        print(f"{d['id']}\t{status}")
    print(f"{len(docs) - bad} of {len(docs)} files verified")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
