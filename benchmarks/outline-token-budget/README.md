# Outline first, one section second: a token budget

How many tokens does an agent receive when it reads a PDF's outline and then one section, instead of
the whole extracted text? This folder measures that for Section Anything's Free mode on 21 public
long documents, and has everything needed to run it again: the document list with SHA-256 hashes, a
script that downloads the documents, and a script that measures them.

Free mode uses rules only: no model, no API key, no cost. A run of all 21 documents takes about a
minute on a laptop.

## What it measures

For each document, Section Anything runs once in Free mode. The script counts tokens with tiktoken's
`cl100k_base` encoding for:

- **full text**: `tree.text`, the whole text the library extracts (what an agent reads without an
  outline);
- **compact outline**: one line per section, `## 2.3 Title (p. 4-6)` (title, level, pages);
- **MCP `outline_pdf`**: what the MCP server's outline tool returns today (the compact outline plus
  each section's index and a first line naming mode, pages and section count);
- **CLI outline**: `tree.to_markdown()`, what `section-anything file.pdf` prints;
- **MCP `section_pdf` JSON**: the full heading tree as JSON (`tree.to_dict()`);
- **each section's body**, as the MCP `read_sections` tool returns it (from its heading to the next
  heading of any level, reflowed, running headers and footers removed). The median over a
  document's sections is the "one section" read; the largest section is the worst single read.

The main ratio is `full text / (compact outline + median section)`. The pessimistic one is
`full text / (compact outline + largest section)`. Front-matter sections are left out of both.

Why it matters: an agent that answers a question about a 100-page PDF does not need all 100 pages
in its context if it can see the outline and fetch the section it needs. This benchmark measures
the size of that saving. It does not measure whether the agent then answers correctly (see
Limitations).

## Results (section-anything 0.1.12)

From [`results/summary.md`](results/summary.md) and [`results/results.csv`](results/results.csv).
Medians are over the 20 documents that got an outline; one document got none (see below).

| Quantity | Median | Range |
|---|---|---|
| Full / (compact outline + median section) | **18.4x** | 1.7x to 35.4x |
| Documents at 10x or more | **17 of 20** | |
| Full / (compact outline + largest section) | **6.25x** | 1.6x to 13.5x |
| Full / (MCP `outline_pdf` + median section) | 16.4x | 1.5x to 33.0x |
| Full / (MCP `section_pdf` JSON + median section) | 3.3x | 0.3x to 8.8x |
| Full text tokens | 31,239.5 | 6,772 to 114,306 |
| Compact outline tokens | 848 | 82 to 11,185 |
| MCP `outline_pdf` tokens | 981.5 | 125 to 12,120 |
| MCP `section_pdf` JSON tokens | 7,093.5 | 798 to 65,980 |
| Compact outline as % of full text | 3.05% | 0.1% to 60.4% |
| Median section tokens | 267.5 | 15 to 9,074 |
| Largest section tokens | 2,814.5 | 321 to 25,741 |
| Pages | 67 | 7 to 148 |
| Free mode wall time per document | 1.5 s | 0.39 s to 15.56 s |

What the MCP server's outline costs today: `outline_pdf` is a median 981.5 tokens, and with it the
median saving is 16.4x. `section_pdf` returns the full JSON tree (parents, heading paths, character
spans, confidence, heading boxes) at a median 7,093.5 tokens, about seven times `outline_pdf`; read
before one section, it saves a median 3.3x, and on the conference programme it is larger than the
full text (0.3x). Use `outline_pdf` for a first look and `section_pdf` only when those fields are
needed.

Per document:

| Document | Type | Pages | Sections | Free s | Full text tok | Outline tok (compact / MCP outline_pdf / CLI / MCP section_pdf JSON) | Median section tok | Largest section tok | Full / (outline + median) | Full / (outline + largest) |
|---|---|---|---|---|---|---|---|---|---|---|
| docbench-0 | academia | 10 | 17 | 1.32 | 10,600 | 303 / 370 / 206 / 2,577 | 323 | 1,634 | 16.9x | 5.5x |
| docbench-1 | academia | 11 | 14 | 0.42 | 9,622 | 224 / 285 / 139 / 1,956 | 239 | 3,175 | 20.8x | 2.8x |
| docbench-5 | academia | 14 | 18 | 0.6 | 13,689 | 289 / 358 / 181 / 2,515 | 534 | 3,748 | 16.6x | 3.4x |
| docbench-12 | academia | 7 | 13 | 0.39 | 6,772 | 201 / 260 / 126 / 1,849 | 424 | 1,477 | 10.8x | 4.0x |
| docbench-50 | finance | 100 | 239 | 3.13 | 89,968 | 3,838 / 4,349 / 2,483 / 31,179 | 167 | 2,887 | 22.5x | 13.4x |
| docbench-60 | finance | 148 | 246 | 7.28 | 106,635 | 3,854 / 4,428 / 2,433 / 32,666 | 127 | 7,373 | 26.8x | 9.5x |
| docbench-90 | government | 23 | 11 | 1.02 | 8,494 | 255 / 310 / 181 / 1,909 | 482 | 1,938 | 11.5x | 3.9x |
| docbench-100 | government | 18 | 74 | 0.77 | 7,085 | 1,682 / 1,896 / 1,298 / 12,035 | 27 | 561 | 4.1x | 3.2x |
| docbench-140 | legal | 17 | 17 | 0.62 | 6,980 | 170 / 237 / 65 / 2,182 | 296 | 1,461 | 15.0x | 4.3x |
| docbench-150 | legal | 64 | 66 | 2.36 | 32,891 | 1,021 / 1,186 / 620 / 8,897 | 376 | 2,966 | 23.5x | 8.2x |
| longdocurl-4071554 | conference programme | 51 | 451 | 0.94 | 18,505 | 11,185 / 12,120 / 8,865 / 65,980 | 15 | 321 | 1.7x | 1.6x |
| longdocurl-4053330 | instruction manual | 65 | 112 | 1.15 | 18,271 | 1,551 / 1,896 / 962 / 18,040 | 116 | 1,060 | 11.0x | 7.0x |
| longdocurl-4080988 | research report | 69 | 37 | 1.67 | 30,421 | 519 / 631 / 290 / 5,290 | 355 | 7,161 | 34.8x | 4.0x |
| longdocurl-4077673 | report | 74 | 92 | 2.36 | 38,222 | 1,742 / 2,003 / 1,222 / 17,375 | 185 | 1,079 | 19.8x | 13.5x |
| longdocurl-4120427 | education paper | 79 | 32 | 1.44 | 32,058 | 675 / 777 / 452 / 4,956 | 699 | 2,742 | 23.3x | 9.4x |
| longdocurl-4016916 | legislation | 90 | 22 | 1.56 | 36,963 | 446 / 523 / 294 / 3,590 | 597 | 4,854 | 35.4x | 7.0x |
| longdocurl-4174854 | technical manual | 98 | 194 | 2.67 | 47,283 | 2,630 / 3,133 / 1,513 / 28,173 | 148 | 1,081 | 17.0x | 12.7x |
| longdocurl-4181009 | statistics listing (no ToUnicode fonts) | 112 | 0 | 3.93 | 577,324 | 0 / 27 / 0 / 5,212 | - | - | - | - |
| longdocurl-4010333 | manual | 123 | 5 | 3.69 | 66,873 | 82 / 125 / 47 / 798 | 9,074 | 25,741 | 7.3x | 2.6x |
| longdocurl-4046780 | international report | 129 | 235 | 15.56 | 114,306 | 4,770 / 5,286 / 3,412 / 34,442 | 116 | 3,699 | 23.4x | 13.5x |
| longdocurl-4003168 | research report | 147 | 134 | 2.4 | 59,913 | 1,999 / 2,330 / 1,177 / 19,608 | 190 | 6,031 | 27.4x | 7.5x |

Where outline-first does not pay (reported, not hidden):

- **longdocurl-4181009** (112 pages) got **0 sections**. Its fonts have no ToUnicode map, so the
  text layer comes out as `(cid:NN)` codes (577,324 tokens of them). Any tool that reads the text
  layer fails here; it needs OCR. It is left out of the medians, which are over the other 20.
- **longdocurl-4071554** (51-page conference programme): every session slot is a heading, 451
  sections; the outline is 60.4% of the full text and the saving is 1.7x. Outline-first does not
  pay for list-like documents.
- **longdocurl-4010333** (123-page manual): only 5 sections, so one section is a median 9,074
  tokens; the saving is 7.3x, and 2.6x for the largest section.
- **docbench-100** (18 pages): 74 sections of a median 27 tokens; the saving is 4.1x.

## Limitations

Each of these applies to the numbers above.

- **Tokenizer.** `cl100k_base` is OpenAI's encoding, not Claude's (Claude's tokenizer is not
  public). Absolute token counts are approximate. The ratios are more robust, because numerator
  and denominator use the same encoding.
- **Small, hand-picked sample.** n = 20 documents with an outline (21 run), chosen by page count
  and by DocBench domain before any extraction, not a random sample of either dataset. The only
  change after seeing results was adding one spare document (longdocurl-4077673) when
  longdocurl-4181009 gave 0 sections. Nothing was tuned on these documents.
- **No accuracy arm.** This measures context size only. It does not show whether an agent answers
  correctly from the outline plus one section. A section count is not a correctness score: the
  outlines were not checked against a reference (for example, docbench-12's last section,
  "Acknowledgments", runs to the end and holds the references; docbench-100 and the programme are
  probably split too finely).
- **"One section" is optimistic.** Questions whose evidence spans several sections need several
  reads. The largest-section ratio (median 6.25x) is a pessimistic single read; several reads sit
  in between.
- **One extractor.** Full text is the library's own pdfplumber extraction. Another extractor gives
  other full-text counts.
- **Timings** are from one laptop run (16 GB Mac, other programs running, `nice -n 15`); they are
  indicative only.

## The documents

21 PDFs from two public long-document benchmarks. The PDFs are not stored in this repository;
[`documents.tsv`](documents.tsv) lists each one's source, page count, SHA-256 and terms.

- **DocBench**: Anni Zou, Wenhao Yu, Hongming Zhang, Kaixin Ma, Deng Cai, Zhuosheng Zhang, Hai Zhao,
  Dong Yu. *DocBench: A Benchmark for Evaluating LLM-based Document Reading Systems.*
  [arXiv:2407.10701](https://arxiv.org/abs/2407.10701) (paper CC BY 4.0);
  [github.com/Anni-Zou/DocBench](https://github.com/Anni-Zou/DocBench) (no licence file).
  10 documents from four of its domains: academia (0, 1, 5, 12), finance (50, 60), government
  (90, 100) and legal (140, 150), downloaded anonymously from the dataset's public Google Drive
  folder by file id.
- **LongDocURL**: Chao Deng, Jiale Yuan, Pi Bu, Peijie Wang, Zhong-Zhi Li, Jian Xu, Xiao-Hui Li,
  Yuan Gao, Jun Song, Bo Zheng, Cheng-Lin Liu. *LongDocURL: a Comprehensive Multimodal Long Document
  Benchmark Integrating Understanding, Reasoning, and Locating.*
  [arXiv:2412.18424](https://arxiv.org/abs/2412.18424) (paper CC BY-NC-SA 4.0); dataset
  [dengchao/LongDocURL](https://huggingface.co/datasets/dengchao/LongDocURL) on Hugging Face
  (ungated; card licence tag apache-2.0). 11 documents (10 chosen to span 51 to 147 pages, plus the
  spare), streamed from its `pdf_files.tar.gz`. They come from the CCpdf (Common Crawl) corpus.

Each document keeps its own copyright. This folder holds only numbers and, per document, the
heading of its largest section (cut to 120 characters); no document text.

## How to run it

Python 3.10 or newer. In a fresh virtual environment:

```bash
pip install section-anything==0.1.12 tiktoken
cd benchmarks/outline-token-budget

# 1. Download the 21 PDFs into a folder of your choice and check their SHA-256.
#    DocBench: about 13 MB from Google Drive. LongDocURL: streams the 2.6 GB archive and stops once
#    all 11 files are found (about 380 MB read). No login, no token.
python -I fetch.py ~/bench-docs
#    (only check files you already have: python -I fetch.py ~/bench-docs --verify)

# 2. Measure (Free mode: no model, no key, $0). Writes results/json/<id>.json.
python -I measure.py run ~/bench-docs
#    or one document at a time: python -I measure.py run ~/bench-docs --id docbench-0

# 3. Build results/results.csv and results/summary.md from the JSON records.
python -I measure.py summarise
```

The PDFs are third-party files: keep the download folder apart from code, and run Python with `-I`
(as above) so nothing in the current folder is imported. `fetch.py` writes files only under the
names in `documents.tsv` and never uses paths from inside the archive. If Python cannot verify
HTTPS certificates on your network, add `--curl` to `fetch.py` to download with curl instead.

Token counts and ratios should match `results/` exactly with section-anything 0.1.12 and
tiktoken 0.14.0 (pdfplumber 0.11.11, pdfminer.six 20260107 in this run); timings will differ.

## Earlier run (0.1.9)

The first run of this benchmark used section-anything 0.1.9 (10 November 2026), on the same 21
files (same SHA-256). Compared with 0.1.12:

| Quantity (median over 20) | 0.1.9 | 0.1.12 |
|---|---|---|
| Full / (compact outline + median section) | 18.7x | 18.4x |
| Documents at 10x or more | 17 of 20 | 17 of 20 |
| Full / (compact outline + largest section) | 6.25x | 6.25x |
| Compact outline tokens | 848 | 848 |
| MCP `section_pdf` JSON tokens | 4,772.5 | 7,093.5 |
| Full / (MCP `section_pdf` JSON + median section) | 4.65x | 3.3x |

Full-text tokens, section counts, and each document's median and largest section are the same on
all 21 documents. Seven compact outlines grew by 3 to 172 tokens, because 0.1.12 keeps the second
line of a title that wraps (for example "Peak Number" became "Peak Number of Packets/Sec" in
longdocurl-4174854); the words moved from the section's body into its title, so a few more bodies
are empty. On some documents the longer titles belong to lines that are not real headings (in
longdocurl-4046780, sentence fragments taken as headings now carry their second line too), so part
of this growth is noise, not better titles. Two outlines shrank by 4 and 6 tokens (docbench-1 and
docbench-0), because 0.1.12 turns ligature characters such as "ﬁ" into plain letters. Together this
moves the median ratio from 18.7x to 18.4x. The `section_pdf` JSON grew because 0.1.10 added
`heading_bbox` (where each heading is printed) to every section. `outline_pdf` did not exist in
0.1.9; it was added in 0.1.10.
