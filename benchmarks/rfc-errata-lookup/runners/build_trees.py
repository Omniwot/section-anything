"""Build Section Anything Free-mode trees (with text) for every RFC in documents.tsv.

    pip install section-anything==0.1.15rc1       # requirements/section-anything.txt (0.1.14 for runs/0.1.14/)
    python runners/build_trees.py RFC_DIR TREE_DIR

RFC_DIR is fetch.py's folder (pdf/ for family 1a, render/ for family 1b). Settings as in the published run:
section(pdf, mode="free", max_pages=2000, extract_timeout=900), to_dict(text=True); everything else at the defaults.
No model, no API key. Trees already built are skipped."""
import json, os, sys, time, hashlib
from pathlib import Path
HERE = Path(__file__).resolve().parent.parent
from section_anything import section
import importlib.metadata
rfc_dir, out = Path(sys.argv[1]), Path(sys.argv[2])
lines = (HERE / "documents.tsv").read_text(encoding="utf-8").splitlines()
head = lines[0].split("\t")
for line in lines[1:]:
    d = dict(zip(head, line.split("\t")))
    fam, rfc = d["family"], int(d["rfc"])
    pdf = rfc_dir / ("pdf" if fam == "1a" else "render") / f"rfc{rfc}.pdf"
    dst = out / fam / f"rfc{rfc}.json"
    if dst.exists():
        continue
    dst.parent.mkdir(parents=True, exist_ok=True)
    t = time.time()
    tree = section(str(pdf), mode="free", max_pages=2000, extract_timeout=900)
    j = tree.to_dict(text=True)
    j.update({"_rfc": rfc, "_family": fam, "_pdf_sha256": hashlib.sha256(pdf.read_bytes()).hexdigest(),
              "_lib": "section-anything " + importlib.metadata.version("section-anything")})
    dst.write_text(json.dumps(j))
    print(f"rfc{rfc} {fam}: {len(j['sections'])} sections, {time.time() - t:.1f}s", flush=True)
