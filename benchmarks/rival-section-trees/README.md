# Model-free section trees: five open-source tools on 40 public documents

Several open-source libraries can build a section tree from a PDF on your own machine with no model and no API
key. This benchmark asks how complete and how correct those trees are, measured against answer keys that list each
document's real sections. It compares:

- **Section Anything** (this repository), Free mode
- **PageIndex** (Flash indexer, its model-free settings)
- **pdfstructx**
- **SectionMiner** (its heuristic-only mode)
- **node-chunker** (it reads PDF bookmarks)

on 40 public long documents in four families. Everything here can be rescored from the saved outputs with plain Python
and no PDFs, or rerun from the PDFs.

## Read this first: what this benchmark can and cannot tell you

These limits apply to every number below.

- **It is not a held-out test for Section Anything.** Section Anything's Free rules were developed on these four
  document families, and these 40 documents had been scored many times during that work. The other tools saw them
  for the first time. The 0.1.11 change to Free's levels was developed on the 10 theses in this set (see "Re-run on
  0.1.12").
- **The answer keys and the scorer are ours.** They count untitled numbered paragraphs as sections (for example the
  numbered paragraphs in the schedules of the UK public documents). Section Anything's Free mode was built to split
  those; the other tools were not.
- **PageIndex was not run as it ships.** Its default settings ask a model to expand long nodes and write summaries,
  which could raise its recall. Only its model-free layout tree was scored. Its purpose is retrieval, not a complete
  list of sections, and its `merge` setting drops nodes on purpose.
- **SectionMiner's heuristic mode is its fallback**, not its main product: its normal mode asks a model (an OpenAI
  key) to build the tree. It also needed dependency pins to import (see "Tools").
- **The adapter adds error for the other tools only.** They report a section's title and page, not its position, so
  each of their sections is placed on a printed row by its title. Section Anything's sections carry their position and
  need no adapter.
- **Four document types only** (UK public documents from legislation.gov.uk, IETF RFCs, arXiv PhD theses, GNU
  manuals), 10 documents each, one run per tool. Nothing here says how the tools compare on financial reports, papers,
  scans or slides. PageIndex's README names financial reports, technical manuals and textbooks among its targets;
  SectionMiner's target is academic papers.

## Pre-registration

The question, the tools and their settings, the documents, the metric, the adapter rule and the sensitivity analyses
were written down and hashed (SHA-256) on 11 Nov 2026 at 18:26, before any tool ran on the set. Two addenda followed
before the first score was computed (18:44):

1. 18:28. SectionMiner 0.1.16 as pip installed it that day did not import (`langchain-community` 0.4 dropped
   `ChatLiteLLM`, which it imports, so even the heuristic mode failed on the first two documents). It was run with the
   LangChain stack pinned below 1.0. Nothing else changed.
2. 18:30. The adapter was frozen after reading where it placed the other tools' titles on 7 documents, without
   reading any answer key or computing any score, as the pre-registration allowed. Changes: short titles (a bare
   "3.2.2") matched by their words; a title that runs over two rows placed on the first; a section whose title is not
   found on its page or the next or previous page is placed at the top of its page ("page_top") instead of being
   dropped. Sensitivity analyses were set at the same time (see "Adapter").

Smoke tests before the hash: PageIndex was run once on RFC 8747 (not scored) to see its output format, and Section
Anything was run and scored once on RFC 8747 to check the harness. The pre-registration files are kept by the
author; their content is summarised here.

## Documents

`documents.tsv`: 40 documents, the first 10 by id in each family of a larger keyed set. Columns: id, family, source
URL, pages, number of PDF bookmarks, SHA-256 of the PDF, licence. 4,097 pages in all. 28 of the 40 PDFs have bookmarks
(none from legislation.gov.uk).

| Family | Documents | Pages | With bookmarks |
|---|---|---|---|
| UK public documents (legislation.gov.uk, original versions) | 10 | 1,284 | 0 |
| IETF RFCs (rfc-editor.org) | 10 | 315 | 10 |
| arXiv PhD theses | 10 | 1,808 | 8 |
| GNU manuals (gnu.org) | 10 | 690 | 10 |

`fetch.py` downloads them and checks each hash. On 27 Nov 2026 all 40 downloads matched. The PDFs are not stored in
this repository.

## Tools

Each tool ran in its own virtualenv, with no API key in the environment and the network pointed at a dead proxy,
one document and one tool at a time. No tool used a model. The exact package versions are in `requirements/`
(pip freeze of each virtualenv on the day of the run).
These files record the exact versions each tool ran with so the published outputs can be reproduced; they are
not install advice. Some pinned packages have known security advisories, and the fixed versions conflict with those
tools' own requirements. The library, CI and the demo never install them.

| Arm | Tool and version | Settings |
|---|---|---|
| `sa-0.1.10-free-nobm` | Section Anything 0.1.10, Free | the PDF's text without its bookmarks |
| `sa-0.1.10-free-bm` | same | with the PDF's bookmarks (the library's default) |
| `pageindex-raw-nobm` | PageIndex 0.5.3, `page_index_flash` | `summary=False, optimize=False, use_embedded_toc=False` (every detected node) |
| `pageindex-merge-nobm` | same | `summary=False, optimize="merge", use_embedded_toc=False` (the deterministic half of its default refinement) |
| `pageindex-raw-bm`, `pageindex-merge-bm` | same | as above with `use_embedded_toc=True` (its default) |
| `pdfstructx` | pdfstructx 0.2.4 | `pdfstruct.parse(pdf)` defaults (H1-H6 tree) |
| `sectionminer-heur` | SectionMiner 0.1.16 | the three calls of its CLI's `extract --heuristic-only` (PyMuPDF backend) |
| `nodechunker-bm` | node-chunker 0.1.2 | `chunk_document_by_toc_to_text_nodes(pdf)` defaults (reads bookmarks only) |

pdfstructx and SectionMiner do not read bookmarks, so one run of each serves both conditions. node-chunker returns the
whole document as one node when a PDF has no bookmarks; that scores 0 sections. Not run: PageIndex's default
(`optimize="full"`, `summary=True`) and its "standard" mode, and SectionMiner's normal mode, which need a model;
docling-hierarchical-pdf, which needs Docling's neural layout model.

What the other tools do that this benchmark does not measure: PageIndex has node summaries, model-based tree
expansion, agentic retrieval and cloud OCR; pdfstructx extracts tables, images, captions and language; SectionMiner has
model-based consolidation and an OCR backend; node-chunker builds LlamaIndex nodes from HTML, Word, Markdown and
notebooks too.

Section Anything 0.1.10 ran on a saved copy of its own text extraction of each PDF; 0.1.12 (below) ran from the PDFs.
The two extractions are identical for all 40 documents (`rows_match` in the 0.1.12 outputs).

## Answer keys and scorer

`keys/<doc>.json` lists every **section** of a document, titled or not, as the publisher's structured source defines it:
the UK public documents from legislation.gov.uk's CLML XML (Parts, Chapters, cross-headings, sections, Schedules and
every numbered schedule paragraph, titled or not); RFCs from RFC XML v3 (every section and appendix, references,
Authors' Addresses); GNU manuals from the makeinfo HTML of the same Texinfo (sectioning and heading commands, and the
top-level numbered clauses of licence texts); theses from arXiv's LaTeXML HTML headings (part, chapter, section,
subsection, appendix, bibliography; run-in paragraph headings are optional). Each key section is anchored to the printed
rows of the PDF (its "start block": its first row through the last row of its printed heading). All 40 keys are complete
(at least 90% of their sections anchored); 5,433 sections are scored.

Not sections: subsections such as (1), (a); contents entries; running headers and footers; index entries; definition
lines in manuals; captions; and a second prediction on a section already taken. Optional, neither rewarded nor
penalised: front matter (Abstract, Status of This Memo, ...), the document title, the contents title, run-in
paragraph headings in theses.

`score.py` (strict scorer, standard library only):

- A predicted section's start is the extraction line that holds its character offset, and that line's printed row
  (`rows/<doc>.json` holds the line offsets and rows; no text).
- It matches a key section when that row is inside the key section's start block. Matching is one to one, nearest
  row first, then document order.
- Left out on both sides: predictions Section Anything itself flags as front matter, predictions matched to optional
  key items, and unmatched predictions that start in the front-matter zone or on a contents-title line. Every other
  unmatched prediction is a false section.
- Per document: precision, recall, F1. **Level agreement**: over matched pairs whose key parent is none or also
  matched, the share whose predicted parent (the nearest earlier prediction of a lower level that is itself matched)
  is matched to the key parent. It is computed over matched sections only, so a tool that matches fewer sections is
  judged on fewer.
- Means over documents; a document with no output scores 0. Paired differences (tool minus Section Anything Free in
  the same condition) with a bootstrap over documents (10,000 draws, seed 7), 95% interval, and counts of documents
  where the tool is higher / the same / lower.

## Adapter

The other tools give a title and a page. `adapt.py` puts each of their sections on a printed row of that page by its
title text: an exact match of a row, a column segment or 2-4 joined rows first; then a prefix or suffix match; then a
fuzzy match (ratio at least 90); rows that are page furniture last; then the neighbouring pages; else the top of the
page ("page_top"). PageIndex's synthetic nodes ("(intro)" nodes, a "Preface" node for pages before the first
heading) are not sections and are left out. The full rule is in `adapt.py`.

How the sections were placed (`results/original/tables.txt`, "mapping"): PageIndex 4,689 of 4,707 by text (18 at
page top), pdfstructx 4,816 of 4,898, SectionMiner 2,767 of 3,070, node-chunker 1,885 of 1,890; none dropped.

Sensitivity analyses (pre-registered): **oracle** (ties between equally good rows resolved in the tool's favour, and a
page_top section put on a key section's row; an upper bound and the only place the adapter reads the key),
**textonly** (page_top sections dropped) and **noselfflag** (Section Anything's own front-matter flags ignored). None
moves an F1 difference by more than 0.025 (largest: PageIndex merge with bookmarks, -0.251 to -0.227
under "oracle"). Under "oracle", F1 minus Free: PageIndex -0.106, pdfstructx -0.223,
SectionMiner -0.379, node-chunker -0.243, PageIndex with bookmarks -0.203 (`results/original/tables.txt`).

## Results of the original run (11 Nov 2026, Section Anything 0.1.10)

From `results/original/tables.txt`. P = precision, R = recall, F1 = section F1, Level = level agreement; means over
40 documents. Differences are tool minus Section Anything Free in the same condition, with the 95% interval and the
counts of documents where the tool is higher / same / lower.

**Condition A, no bookmarks (primary).** Section Anything's keys and earlier scores use this condition.

| Arm | P | R | F1 | Level | F1 minus Free (95% CI), higher/same/lower |
|---|---|---|---|---|---|
| Section Anything 0.1.10 Free | 0.784 | 0.856 | 0.792 | 0.847 | |
| PageIndex Flash, every node | 0.781 | 0.702 | 0.686 | 0.912 | -0.106 (-0.168, -0.047), 12/0/28 |
| PageIndex Flash, merge | 0.887 | 0.481 | 0.577 | 0.924 | -0.215 (-0.285, -0.145), 7/0/33 |
| pdfstructx | 0.585 | 0.702 | 0.568 | 0.715 | -0.224 (-0.296, -0.152), 5/0/35 |
| SectionMiner heuristic-only | 0.498 | 0.455 | 0.409 | 0.705 (32 docs) | -0.383 (-0.502, -0.262), 4/0/36 |

The gap to PageIndex is recall (0.702 against 0.856), largest on the UK public documents; precision is level
(difference -0.003, CI -0.059 to +0.054). PageIndex `merge` has the highest precision of any arm, +0.104 (+0.058,
+0.153), at about half the recall. SectionMiner returned no sections on one of the UK public documents. Level agreement
is over matched sections only (pooled: Free 3,098 of 4,189 pairs, 0.740; PageIndex 2,313 of 2,549, 0.907).

By family, F1 (n = 10 each; tool minus Free with 95% CI):

| Family | Free 0.1.10 | PageIndex (every node) | pdfstructx | SectionMiner heuristic |
|---|---|---|---|---|
| UK public documents | 0.746 | 0.466, -0.280 (-0.385, -0.190) | 0.437, -0.309 (-0.372, -0.235) | 0.022, -0.724 (-0.803, -0.647) |
| RFCs | 0.892 | 0.779, -0.113 (-0.241, +0.012) | 0.637, -0.255 (-0.313, -0.198) | 0.740, -0.152 (-0.230, -0.084) |
| Theses | 0.837 | 0.834, -0.003 (-0.064, +0.057) | 0.464, -0.373 (-0.532, -0.225) | 0.134, -0.703 (-0.844, -0.552) |
| GNU manuals | 0.692 | 0.664, -0.028 (-0.123, +0.071) | 0.733, +0.041 (-0.068, +0.155) | 0.740, +0.048 (-0.087, +0.197) |

**Where the other tools do better (condition A)**

- PageIndex's levels on theses: level agreement 0.910 against Free 0.1.10's 0.597, +0.313 (+0.153, +0.480). (Free's
  levels changed in 0.1.11; see the re-run.)
- PageIndex on theses: F1 level with Free (-0.003), precision +0.057 (-0.007, +0.122; 8 of 10 documents higher).
- GNU manuals: pdfstructx recall 0.925 against 0.807, +0.117 (-0.003, +0.222), and F1 0.733 against 0.692;
  SectionMiner's precision 0.863 against 0.653, +0.211 (+0.034, +0.392), and F1 0.740 against 0.692. Neither F1
  interval excludes 0. Every tool that reads fonts lists definition lines in these manuals as sections; Section
  Anything does too (precision 0.653).

**Condition B, PDF as published (secondary).** Each tool at its default; 28 of the 40 PDFs have bookmarks.

| Arm | P | R | F1 | Level | F1 minus Free with bookmarks (95% CI), higher/same/lower |
|---|---|---|---|---|---|
| Section Anything 0.1.10 Free, bookmarks | 0.907 | 0.835 | 0.854 | 0.871 | |
| PageIndex Flash, bookmarks on, every node | 0.676 | 0.738 | 0.637 | 0.892 | -0.217 (-0.267, -0.167), 1/0/39 |
| PageIndex Flash, bookmarks on, merge | 0.851 | 0.520 | 0.603 | 0.922 | -0.251 (-0.304, -0.201), 0/0/40 |
| node-chunker (0 on the 12 PDFs without bookmarks) | 0.641 | 0.569 | 0.592 | 0.987 (28 docs) | -0.262 (-0.380, -0.156), 11/4/25 |
| pdfstructx (same output as A) | 0.585 | 0.702 | 0.568 | 0.715 | -0.286 (-0.347, -0.226), 2/0/38 |
| SectionMiner heuristic (same output as A) | 0.498 | 0.455 | 0.409 | 0.705 | -0.445 (-0.544, -0.346), 1/1/38 |

- **node-chunker is better than Section Anything on the 10 RFCs: F1 1.000 against 0.961, +0.039 (+0.014, +0.077),
  7/3/0.** The RFCs' bookmarks match the keys, and Free still adds or drops a few sections.
- Post hoc (not pre-registered), the 28 documents with bookmarks only (`results/original/posthoc.txt`): Free 0.885,
  node-chunker 0.846, -0.039 (-0.089, +0.004), 11/4/13, with better levels (+0.075, +0.006 to +0.159); on the 8
  bookmarked theses node-chunker's levels are better (+0.260, +0.049 to +0.482).
- With bookmarks on, PageIndex grafts its detected nodes into the bookmark frame; on GNU manuals those include
  function and variable definition lines, so its precision drops (0.676 against 0.781 without bookmarks).

## Re-run on 0.1.12 (27 Nov 2026)

Section Anything 0.1.12 (from PyPI) ran Free from the same 40 PDFs (hashes checked), without and with bookmarks, at no
cost and with no model. The other tools were not re-run; their outputs and scores are unchanged.
From `results/rerun-0.1.12/tables.txt` (paired differences are 0.1.10 minus 0.1.12):

| Section Anything Free | P | R | F1 | Level | Level, pooled pairs |
|---|---|---|---|---|---|
| 0.1.10, no bookmarks | 0.784 | 0.856 | 0.792 | 0.847 | 3,098 / 4,189 |
| 0.1.12, no bookmarks | 0.784 | 0.856 | 0.792 | 0.935 | 3,483 / 4,189 |
| 0.1.10, bookmarks | 0.907 | 0.835 | 0.854 | 0.871 | 3,102 / 4,140 |
| 0.1.12, bookmarks | 0.907 | 0.835 | 0.854 | 0.937 | 3,429 / 4,140 |

- Section starts are identical on all 40 documents in both conditions, so precision, recall and F1 do not change on
  any document. Only levels (and some titles, which are not scored) differ.
- Level agreement changes on the theses only: 0.597 to 0.949 without bookmarks (0.1.10 minus 0.1.12: -0.352, CI
  -0.535 to -0.174) and 0.697 to 0.958 with bookmarks. The UK public documents, RFCs and GNU manuals are unchanged.
- **This gain is not independent evidence.** The 0.1.11 change behind it (Free's levels follow the document's running
  section numbers) was developed on these same 10 theses. Its changelog entry reports the effect on 28 other theses
  (0.709 to 0.897) and on 325 keyed documents outside the development set (0.820 to 0.839).
- Against 0.1.12, without bookmarks: PageIndex (every node) F1 -0.106 (-0.168, -0.047), level -0.024 (-0.074,
  +0.040); on theses PageIndex's level agreement is now lower than Free's, -0.039 (-0.087, -0.004), on the documents
  the change was developed on. pdfstructx F1 -0.224, SectionMiner -0.383, as before.
- With bookmarks, node-chunker's F1 on RFCs is still higher, +0.039 (+0.014, +0.077), 7/3/0; its level agreement is
  now level with Free's (+0.001, -0.020 to +0.018, 28 documents).

## Files

| Path | What |
|---|---|
| `documents.tsv` | the 40 documents: source URL, pages, bookmarks, SHA-256, licence |
| `keys/` | answer keys: sections with number, title (at most 120 characters), parent, optional flag and anchor rows |
| `rows/` | per document: where each extraction line starts and which printed row it is on (numbers only) |
| `outputs/raw/<arm>.jsonl` | each tool's output per document, reduced to what is scored (titles cut to 120 characters) |
| `outputs/mapped/<arm>.jsonl` | the other tools' sections after the adapter: offset, level, row, how it was placed (primary and oracle) |
| `results/original/` | scores of the original run: `tables.txt`, `results.json`, `per-doc.jsonl`, `posthoc.txt` |
| `results/rerun-0.1.12/` | the same with Section Anything 0.1.12 as the baseline and 0.1.10 beside it |
| `score.py` | scorer and tables (standard library only) |
| `adapt.py` | adapter for the other tools' outputs (needs the PDFs and Section Anything) |
| `rows.py` | rebuild or check `rows/` from the PDFs |
| `fetch.py` | download the PDFs and check their hashes |
| `pack.py` | reduce a runner's per-document outputs to `outputs/raw/<arm>.jsonl` |
| `runners/` | one script per tool, each run in that tool's own virtualenv |
| `requirements/` | exact versions for each tool's virtualenv |

## Rescore (no PDFs, no packages)

```sh
cd benchmarks/rival-section-trees
python score.py                                          # -> results/original/
python score.py --sa 0.1.12 --others 0.1.10 --out results/rerun-0.1.12
```

Each takes about half a minute (the bootstrap). The committed `results/` were written by these commands. Run on the
original saved outputs, `score.py` reproduces every number of the original analysis exactly (all summaries, paired
differences, intervals, mapping counts and the 1,000 per-document rows).

## Rerun

Download the PDFs into a folder of your choice:

```sh
python fetch.py ~/pdfs/rival-section-trees
```

Section Anything (Python 3.11 or later):

```sh
python -m venv venv-sa && venv-sa/bin/pip install -r requirements/section-anything.txt
cut -f1 documents.tsv | tail -n +2 | while read doc; do
  venv-sa/bin/python -I runners/run_section_anything.py ~/pdfs/rival-section-trees/$doc.pdf $doc runs
done
for v in nobm bm; do python pack.py runs/sa-0.1.12-free-$v outputs/raw/sa-0.1.12-free-$v.jsonl; done
python score.py --sa 0.1.12 --out my-results
```

The other tools, each in its own virtualenv (`requirements/<tool>.txt`), with no API key set:

```sh
python -m venv venv-pageindex && venv-pageindex/bin/pip install -r requirements/pageindex.txt
cut -f1 documents.tsv | tail -n +2 | while read doc; do
  venv-pageindex/bin/python -I runners/run_pageindex.py ~/pdfs/rival-section-trees/$doc.pdf $doc runs
done
# likewise run_pdfstructx.py, run_sectionminer.py, run_nodechunker.py in their own virtualenvs
venv-sa/bin/python adapt.py --pdfs ~/pdfs/rival-section-trees --raw runs --mapped my-mapped
```

`adapt.py` reads either `<arm>.jsonl` files or a runner's `<arm>/<doc>.json` folders. To score your own mapped
outputs, put them with the raw Section Anything outputs in one folder (`raw/`, `mapped/`) and pass it as
`score.py --outputs`. The original run used Python 3.12 for the other tools; run one document and one tool at a time on
a small machine.

Running `adapt.py` on the published `outputs/raw/` instead of a fresh run gives slightly different placements: those
files cut titles at 120 characters, and 26 of 25,562 sections (in 17 tool-document pairs) have longer titles that
then land on another row. No mean precision, recall or F1 in the tables changes. The committed `outputs/mapped/` were
made from the full titles and reproduce the original scores exactly.

## Data licences

The code in this folder is Apache-2.0, like the rest of the repository. The data is not: the keys, rows and outputs
are derived from third-party documents, which keep their own licences (`documents.tsv`).

- UK public documents (legislation.gov.uk): Crown copyright, Open Government Licence v3.0.
- RFCs: IETF Trust Legal Provisions (BCP 78). Section titles and the other tools' heading strings are unmodified
  excerpts of the RFC named in each file's id, attributed to the IETF (TLP 5.0, section 3.c.iii).
- arXiv theses: CC BY 4.0 (9) and CC BY 3.0 (1), as each paper's arXiv page states; attribution through the arXiv
  link in `documents.tsv`.
- GNU manuals: nine under the GNU Free Documentation License. GNU Screen's manual carries its own notice, quoted here
  as the notice requires for derived works: "Copyright © 1993-2024 Free Software Foundation, Inc. Permission is
  granted to make and distribute verbatim copies of this manual provided the copyright notice and this permission
  notice are preserved on all copies. Permission is granted to copy and distribute modified versions of this manual
  under the conditions for verbatim copying, provided that the entire resulting derived work is distributed under the
  terms of a permission notice identical to this one. Permission is granted to copy and distribute translations of
  this manual into another language, under the above conditions for modified versions, except that this permission
  notice may be stated in a translation approved by the Foundation."
- Quoted strings (section titles, the tools' heading strings) are cut to at most 120 characters. No body text is
  kept: the keys keep headings and row numbers only, and `rows/` holds numbers only. Some tools report body lines as
  headings (table cells, bold words, footnotes); those strings are kept as the tool reported them, cut to 120
  characters, because they are what was scored.
- No document was left out for licence reasons.
