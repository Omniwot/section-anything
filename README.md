# Section Anything

[![PyPI](https://img.shields.io/pypi/v/section-anything)](https://pypi.org/project/section-anything/)
[![CI](https://github.com/Omniwot/section-anything/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Omniwot/section-anything/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)
[![Open in Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/Omniwot/section-anything/blob/main/notebooks/quickstart.ipynb)
[![Open in Spaces](https://huggingface.co/datasets/huggingface/badges/resolve/main/open-in-hf-spaces-sm.svg)](https://huggingface.co/spaces/Omniwot/section-anything)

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

Output of 1.0.0, with `...` where lines are left out, on [`01_control.pdf`](benchmarks/section-traps/pdfs/01_control.pdf), a
made-up four-page pump manual with clean headings. Real documents are harder: see "Not a fit".

**[Try it in the browser](https://huggingface.co/spaces/Omniwot/section-anything)** on a PDF of up to 100 pages
and 20 MB: no key needed; do not upload anything confidential.

**A good fit**

- Long PDFs with a text layer, such as papers, manuals and theses. Best with bookmarks or a printed table of contents.
- Retrieval over whole sections, or an agent that reads the outline first and then only the sections it needs.
- Repeatable results without a model: `free` gives the same sections every time for the same file, release,
  Python version and installed packages.
- Documents you already convert with Docling: its output can be the input ([how](packages/section-anything/README.md#use-with-docling)).

**Not a fit**

- Scanned PDFs on their own: there is no OCR here. Run OCR first, or pass Docling's output of the scan.
- Tables, figures or equations as structured data: tables in a plain PDF are not rebuilt, and some of their numbers
  can be missing from the section text.
- Work where every heading must be found: `free` still misses some real headings, more so in PDFs without bookmarks.

Every known limit, in one place: [Known limits](docs/LIMITS.md).

Questions and wrong splits: [GitHub Discussions](https://github.com/Omniwot/section-anything/discussions).

![Python session: section_anything.section("paper.pdf", mode="quick") prints the paper's heading tree and the run's summary; then one section, 4.1 Architecture, as a chunk: its number, title, level, pages and character span, and its text, sliced from tree.text by that span](docs/assets/demo.gif)

Real output of section-anything 0.1.11, Quick mode (gpt-6-luna), on *Visual Instruction Tuning*, Liu et al.,
[arXiv:2304.08485](https://arxiv.org/abs/2304.08485), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/);
the wait for the run is shortened ([capture](docs/assets/demo-capture.txt), [script](docs/assets/make_demo.py)).
Quick mode's output can vary between runs. Try it on that paper in the [Colab notebook](https://colab.research.google.com/github/Omniwot/section-anything/blob/main/notebooks/quickstart.ipynb)
(Free mode, no key needed), or in the browser on the [Hugging Face Space](https://huggingface.co/spaces/Omniwot/section-anything) (Free mode
on any PDF, plus saved Quick check and Standard runs on three example papers; don't upload confidential documents).

> **Version 1.0.** The names, options, flags, environment variables and output keys that the Stability page lists as
> stable are not removed, renamed or given another meaning in any 1.x release. Not part of that promise: the sections
> found for a document, as the rules can still improve, and default values other than the default mode, `free`. What is
> stable and what may change: [Stability](docs/STABILITY.md).

**Website:** https://omniwot.github.io/section-anything/ (how it works, benchmarks, examples)

Built for RAG pipelines and document tools that need structure, with a dial from free rules to an LLM
that reads the whole document, and a per-document cost cap that is checked before every model call:

```python
import section_anything

tree = section_anything.section("paper.pdf")  # free mode, the default: rules only, no API key
print(tree.to_markdown())
# # A Study of Sectioning
# ## 1 Introduction
# ### 1.1 Scope
# ## 2 Methods
print(tree.summary())  # mode, model, pages, sections, section_count, calls, tokens, cost_usd, seconds

# quick mode: a small model checks the headings; needs an API key (OPENAI_API_KEY or SECTIONANY_API_KEY)
tree = section_anything.section("paper.pdf", mode="quick")
```

## Use from an agent

An agent can take a PDF's outline first and then read only the sections it needs (0.1.6 or newer).

**MCP server** for Claude Code, Claude Desktop, Cursor and other MCP hosts, with four read-only
tools: `outline_pdf` (the outline as text: one line per section with its index, heading and pages;
free mode by default, no model, $0), `section_pdf` (the same heading tree as JSON, about five times
the tokens), `read_sections` (the text of chosen sections) and `estimate_cost` (what `quick` and
`standard` would cost). An agent reads the outline first and then fetches the sections it needs by
index.

```sh
claude mcp add --transport stdio section-anything -- uvx --from "section-anything[mcp]" section-anything-mcp
```

Other hosts take the same command in their `mcpServers` JSON:

```json
{"mcpServers": {"section-anything": {"command": "uvx",
  "args": ["--from", "section-anything[mcp]", "section-anything-mcp", "--max-usd", "0"]}}}
```

Paid modes use the API keys in the server's environment (`claude mcp add --env OPENAI_API_KEY=...`)
and are capped per document by `--max-usd` (default 0.50; `0` keeps every run free). `--root DIR`
limits the folders the server may read.

**Agent skill:** copy [`skills/section-anything`](skills/section-anything/SKILL.md) into your
agent's skills folder (Claude Code: `~/.claude/skills/`) and the agent uses the command line the
same way: outline, then the sections it needs.

**Shell:** `section-anything paper.pdf --format json --body` prints every section with its
`heading_path`, `parent`, pages and `text`.

## Notebooks

All run in Free mode, with no API key.

- [`notebooks/quickstart.ipynb`](notebooks/quickstart.ipynb): install, section one paper, read one section (optional Quick mode with your own key).
- [`notebooks/heading-levels.ipynb`](notebooks/heading-levels.ipynb): heading trees from Section Anything, Docling (default and with its heading hierarchy on) and pymupdf4llm on three papers, side by side.
- [`notebooks/markdown-chunks.ipynb`](notebooks/markdown-chunks.ipynb): `tree.to_markdown(body=True)` and pymupdf4llm Markdown through the same LangChain `MarkdownHeaderTextSplitter` and LlamaIndex `MarkdownNodeParser`; chunks with a heading path, chunks starting mid-sentence.

## Why

PDF converters often infer headings from how a line looks, so paper titles, author names,
captions and theorem statements can come out as sections, and real subsections can get the wrong
level. Anything that chunks or navigates by headings inherits those mistakes. Some tools can also read
the PDF's bookmarks: Docling and OpenDataLoader with an option turned on, PageIndex by default (their
documentation or source, read on 27 December 2026). Section Anything combines the PDF's own outline
(bookmarks) and printed table of contents, typography and numbering rules, and optionally a model that
reviews or reads the text.

## Results

Heading-tree similarity (TEDS, 0–100, higher is better) on [READoc](https://github.com/icip-cas/READoc)
with READoc's own scoring code. Docling and MinerU convert whole documents (layout, tables, figures,
formulas, OCR); these numbers compare only the heading tree. Papers not used while developing the
method, run end to end from the PDFs with release 0.1.11 on 13 November 2026 (one run; `quick` and
`standard` vary between runs):

| READoc arXiv papers (held out) | Docs | TEDS |
|---|---|---|
| Section Anything `quick` (gpt-6-luna) | 905 | **69.9** |
| Section Anything `standard` (gpt-6-luna) | 905 | 68.0 |
| Section Anything `free` (no model) | 905 | 61.7 |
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
95% CI +6.0 to +7.2; higher on 515 papers, lower on 45, by more than 0.5 points). With its default
settings (heading hierarchy off, so every section heading comes out at one level), Docling 2.158.0 scores
42.7 on a random 100 of them; that setting was not run on the rest. On all 905 papers the saved October
`standard` outputs (gpt-6-luna, 21 October 2026, the run behind the earlier 70.0; saved outputs, not re-run;
not release 0.1.11 in the table and not the current release) score 70.0, 14.0 above Docling 2.158.0 with
the option (95% CI +12.9 to +15.1; higher on 730 papers, lower on 128). `free` and `quick` were not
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
lost in each set. What is lost and why is under [Limitations](#limitations) and in the
[changelog](CHANGELOG.md).

Before 0.1.11 this table read `standard` 70.0 (October), `quick` 68.0 (release 0.1.2) and `free` 60.0
(release 0.1.5), on text extracted by earlier releases. 0.1.1 found the abstract's heading (journals often set it
small, bold or run into the first line): +2.4 to `free` and +3.7 to `quick` in a pre-registered
held-out test (0.1.0: 54.8 and 63.9). 0.1.2 keeps a section number that the PDF extractor split
off its title ("1" | "Introduction"): +0.7 to `free` (95% CI +0.5 to +1.0) and +0.5 to `quick`
(95% CI +0.4 to +0.8; +1.7 on the 291 papers it changes) in a second pre-registered test (0.1.1:
57.2 and 67.4).
0.1.5 gives back matter (References, Acknowledgements, Appendix) and appendix sections the level of the
numbered sections: +2.1 to `free` (95% CI +1.7 to +2.4; 136 papers better, 4 worse) in a fourth
pre-registered test on these papers (0.1.4: 57.9); READMEs unchanged.
`standard` uses none of these. See the [changelog](CHANGELOG.md).

On the same 905 papers with MinerU's cloud (3.4.4, VLM; measured October 2026): Section Anything's `quick` 69.9, its
`standard` 68.0, MinerU + its own LLM title levels (gpt-6.1-sol) 64.8 (paired difference: `quick` +5.1,
95% CI +4.1 to +6.1, or +3.0, 95% CI +1.9 to +4.0, without the 154 papers where that step, which I ran on
gpt-6.1-sol, returned no parsable levels and kept MinerU's raw levels; `standard` +3.2, 95% CI +2.2 to
+4.2, but about level without those papers: +1.0, 95% CI +0.0 to +1.9),
MinerU alone 53.9, Docling 2.140 (October) 49.4.

On GitHub READMEs, `free` scores higher than Docling: on the 1,124 READoc READMEs not used in
development, 81.4 against 75.2 (+6.2, 95% CI +5.2 to +7.1; release 0.1.11, Docling 2.140 from October).
In October, on the 1,112 of them that had bookmarks, `free` scored 81.9 against 75.5, and Docling reached
79.7 with the opt-in outline check I proposed upstream
([docling#5002](https://github.com/docling-project/docling/issues/5002)), the same idea as `free`'s
outline check.
On 27 UK government reports never used in development (answer keys from each report's HTML
version), the outline check improved `free` by +5.7 (95% CI +0.4 to +12.2; 43.1 → 48.8; measured on 0.1.0).

**Where others win:** on the 1,124 held-out READoc READMEs `quick` and `standard` are only about
level with Docling (76.3 against 75.2; +1.1, 95% CI −0.0 to +2.2), five points below `free`
there. On the 905 held-out papers Docling 2.140 (heading hierarchy on; measured October 2026) scored
higher than `quick` (release 0.1.11) on 79 papers and lower on 774 (heading-tree TEDS, by more than 0.5
points); Docling 2.158.0 was not compared paper by paper with `quick`. On the 161 of
those papers whose PDFs have no bookmarks, `free` is weaker than
Docling 2.158.0 with its heading hierarchy option on: 48.7 against 56.0 (heading-tree TEDS; paired
difference −7.4, 95% CI −10.5 to −4.2, from the saved per-paper scores of the two runs: release 0.1.11 of
13 November 2026 and Docling of 13 to 19 December 2026; Docling 2.140 in October: 51.1; `quick` 68.2,
`standard` 64.4). Nougat, an OCR model trained on arXiv, has the highest published READoc arXiv score
(88.5 in the READoc paper, older tool versions; I have not run it). Docling and MinerU also read
scanned pages with OCR; Section Anything needs a text layer. Better headings improved RAG retrieval in a
[Qasper test](docs/rag-qasper.md) but not answer quality.

Three smaller benchmarks come with their scripts and saved results, with Section Anything in Free mode at
no cost ([`benchmarks/`](benchmarks/)): on 20 public long documents, an outline plus one section is a median 18.4x
fewer tokens than the full text (token counts only, no accuracy test); on 40 documents in four families,
Free's section tree scores section F1 0.792 against 0.686 for the model-free tree of PageIndex 0.5.3
(Flash), both without the PDFs' bookmarks (release 0.1.10, 11 November 2026; not a held-out test for
Section Anything: its rules were developed on these families). That lead rests mainly on one family, UK
public documents (10 documents, 0.746 against 0.466); on the other 30 (RFCs, theses and GNU manuals;
pooled afterwards) it is 0.807 against 0.759, a difference whose 95% CI, −0.010 to +0.109,
includes zero, so no lead is shown there. PageIndex has since reached 0.8.13, which was not tested.
Given the sections
that RFC errata name (plain section numbers such as "4.1", not written instructions), the
[section lookup](packages/section-anything/README.md#looking-a-section-up-from-an-instruction)
in 0.1.15 returns the named section with its printed number and title for all 440 held-out targets whose
section is in the tree, in 400 older RFCs rendered from their text (pre-registered; 95% CI 99.1 to 100),
against 434 for Claude Haiku 5.5 choosing from the full section list; the tree holds 96.5% of the 456
checked targets (0.1.14: 72.6%), so 96.5% end to end (0.1.14: 71.9%). On the benchmark's own 1,999
errata targets, which 0.1.15 was developed on, it scores 99.7% in the publisher's PDFs (335 targets) and
97.9% end to end in the rendered RFCs (1,396), against 98.8% and 81.9% for the pre-registered 0.1.14 run.

## Settings and cost

| Mode | What runs | Sent to a model | Cost per 1,000 pages |
|---|---|---|---|
| `free` (default) | bookmarks or the printed contents as the outline, then typography and numbering rules; headings a complete-looking outline does not list are dropped | nothing | $0 |
| `quick` | rules propose candidate heading lines; a small model keeps the real ones and sets levels | candidate lines only | about $0.07 (gpt-6-luna) |
| `standard` | a model reads every line, with font hints, and marks where sections start and end | the document text | about $0.12 (gpt-6-luna, the default; measured on 0.1.11); $2.90 with gpt-6.1-sol (measured in October) |
| `local:<model>` | `quick`, answered by a local Ollama model | nothing leaves the machine | $0 |
| `auto` | `free`, then `quick` only for documents where Free is unsure of its headings | nothing, or what `quick` sends | $0 for documents Free is sure of; `quick`'s cost for the rest |

**`auto` is the recommended mode** when a model may be called. In a test on 145 fresh arXiv papers (release
0.1.18, Claude Haiku 5.5, one run per paper, heading-tree TEDS x100), `free` scored 68.60, `auto`
72.56 and `quick` 73.23. `auto` scored 3.95 above `free` (95% interval 2.19 to 5.97) and called the
model on 22 of the 145 papers, 11.2% of `quick`'s spend; against `quick` it was -0.67 (95% interval
-3.24 to +1.90). Limits: arXiv papers only, one model, one run, and a score of heading titles and
levels.

Every paid run is estimated first and capped (default $0.50 per document); over the cap it
downgrades (standard → quick → free) or fails, as you choose.

Four input limits protect against oversized files, checked in this order:

| Limit | Default | Command line | Python | Environment |
|---|---|---|---|---|
| file size, before anything is parsed | 100 MB | `--max-mb` | `max_mb=` | `SECTIONANY_MAX_MB` |
| pages | 500 | `--max-pages` | `max_pages=` | `SECTIONANY_MAX_PAGES` |
| characters of text | 5,000,000 | `--max-chars` | `max_chars=` | `SECTIONANY_MAX_CHARS` |
| extraction time | 120 s | `--timeout` or `--extract-timeout` | `extract_timeout=` | `SECTIONANY_EXTRACT_TIMEOUT_SECONDS` or `SECTIONANY_EXTRACT_TIMEOUT` |

A refusal says how to raise the limit it hit and names the ones checked after it; a PDF of several
thousand pages usually needs all four raised. All settings:
[Configuration](packages/section-anything/README.md#configuration).

**Your own model call** (new, may change). In `quick`, `standard` and `auto`, `model_call=` takes a plain Python function in
place of a built-in provider: any provider, gateway or local server, or recorded answers. It gets the prompt and returns
the answer's text. `model=` and a price are needed, so that the cost cap can be worked out:

```python
from section_anything import section

def ask(prompt):  # a str; prompt.system, prompt.user, prompt.schema and prompt.max_output_tokens are there too
    reply = my_client.generate(prompt, max_tokens=prompt.max_output_tokens)  # your own client
    return reply.text, reply.input_tokens, reply.output_tokens  # or only the text

tree = section("paper.pdf", "quick", model_call=ask, model="my-model",
               prices={"my-model": {"input": 0.10, "output": 0.50}})  # USD per 1M tokens
print(tree.cost_usd, tree.warnings)
```

The per-document cap is checked before every call, and holds as far as the function keeps to `prompt.max_output_tokens`,
returns the real token counts, sends nothing beyond the prompt and raises no error after the model has answered. Without
counts the cost is an estimate, usually far too high, and the result says so;
a long document can then reach the cap early and step down to a cheaper mode. Calls run in threads, several at a time.
The library has been measured with its built-in providers only, not with other models through this option. All the rules:
[Your own model call](docs/MODEL-CALL.md).

For many long documents of one type, `standard` can take optional collection tuning: a short
guidance text on what that type's sections look like, which the library can write from a few sample
PDFs (`write_guidance`, or `section-anything guidance samples/*.pdf -o sheet.md`) and which is
appended to the model's instructions (`Settings(heading_guidance=...)`). Off by default; `quick`
ignores it, since sheets made it drop real sections in tests. In pre-registered tests, sheets a
model wrote from a few sample documents raised Claude Haiku 5.5's section F1 by 0.081 (95% CI
+0.037 to +0.127, 39 documents of four types) and gpt-6-luna's by 0.028 (CI +0.006 to +0.053, 40
documents); a sheet written from unrepresentative samples can lower it. See the
[package README](packages/section-anything/README.md#optional-collection-tuning-heading_guidance).

The default model for `quick` and `standard` is gpt-6-luna, the model behind their READoc scores
above. `standard` can run on gpt-6.1-sol instead (`SECTIONANY_STANDARD_MODEL=gpt-6.1-sol` or
`model="gpt-6.1-sol"`) at about 18 times the cost when both were measured in October. On development documents only (98 READoc papers
and 100 READMEs, same code) it scored 5.8 points higher on READMEs (95% CI +2.1 to +9.6) and 0.9
higher on papers (CI -0.3 to +2.1, not significant); this is not confirmed on held-out documents.

## Install

Python 3.11, 3.12 or 3.13 (the versions tested; newer ones are not tested yet). The plain install is the
first command on this page; the extras are optional:

```sh
pip install "section-anything[anthropic]" # optional: Claude models on Anthropic's own API
pip install "section-anything[docling]"   # optional: tree.to_docling_document()
pip install "section-anything[langfuse]"  # optional Langfuse tracing
pip install "section-anything[mcp]"       # optional MCP server: section-anything-mcp
# latest from GitHub:
pip install "git+https://github.com/Omniwot/section-anything#subdirectory=packages/section-anything"
```

Command line:

```sh
section-anything paper.pdf                                # free, Markdown headings
section-anything paper.pdf --mode quick --format json     # JSON with spans and cost
section-anything paper.pdf --mode standard --max-usd 0.5  # cap this document at $0.50
```

API keys come from the environment only (`SECTIONANY_API_KEY`, or `OPENAI_API_KEY` for OpenAI's
endpoint); any OpenAI-compatible endpoint works. Claude models run on Anthropic's own API with
the `anthropic` extra and `ANTHROPIC_API_KEY`; on development documents Claude Haiku 5.5 tied the
default at about 3 times the cost ([Providers](packages/section-anything/README.md#providers)). Full options, output format and the security
model for untrusted PDFs: [packages/section-anything/README.md](packages/section-anything/README.md).

## Integrations

One document per section, with the heading path, pages and character span as metadata. Each
package depends only on `section-anything` and the framework's core package.

```sh
pip install langchain-section-anything
pip install llama-index-readers-section-anything
pip install section-anything-haystack
pip install lightrag-section-anything
```

| Framework | Package | Use |
|---|---|---|
| LangChain | [`langchain-section-anything`](packages/langchain-section-anything) | `SectionAnythingLoader("paper.pdf", mode="free").load()` |
| LlamaIndex | [`llama-index-readers-section-anything`](packages/llama-index-readers-section-anything) | `SectionAnythingReader(mode="free").load_data("paper.pdf")`, or as the `.pdf` reader of `SimpleDirectoryReader` |
| Haystack | [`section-anything-haystack`](packages/section-anything-haystack) | `SectionAnythingConverter(mode="free").run(sources=["paper.pdf"])`, or as the converter of an indexing pipeline |
| LightRAG | [`lightrag-section-anything`](packages/lightrag-section-anything) | parser engines (`sectionany_free`, `sectionany_quick`, ...) for LightRAG's heading-based chunker, without a MinerU or Docling service |

**Section records for RAG** need no loader: every section already carries its title, heading
path, level, page span, the heading's position on the page (`heading_bbox`, PDF points) and, with
`to_dict(text=True)`, its text ([`examples/section_records.py`](examples/section_records.py), with
[its output](examples/section_records.out.txt) on RFC 8747):

```python
from section_anything import section

for sec in section("rfc8747.pdf").to_dict(text=True)["sections"]:
    print({k: sec[k] for k in ("title", "heading_path", "level", "page_start", "page_end", "heading_bbox", "text")})
# {'title': 'Abstract', 'heading_path': ['Proof-of-Possession Key Semantics ...', 'Abstract'], 'level': 2,
#  'page_start': 1, 'page_end': 1, 'heading_bbox': {'page': 1, 'x0': 65.91, 'y0': 545.84, 'x1': 128.24, 'y1': 560.24},
#  'text': 'Abstract\nThis speciﬁcation describes how to declare in a CBOR Web Token ...'}
```

**Chunks with a size cap** come from the tree itself: `tree.chunks()` splits a long section on
paragraph breaks (then sentence ends, then cuts) up to `max_chars`, merges short sibling sections
up to `min_chars`, keeps a heading with no body as a chunk of its own, and gives every chunk its
heading path and pages. A long table of a Docling document is split between its rows, and each
later piece starts with the table's header when Docling marks one. With `lead_in=True` (off by default),
a chunk that starts inside a list also carries the line that introduces the list (`lead_in`, for example
"Apply the following changes to Method 2:", shown above the text in `prefixed_text`)
([`examples/section_chunks.py`](examples/section_chunks.py)):

```python
from section_anything import section

for chunk in section("report.pdf").chunks(max_chars=1500, min_chars=200):
    print(chunk.heading_path, chunk.page_start, chunk.page_end, len(chunk.text))
    chunk.prefixed_text  # "3 Safety > 3.2 Storage\n\n..." for embedding
# ['3 Safety', '3.2 Storage'] 12 13 1472
```

`length=` takes a token counter (tiktoken's `lambda s: len(enc.encode(s))`) to cap by tokens, and
the LangChain loader, LlamaIndex reader and Haystack converter take `chunk=True` or
`chunk={"max_chars": 1500}` to return chunks with `heading_path` and `chunk_index` in their metadata.

**Cross-references** in the text ("see Section 4.2", "Sections 3 to 5", "Appendix B") come from
`tree.references()`: each phrase is linked to the section it names, with a status (`resolved`,
`ambiguous`, `unresolved` or `external` for another document) and never a guess; rules only, no
model ([how](packages/section-anything/README.md#cross-references)). On xref-bench's 130 test
documents (116 RFCs, 14 GNU manuals; 8,242 references; link-stripped PDFs; one pre-registered run,
release 0.1.12), end-to-end F1 0.905 against 0.709 for a regex baseline
(the benchmark and the resolver come from the same project).

To run Docling's `HybridChunker` or Unstructured's `chunk_by_title` on these headings, export the
tree with `tree.to_docling_document()` or `tree.to_unstructured_elements()`
([how](packages/section-anything/README.md#use-doclings-or-unstructureds-chunkers)). If you already
run Docling, `section("report.pdf", docling=doc)` takes its layout labels as hints, and
`section(doc)` sections a scanned PDF from Docling's text, or a Word, HTML, Markdown, AsciiDoc or
plain-text file that Docling converted (no page numbers there; known gaps in the changelog)
([how](packages/section-anything/README.md#use-with-docling)).

## Limitations

- Reads the PDF's text layer; scanned PDFs need OCR first, or Docling's output of them
  ([Use with Docling](packages/section-anything/README.md#use-with-docling), opt-in).
- Tables, figures and equations are not structured; their text stays in the section text. Only the
  tables of a Docling document passed as the input come out as Markdown tables.
- `free` is best when the PDF has bookmarks or a printed table of contents. When the bookmarks look
  complete, it drops headings they do not list; if the bookmarks stop at the top levels, real deeper
  headings are lost (about 6% of READMEs lose more than 5 points). Turn this off with
  `SECTIONANY_DEMOTE_UNLISTED_HEADINGS='[]'`.
- Every known limit, with the bookmark, level, parent, page-span, time, model-mode and Docling gaps that
  the releases' tests found, is listed in one place: [Known limits](docs/LIMITS.md).
- `quick` and `standard` send text to the provider you configure. They, and `auto` when it calls
  `quick`, can give different sections from run to run: the same request can get a different answer
  from the model, and the library does not remove this. In a December 2026 test (Claude Haiku 5.5,
  `quick`, one document, the same request sent 10 times) the answers held 16 to 37 sections.
  Compare several runs before concluding that a release changed a document's sections, and use `free`
  when a repeatable result is needed: it calls no model and gives the same sections every time for the
  same file, release, Python version and installed packages ([Known limits](docs/LIMITS.md#the-model-modes-quick-standard-auto-and-local)).

## Repository

| Path | What it is |
|---|---|
| `packages/section-anything/` | the library and CLI (Apache-2.0) |
| `packages/langchain-section-anything/` | LangChain document loader |
| `packages/llama-index-readers-section-anything/` | LlamaIndex reader |
| `packages/section-anything-haystack/` | Haystack converter |
| `packages/lightrag-section-anything/` | LightRAG parser plugin |
| `backend/`, `frontend/` | a demo web app: upload a PDF, see the sections highlighted ([docs/app.md](docs/app.md)) |
| `site/` | project website and benchmark tables (`site/data/results.js`) |
| `corpus/` | the test corpus: answer keys, results and the tools that rebuild it (no PDFs stored) |
| `benchmarks/` | benchmarks you can rerun at no cost, with their scripts and saved results (no PDFs stored, except eight small generated ones) |
| `docs/` | write-ups: [RAG on Qasper](docs/rag-qasper.md), [the Docling contribution](docs/docling-pr/), plans and a paper draft |

## Data and credits

- Benchmarks use [READoc](https://arxiv.org/abs/2409.05137) (dataset MIT,
  [Hugging Face](https://huggingface.co/datasets/lazyc/READoc)) with READoc's own scoring code,
  which is not included here.
- Unseen-document checks use public long documents of several kinds, from the
  [HiPS](https://arxiv.org/abs/2509.00909) dataset (its annotations are CC BY-NC 4.0), UK government
  reports (Open Government Licence v3) and Canada's Justice Laws website.
- Every corpus source and its licence: [`corpus/DATA-LICENSES.md`](corpus/DATA-LICENSES.md).
- To cite this project, see [`CITATION.cff`](CITATION.cff).

## Licence

Code: Apache-2.0 (`LICENSE`, `NOTICE`). The data under `corpus/` keeps its sources' licences: see
[`corpus/DATA-LICENSES.md`](corpus/DATA-LICENSES.md).
