# Stability

Section Anything is a personal project. This page is in force from version 1.0.0 on. It says what every 1.x release
promises about the library's interface: which names, options, flags, environment variables and output keys are
stable, which may change, and which are private. It covers the library, `section-anything`, only: the loader packages
have versions of their own.

## What the labels mean

- **Stable.** Not removed, renamed or given a different meaning in any 1.x release. A removal waits for 2.0. Before it,
  for at least one minor release, the changelog names the item as deprecated, and using it warns: a Python name, a
  parameter or an environment variable gives a `DeprecationWarning`, a command-line flag a warning on stderr. What
  cannot warn, such as an output key or an exit code, is announced in the changelog only.
- **May change.** Public and documented, but may change in a 1.x minor release: these are experimental options,
  options measured on few documents or one platform, parts too new to promise, and shapes that follow another
  project's format. The [changelog](../CHANGELOG.md) names every such change.
- **Private.** Not promised. Some private names can be imported today because the library's own modules or the
  LightRAG loader package use them; do not build on them.

Adding is not breaking: a minor release can add names, optional parameters, flags, environment variables, output keys
and values. Code that reads the output should ignore keys and values it does not know.

## What each kind of release is for

- **Patch releases (1.0.1, 1.0.2):** fixes.
- **Minor releases (1.1, 1.2):** additions, changes to what this page marks "may change", and changed default values.
- **2.0:** removals, and any other change that breaks what is stable.

## What is not promised

- **The sections found for a given document.** The rules improve from release to release, so the sections, levels,
  titles, page spans and character spans found for the same document can change in any release, as can the text
  extracted from it. The changelog says which outputs changed and on what documents that was measured. In `quick`,
  `standard`, `auto` and `local` they can also differ between two runs of the same release, because the model's answer
  can differ ([known limits](LIMITS.md#the-model-modes-quick-standard-auto-and-local)); `free` gives the same sections
  every time for the same file, release, Python version and installed packages.
- **Default values**, with one exception: the default mode stays `free`, so nothing goes to a model unless you ask for
  it. Any other default can change in a minor release, and the changelog names it.
- The wording of error messages, warnings (`tree.warnings`, logged warnings), `Lookup.note`, `AutoInfo.reason`,
  `PossibleMiss.evidence`, the notes in `tree.downgraded` and the messages a `progress` callback gets, and which cases
  give a warning. The exception types and their bases are stable; so is the rule that an error message or a
  warning never quotes document text.
- Default model ids, the built-in price list (`DEFAULT_PRICES`) and the `auto` threshold: models are retired and
  prices change.
- Benchmark scores and timings.
- A fix for any of the [known limits](LIMITS.md).

## Modes

The mode names `free`, `quick`, `standard`, `auto`, `local` and `local:<tag>` are stable, in Python, on the command line
and in the MCP server's tools. The default is `free`, and that stays so.

## Python names

`section_anything.__all__` has 44 names: 36 are stable and 8 may change.

Stable, in `__all__` (36):

- `section`, `asection`, `SectionTree`, `Section`, `HeadingBox`, `TreeDict`, `PossibleMiss`, and `AutoInfo` (the shape
  of `tree.auto`; also `section_anything.api.AutoInfo`)
- `Chunk`, `chunk_sections`, and `ReferencedSection` (the shape of `Chunk.referenced`; also
  `section_anything.chunking.ReferencedSection`)
- `section_many`, `asection_many`, `DocumentResult`
- `Settings`, `Price`, `PdfInput`
- `Reference`
- `Lookup`, `lookup_section`, `SectionIndex`, `section_numbers`
- `write_guidance`, `awrite_guidance`
- `heading_text(section)` (a section's number and title as one line, as `to_markdown()`, `heading_path` and the loader
  packages print it) and `markdown_heading(section)` (the Markdown line `to_markdown()` prints for its heading; "" for
  front matter). Both take a `Section`, or any mapping with its keys.
- the exceptions `SectionAnythingError`, `ConfigError`, `UnpricedModelError`, `CostCapExceeded`, `LlmCallFailed`,
  `PdfError`, `PdfTooLarge`, `ExtractionTimeout`, `ExtractionFailed`, with their bases
- `__version__`

Stable outside `__all__` (1): `section_anything.mcp_server.main`, the entry point of the `section-anything-mcp`
command (it takes the command's arguments as a list, or reads them from the command line when given none, and
returns its exit code). The `section-anything-mcp` package runs the server through it.

May change (17):

- in `__all__`: `resolve_mode`, `DEFAULT_PRICES`, `extract_pdf`, `check_pdf`, `Extraction`, `find_references`,
  `Footnote`, `Usage` (the running tally and call-record sink, also importable as `section_anything.llm.Usage`);
- outside it: `section_anything.evaluate.score_sections`, the saved extraction
  format (`section_anything.extract.Page`, `Line`, `OutlineItem`, `EXTRACTOR_VERSION`, `TEXT_COMPATIBLE_SINCE`),
  `section_anything.mcp_server.build_server`, and `section_anything.model_call.ModelPrompt` and `ModelCall` (the types of
  what a `model_call` function gets and of the function itself).

Private (11), although importable: `section_anything.lookup.number_path`; `section_anything.export.heading_text`
(use `section_anything.heading_text`), `markdown_hashes` (use `section_anything.markdown_heading`), `section_bodies`, `heading_lines` and `reflow`; `section_anything.structure.furniture_of` and
`text_furniture_of`; `section_anything.references.reference_records`; `section_anything.bridge.BrowserBridge` and
`BridgeError`. Every other module-level name not listed on this page is private too (the methods, fields and
parameters of the names above are covered below), and so is every name or parameter that starts with an underscore
(`_usage`, `_extract`, `_sources`, `_writers`).

### Parameters, methods and fields

Stable unless listed below:

- `section` and `asection`: `page_workers`, `parallel_windows` and `separate_footnotes` may change (the last is
  experimental), and so does `usage`, with `Usage`. `model_call` ([your own function](MODEL-CALL.md) for
  the model calls) may change: what the function gets, what it may return and how its tokens are estimated.
- A Docling document as the input, or as hints for a PDF (`docling=`, `--docling`), is stable. One part may change: a
  Docling document without pages (made from a Word, HTML, Markdown, AsciiDoc or plain-text file) as the input, with
  its `pages` of 0 and its page fields of None, as it was tested with Docling 2.158 only and in `free` mode only.
- `section_many` and `asection_many`: `workers`, `extract_workers` and `model_call` may change.
- `SectionTree`: the fields `usage`, `extraction`, `separate_footnotes`, `page_labels` and `page_labels_from` may
  change; `resolved` is private. Building a tree by hand (the dataclass constructor) may change, and so may building a
  `Chunk` or a `DocumentResult` by hand. `references(review=...)`, `to_unstructured_elements()` and
  `to_docling_document()` may change (the exports follow other projects' formats).
- `chunk_sections`: `footnotes` may change.
- `write_guidance` and `awrite_guidance`: `parallel_reads`, `usage` and `model_call` may change.
- `extract_pdf`: `stop` is private.
- `Settings`: a field is stable, or may change, as its environment variable below does; so `bookmark_levels` and
  `title_on_tie` may change. The methods (`provider_for`, `base_url_for`, `api_key_for`, `price_for`, `all_prices`,
  `with_overrides`) may change.
- `Price`: the fields are stable; the methods (`for_prompt`, `cost`, `estimate`) may change.
- `SectionIndex`: the constructor, `lookup`, `number_of` and `title_of` are stable; its other methods and
  attributes are private.

### Output keys

- `Section`: the 12 keys `number`, `title`, `level`, `page_start`, `page_end`, `start`, `end`, `flags`,
  `confidence`, `parent`, `heading_path`, `heading_bbox`, and `text` (with `to_dict(text=True)`) are stable;
  `footnotes`, `page_start_label` and `page_end_label` may change.
- `flags` values: `doc_title`, `front_matter`, `generated_title`, `kept_strong` and `from_contents` are stable; the
  check flags (`start_marker_fuzzy`, `start_marker_not_found`, `end_marker_not_found`, `end_mismatch`,
  `title_not_in_text`) may change.
- `HeadingBox`, `AutoInfo`, `PossibleMiss`: keys stable.
- `SectionTree.json_schema()` lists the keys that may change for page labels as optional: JSON written before
  them fits it.
- `TreeDict` (what `to_dict()` returns and `to_json()` writes): keys stable, except `usage`, whose keys may change, and
  `page_labels` and `page_labels_from`, which may change.
- `SectionTree.summary()`: keys stable: `mode`, `model`, `pages`, `sections` and `section_count` (both the number of sections),
  `flagged`, `calls`, `input_tokens`, `output_tokens`, `cost_usd`, `seconds`, `downgraded`, and `auto` (only from mode
  `auto`).
- `Chunk` fields and `prefixed_text`: stable, except `footnotes` and the page labels
  (`page_start_label`, `page_end_label`, `text_page_start_label`, `text_page_end_label`), which may change. `ReferencedSection`: stable.
- `Reference`: keys, `status` values and `kind` values stable; `reason` and `label` values may change.
- `Lookup`: keys and `step` values stable.
- `Footnote`: may change.
- Markdown (`to_markdown()`): the heading layout is stable.
- The command line's `--references` JSON: may change. It is not described by `SectionTree.json_schema()`.
- MCP server: the tools `outline_pdf`, `section_pdf`, `read_sections` and `estimate_cost`, their parameters and the keys
  of their results are stable, with two exceptions: the keys inside `usage` and the text layout of `outline_pdf` may
  change. `section_pdf` returns the keys of `TreeDict` without the page labels.

## Command line

`section-anything`: every flag is stable, `--extract-timeout` included, except `--parallel-windows`, `--separate-footnotes`, `--page-workers`,
`--workers` and `--extract-workers`, which may change. `section-anything guidance` and `section-anything-mcp`: every
flag is stable. The exit codes are stable: for one PDF 0 done, 2 bad arguments or configuration, 3 refused by a cost
cap, 4 the PDF could not be read, 1 anything else; in folder mode 0 every PDF done or skipped, 4 one or more failed,
2 bad arguments or configuration, 1 anything else. `python -m section_anything` runs the same command and stays.

Flags are promised by their full names. The command line also takes a shortened flag when only one flag starts
that way (`--extract` for `--extract-workers`); a new flag can make such a shortened form ambiguous, so scripts
should use the full names. The second name `--extract-timeout` is never shortened, so every shortened flag that
0.1.22 accepted still means the same flag.

## Names that match

Each `section()` argument that has a command-line flag and an environment variable uses one name for all three:
`max_usd`, `--max-usd`, `SECTIONANY_MAX_USD`; `extract_timeout`, `--extract-timeout`, `SECTIONANY_EXTRACT_TIMEOUT`;
`max_pages`, `--max-pages`, `SECTIONANY_MAX_PAGES`; and so on. The older names `SECTIONANY_MAX_USD_PER_DOC`,
`--timeout` and `SECTIONANY_EXTRACT_TIMEOUT_SECONDS` stay stable and work as before; where an older and a newer
environment name are both set, the older one is used. The two shorter environment names are read from the process
environment only, not from an env file that a `Settings` subclass names, and a subclass with its own `env_prefix`
reads them with that prefix (`MYAPP_MAX_USD`), never as `SECTIONANY_*`. `tree.summary()` gives the number of sections as
`section_count` beside the older `sections`. `Settings` keeps its field names (`max_usd_per_doc`,
`extract_timeout_seconds`).

## Environment variables

Every `SECTIONANY_<NAME>` variable that sets a `Settings` field is stable as a name, plus `SECTIONANY_MAX_USD` and
`SECTIONANY_EXTRACT_TIMEOUT` (see above), `OPENAI_API_KEY` and `ANTHROPIC_API_KEY`, except these, which may change: `SECTIONANY_PAGE_WORKERS`, `SECTIONANY_LLM_STALL_SECONDS`,
`SECTIONANY_STORE_PROMPTS`, `SECTIONANY_LANGFUSE`, `SECTIONANY_BOOKMARK_LEVELS` and `SECTIONANY_TITLE_ON_TIE`. The loader packages read a few variables of
their own with the same prefix (the LightRAG package's `SECTIONANY_MODE` and `SECTIONANY_SYNTHETIC_TITLES`); those
belong to that package, not to the library, and `Settings` ignores `SECTIONANY_*` variables it does not know.

## Python versions

Python 3.11, 3.12 and 3.13 are promised: the tests run on all three, on Linux. Windows is not tested. A later Python
release is added once the tests pass on it; until then it may work but is not promised. Dropping a version happens in
a minor release and is named in the changelog first.

## Saved extractions

`Extraction.save` and `Extraction.load` and the JSON they write may change: the format is versioned by
`EXTRACTOR_VERSION`, and extractions saved by an older version should be made again. From 0.1.29, `Extraction.load`
logs a warning for a file of a version before 10 (0.1.27 or earlier) that has a page whose box does not start at
height zero, as its heights on that page are wrong. `Extraction.load` ignores keys
it does not know, at the top of the file and in each page, line and bookmark, so a file written by a later release
that adds a field still loads (the added field is left out). This holds for readers from the release after 0.1.22
on; 0.1.22 and older refuse a file with an added page, line or bookmark field with a `TypeError`. A file written by 0.1.22 loads as before, and saving it
again writes the same bytes. Any key it does not know is ignored, a misspelt optional key
included (that field then takes its default); a file whose pages, lines or bookmarks are not all JSON objects is
still refused with a `TypeError`.

The labels of a PDF's own table are saved under `page_labels` at the top of the file. Releases 0.1.22 to 0.1.31 load
such a file and leave the labels out; from 0.1.32 on they are read. A file saved by 0.1.31 or earlier has none, and the version number does not tell: it is the same,
as the text and the geometry are.
