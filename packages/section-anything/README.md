# section-anything

A personal project: a Python library and command-line tool that takes a long PDF (or a Docling document) and
gives back its sections, each with its heading, level, pages and text.

```sh
pip install section-anything
```

```python
from section_anything import markdown_heading, section

tree = section("01_control.pdf")  # free mode, the default: rules only, no API key
for s in tree.sections:
    print(markdown_heading(s), "| pages", s["page_start"], "to", s["page_end"])
print(tree.text[tree.sections[6]["start"]:tree.sections[6]["end"]])
```

```text
## 1 Overview | pages 1 to 1
### 1.1 Scope | pages 1 to 1
### 1.2 Safety notes | pages 1 to 1
## 2 Routine maintenance | pages 2 to 2
### 2.1 Daily checks | pages 2 to 2
### 2.2 Lubrication | pages 2 to 3
#### 2.2.1 Grease points | pages 3 to 3
...
2.2.1 Grease points
Record the bearing temperature on the log sheet at the end of every shift. Use only the grease grade
printed on the plate next to each grease point. Close the suction valve and let the casing drain before any
...
```

Output of 1.0.0, with `...` where lines are left out, on [`01_control.pdf`](https://github.com/Omniwot/section-anything/blob/main/benchmarks/section-traps/pdfs/01_control.pdf), a
made-up four-page pump manual with clean headings. Real documents are harder: see "Not a fit".

**[Try it in the browser](https://huggingface.co/spaces/Omniwot/section-anything)** on a PDF of up to 100 pages
and 20 MB: no key needed; do not upload anything confidential.

**A good fit**

- Long PDFs with a text layer, such as papers, manuals and theses. Best with bookmarks or a printed table of contents.
- Retrieval over whole sections, or an agent that reads the outline first and then only the sections it needs.
- Repeatable results without a model: `free` gives the same sections every time for the same file, release,
  Python version and installed packages.
- Documents you already convert with Docling: its output can be the input ([how](#use-with-docling)).

**Not a fit**

- Scanned PDFs on their own: there is no OCR here. Run OCR first, or pass Docling's output of the scan.
- Tables, figures or equations as structured data: tables in a plain PDF are not rebuilt, and some of their numbers
  can be missing from the section text.
- Work where every heading must be found: `free` still misses some real headings, more so in PDFs without bookmarks.

Every known limit, in one place: [Known limits](https://github.com/Omniwot/section-anything/blob/main/docs/LIMITS.md).

Questions and wrong splits: [GitHub Discussions](https://github.com/Omniwot/section-anything/discussions).

> **Version 1.0.** The names, options, flags, environment variables and output keys that the Stability page lists as
> stable are not removed, renamed or given another meaning in any 1.x release. Not part of that promise: the sections
> found for a document, as the rules can still improve, and default values other than the default mode, `free`. What is
> stable and what may change: [Stability](https://github.com/Omniwot/section-anything/blob/main/docs/STABILITY.md).

One call, with a dial from free rules to an LLM that reads the whole document, and a per-document cost
cap that is checked before every model call. Each section also has its exact character range in the
extracted text:

```python
import section_anything

tree = section_anything.section("paper.pdf")  # free mode, the default: rules only, no API key
print(tree.to_markdown())
# # A Study of Sectioning
# ## 1 Introduction
# ### 1.1 Scope
# ## 2 Methods
print(tree.sections[1])
# {'number': '1', 'title': 'Introduction', 'level': 1, 'page_start': 1, 'page_end': 1,
#  'start': 22, 'end': 484, 'flags': [], ...}
print(tree.summary())  # mode, model, pages, sections, section_count, calls, tokens, cost_usd, seconds

# quick mode: a small model checks the headings; needs an API key (OPENAI_API_KEY or SECTIONANY_API_KEY)
tree = section_anything.section("paper.pdf", mode="quick")
```

## Install

Python 3.11+. The plain install is the first command on this page; the extras are optional:

```sh
pip install "section-anything[anthropic]" # optional: Claude models on Anthropic's own API
pip install "section-anything[docling]"   # optional: tree.to_docling_document()
pip install "section-anything[langfuse]"  # optional Langfuse tracing
pip install "section-anything[mcp]"       # optional MCP server: section-anything-mcp
# latest from GitHub:
pip install "git+https://github.com/Omniwot/section-anything#subdirectory=packages/section-anything"
# from a checkout of the repository:
pip install -e ./packages/section-anything
```

Dependencies: pdfplumber and pdfminer.six (MIT), pypdfium2 (Apache-2.0 / BSD-3-Clause),
RapidFuzz (MIT), openai (Apache-2.0), pydantic and pydantic-settings (MIT). No PyMuPDF (AGPL).
The `anthropic` extra adds Anthropic's Python SDK (Apache-2.0), the `docling` extra docling-core (MIT).

## Modes

| Mode | What runs | Sent to a model | Cost per 1,000 pages |
|---|---|---|---|
| `free` (default) | PDF bookmarks or the printed table of contents as the outline, then typography and numbering rules; headings a complete-looking outline does not list are dropped | nothing | $0 |
| `quick` | the rules propose candidate heading lines; a small model keeps the real ones and sets levels | candidate lines and a 70-character peek at the next line | about $0.07 (`gpt-6-luna`) |
| `standard` | a model reads every line, with font hints, and marks where sections start and end | the document text | about $0.12 (`gpt-6-luna`, the default; measured on 0.1.11); $2.90 with `gpt-6.1-sol` (measured in October) |
| `local:<model>` | `quick`, answered by a local [Ollama](https://ollama.com) model | nothing leaves the machine | $0 |
| `auto` | `free`, then `quick` only when Free is unsure of its headings | nothing, or what `quick` sends | $0 for documents Free is sure of, `quick`'s cost for the rest |

After the model has answered, `quick` and `standard` (and `local`, and `auto` when it goes on to `quick`) mark a paper's
title that is only as large as its headings as the title (`doc_title`) when an Abstract is among the next five headings
(`SECTIONANY_TITLE_ON_TIE`, on by default). They can also take heading levels from the PDF's bookmarks
(`SECTIONANY_BOOKMARK_LEVELS`, off by default). Neither makes another call; see [Configuration](#configuration).

Costs are measured averages at the built-in list prices; your documents may differ. The
`quick` and `standard` READoc scores below were measured with the default model, `gpt-6-luna`.

To run `standard` on the larger `gpt-6.1-sol`, set `SECTIONANY_STANDARD_MODEL=gpt-6.1-sol` or
pass `model="gpt-6.1-sol"` (`--model gpt-6.1-sol` on the command line). It costs about 18 times
as much. In one development-set comparison on READoc (98 papers and 100 READMEs, same code) it scored
5.8 points higher on READMEs (95% CI +2.1 to +9.6) and 0.9 higher on papers (CI -0.3 to +2.1,
not significant). This has not been confirmed on held-out documents.

`auto` runs `free` first and gives every heading a `confidence` (see Output). When Free found
fewer than three headings, or their mean confidence is below 0.72 (`SECTIONANY_AUTO_THRESHOLD`),
the document goes to `quick` instead; `tree.auto` says which mode ran and why. It needs the same
API key as `quick` and stays within the same per-document cap. On READoc documents not used to
choose the threshold (an earlier version was scored on them once), it sent 28% of 905 arXiv papers
to `quick` and scored 68.4, level with `quick` (68.0; +0.5, 95% CI -0.5 to +1.6) and above `free`
(60.1); it sent 3.5% of 1,124 READMEs and scored 81.6, level with `free` (81.4) and above `quick`
(70.8). That is 29% of `quick`'s cost on those papers and 3% on those READMEs. These numbers are
one comparison, made on 2 November 2026 before `auto` shipped in 0.1.9: `free` and `auto` on the
code as it stood then, and `quick` from the saved gpt-6-luna runs of releases 0.1.0 to 0.1.2 (not
run again). Compare the three modes within this paragraph and not with the
[benchmark tables](#benchmarks-summary), which are release 0.1.11 (`quick` 69.9 on those papers and
76.3 on those READMEs). Other kinds of documents (manuals, reports and more) have
not been tested on held-out documents yet.

**`auto` is the recommended mode** when a model may be called. In a test on 145 fresh arXiv papers (release
0.1.18, Claude Haiku 5.5, one run per paper, heading-tree TEDS x100), `free` scored 68.60, `auto`
72.56 and `quick` 73.23. `auto` scored 3.95 above `free` (95% interval 2.19 to 5.97) and called the
model on 22 of the 145 papers, 11.2% of `quick`'s spend; against `quick` it was -0.67 (95% interval
-3.24 to +1.90). Limits: arXiv papers only, one model, one run, and a score of heading titles and
levels.

### Optional collection tuning (`heading_guidance`)

When you section many long documents of one type (one publisher's manuals, one series of
standards, one kind of report), you can give `standard` a short guidance text on what
the sections of that type look like. It is appended to the model's instructions on every call;
with no guidance (the default) the instructions are unchanged. `quick` (also `auto`'s quick step
and `local:<model>`) ignores it and logs one warning: with Claude Haiku 5.5's own sheets `quick` was
level overall (-0.012, 95% CI -0.046 to +0.020, 40 documents) but dropped real sections on UK public documents
(-0.134, CI -0.214 to -0.059).

Write the sheet once from two to five sample PDFs of the type, then use it with `standard`:

```python
from section_anything import Settings, section, write_guidance

sheet = write_guidance(["samples/a.pdf", "samples/b.pdf", "samples/c.pdf"], max_usd=1.00)
open("manuals-guidance.md", "w").write(sheet)
tree = section("manual.pdf", "standard", settings=Settings(heading_guidance=sheet))
```

```sh
section-anything guidance samples/*.pdf -o manuals-guidance.md --max-usd 1
SECTIONANY_HEADING_GUIDANCE="$(cat manuals-guidance.md)" section-anything manual.pdf --mode standard
```

`write_guidance` gives the model the full text of every sample, in the form `standard` shows it
(every line, numbered, with size and bold tags), and asks for a sheet of at most about 1,400 words
on what counts as a section in that type, which look-alikes do not, and hard cases. It always
includes two rules: a numbered paragraph or provision is a section even without a title, and index
letters, running heads and contents entries are not. Samples longer than one call (about 90,000
characters) are read in parts and the partial sheets merged; headings copied from one sample are
replaced by placeholders. It uses the `standard` model by default (`model=` or `--model` to change
it; write the sheet with the model you will run it on) and works with OpenAI-compatible models and
Claude models (the `anthropic` extra). The whole job is estimated first and refused when the
estimate is over `max_usd` (default the per-document cap, $0.50); each call is checked against the
cap again. Fewer than two samples log a warning. **The samples must represent the documents you
will run the sheet on**, including their less common parts (appendices, annexes, back matter).
The samples are read one at a time; `write_guidance(..., parallel_reads=True)` reads two at a time,
meant for several long samples (its time was not measured); it needs up to twice the memory (each
read runs its own PDF worker process). Off by default; samples given as streams are always read one
at a time.

These are the prompts measured in my tests: a model read the full text of two to five sample
documents of one type and wrote the sheet (at most about 1,400 words). Measured with
`standard` and the default `keep_strong`, section F1 against hand-checked section keys
(pre-registered):

- Claude Haiku 5.5 with sheets it wrote itself: +0.081 (95% CI +0.037 to +0.127) on 39 held-out
  documents of four types (UK public documents, RFCs, theses, GNU manuals); gpt-6-luna with its own sheets:
  +0.028 (CI +0.006 to +0.053) on 40.
- Claude Haiku 5.5 on 12 long documents in six publishers' formats (two test documents each): 0.836
  -> 0.931 (+0.096, CI +0.008 to +0.204). Almost all of the gain came from numbered paragraphs
  printed without titles, which the sheet told the model are sections.

A sheet can also make results worse. In the same test one publisher's sheet, written from
samples whose annexes were mostly templates and tables, led the model to skip numbered groups in
another document's annex (that group's recall -0.084). In an earlier round, sheets gpt-6-luna
wrote from a prompt that did not say untitled numbered paragraphs are sections lowered its heading
F1 (-0.034, CI -0.064 to -0.006, 40 documents). Write a sheet from samples that represent the
documents you will run it on, check it on a few documents you know before relying on it, and
keep it general (no titles copied from the samples). It adds its length to every call's input, and the cost estimate counts it.

### Long documents in `standard`: windows read together (`parallel_windows`, off by default)

`standard` reads a long document in windows of about 120,000 characters, one after another, each
told the sections found before it. With `section(pdf, "standard", parallel_windows=True)`
(`--parallel-windows`), window 1 is read alone first, then the other windows are read at the same
time, each told the sections of window 1, so a long document takes less time.

- It applies only to documents of three or more windows read by a hosted model. The windows are
  read one after another as before with a local or browser model, a custom `base_url`, and in
  `section_many` when `workers` above 1 reads several documents at once (a warning says so).
- The windows share the per-document cap: a window waits while the cap could not pay for it beside
  the ones already running, so under a tight cap they go one at a time.
- If a window fails, the windows after it are stopped; calls already sent may be billed.
- Measured on one model only (Claude Haiku 5.5), on 14 long public documents of 3 to 7 windows, 2
  runs each: 71.2 s a document one window after another, 37.4 s with the option (geometric mean of
  the ratios 0.65, 95% interval 0.53 to 0.79; one document was slower); section F1 against reference
  keys 0.829 and 0.841 (difference +0.012, 95% interval -0.003 to +0.030); cost a document $0.0313
  and $0.0314. These documents were also used to choose the design, so this is not a held-out
  result. Other models may differ.

### Long PDFs: pages read in several worker processes (`page_workers`, off by default)

Extraction reads a PDF's pages in one worker process. With `section(pdf, "free", page_workers=4)`
(`--page-workers 4`, or `SECTIONANY_PAGE_WORKERS`; 1 to 4, default 1), a PDF of 32 pages or more is
read by that many worker processes at once, and their results are joined into the same text, lines
and bookmarks one worker gives, so the sections are the same. It works in every mode; only the
extraction step changes.

- Each worker can take as much memory as one worker does, so raise it only with memory to spare. The
  workers share the extraction time limit (`--timeout`); on Linux each gets the memory limit.
- Shorter PDFs, and extraction in this process (`isolate_extraction=False`), use one worker.
- A damaged PDF whose pages pdfminer counts differently from PDFium is read by one worker instead.
- In `section_many` with `extract_workers` above 1, at most 4 worker processes run at once:
  `page_workers` is lowered to 4 // `extract_workers`, with a warning.
- Measured on one laptop (Apple M4, 10 cores, 16 GB, macOS), on 3 long PDFs of 466 to 493 pages,
  whole `free` call, median of 3 runs: 4 workers took 0.35 to 0.49 of the time of one, with about 1.6
  times the peak memory of the process tree (1.60 to 1.63). On 3,741 development PDFs (up to 1,100
  pages) the extraction and sections with 4 workers were the same as with one. Windows and Linux were
  not measured; other machines and PDFs may differ.

## Command line

```sh
section-anything paper.pdf                                   # free, Markdown headings
section-anything paper.pdf --mode quick --format json        # JSON with spans and cost
section-anything paper.pdf --mode standard --max-usd 0.5     # cap this document at $0.50
section-anything paper.pdf --mode local:qwen3:4b --body      # headings plus section text
section-anything paper.pdf --format json --body              # JSON with each section's text
section-anything paper.pdf --references                      # its internal cross-references, as JSON
section-anything paper.pdf --docling paper.json              # Docling's labels as hints (below)
section-anything guidance a.pdf b.pdf -o sheet.md            # guidance sheet for standard (above)
section-anything manual.pdf --max-mb 500 --max-pages 5000 --max-chars 30000000 --timeout 3600  # a very large PDF
```

The result goes to stdout (or `-o FILE`), a one-line summary with the cost to stderr. Exit codes:
0 done, 2 configuration (for example no API key), 3 refused by the cost cap, 4 the PDF could not
be read, 1 anything else (for example a model call that failed after its retries: its message is printed). In
folder mode (below): 0 every PDF done or skipped, 4 one or more PDFs failed (the others are written, and a failed
model call counts as a failed PDF), 2 configuration, before any PDF is read, 1 anything else (for example an
output that cannot be written). `section-anything guidance` uses the codes of one PDF. API keys are read from the
environment only, never from the command line.

Every flag:

| Flag | Default | What it does |
|---|---|---|
| `PDF ...` | | one PDF or Docling JSON file; a folder or several files run in folder mode |
| `--mode` | `free` | `free`, `quick`, `standard`, `auto` or `local:<ollama model>` |
| `--format {md,json}` | `md` | Markdown headings, or JSON with spans, usage and cost |
| `--body` | off | each section's text too (Markdown reflowed under its heading; JSON `text`) |
| `--references` | off | the internal cross-references as JSON in place of the sections |
| `--max-usd` | 0.50 | per-document cost cap in USD |
| `--over-budget {downgrade,fail}` | `downgrade` | over the cap: downgrade standard -> quick -> free, or fail |
| `--model` | the configured model | model for `quick` and `standard` |
| `--provider {openai,anthropic}` | from the model | API for `--model` |
| `--base-url` | OpenAI's endpoint | endpoint for the provider |
| `--parallel-windows` | off | `standard`: read the windows of a long document at the same time (see above) |
| `--docling JSON` | none | Docling's output of the same PDF as hints (one PDF only) |
| `--separate-footnotes` | off | experimental: with Docling JSON as the input, set the notes apart (see below) |
| `--max-mb MB` | 100 | file size limit |
| `--max-pages N` | 500 | page limit |
| `--max-chars N` | 5,000,000 | limit on characters of text |
| `--timeout SECONDS`, also `--extract-timeout` | 120 | extraction time limit |
| `--page-workers N` | 1 | worker processes for the pages of one PDF of 32 pages or more (1 to 4) |
| `-o`, `--output` | stdout | output file; in folder mode, the output folder |
| `-q`, `--quiet` | off | no summary on stderr |
| `--version` | | print the version |
| `--recursive` | off | folder mode: also PDFs in subfolders |
| `--skip-existing` | off | folder mode: skip PDFs whose output file exists |
| `--max-usd-total` | none | folder mode: cost cap for the whole run |
| `--workers N` | 1 | folder mode: PDFs whose model calls wait at the same time (1 to 16) |
| `--extract-workers N` | 1 | folder mode with `--workers`: PDFs read at once (1 to 4) |

`section-anything guidance SAMPLES ...` takes `-o`/`--output`, `--model`, `--provider`, `--base-url`, `--max-usd`
(the cap for the whole sheet), `--max-mb`, `--max-pages`, `--max-chars` and `-q`/`--quiet`, as above.
`section-anything-mcp` takes `--root DIR` (repeatable) and `--max-usd` (see [MCP server](#mcp-server)).
`--help` on each command gives the full text.

Four input limits protect against oversized files and are checked in this order: file size
(`--max-mb`, default 100, before anything is parsed), pages (`--max-pages`, 500), characters of text
(`--max-chars`, 5,000,000) and extraction time (`--timeout`, also spelled `--extract-timeout`, 120 seconds). A refusal says how to
raise the limit it hit (flag, Python argument and environment variable, with a value that would
fit) and names the limits checked after it, because a PDF of several thousand pages usually needs
all four raised. See [Configuration](#configuration) for the Python and environment forms.

## Many PDFs

```python
from section_anything import section_many

for r in section_many(["a.pdf", "b.pdf", "c.pdf"], "quick", max_usd_total=2.00, max_usd=0.10):
    if r.ok:
        print(r.path, len(r.tree.sections), f"${r.cost_usd:.4f}")
    else:
        print(r.path, type(r.error).__name__, r.error)
```

- `section_many(pdfs, mode, *, max_usd_total=None, on_error="record", progress=None, workers=1,
  extract_workers=1, **options)` takes paths and returns an iterator of `DocumentResult`: `path`,
  `tree` (or `None`), `error` (the exception, or `None`), `cost_usd` and `max_usd` (the cap the
  document ran with). Each PDF is read when its result is asked for, so outputs can be written as
  the run goes and breaking the loop stops it; `list(...)` collects them all. Other options go to
  `section` (`model`, `max_usd`, `over_budget`, `settings`, ...). `asection_many` is the async form.
- **Total budget.** With `max_usd_total`, each PDF's cap is the smaller of its own (`max_usd` or
  `SECTIONANY_MAX_USD_PER_DOC`) and what is left of the total. As the total runs out, paid runs are
  downgraded (standard -> quick -> free), or refused with `CostCapExceeded` when
  `over_budget="fail"`; once nothing is left, those refusals happen without reading the PDF. What is
  spent counts every model call, including those of a PDF that then failed. Free and local modes
  never spend.
- **Errors.** `on_error="record"` (the default) keeps going and records a `SectionAnythingError` in
  the PDF's result; `"raise"` raises the first one. A `ConfigError` (unknown mode, no API key, a
  model with no price) is always raised, before any PDF is read: it would fail every PDF the same way.
- By default PDFs run one at a time, in the order given. Extraction already runs in a worker
  process, and one at a time keeps a laptop usable and the total budget exact. `progress(fraction,
  message)` reports on the whole run.
- **Several at once (`workers`, `extract_workers`, both 1 by default).** With `section_many(...,
  workers=4)` (`--workers 4`; at most 16), up to that many `quick` or `standard` PDFs wait on their
  model calls at the same time, so a batch can take less time as far as the provider's rate limits
  allow (not yet timed with a real model). Results still come in input order, and each PDF starts with its own cap and options. Only
  the waiting overlaps: reading the PDFs runs for `extract_workers` PDFs at a time
  (`--extract-workers`; at most 4; it counts only with `workers` above 1; each runs a worker process
  that can take a lot of memory, so raise it only with memory to spare; with `page_workers` too, at
  most 4 worker processes run at once), and the rules run one PDF
  at a time, so in `free` mode `workers` gains little. A PDF's result is the same as one at a time
  unless one of its calls nears its time limit: another PDF's rule work pauses the reading of its
  answer, so the call can be cut and sent again (an extra attempt, which the provider may bill) or,
  with a short time limit, fail. PDFs run one at a time anyway, with a warning, when `max_usd_total`
  or `llm_stall_seconds` is set, and for local and browser models and a custom `base_url`.

On the command line, a folder or several PDFs run in folder mode, with one output per PDF in
`-o DIR`:

```sh
section-anything papers/ -o out/                              # out/<name>.md for each papers/*.pdf
section-anything papers/ -o out/ --recursive --format json    # subfolders too: out/sub/<name>.json
section-anything papers/ -o out/ --mode quick --max-usd-total 2  # at most $2 for the whole run
section-anything papers/ -o out/ --skip-existing              # resume: skip PDFs already written
section-anything a.pdf b.pdf -o out/                          # several files
```

- A folder's PDFs (`*.pdf` in any case; hidden files and folders left out) keep their place below it,
  so `papers/a/x.pdf` and `papers/b/x.pdf` give `out/a/x.md` and `out/b/x.md`. PDFs named on their
  own go straight into `out/`; names that would still clash (ignoring case) get `-2`, `-3`, ...
- Each output is written as soon as its PDF is done, through a temporary file, so a stopped run can
  be resumed with `--skip-existing`. A PDF that failed leaves no output and is retried.
- One line per PDF and a total (PDFs done, failed and skipped, model calls, cost) go to stderr,
  unless `-q`.
- `--recursive`, `--skip-existing`, `--max-usd-total`, `--workers` and `--extract-workers` are for
  folder mode only; with a single file they exit with code 2. A single file works exactly as before.

## PDFs as bytes

`section`, `asection` and `extract_pdf` also take the PDF itself: `bytes`, `bytearray`,
`memoryview` or a binary file-like object (an open file, `io.BytesIO`, an upload stream). This is
for data platforms and serverless functions that hand over a file's bytes, not a path.

```python
tree = section_anything.section(pdf_bytes)  # from object storage, a request body or a table column
with open("paper.pdf", "rb") as f:
    tree = section_anything.section(f)      # read to the end once and left open
```

- The size cap is checked on the bytes before anything is written to disk. A stream over the cap
  is read to the end to measure it, but no more than the cap is kept in memory.
- Data without a `%PDF-` header in its first 1,024 bytes is refused with `PdfError`.
- The bytes then go to a private temporary file (its own folder, readable only by the current
  user), so the page, text, time and memory limits and the extraction worker apply as for a path.
  The file and its folder are removed afterwards, after an error or a timeout too.
- Errors call the document "PDF", never by the temporary file's name.
- `section_anything.PdfInput` is the type of everything these functions accept.

## Use with Docling

Opt-in, for when you already run [Docling](https://github.com/docling-project/docling). Pass its
output in one of two ways. Neither needs docling-core: the `DoclingDocument` object, its JSON as a
dict (`doc.export_to_dict()`) and a JSON file saved with `doc.save_as_json(...)` all work.

```python
from docling.document_converter import DocumentConverter

doc = DocumentConverter().convert("report.pdf").document

tree = section_anything.section("report.pdf", docling=doc)  # a PDF with a text layer: Docling's labels as hints
tree = section_anything.section(doc)                        # a scanned PDF: Docling's text as the lines
```

```sh
section-anything report.pdf --docling report.json    # hints
section-anything scanned.json                        # the Docling document itself
```

- **Hints** (`docling=`): the PDF is read as usual, so its fonts, bookmarks and printed table of
  contents still count. Lines Docling labels `section_header` or `title` become heading candidates
  whatever their style, and its page headers and footers are treated as running headers and
  footers. In `free` mode, styled lines Docling labels as body text, list items, captions or code
  are not taken as headings; lines outside every Docling box keep their own style. `quick` reviews
  the candidates as usual. `standard` reads every line anyway, so only the page headers and footers
  change what it sees. `auto` runs `free` with the hints and decides on that result.
- The hints must be Docling's output of the same PDF. When too few of the PDF's lines match the
  text in Docling's boxes, `section` raises `ConfigError`. A Docling run on some of the pages gives
  hints for those pages only.
- **A Docling document as the input** (`section(doc)`): for a Docling document made from a PDF or
  from scanned pages. Docling gives no font sizes, so heading levels come from Docling's own levels
  when they differ (its heading-hierarchy stage), and otherwise from the height of each heading's
  box. `tree.text` puts Docling's page headers first and its page footers last on each page. The
  page and character caps apply; the file-size cap and the extraction worker do not, as no PDF is
  read. Its tables come out as Markdown tables (see below).
  With `auto`, Docling's levels are not counted as outline evidence for its own headings, so Free's
  confidence rests on numbering, style and heading names (with pages or without).
- **A Docling document without pages** (one that Docling made from a Word, HTML, Markdown, AsciiDoc
  or plain-text file, whose items carry no page numbers) works too, so long documents written in
  those formats can be sectioned without a PDF. Only Docling's body layer is read, in Docling's
  order: what Docling keeps outside it (a Word file's headers, footers, comments, hidden text,
  footnotes and endnotes; a web page's `<title>` and the text its HTML reader sets apart before the
  first heading) is in no output, and `tree.warnings` gives the number of notes and words left out
  this way. A paragraph or heading that Docling stores as runs of bold, italic, linked or code text
  is one paragraph or heading. In `free` mode the sections are the headings Docling labels, a
  contents list's own heading aside; levels come from Docling's levels, starting at 1 (at 2 when a
  document has one title and one heading level), and when a document has several titles each title
  starts a top-level section (in a Word file whose headings use two or more levels, the headings
  keep their levels beside the titles). Text before the first heading is a front-matter section;
  when no heading is found, all the text is one, with a warning. Nothing about pages is made up:
  `tree.pages` is 0; `page_start`, `page_end` and `heading_bbox` of each section, the page fields of
  each chunk, all page labels, and the `page` of each reference, note and possible miss are None; the Unstructured
  export has no `page_number` or `coordinates`, and `to_docling_document()` has no provenance;
  `tree.warnings` says so. The running header and footer rules need pages and are off. The page cap
  does not apply; the character cap does. Known gaps, among others: page furniture that Docling
  keeps in the body (a site's navigation or sidebar, a footer that holds a heading) is read as text
  and sections; a heading named Contents is left out only when at least half the lines under it
  equal later headings, so other contents lists keep their heading as a section; bold paragraphs
  without heading styles are not headings; Word footnotes, endnotes and comments are left out; a
  code block is one paragraph. [Known limits](https://github.com/Omniwot/section-anything/blob/main/docs/LIMITS.md)
  lists every known gap. Tested with Docling
  2.158 in `free` mode on 24 made-up files of these formats, on 612 README files and on 61 real web
  pages and 39 real Word files not used while building: in those real files, 0 of 61 and 0 of 39
  lost a Docling heading (headings named like a contents list aside) or a body word (the figures are
  in the changelog). The model modes were not run on such documents. As hints for a PDF
  (`docling=`), such a document gives no hints.
- **Tables** of a Docling document passed as the input, with pages or without, are Markdown tables in
  `section_bodies()`, `to_markdown(body=True)`, the chunks, the exports to Unstructured and Docling, and
  the LangChain, LlamaIndex and Haystack loaders: a line per row, the cells between bars, a rule line
  under the first row, which is taken as the header row. `tree.text` keeps the words alone, a line per
  row. A table of one row or one column stays words, and so does one with a cell that holds paragraphs
  of its own (a table used for layout) or with text in more than 50 columns. The
  [Known limits](https://github.com/Omniwot/section-anything/blob/main/docs/LIMITS.md#docling-input)
  say what else is and is not printed.
- `docling=` belongs to one PDF: `section_many` and folder mode refuse it. The MCP server does not
  take Docling output yet.

### Notes set apart (`separate_footnotes`, experimental)

Off by default, and only for a Docling document as the input. In long documents a note printed at
the foot of a page otherwise lands in the middle of a sentence that runs onto the next page.

```python
tree = section_anything.section(doc, separate_footnotes=True)
tree.sections[3]["footnotes"]   # [{"text": "12 See the field notes.", "page": 7, "marker": "12", "found_by": "marker"}]
for chunk in tree.chunks():
    chunk.text, chunk.footnotes  # the text without the notes; the notes this chunk's text refers to
```

```bash
section-anything report.json --separate-footnotes --format json
```

- The items Docling labels as footnotes are taken out of the text that chunks, Markdown bodies and
  the exports use, so the sentence reads whole. Sections, `tree.text` and character offsets do not
  change.
- Each note is kept once: in the `footnotes` of the section whose text refers to it, and on the
  chunk that holds that text. A note goes to the place where its marker ("12", "( 3 )", "*")
  appears on its page; when no single place is found, it stays where Docling put it (`found_by` is
  `"marker"` or `"position"`).
- It goes by Docling's labels alone: a note that Docling did not label as a footnote stays in the
  text, and text that Docling wrongly labels as a footnote is moved out and listed as a note.
- With a PDF as the input (with or without `docling=`) the option changes nothing and adds a line
  to `tree.warnings`.
- Markdown output does not print the notes, and `to_unstructured_elements()` and
  `to_docling_document()` leave them out; they are in `to_dict()` / `to_json()` and on the chunks.
- A Docling document without pages: notes that Docling keeps in the body layer are set apart as
  above, with `page` None. Word footnotes and endnotes are outside it (Docling 2.158 keeps them
  after the body, without their markers), so they are not read and cannot be listed;
  `tree.warnings` gives their number. Checked on made-up files only, not on real Word notes.
- Experimental: checked on documents converted by one Docling version. The option, the field names
  and where a note is placed may change.

## Output

`tree.sections` is a list of dicts in reading order:

| Key | Meaning |
|---|---|
| `number`, `title` | numbering as printed (`"2.3"`, `"Chapter 4"`, or `""`) and the heading text |
| `level` | 1 = top level, 2 = its subsections, ... The document title (flag `doc_title`) is level 1, beside the top divisions (a document's top-level parts), in every mode |
| `page_start`, `page_end` | 1-based physical pages; None for a Docling document without pages |
| `start`, `end` | character range of the section's own text in `tree.text` (up to the next heading) |
| `flags` | `doc_title` (the document's own title), `front_matter` (text before the first heading), `generated_title` (`standard` wrote a title for text that has no printed heading), `kept_strong` (`quick` or `standard` left out a heading Free had strong evidence for, and it was put back: see `keep_strong` under Settings), `from_contents` (added by the opt-in contents check), and the checks of the model modes' answers: `start_marker_fuzzy` (the section's start was found only by a fuzzy match), `start_marker_not_found` (not found; the section starts where the model's line points), `end_marker_not_found` and `end_mismatch` (`standard`: the end the model gave was not found, or disagrees with the next heading), `title_not_in_text` (a title the model read from the text is not near the section's start) |
| `confidence` | `free` only: 0 to 1, how much of Free's own evidence backs the heading (the PDF's outline lists it; its style is used on several pages and for little else; its number follows the previous one; a standard name such as References; not over ten words). A ranking within a document, fitted mostly on papers and READMEs, not a probability. `None` for front matter and in the model modes |
| `parent` | index in `tree.sections` of the nearest enclosing section, or `None` |
| `heading_path` | headings from the outermost enclosing section down to this one: `["1 Introduction", "1.1 Scope"]`. The document title's path is the title alone and front matter's is empty; neither is a parent |
| `heading_bbox` | where the heading is printed: `{"page": 4, "x0": 65.91, "y0": 545.84, "x1": 128.24, "y1": 560.24}`, PDF points from the page's bottom-left corner (the union box when a heading wraps onto several lines; a Docling-document input keeps Docling's own box). `None` for front matter, for a title a model wrote (flag `generated_title`), which is printed nowhere, and for a Docling document without pages |
| `page_start_label`, `page_end_label` | the labels of those two pages (`"iv"`, `"A-3"`, `"12"`), or `None` (see [Page labels](#page-labels)) |

- `tree.to_markdown()`: the document title as `#`, every other heading as `#` x (level + 1),
  capped at six. `to_markdown(body=True)` adds each section's text, reflowed into paragraphs,
  with running headers and footers removed.
- `tree.section_bodies()`: each section's body as a list of paragraphs, in the order of
  `tree.sections`, without the heading lines and the running headers and footers. It is the text
  that `to_markdown(body=True)`, `chunks()`, the exports, the MCP server and the integrations give;
  with `separate_footnotes=True` the notes are left out. Empty for a tree built by hand.
- `section_anything.heading_text(sec)` and `section_anything.markdown_heading(sec)`: a section's
  heading as one line (`"2.3 Cell Cycle"`, as in `heading_path`) and as the Markdown line
  `to_markdown()` prints for it (`"### 2.3 Cell Cycle"`; `""` for front matter). With
  `section_bodies()` they rebuild `to_markdown(body=True)` one section at a time, which is how the
  LangChain, LlamaIndex and Haystack packages build their documents.
- `tree.to_json()` / `tree.to_dict()`: the sections plus mode, model, pages, calls, tokens,
  cost, any downgrades and, for `auto`, `auto`: the mode it took (`path`), why (`reason`), Free's
  document `confidence` and the `threshold`. With `text=True` (`--format json --body` on the
  command line), each section also has `text`: exactly `tree.text[start:end]`, from its heading to
  the next heading.
- `tree.possible_misses` (also in `to_dict()`): lines with heading evidence that the result does not
  have as headings, best first, with page, text, the evidence in words and a score from 0 to 1, at
  most one per 5 pages. It is a short list to check by eye: on held-out documents it held 1% to 4% of
  the headings `free` missed, at 0.2 to 0.5 wrong entries per 10 pages.
- `tree.warnings` (also in `to_dict()` and the JSON output, and logged as warnings): what the run
  could not read, in plain words. "no readable text on 3 of 40 pages (pages 2, 17-18)" names the
  pages that gave no text while others did: blank pages, images or scans (which need OCR first), or
  text stored in a way this library does not read. Pages whose text comes out as single letters, one
  per line (printed sideways, or set from top to bottom), are named too, when they hold 150 or
  more such letters and digits in runs of four or more lines. Pages with less of it are not named
  (a form with short labels in boxes, or charts where only the axis labels or numbers are turned),
  so no warning does not mean that a document has no sideways text. A PDF with more than 5,000
  bookmarks gets a note that only the first 5,000 were read. A Docling document without pages gets
  a note that it has no page numbers, and notes when no heading was found, when footnotes or
  endnotes outside Docling's body layer were left out, and when a web page's words before its
  first heading were left out (with their numbers). Empty when there is nothing to say. A PDF with
  no text on any page is still an error.
- `tree.references()`: the internal cross-references in the text, each linked to its section
  ([Cross-references](#cross-references)).
- `tree.lookup(instruction)`: the section an instruction cites by number or title, with the
  part deeper than the tree located in its text ([Looking a section up](#looking-a-section-up-from-an-instruction)).
- `section_anything.Section` and `TreeDict` type the sections and `to_dict()`;
  `SectionTree.json_schema()` returns the JSON Schema of the JSON output.
- `tree.extraction` holds the lines with their boxes (PDF points), for highlighting.
- `section_anything.evaluate.score_sections(gold, tree.sections)` scores a result against an answer key
  that gives each section's parent path and first and last page: per gold section, whether it was found,
  whether its parent path is right and whether its page span is right, plus the predicted sections that
  match none. A small set of generated PDFs with such keys is in
  [`benchmarks/section-traps`](https://github.com/Omniwot/section-anything/tree/main/benchmarks/section-traps).

### Page labels

`tree.page_labels` lists each physical page's label (`None` for a page without one; an empty list when no page has one), and
`tree.page_labels_from` says where they are from:

- `"pdf"`: the PDF's own label table, which a PDF viewer shows. It is taken as it is, also when it differs from the printed numbers.
- `None`: the PDF has no such table, or one with only empty labels. A label is never made up from the physical page number, which
  stays in `page_start` and `page_end`.

Each section has the labels of its first and last page, and each chunk those of its four page fields.

### Chunks with a size cap

`tree.chunks(max_chars=2000, min_chars=200, overlap_chars=0, length=len, prefix=False, lead_in=False,
repeat_table_header=True)`
returns section-aware chunks in reading order, each a `Chunk` with `text`, `heading_path` (outermost
heading down to the chunk's section), `section_index`, `chunk_index` (within the section),
`page_start`, `page_end` (the pages of the chunk's sections), `text_page_start`, `text_page_end` (the pages of
the chunk's own text), `start`, `end` (that text's character span in `tree.text`), the four pages' labels (`page_start_label`,
`page_end_label`, `text_page_start_label`, `text_page_end_label`), `lead_in` ("" unless asked
for, see below) and `prefixed_text` (the heading path on top: `"3 Safety > 3.2 Storage\n\n..."`).

```python
tree = section_anything.section("report.pdf")
for chunk in tree.chunks(max_chars=1500):
    store(chunk.prefixed_text, metadata={"heading_path": chunk.heading_path, "pages": (chunk.page_start, chunk.page_end)})
```

- A section's text is its body as `to_markdown(body=True)` prints it: reflowed into paragraphs,
  heading lines and running headers and footers removed.
- A section over `max_chars` is split on paragraph breaks (blank lines), a paragraph over it on
  sentence ends, a sentence over it at a space (or anywhere, as a last resort), packing greedily.
- A Markdown table (a Docling document's tables are printed so) that is longer than `max_chars`, less
  `overlap_chars`, is split between its rows. The header row, the rule line and the first row stay
  together when the three fit in that limit. A row over the limit is split on sentence ends, a sentence
  over it at the end of a cell or at a space (or anywhere, as a last resort).
- `repeat_table_header=True` (the default): a chunk that starts further down in such a table starts with
  the table's header and the rule line. The header is the rows at the top of the table that Docling marks
  as column headers, one or several. Nothing is repeated for a table without them, as its first row can
  be a row of data, or for one whose marked rows hold only a title in one cell over several columns. The
  header counts in `max_chars`: a row that fits `max_chars` alone is cut when it does not fit beside the
  header. It is not repeated when it is longer than a third of `max_chars` less `overlap_chars`. `start`,
  `end`, the pages, `lead_in` and `footnotes` leave it out, as they do the repeated overlap, which
  follows it. With `False`, only `overlap_chars` repeats text.
- Consecutive sections under `min_chars` merge with the following sections under the same parent
  until `min_chars` is reached, never across a different parent; a last short sibling joins the
  previous chunk when that stays within `max_chars`. A merged chunk's `heading_path` is the
  parent's, and the sections' own headings are in its text.
- A heading with no body of its own is one chunk whose text is the heading, so a PDF of headings
  gives chunks rather than nothing.
- `page_start` and `page_end` are the pages of the chunk's sections, so every piece of a long section
  gets the whole section's pages. `text_page_start` and `text_page_end` are the pages its own text is
  printed on (not the heading path, a repeated table header, the repeated overlap or the lead-in): a
  piece in the middle of a 40-page chapter gets its one or two pages. `start` and `end` give the same
  text's span in `tree.text`. A merged section's heading counts as printed on its heading lines; a
  heading whose section has no line of its own takes its section's pages, with no span. Both are None for
  `chunk_sections` on plain section dicts, whose text carries no positions.
- `overlap_chars` > 0 repeats that much of the previous chunk's tail (from a word boundary; in a
  Markdown table, from the start of a row, unless the row itself is cut) at the start of the next
  chunk of the same section; chunks stay within `max_chars`, so a paragraph or table is then split
  when it is longer than `max_chars` less `overlap_chars`.
- `length` measures `max_chars`, `min_chars` and `overlap_chars`: `len` by default, or a token
  counter, for example tiktoken's `length=lambda s: len(enc.encode(s))`.
- `prefix=True` puts the heading path into `text` itself.
- `lead_in=True` (off by default) carries the line that introduces a list into a chunk that starts
  with an item of that list, or inside one, when that line is in an earlier chunk of the same
  section: the chunk's `lead_in` holds it and `prefixed_text` shows it on its own line above the
  text. A chunk starting at "(ii) Record the result of step 5 in the log." gets "2.) Apply the
  following changes to Method 2:", so its items read on their own. The line is the last sentence
  that ends in ":", a dash, "as follows" or "the following" (or that runs into the list's first
  item) and whose list has items of the same kind as the chunk's item, found by looking back over
  list items (and the paragraphs that continue them) within the chunk's own section; at most 300
  characters; not counted in `max_chars`. With `overlap_chars`, the chunk's own first paragraph
  (after the repeated tail) decides. The rows of a Markdown table are not read as list items; a list
  inside a cell is, and only its own row can introduce it. `text` does not change. With the default,
  `lead_in` is "" on every chunk and `prefixed_text` is the heading path and the text.
- `section_anything.chunk_sections(sections, ...)` does the same on section dicts with `text`
  (as `to_dict(text=True)` gives), for trees loaded back from JSON. That text is the document's
  own, line by line: a Docling document's tables are words in it, not Markdown tables. It has no
  `repeat_table_header`: plain text does not say whether a table's first row is a header.

Pure Python, deterministic, no model and no extra package. The LangChain loader and LlamaIndex
reader take `chunk=True` or a dict of these options.

### Cross-references

`tree.references()` finds the phrases in the sections' text that point at another part of the same
document ("see Section 4.2", "Sections 3 to 5", "paragraphs (a) to (c)", "Appendix B", "this
chapter") and links each to the section it names. Rules only: no model, nothing leaves the
machine, the same result every time.

```python
tree = section_anything.section("rfc9716.pdf")
for ref in tree.references():
    src = tree.sections[ref["source"]]
    print(src["number"], ref["text"], ref["status"], [tree.sections[t]["number"] for t in ref["targets"]])
# 4.1 Section 7.2 resolved ['7.2']
# 4.1 Appendix A resolved ['Appendix A']
# 6 Section 3.1 external []          <- "Section 3.1 of [RFC7230]"

tree.references_from(7)   # the references in section 7's text
tree.references_to(12)    # the resolved references that point at section 12
```

Each reference is a dict (`section_anything.Reference`):

| Key | Meaning |
|---|---|
| `source` | index in `tree.sections` of the section whose text holds the reference |
| `start`, `end` | character range in that section's own text (`tree.text[sec["start"]:sec["end"]]`) |
| `text` | the matched words, whitespace collapsed: `"Section 4.2"`, or `"5"` for a later member of a list |
| `expression_start`, `expression_end` | range of the whole expression the item belongs to (`"Sections 3, 5 and 9"`) |
| `page` | 1-based page the reference starts on; None for a Docling document without pages |
| `kind` | `single`, `range`, or `relative` (read from where it stands: "this Part", "subsection (2)") |
| `label`, `number` | the structural word (`"section"`, `"appendix"`, `"paragraph"`) and the number as written, list members and ranges filled in: `"12(3)(b)"`, `"4 to 7"` |
| `status` | `resolved`, `ambiguous`, `unresolved` or `external` |
| `reason` | why it is not a plain link: `several_candidates`, `local_numbering`, `no_such_number`, `no_such_title`, `no_such_label`, `no_enclosing_label`, `external_context`, `quoted_text`, `target_document_unclear`, `direction_mismatch`, `range_out_of_order`, `named_document`, `citation`; `target_deeper_than_tree` on a partial link |
| `targets` | resolved: the target section's index; for a range every covered section, in order |
| `range_start`, `range_end` | range: the sections of its two ends |
| `partial`, `remainder` | the exact target is deeper than the tree ("section 12(3)(a)" where the tree stops at 12): `targets` is the nearest section that exists and `remainder` the rest of the path, `"(3)(a)"` |
| `candidates` | ambiguous: the sections that carry the number, nearest first |

- **The words come from the document.** The labels its headings carry ("Part 2", "Appendix B",
  "Annex IV", "Lesson 3") are read as written; the unit words (section, clause, article,
  paragraph, chapter, with their plurals and short forms: "Sec.", "§", "ss.", "para.") name its
  bare numbers ("4.2", "12"). Nothing depends on the type of document.
- **Lists, ranges and nested paths.** "sections 3, 5(2)(a) to (c) and 9 to 11" gives one link per
  member; a range has its two ends and every section it covers; "(b)" after "12(3)(a)" is 12(3)(b).
- **Relative references** are read from the referring section outwards: "this Part" is the Part it
  is in; "subsection (2)" and "paragraph (b)" are inside the referring section (a partial link to
  it, unless the tree has sections numbered "(2)"); "paragraph 3 of Appendix B" and "section 4 of
  this Part" are looked up inside that division only.
- **Another document is never linked.** "Section 3.1 of [RFC7230]", "[RFC7230], Section 3.1",
  "Section 2 of RFC 7841" and 'Section "Overview" in the Regex manual' are `external`, as is a
  reference whose "of" names nothing readable ("Section 5.6 of )": a PDF can print a link's words
  elsewhere on the page). "hereof", the document's own title and the name its running head prints
  ("Section 4 of RFC 9716" inside RFC 9716) mark a reference as this document's.
- **Read as printed.** Pieces of one printed line that the PDF draws apart are put back in order,
  a word hyphenated at a line end ("see Sec-" / "tion 4.10") is joined, and a wrapped reference's
  number alone on its line is read. A section named by its quoted title ('Section "Security
  Considerations"') is looked up by title.
- **Nothing is guessed, and nothing is dropped.** A number that several sections carry (numbering
  that restarts in each Part or Appendix) is resolved only when the text says which ("of Part 2"),
  or the reference stands in the body among its own run of numbers; otherwise it is `ambiguous` with
  its candidates. A reference with no target stays in the list as `unresolved` with its reason.
- **Not read:** headings, contents lists, running headers and footers, and lines that only print
  a label ("Chapter 3: Using libtool"). Text inside quotation marks, text that says it changes another
  document ("after section 4 insert") and bare numbers that follow the
  name of another document are reported as `unresolved` (`quoted_text`, `external_context`), not linked.
- `tree.to_json(references=True)` / `to_dict(references=True)` add the list as `references`; the
  default output is unchanged. `section-anything doc.pdf --references` prints the references as
  JSON, each with its range in the whole text (`document_start`, `document_end`) and its target
  sections written out (index, number, label, title, first page).
- `section_anything.find_references(sections)` does the same on section dicts with `text`. Its
  `review=` argument takes a function that gets the finished list and returns the one to use.
- **Expansion is optional and off by default.** `tree.chunks(expand_references=2,
  reference_chars=500)` gives each chunk a `referenced` list: up to two of the sections its text
  refers to, each with `section_index`, `heading_path`, the first 500 characters of its body and
  `truncated`. The chunk's own `text` does not change. Only resolved links are followed, one step.

Limits: English wording only. References by title alone ("see Installation"), to the next or
previous section, and to tables, figures and equations are not read. A link is only as good as the
sections: a heading the tree lacks cannot be a target (the reference is then `unresolved`, or a
partial link to the section above it), and text placed in the wrong section resolves its relative
references from there.

Measured on xref-bench, text-only track (link-stripped PDFs, references and targets from the
publishers' source markup; RFCs and GNU manuals only), test split, one
pre-registered run of release 0.1.12's resolver with `free` sections and no model: 130 documents
(116 RFCs, 14 GNU manuals), 8,242 scored references, end-to-end F1 (found and resolved correctly)
0.905 against 0.709 for the benchmark's regex baseline (+0.197, 95% interval +0.152 to +0.253).
The benchmark and the resolver come from the same project, and nothing was measured on other
kinds of document.

### Looking a section up from an instruction

`tree.lookup(instruction)` answers the other direction: given a line that cites a part of the
document ("Refer to section 2.2.4.1(b) paragraph 3", "In chapter 2: see item 4", "sec. 3A", "Check
the 'Storage conditions' section"), which stored section is meant. The number is read with one
generic pattern and looked up in a table keyed by section number: the exact printed form first
("298C" is not "298(c)" when both exist), then the normalised form ("2a", "2A" and "2(a)" are one
form), then the longest stored parent, so a citation deeper than the tree lands on the section that
contains it, with the rest located in that section's text as a character span. Label words are not
matched by name: the document's own headings say which word names which depth, so "section 3
paragraph 2" is 3.2 in a document numbered that way, and "section 3" is not "Part 3". Only a word
the headings print is held to its kind: "Part II" is not "Chapter II" in a document with parts
(nothing is returned when no Part II is stored), and a bracketed part stays in the heading that
prints the cited word ("Section 18(2)" is Section 18 with the remainder (2), not a heading "18.2."
printed in an appendix); "section" names any heading. A number
that several sections carry is narrowed by the stated context ("In Appendix B, section 2";
"Section 3 of Part 2") and by the depth and label of the heading; a number unique in the document
wins outright. A chain joined by "of" is read from the outer end inward ("item (e) of paragraph (1)
of section 8" is section 8, then (1), then (e)), an inner number that already carries the outer one
is read as written ("Part 2.4 of Chapter 2" is 2.4, not 2.2.4), a part after a comma stays in the
unit before it ("section 2(1), item (26)" is in section 2, not section 26), and letter-prefixed
numbers ("S1.3.1", "A1.2") are numbers. A reference with no number is found by its title. Rules
only, no model, the same result every time.

Back matter (appendices, annexes, schedules, exhibits, attachments, forms, enclosures) often repeats
the main text's numbers: "section 3(1)" can match section 3 and item 3 of an appendix. A heading
opens such a part when it starts with the word and its number or letter ("APPENDIX C", "Appendix B:",
"Attachment 2", "SECOND APPENDIX"), and a section is in back matter when it or a heading above it opens
one; in a flat tree, where sections have no parents, everything after the first top-level heading
that opens a numbered schedule, annex or appendix is (or, when there is none, a numbered form,
exhibit, attachment or enclosure, so that "Exhibit 1: Revenue" in the body of a report does not
count). When several sections still carry the cited number, a citation that names a part
("Appendix B, item 3", "item 1 of Appendix B") or a `context` that names one keeps the ones
inside it, and one that names none keeps the one in the main text. That answers only when exactly one is left, and never
picks a heading that prints another label word ("section 6(2)" is neither "Chapter 6" nor "Appendix
6"); otherwise the result stays ambiguous. A path that matches only through a part's number ("6(1)"
read as item 1 of Appendix 6) gives way to the main text's section 6 when the citation names
no part. A lettered number that is not stored ("19T") lands on the stored number before it in its
series ("19M") when the document stores others of the series, with a `note` saying so (lower-case
insertions follow their letter: "27da" lands on 27d); without a series the parent fallback answers
as before ("52B" is 52 with the remainder (b)).

When a section's `number` is empty but its heading carries one elsewhere, the lookup reads it from
there without changing the tree: the start of the title ("Section 7b Monitoring" is 7b, so a citation
of 7b lands on it rather than on its parent 7; also "2.2.4: Calls", "Appendix A.2. Forms" and "§ 4.2
Scope.", where "§" is the label word "section", so "§ 4.2(b)" lands on § 4.2 with the
remainder (b)) or the start of the first body line in documents that print the number after the title ("Training" /
"24. Each team must ..."), accepted only when the sibling sections show the same run of increasing
numbers, so a body that starts with a numbered list is not read as one. A lettered number in a title
needs the same kind of support, its predecessor printed ("11A. Backups" after "11", "11B Restores" after
"11A"), and so do appendix letters printed without a dot, which must run on from A, three or more ("A
Dataset Construction", "B Evaluation Protocol", "C Prompts"); "A Note on Terms", "5G: Networks" and
"3D printing" stay titles. The result's `section_number` and `section_title` report the found section as the
lookup sees it, and `section_anything.section_numbers(sections)` gives that number for every section.

```python
tree = section_anything.section("handbook.pdf")
hit = tree.lookup("Refer to section 2.2.4.1(b) paragraph 3.")
sec = tree.sections[hit["sections"][0]]
print(sec["number"], sec["title"], hit["step"], hit["remainder"])
# 2.2.4 Shelving parent (1)(b)
span = (sec["start"] + hit["remainder_start"], sec["start"] + hit["remainder_end"])  # where "(b)" starts in tree.text

tree.lookup("Check the 'Cold storage' section.")["step"]   # 'title'
tree.lookup("See section 2.", context="Appendix B")         # the context scopes the number and is never the answer
```

The result (`section_anything.Lookup`) carries `sections` (one index; several when the step is
``ambiguous``; none when ``none``), `step` (``exact``, ``parent``, ``context``, ``title``,
``choice``, ``fallback``, ``ambiguous`` or ``none``), the cited `number`, the `remainder` with its
span in the section's own text, ranked `candidates` (up to `limit`, default 15), a `note`, the
found section's `section_number` and `section_title` as the lookup sees them, and `is_named_section`
(whether that section is the one named or a nearby one; see the limit below). What
is still ambiguous is returned as candidates rather than guessed. An optional `choose(instruction,
candidates)` callable is called with the few candidates when the rules leave several, and with
every section when they find none, and returns a section index or None: the place for a model call
or a question to the user, kept outside the library so that the default stays free and
deterministic. `section_anything.lookup_section(sections, instruction)` does the same for section
dicts, and `SectionIndex` builds the table once for many lookups.

One limit to know: when the named section is missing from the tree (a heading the tree merged into
another or did not find), the lookup still returns a nearby section by default, such as the parent of the
cited number. The result's `is_named_section` says which case it is: True when the one section returned is
the section the citation names itself, False when a nearby section answers instead (and when several or none
are returned). When one nearby section answers, `note` says so in words too, after any text it already
carries: "section 4.1.2 is not in the tree; nearest is 4.1", or, when the cited section is stored and only a
part below it is not a section, "paragraph 2 of section 2.1 is not a section in the tree; section 2.1 holds
it". With `strict=True` a nearby section is not returned at all: `sections` is empty, `step` is
``none``, `note` carries the same words (it ends "section 2.1 is the nearest" where the default says "is
returned", when the part was not found in the section's text) and `candidates` lists the nearby sections first.

```python
hit = tree.lookup("Section 4.1.2")                 # 4.1.2 is not in the tree, 4.1 is
hit["sections"], hit["step"], hit["is_named_section"]   # ([12], 'parent', False): section 4.1, not the one named
hit["note"]                                        # 'section 4.1.2 is not in the tree; nearest is 4.1'
hit = tree.lookup("Section 4.1.2", strict=True)
hit["sections"], hit["note"]     # ([], 'section 4.1.2 is not in the tree; nearest is 4.1')
```

A part deeper than any heading ("4.1(b)" in a document whose headings stop at 4.1) and a section the tree is
missing look the same to the lookup, so both give False, and nothing under `strict=True`. `strict` is off by
default for that reason: a reference with a part deeper than any heading, such as "4.1(b)", is answered by
section 4.1 today and would return nothing under `strict`. Two cases are not caught: a tree that stores another heading under the cited number (a
contents line kept as a section) and a tree that puts a heading under the wrong parent, so that "6.1" under "7"
reads as 7.6.1; both come back as the named section. On the RFC errata benchmark below (0.1.16 trees), every
single section the lookup returns for the 1,705 checked numbers is marked True (1,700 of them the right section
with its printed number and title), so `strict=True` returns the same sections there; with the right section
deleted from the section list, 1,700 of 1,701 lookups were marked False or returned nothing, and one returned a
section nested under the wrong parent as the named one.

Measured on a fresh held-out set built before the library was run on it (pre-registered rule; measured
on 0.1.14, and 0.1.15 scores the same): 1,152 references generated from the section tables of 46 public
documents (specifications, software manuals, reports, papers, books and textbook excerpts; the trees from
`free` where no gold structure exists), gold known by construction. Rules only: 0.992
of references land on the gold section (95% interval 0.985 to 0.996), 99.6% answered, against 0.920
(0.903 to 0.934) for a Claude Haiku 5.5 call that sees the whole section list; with a Haiku call over
the few remaining candidates, 0.994. On 154 Haiku-written instructions, 0.974 against 0.942. Giving
Haiku the 15 best candidates instead of the rules' answer is worse (0.963): the gold section is among
the 15 for 99.5% of references, but the model then picks a neighbour, most often reading "section 2.3,
paragraph 2" as the second subsection of 2.3. The references are template-written from the trees
themselves, and the remaining errors are mostly numbering that the `free` trees read off figures and
running text.

On a benchmark you can rerun
([`benchmarks/rfc-errata-lookup`](https://github.com/Omniwot/section-anything/tree/main/benchmarks/rfc-errata-lookup)),
built from the sections that RFC errata name, the references are plain section numbers from a form field ("4.1",
"Appendix A.2"), so it tests the tree and the number matching more than reading a written instruction. Held out for
0.1.15 (pre-registered; 400 older RFCs rendered to PDF from their text, none used in its development, with 510 targets
drawn and frozen before the 0.1.15 release candidate existed): of the 456 targets whose printed heading and errata quote were
checked, 0.1.15's trees give 440 a section of their own (96.5%; 0.1.14: 72.6%), and the lookup returns all 440 with
their printed number and title (100%, 95% interval 99.1% to 100%), so 96.5% end to end (94.6% to 98.2%; 0.1.14:
71.9%). On the same 440 targets, Claude Haiku 5.5 choosing from the full section list returned 434 (98.6%), and a
naive script that matches the first number exactly 435: once the section is in the tree, a bare number is easy to
match, and most of the change from 0.1.14 is the tree's. On the benchmark's own 1,999 targets, where 0.1.15 was
developed (so not held out), 0.1.15 returns the named section with its printed number and title for 99.7% of 335
targets in the publisher's PDFs and 99.7% of 1,370 in older RFCs rendered from their text, 97.9% of 1,396 end to end
on the rendered RFCs; the pre-registered 0.1.14 run there scored 98.8% and 97.3% (81.9% end to end), against 97.0%
and 95.3% for Haiku.

### Use Docling's or Unstructured's chunkers

To chunk with Docling's or Unstructured's own section-aware chunkers instead, export the tree to
their formats and run them on these headings.

Unstructured (`pip install unstructured`; the export itself needs no extra):

```python
from unstructured.chunking.title import chunk_by_title
from unstructured.staging.base import elements_from_dicts

tree = section_anything.section("paper.pdf")
elements = elements_from_dicts(tree.to_unstructured_elements("paper.pdf"))
chunks = chunk_by_title(elements, max_characters=1500)
```

Docling (`pip install "section-anything[docling]" "docling-core[chunking]"`):

```python
from docling_core.transforms.chunker.hybrid_chunker import HybridChunker

tree = section_anything.section("paper.pdf")
doc = tree.to_docling_document("paper.pdf")
for chunk in HybridChunker().chunk(doc):
    print(chunk.meta.headings, chunk.text[:60])
```

- `to_unstructured_elements()` returns Unstructured's element dicts (its JSON format): a `Title`
  per heading, then a `NarrativeText` per body paragraph. A `Title`'s `category_depth` is 0 for
  the document title and level - 1 for other headings; `parent_id` points to the enclosing
  heading. Front matter has no `Title`. Each element has `page_number` and `coordinates`, except
  for a Docling document without pages.
- `chunk_by_title` starts a chunk at every `Title`. By default it also merges short sections into
  one chunk; `combine_text_under_n_chars=0` keeps every section apart.
- `to_docling_document()` returns a `DoclingDocument`: the document title as a `TitleItem`, other
  headings as `SectionHeaderItem`s at their level, and body paragraphs as text items under their
  heading, with page, box and character span (none for a Docling document without pages).
- `HybridChunker` gives each chunk `meta.headings`: the document title, then the section's
  `heading_path`. Its default tokenizer downloads a Hugging Face model; pass `tokenizer=` to use
  another.
- The body text is what `to_markdown(body=True)` prints. Tables, figures and lists come through as
  plain paragraphs. When the input was a Docling document, a table is a paragraph that holds a
  Markdown table, still a `NarrativeText` or a text item, not a table of that format.

## MCP server

`pip install "section-anything[mcp]"` adds `section-anything-mcp`, an MCP server on stdio for
Claude Code, Claude Desktop, Cursor and other MCP hosts:

```sh
claude mcp add --transport stdio section-anything -- section-anything-mcp --max-usd 0.10
```

| Tool | Returns |
|---|---|
| `outline_pdf(path, mode="free", model=None, max_usd=None)` | the outline as text: a first line with the mode that ran, then one line per section with its index, heading (as Markdown) and pages |
| `section_pdf(path, mode="free", model=None, max_usd=None)` | the `to_dict()` output: every section with level, pages, `parent`, `heading_path` and span, no text |
| `read_sections(path, indexes, mode="free", ..., max_chars=20000, referenced=0)` | the chosen sections' text, reflowed as `--body` prints it (at most 50 per call). With `referenced=N` (off by default, at most 20), also up to N sections that their text refers to ("see Section 4.2"), in `referenced`, each with `referenced_by` and its text cut at `referenced_max_chars` (2,000) |
| `estimate_cost(path, max_usd=None)` | calls, tokens and dollars for each mode, without calling a model |

- All four are read-only. Results are cached (the last 8 PDFs and modes), so `read_sections` after
  `section_pdf` does not extract or pay again.
- Paid modes use the API keys in the server's environment and are capped per document by
  `--max-usd` (default 0.50); a call can lower that cap, not raise it, and `--max-usd 0` keeps every
  run in free mode.
- `--root DIR` (repeatable) limits the folders the tools may open; paths must be absolute `.pdf`
  files.
- Errors (no text layer, no API key, unknown mode, a path outside `--root`) come back as tool errors
  the agent can read.
- Section text is the PDF's content: the server's instructions tell the agent to treat it as data.

## Configuration

Every setting can be passed in code or set as an environment variable `SECTIONANY_<NAME>`.
Arguments win over the environment, with one exception: a variable set to a value that is not valid (for example
`SECTIONANY_MAX_USD_PER_DOC=abc`) is refused even when a `section()` argument or a command-line flag sets the
same setting (a `Settings(...)` argument does replace it). Two settings also take a shorter environment name, the
same as their `section()` argument and command-line flag: `SECTIONANY_MAX_USD` (`max_usd=`, `--max-usd`) and
`SECTIONANY_EXTRACT_TIMEOUT` (`extract_timeout=`, `--extract-timeout`); the long names keep working and win when
both are set, and an empty shorter name counts as unset. **No `.env` file is read, and nothing is ever written to
`os.environ`.**

| Setting | Default | |
|---|---|---|
| `SECTIONANY_PROVIDER` / `provider=` | (from the model) | `openai` or `anthropic`; unset, `claude-*` models use Anthropic and all others OpenAI-compatible endpoints (see [Providers](#providers)) |
| `SECTIONANY_API_KEY` / `api_key=` | (none) | Falls back to `OPENAI_API_KEY` only while `base_url` is OpenAI's own endpoint, and for Claude models to `ANTHROPIC_API_KEY` only while requests go to Anthropic's own endpoint |
| `SECTIONANY_BASE_URL` / `base_url=` | `https://api.openai.com/v1` | Any OpenAI-compatible endpoint with JSON-schema outputs; always passed explicitly to the client. Left at the default, Claude models go to `https://api.anthropic.com`; set it to put a gateway or relay in front of either provider |
| `SECTIONANY_QUICK_MODEL`, `SECTIONANY_STANDARD_MODEL` / `model=` | `gpt-6-luna`, `gpt-6-luna` | the models all published scores used; `gpt-6.1-sol` is also priced (see [Modes](#modes)) |
| `SECTIONANY_LOCAL_MODEL` | (none) | Ollama tag for `local` |
| `SECTIONANY_OLLAMA_BASE_URL` | `http://localhost:11434/v1` | |
| `SECTIONANY_PRICES` / `prices=` | built-in list | JSON `{"model": {"input": 2.0, "output": 10.0, "cached": 0.1}}`, USD per 1M tokens, merged over the built-in list. Optional: `cache_write`, `cache_write_1h`, and `long_prompt_tokens` with a `long_prompt` price for longer prompts |
| `SECTIONANY_MAX_USD_PER_DOC` or `SECTIONANY_MAX_USD` / `max_usd=` / `--max-usd` | `0.50` | per-document cost cap |
| `SECTIONANY_OVER_BUDGET` / `over_budget=` | `downgrade` | or `fail` |
| `SECTIONANY_MAX_MB` / `max_mb=` / `--max-mb` | 100 | file size in MB; a larger file is refused before anything is parsed. The four input limits (this one and the three below) are checked in this order, and each refusal says how to raise its limit and names the ones checked after it |
| `SECTIONANY_MAX_PAGES` / `max_pages=` / `--max-pages` | 500 | pages; counted from the page tree, without parsing page content |
| `SECTIONANY_MAX_CHARS` / `max_chars=` / `--max-chars` | 5,000,000 | characters of text; counted before layout analysis starts |
| `SECTIONANY_DEMOTE_UNLISTED_HEADINGS` / `demote_unlisted_headings=` | `["free"]` | modes in which sections that a complete-looking PDF outline does not list are dropped (JSON list; `[]` turns it off) |
| `SECTIONANY_COVERAGE_RETRY` / `coverage_retry=` | `true` | `standard`: a window whose answer leaves many heading-like lines unlisted is read once more, and the answer that lists more of them is kept. At most one extra call per window, only while the per-document cap covers it and the windows after it; not counted in the up-front estimate. Each re-read is listed in `tree.usage["coverage_retries"]` |
| `SECTIONANY_KEEP_STRONG` / `keep_strong=` | `ask` | `quick` and `standard` (and `local`): Free's headings with evidence that needs no model (the outline lists them, their number follows the previous one, a standard name such as References) that the model's answer leaves out are put back when the outline lists them, and otherwise shown to the model once more in one call per document to keep or reject (`ask`); `restore` puts them all back without a call, `off` leaves the answer as it is. Decisions are in `tree.usage["kept_strong"]`. On a random 980 of the held-out READoc documents, Claude Haiku 5.5, `ask` raised `quick`'s heading-tree TEDS by 1.76 (95% CI 1.36 to 2.18) |
| `SECTIONANY_BOOKMARK_LEVELS` / `Settings(bookmark_levels=...)` | `false` | `quick` and `standard` (and `local`, and `auto` when it goes on to `quick`), off by default. `true`: after the model has answered, a heading that the PDF's bookmarks name takes the bookmark's level, and a heading they do not name moves by as many levels as the nearest named one before it (before the first named one: as that one), never above level 1. No extra call. Only with usable bookmarks (at least three, and at least 60 in 100 of them, found in the text); a printed contents page is not used, and a Docling document as the input does not change. Known to go wrong: a chapter whose label and title the model lists as two headings (the title moves up beside its label), a heading without a bookmark after a deeper one that has one (it takes that one's move), and bookmarks all at one level (every heading they name goes to level 1, unless their own labels or numbers show the levels) |
| `SECTIONANY_TITLE_ON_TIE` / `Settings(title_on_tie=...)` | `true` | `quick` and `standard` (and `local`, and `auto` when it goes on to `quick`): the first heading gets the flag `doc_title` also when it is only as large as the largest other heading, if an Abstract is among the next five headings. `false`: only when it is at least 1 pt larger than every other heading, as in `free` |
| `SECTIONANY_CONTENTS_CHECK` / `contents_check=` | `[]` | modes (JSON list of `free`, `quick`, `standard`) in which bookmark and contents entries that no section covers are looked for in the body and added (flag `from_contents`); entries not found go to `tree.possible_misses`. Off by default: it removed under 1% of `free`'s missed headings on held-out documents |
| `SECTIONANY_HEADING_GUIDANCE` / `Settings(heading_guidance=...)` | (empty) | `standard` only: text appended to the model's instructions on every call, for documents of one type (see [Optional collection tuning](#optional-collection-tuning-heading_guidance)). Off by default; a sheet written from unrepresentative samples can lower accuracy. `quick`, `auto` and `local` ignore it and log a warning |
| `SECTIONANY_EXTRACT_TIMEOUT_SECONDS` or `SECTIONANY_EXTRACT_TIMEOUT` / `extract_timeout=` / `--timeout` or `--extract-timeout` | 120 | seconds; the extraction worker is killed after this. The refusal suggests a value from the pace so far |
| `SECTIONANY_EXTRACT_MEMORY_MB` | 4096 | worker memory limit (Linux only; 0 = none) |
| `SECTIONANY_ISOLATE_EXTRACTION` | `true` | run extraction in a separate process |
| `SECTIONANY_PAGE_WORKERS` / `page_workers=` / `--page-workers` | 1 | worker processes that read the pages of one PDF of 32 pages or more at once (1 to 4); same result as one (see [Long PDFs](#long-pdfs-pages-read-in-several-worker-processes-page_workers-off-by-default)) |
| `SECTIONANY_LLM_TIMEOUT_SECONDS`, `SECTIONANY_LOCAL_TIMEOUT_SECONDS` | 300, 600 | total time per call, including streaming (cloud models, local models); a call past it is stopped and retried once like any timeout, so one call can take up to twice this |
| `SECTIONANY_LLM_STALL_SECONDS` / `Settings(llm_stall_seconds=...)` | (none: off) | Claude models: end an attempt when no data at all (no event, no ping) has arrived for this many seconds, then retry it. Off by default because a healthy call can be quiet for a long time while the model thinks; set it only from measured quiet times (`longest_quiet_ms` in `Usage.attempt_stats`, which has each attempt's timings, waits and rate-limit headers). With it set, `section_many` runs PDFs one at a time even with `workers` above 1 |
| `SECTIONANY_STORE_PROMPTS` | `false` | keep prompt text in call records passed to a `Usage(sink=...)` (see [Costs and caps](#costs-and-caps)) |
| `SECTIONANY_LANGFUSE` | `false` | trace calls with Langfuse (needs the `langfuse` extra and Langfuse's own keys); OpenAI-client calls only, Claude calls are not traced |

Or build a `Settings` object once: `section(pdf, "quick", settings=Settings(max_usd_per_doc=1.0))`.
Async code can `await section_anything.asection(...)`.

## Providers

`quick` and `standard` call a chat model through the OpenAI Python client
(`chat.completions.parse` with a JSON schema), or, for Claude models, through Anthropic's own
Python SDK (`messages.stream` with a JSON schema in `output_config.format`). `local` calls Ollama.

| Provider | Status | Setup |
|---|---|---|
| OpenAI | tested (all benchmarks) | `OPENAI_API_KEY`, or `SECTIONANY_API_KEY` |
| Ollama (local) | tested | `--mode local:<tag>`; no key, nothing leaves the machine |
| Anthropic (native API) | supported; `standard` tested on development documents only (below) | `pip install "section-anything[anthropic]"`, `ANTHROPIC_API_KEY`, a Claude model (below) |
| Other OpenAI-compatible endpoints: Azure OpenAI, OpenRouter, Groq, Together, vLLM, LM Studio, a LiteLLM proxy | not tested | base URL, key, model and price (below) |
| Google Gemini | not tested | no native client; use an OpenAI-compatible endpoint or gateway that meets the requirements below |

### Anthropic (Claude)

Claude models are opt-in: the defaults stay `gpt-6-luna`. A model id starting with `claude-` is
sent to Anthropic's own API; set `SECTIONANY_PROVIDER=openai` to send it to an OpenAI-compatible
gateway instead. Priced built in: `claude-haiku-5-5`, `claude-sonnet-5-5`, `claude-opus-5-5`,
`claude-fable-5-1`.

```bash
pip install "section-anything[anthropic]"
export ANTHROPIC_API_KEY="..."                       # or SECTIONANY_API_KEY
export SECTIONANY_STANDARD_MODEL="claude-haiku-5-5"  # or SECTIONANY_QUICK_MODEL
section-anything paper.pdf --mode standard
section-anything paper.pdf --mode quick --model claude-haiku-5-5
```

```python
tree = section_anything.section("paper.pdf", mode="standard", model="claude-haiku-5-5")
```

- Each request sends the schema as `output_config.format` and `output_config.effort="medium"`,
  streams the answer, and checks `stop_reason`:
  a refusal or an answer cut off at `max_tokens` is retried once and counted against the cost cap.
  No `temperature`, `top_p`, `top_k` or `thinking` setting is sent.
- Effort is `"medium"` where OpenAI models get `"low"`: OpenAI's `"low"` still reasons, but in one
  test Claude Haiku 5.5 at `"low"` did not think at all and returned only the paper's title as a
  section; at `"medium"` it found the headings.
- The models need the effort setting: older Claude models without it, such as Claude Haiku 4.5,
  are not supported.
- Keys never cross providers: `OPENAI_API_KEY` is never sent to Anthropic, nor `ANTHROPIC_API_KEY`
  to OpenAI, and a key that is plainly the other provider's is refused rather than sent.
  `SECTIONANY_BASE_URL` puts a gateway or local relay in front of either provider.
- Anthropic's OpenAI-compatible endpoint is not used: it ignores `response_format` and
  `reasoning_effort`, which these modes need.

`standard` on development documents only (98 READoc arXiv papers and 100 GitHub READMEs, same
code, October 2026; differences against `gpt-6-luna` are paired, with 95% CIs):

| Model | Papers | READMEs | Cost per 1,000 pages | Time per document |
|---|---|---|---|---|
| `gpt-6-luna` (default) | 69.4 | 72.0 | $0.16 | 11.9 s |
| `claude-haiku-5-5` | 69.2 (-0.2, -3.2 to +2.4) | 72.0 (+0.0, -3.8 to +4.0) | $0.49 | 26.6 s |
| `claude-sonnet-5-5` | 65.0 (-4.5, -7.8 to -1.7) | 63.6 (-8.4, -14.0 to -3.4) | $4.04 | 8.5 s |

Claude Haiku 5.5 ties the default at about 3 times the cost. Claude Sonnet 5.5 at `"medium"` did
not think on any document and sometimes returned only one or two sections. Not confirmed on
held-out documents; `quick`, Opus and Fable were not tested.

### Other OpenAI-compatible endpoints

An endpoint works if it:

- supports structured outputs (`response_format` with a strict JSON schema);
- accepts `max_completion_tokens` and `reasoning_effort` (`"low"`), which every request sends;
- has a price set for the model. A model with no price is refused, so the cost cap can always be
  enforced.

```bash
export SECTIONANY_BASE_URL="https://openrouter.ai/api/v1"   # the provider's OpenAI-compatible URL
export SECTIONANY_API_KEY="..."                              # the provider's key
export SECTIONANY_QUICK_MODEL="vendor/model-name"            # or SECTIONANY_STANDARD_MODEL
export SECTIONANY_PRICES='{"vendor/model-name": {"input": 0.15, "output": 0.60}}'  # USD per 1M tokens
section-anything paper.pdf --mode quick
```

```python
tree = section_anything.section(
    "paper.pdf", mode="quick",
    base_url="https://openrouter.ai/api/v1", api_key="...", model="vendor/model-name",
    prices={"vendor/model-name": {"input": 0.15, "output": 0.60}},
)
```

### Your own function (`model_call`, may change)

`section(..., model_call=ask, model="my-model", prices=...)` sends the model calls of `quick`, `standard` and `auto` to your
own Python function, in place of the providers above: `ask(prompt)` gets the prompt as a `str` and returns the answer's text,
or `(text, input_tokens, output_tokens)`. The endpoint then needs no structured outputs. Not on the command line or in the
MCP server. Example and limits: [the main README](https://github.com/Omniwot/section-anything#settings-and-cost); the
whole contract: `help(section_anything.section)`.

Benchmark numbers are for the OpenAI models above; other models, Claude included, can score
differently. If you run one, results are welcome in an issue.

## Costs and caps

- **Unknown prices are refused.** A cloud model with no price (built-in, `SECTIONANY_PRICES` or
  `prices=`) is refused before the PDF is read, so the cap can always be enforced. Local models
  are free.
- **Estimate first.** Before a paid mode runs, its cost is estimated from the document. Over
  `max_usd`, the run is downgraded (standard -> quick -> free) and the downgrade is reported in
  `tree.downgraded`, or refused with `CostCapExceeded` when `over_budget="fail"`. A model you pass
  (`model=`, `--model`) stays with the run: Standard on it goes to Quick on it.
- **The cap while running.** Before every model call the library counts the prompt at a little
  more than one token per byte of text, far more than ordinary text needs, plus an allowance for
  the answer format (for Claude models it may ask Anthropic's free token-count endpoint for the
  real size of a call that fits at that count; see below),
  and limits the length of the answer so that the call fits in what is left of the cap. A call
  that cannot fit is not made. A downgrade continues the same budget. The SDK's own retries are
  off; one retry on an unusable answer is counted. Costs are worked out from the token counts the
  provider returns and the prices in the library's list, so check that list against your
  provider's prices; a request that breaks off before the provider answers is not counted. The
  cap limits what this library sends; it is not a spending limit on your provider account.
- **What you may notice near the cap.** Because each prompt is counted at its largest size, a call
  needs more room in the cap before it runs than in 0.1.18. Near the cap a call gets a shorter
  answer limit or is not made sooner than before, and the run goes on in a cheaper mode (or stops
  with `over_budget="fail"`). At a cap far below the default (a few cents) an answer that used to
  fit can now be cut short. At the default cap ($0.50) a replay of `standard` on 200 development
  documents changed no request.
- **The token-count request (Claude models).** On Anthropic's own API, when a call fits in the
  cap at its byte count but that count would price it at the long-prompt rate, lower its answer
  limit or keep a window waiting, the library first asks Anthropic's token-count endpoint for the
  prompt's real size. The request is free (no model runs) and goes to the same API, with the same
  key, as the model call. It carries what the call carries except the answer limit: the model
  name, the instructions, the document text of that call, the answer format and the effort. At
  most one request per prompt, and only for a prompt that is then sent: a call that does not fit
  at its byte count is refused without asking, and the next window read beside a coverage
  re-read is not asked about before it starts. A prompt asked about can still go unsent when the
  run stops first (with `parallel_windows`, an earlier window failed or the run was cancelled),
  or when calls running at the same time use up the room while the request is answered (the
  call is then refused). None is made for other providers or with a custom `base_url`. If the
  request fails or takes more than 20 seconds, the byte count is used. Each request goes to a
  `Usage(sink=...)` as a call record of its own: status `counted` (the endpoint's count in
  `response`) or `count_failed`, attempt 0, no tokens, cost 0, with the prompt's hash and, only
  with `SECTIONANY_STORE_PROMPTS`, its text. `Usage.count_requests` counts these requests. There
  is no setting for it.
- **A warning if the count was too low.** If the provider reports more prompt tokens for a call
  than the check counted, one warning is logged for the run ("this run may pass its cost cap"),
  `Usage.undercounted` counts such calls and `tree.usage` gains `undercounted_calls`. It is not
  expected to happen.
- **A total for many PDFs.** `section_many(..., max_usd_total=)` and `--max-usd-total` lower each
  PDF's cap to what is left of the total (see [Many PDFs](#many-pdfs)).
- **Call records and running totals (`Usage`).** Pass a `Usage` to see each model call as it finishes:

  ```python
  from section_anything import Usage, section

  async def record(call: dict) -> None:  # one dict per model call: step, model, status, tokens, cost_usd, ...
      print(call["step"], call["status"], call["cost_usd"])

  usage = Usage(sink=record)
  tree = section("paper.pdf", "quick", usage=usage)
  print(usage.calls, usage.cost_usd, usage.attempt_stats[:1])
  ```

  `write_guidance(..., usage=)` takes one too. The `Usage` also holds what a run spent when it failed. The cap
  counts what a `Usage` already holds, so pass a new one for each document; `section_many` keeps one per
  document itself and refuses `usage=`. Prompt text is in the records only with `SECTIONANY_STORE_PROMPTS`. An
  error raised by the sink is logged and never stops the run. `Usage` and the records' keys may change in a minor
  release ([Stability](https://github.com/Omniwot/section-anything/blob/main/docs/STABILITY.md)).
- The built-in prices are list prices from October 2026. Check your provider's prices and
  override them with `SECTIONANY_PRICES`.
- Claude prices include cache reads and writes, and Claude Haiku 5.5's higher price for prompts
  over 100,000 tokens (each request is priced on its own prompt). For Claude models the up-front
  estimate counts more tokens for the same text (1.5 characters per token, the low end of what
  Claude's token counter gave on 200 READoc documents) and adds thinking at the effort sent (half
  the prompt's tokens at `"medium"`, within each call's 32,000-token output limit), so it errs high:
  a long document on a pricier model such as Claude Sonnet 5.5 can be downgraded before it runs.
  The cap during the run is enforced from each response's token counts.

## Handling untrusted PDFs

- File size and page count are checked first, from the PDF's page tree, without parsing any
  page content.
- Text extraction runs in a separate Python process: the text size is counted (PDFium) before
  layout analysis starts, the process is killed at the time limit, has a memory limit on Linux,
  runs in an empty temporary directory, and inherits no API keys. It returns JSON, not pickles.
  With `page_workers` above 1, a long PDF is read by up to four such processes, each with these
  limits; the time limit is shared.
- Document text is treated as untrusted in every prompt; model output is validated against a
  schema and clipped (strings to 300 characters, lists to 2,000 items). In `quick`, a heading
  title the model rewrote is replaced by the printed line; in `standard`, titles the model wrote
  for headingless text are flagged `generated_title`.
- Log messages and errors name the error type, HTTP status and error code, never prompt or
  response text.

## Benchmarks (summary)

Heading-tree similarity (TEDS, 0-100, higher is better) with
[READoc](https://github.com/icip-cas/READoc)'s own scoring code. Docling and MinerU
convert whole documents (layout, tables, figures, formulas, OCR); these numbers compare only the
heading tree. The full tables, methods and per-document results are in the repository:
`site/data/results.js` (rendered by the project site in `site/`) and `corpus/results/`.

The table is release 0.1.11, run end to end from the PDFs on 13 November 2026 (one run; `quick` and
`standard` vary between runs).

| READoc arXiv papers not used during development | Docs | Score |
|---|---|---|
| Section Anything `quick` (gpt-6-luna) | 905 | **69.9** |
| Section Anything `standard` (gpt-6-luna) | 905 | 68.0 |
| Section Anything `free` | 905 | 61.7 |
| Docling 2.158.0 (heading hierarchy on; measured December 2026; details below) | 905 | 56.0 |
| Docling 2.140 (heading hierarchy on; measured October 2026) | 905 | 49.4 |

On these papers `quick` is 1.9 points ahead of `standard` (95% CI +1.2 to +2.6), and `standard` is 1.9
lower than its October run (95% CI −2.5 to −1.3). The cause is how 0.1.11 reads section titles from the
printed line (paragraph text left in run-in titles, wrapped titles cut, ligatures, number dots).
0.1.12 fixes the first three: re-scored at no cost on the saved outputs, `standard` gains 0.83
on these papers (95% CI +0.64 to +1.03). The scores above are 0.1.11's.

**Docling 2.158 (re-checked December 2026).** Docling's heading levels have improved since the October
run in the table. On all 905 papers, scored the same way (one run per paper, 13 to 19 December 2026),
Docling 2.158.0 with its heading hierarchy option on (`HeadingHierarchyOptions(enabled=True)`, what the
CLI's `--heading-hierarchy` sets; every other option at its default; its own Markdown export scored)
scores 56.0, against 49.4 for the saved Docling 2.140 outputs in the table: +6.6 (paired bootstrap
95% CI 6.0 to 7.2; higher on 515 papers, lower on 45, by more than 0.5 points). With its default
settings (heading hierarchy off, so every section heading comes out at one level), Docling 2.158.0 scores
42.7 on a random 100 of them; that setting was not run on the rest. On all 905 papers the saved October
`standard` outputs (gpt-6-luna, 21 October 2026, the run behind the earlier 70.0; saved outputs, not re-run;
not release 0.1.11 in the table and not the current release) score 70.0, 14.0 above Docling 2.158.0 with
the option (95% CI 12.9 to 15.1; higher on 730 papers, lower on 128). `free` and `quick` were not
scored in this re-check, and the table's other rows were not re-run. As above, only the heading tree is
compared; Docling also does layout, tables and OCR.

**`free` in 0.1.18.** 0.1.18 matches many more PDFs' bookmarks to their heading lines (with the section
numbers set aside) and no longer takes the author and date lines under a title on page 1 as sections. On
the 905 papers above, `free` scores 73.1 with 0.1.18 against 62.4 with 0.1.17 (heading-tree TEDS). These
rules were built on those papers, so 73.1 is a development figure, not a held-out one, and it is not in
the table; `quick` and `standard` were not re-run on 0.1.18. On the 1,124 READoc READMEs, also
development data for this release: 81.62 against 81.60. On arXiv papers never used in development, in
four separate draws of 200, 150, 150 and 150 papers (answer keys built by READoc's method from arXiv's
own HTML, each draw scored once), 0.1.18's rules scored +9.60, +9.45, +11.93 and +11.96 points above
0.1.17 (95% intervals +6.92 to +12.47, +6.31 to +12.83, +8.61 to +15.60 and +8.65 to +15.55); the first
three were measured before later repairs in the release, the fourth on the released code. On long PDFs
with bookmarks that are not short papers (manuals, textbooks, long papers; three sets of 40, no answer
keys), the 95 trees that changed were read by hand: 62 better, 31 equal, 2 worse, with one real heading
lost in each set. What is lost and why is in
[Known limits](https://github.com/Omniwot/section-anything/blob/main/docs/LIMITS.md) and the
[changelog](https://github.com/Omniwot/section-anything/blob/main/CHANGELOG.md).

Before 0.1.11 this table read `standard` 70.0 (October), `quick` 68.0 (release 0.1.2) and `free` 60.0
(release 0.1.5), on text extracted by earlier releases. 0.1.1 found the abstract's heading (journals often set it
small, bold or run into the first line): +2.4 to `free` and +3.7 to `quick` in a pre-registered
held-out test (0.1.0: 54.8 and 63.9). 0.1.2 keeps a section number that the PDF extractor split
off its title ("1" | "Introduction"): +0.7 to `free` (95% CI 0.5 to 1.0) and +0.5 to `quick` (95%
CI 0.4 to 0.8; +1.7 on the 291 papers it changes) in a second pre-registered test (0.1.1: 57.2 and
67.4).
0.1.5 gives back matter (References, Acknowledgements, Appendix) and appendix sections the level of the
numbered sections: +2.1 to `free` (95% CI 1.7 to 2.4; 136 papers better, 4 worse) in a fourth
pre-registered test on these papers (0.1.4: 57.9); READMEs unchanged.
`standard` uses none of these. See the
[changelog](https://github.com/Omniwot/section-anything/blob/main/CHANGELOG.md).

On the same 905 papers with MinerU's cloud service (3.4.4, VLM; measured October 2026): Section Anything's
`quick` 69.9, its `standard` 68.0, MinerU + its LLM title levels (gpt-6.1-sol) 64.8 (paired difference: `quick`
+5.1, 95% CI 4.1 to 6.1, or +3.0, 95% CI 1.9 to 4.0, without the 154 papers where that step, which I ran
on gpt-6.1-sol, returned no parsable levels and kept MinerU's raw levels; `standard` +3.2, 95% CI 2.2 to
4.2, but about level without those papers: +1.0, 95% CI 0.0 to 1.9),
MinerU cloud alone 53.9, Docling 2.140 (October) 49.4.

On the 1,124 READoc GitHub READMEs not used in development, `free` scores 81.4 against Docling's 75.2
(+6.2, 95% CI 5.2 to 7.1; release 0.1.11, Docling 2.140 from October). In October, on the 1,112 of them
that had bookmarks, `free` scored 81.9 against 75.5, and Docling reached 79.7 with the opt-in outline
check I proposed upstream
([docling#5002](https://github.com/docling-project/docling/issues/5002)), the same idea as
`free`'s outline check. On 27 UK government reports never used in development (answer keys from each report's HTML version), the outline check improved `free` by +5.7 (95% CI +0.4 to +12.2; 43.1 → 48.8; measured on 0.1.0).

Where others win: on the 1,124 held-out READoc READMEs `quick` and `standard` are only about level
with Docling (76.3 against 75.2; +1.1, 95% CI −0.0 to 2.2), five points below `free` there;
on the 905 held-out papers Docling 2.140 (heading hierarchy on; measured October 2026) scored higher
than `quick` (release 0.1.11) on 79 papers and lower on 774 (heading-tree TEDS, by more than 0.5 points);
Docling 2.158.0 was not compared paper by paper with `quick`; on the 161 of
those papers whose PDFs have no bookmarks, `free` is weaker than
Docling 2.158.0 with its heading hierarchy option on: 48.7 against 56.0 (heading-tree TEDS; paired
difference −7.4, 95% CI −10.5 to −4.2, from the saved per-paper scores of the two runs: release 0.1.11 of
13 November 2026 and Docling of 13 to 19 December 2026; Docling 2.140 in October: 51.1; `quick` 68.2,
`standard` 64.4); Nougat, an OCR model trained on arXiv, has the highest
published READoc arXiv score (88.5 in the READoc paper, older tool versions; I have not run it).
Docling and MinerU also read scanned pages with OCR; Section Anything needs a text layer.

## Integrations

Separate packages on PyPI, each depending only on this library and the framework's core package
([usage](https://github.com/Omniwot/section-anything#integrations)):

```sh
pip install langchain-section-anything            # LangChain loader: one Document per section
pip install llama-index-readers-section-anything  # LlamaIndex reader: one Document per section
pip install section-anything-haystack             # Haystack converter: one Document per section
pip install lightrag-section-anything             # LightRAG parser engines
```

## Limitations

- Reads the PDF's text layer. Scanned PDFs need OCR first, or Docling's output of them
  ([Use with Docling](#use-with-docling)).
- Tables, figures and equations are not structured; their text is part of the section text. Only the
  tables of a Docling document passed as the input come out as Markdown tables
  ([Use with Docling](#use-with-docling)).
- At most 5,000 bookmarks are read from one PDF. A longer outline is cut there, with a logged
  warning and a note in `tree.warnings`; sections on the pages after the cut can be missing.
- `free` relies on bookmarks or a printed table of contents for its best results; without them it
  is weaker than `quick` on papers. When the bookmarks look complete it drops headings they do not
  list, so bookmarks that stop at the top levels lose real deeper headings (about 6% of READMEs
  lose more than 5 points); set `SECTIONANY_DEMOTE_UNLISTED_HEADINGS='[]'` to turn this off.
- Every known limit, with the bookmark, level, parent, page-span, time, model-mode and Docling gaps that
  the releases' tests found, is listed in one place:
  [Known limits](https://github.com/Omniwot/section-anything/blob/main/docs/LIMITS.md).
- `quick` and `standard` send text to the provider you configure.
- `quick`, `standard`, and `auto` when it calls `quick`, can give different sections from run to run:
  the same request can get a different answer from the model, and the library does not remove this.
  In a December 2026 test (Claude Haiku 5.5, `quick`, one document, the same request sent 10
  times) the answers held 16 to 37 sections. Compare several runs before concluding that a release
  changed a document's sections, and use `free` when a repeatable result is needed: it calls no model
  and gives the same sections every time for the same file, release, Python version and installed
  packages. More in
  [Known limits](https://github.com/Omniwot/section-anything/blob/main/docs/LIMITS.md#the-model-modes-quick-standard-auto-and-local).
- `local` uses Ollama's OpenAI-compatible endpoint, whose default context is small (4k tokens on
  most laptops) and truncates silently. Candidate batches are kept small, but give the model a
  larger context (for example a Modelfile with `num_ctx 8192`) for long documents. Quality with
  local models has not been measured.
- Python 3.11, 3.12 or 3.13: the versions tested. Newer versions may work but are not tested.

## Licence

Apache-2.0. See `LICENSE` and `NOTICE`.
