# Changelog

Releases of the `section-anything` library on [PyPI](https://pypi.org/project/section-anything/).
Scores are READoc heading-tree TEDS (0-100) with READoc's own scoring code.

## 1.1.0 (2027-01-01)

### Added

- **Your own model call (`model_call=`)**, on `section`, `asection`, `section_many`, `asection_many`, `write_guidance` and
  `awrite_guidance`. A plain Python function takes the place of the built-in providers in `quick`, `standard` and `auto`:
  it gets the prompt (a `str` that also has `system`, `user`, `schema` and `max_output_tokens`) and returns the answer's
  text, or `(text, input_tokens, output_tokens)`. It may change in a minor release ([Stability](docs/STABILITY.md)).
  - `model=` is required with it, with a price in `prices=` or in the built-in list. The per-document cost cap is checked
    before every call, as for a built-in provider. It holds as far as the function keeps to `prompt.max_output_tokens`,
    returns the real counts, sends nothing beyond the prompt and raises no error after the model has answered.
  - Without token counts the cost is an estimate, on the high side: `tree.usage` has `estimated_calls`, `tree.warnings` a line
    that says so, and a long document can reach the cap early and step down to a cheaper mode. An answer that is
    empty or seen to be cut off is counted at no less than the call's whole output limit.
  - Calls that raised an error are counted as not billed. `tree.usage` has their number as `raised_calls`, and `tree.warnings`
    a line that says the real cost is higher if the provider had already answered.
  - Calls run in threads and can run at the same time. An error in the function is tried again by the same rules as a
    provider's, then surfaces as `LlmCallFailed` with the function's exception as its cause (`KeyboardInterrupt` and
    `SystemExit` pass through as they are).
  - An answer must hold one JSON object and no other opening brace outside it. Words or a code fence around it do no harm;
    anything else in braces is refused, as a draft, an example or a broken answer cannot be told from the answer.
    An answer longer than 16 characters for each output token the call was allowed is refused before it is read.
  - Not on the command line or in the MCP server. The loader packages do not pass it on, and the option has not been tested
    through them.
  - The library has been measured with its built-in providers only, not with other models through this option.
  - All the rules are on a page of their own: [Your own model call](docs/MODEL-CALL.md).

### Fixed

- **The cost cap with a price of 0 and a priced step for long prompts** (`long_prompt_tokens` with a `long_prompt` price above 0):
  such a price counted as free, so the cap was not applied. It is now. No price in the built-in list is of this kind.

`free` and the requests to the built-in providers are otherwise as in 1.0.0.

### Loader packages

- `lightrag-section-anything` 0.2.1 allows this release (`section-anything>=1.0,<1.2`); its tests pass against 1.1.0, and
  nothing else in it changed. The other four packages already allow 1.1 and are unchanged.

## 1.0.0 (2026-12-31)

The interface is now stable. Section Anything is a personal project that splits long documents into their real sections,
and from this release on its [Stability](docs/STABILITY.md) page is a promise and no longer a plan. This release adds no
feature and changes no behaviour: the output of every mode is the same as in 0.1.32 (in the modes that ask a model, for the
same answers), but for the library's version number where it is reported: the key `section_anything` in the JSON output (of
Python, of the command line, `--references` included, and of the MCP tool `section_pdf`), `--version`, and the version that
the MCP server gives its client. It is not in saved extractions, in the exports, in what a model is sent, or in the key of
the MCP server's cache.

### What 1.x promises

- **Stable:** a name, option, flag, environment variable or output key that the page lists as stable is not removed, renamed
  or given another meaning in any 1.x release. A removal waits for 2.0, and before it this changelog names the item as
  deprecated for at least one minor release. A Python name, parameter, environment variable or flag also warns when it
  is used; an output key is announced here only.
- **May change, in a minor release and named in this changelog:** experimental options (`separate_footnotes`); options
  measured on few documents or one platform (`parallel_windows`, `page_workers`); the page labels, new in 0.1.32; the
  two settings new in 0.1.31 (`bookmark_levels` and `title_on_tie`, with their environment variables); a Docling document
  without pages as the input; `Usage` and the keys of `usage`; saved extractions; and the exports to other projects'
  formats. The page has the whole list.
- **Not promised:** the sections found for a given document, as the rules can still improve; the wording of messages;
  default models and prices; scores and timings; a fix for any of the known limits. Of the default values, one is
  promised: the default mode stays `free`, so nothing goes to a model unless you ask for it.
- **Versions:** 1.0.x releases are for fixes. 1.1, 1.2 and so on are for additions, changed default values and changes to
  the parts that may change. Removals and other breaking changes to the stable parts wait for 2.0.

### Changed

- **The Stability page** is written as a statement in force. New on it: the version policy above, the mode names, the default
  values, the keys of `summary()` and of the MCP tools' results, and `python -m section_anything`.
- **Moved from stable to "may change" on that page**, where they counted as stable because the page did not name them: the
  settings `bookmark_levels` and `title_on_tie` with their environment variables (both new in 0.1.31); a Docling document
  without pages as the input, as it was tested with Docling 2.158 only and in `free` mode only; the tree's field
  `separate_footnotes`, whose option is experimental; a reference's `label` values; and building a `Chunk` or a
  `DocumentResult` by hand.
- **The package's classifier on PyPI** goes from Alpha to Beta: the interface is stable, the sections found can still improve.
- Both READMEs and the website no longer call the library a pre-release, and Known limits says how old the scores of the
  model modes are.

### Known limits

The whole list is in [Known limits](docs/LIMITS.md). The main ones:

- Only a PDF's text layer is read; a scanned PDF needs OCR first.
- Tables in a plain PDF are not rebuilt, and some of their numbers can be missing from the section text.
- Text printed sideways comes out as single letters. A warning names many pages with much of it, not all.
- `free` still misses some real headings, more so in PDFs without bookmarks, and some levels and parents are wrong.
- The modes that ask a model can give different sections from run to run, and this release comes without a new test of
  them. The published `quick` and `standard` scores with the default model date from 0.1.11, and the test of 0.1.31 on
  150 papers measured only its change to a paper's title.

### Loader packages

- They follow in releases of their own. `langchain-section-anything`, `llama-index-readers-section-anything`,
  `section-anything-haystack` and `section-anything-mcp` go to 1.0.0 and will need `section-anything>=1.0,<2`.
  `lightrag-section-anything` goes to 0.2.0 and will need `section-anything>=1.0,<1.1`: it uses internal parts of the
  library and of LightRAG, so its interface may change.
- Until then, the current releases of all five also accept this version of the library.

### Upgrading

- From 0.1.32: nothing to change. From an older release: read the entries in between, as the sections and the text of some
  documents changed.

## 0.1.32 (2026-12-30)

### Added

- **The page labels a PDF declares.** Many long documents number their pages in their own way: "iv" in the front matter,
  "A-3" in an appendix. A PDF can hold a table of these labels, and a PDF viewer shows them. `tree.page_labels` now lists the
  label of each physical page from that table, and `tree.page_labels_from` is then "pdf". Each section has
  `page_start_label` and `page_end_label`; each chunk has these two and `text_page_start_label` and `text_page_end_label`.
  - **Where they are:** also in `to_dict()`, `to_json()` and the command line's JSON, and optional in
    `SectionTree.json_schema()`, so JSON written by 0.1.31 still fits it. The results of the MCP server do not have them, and
    the loader packages do not pass them on yet.
  - **What stays the same:** the sections, the text, the chunks' text, the Markdown and the exports. A saved extraction gets the
    key `page_labels` when the PDF has labels, and is the same file as before when it has none; its version stays 10.
  - **Limits:** a page without a label has None, never its physical number. A PDF without such a table, or with only empty
    labels in it, has no labels (`page_labels` is empty and `page_labels_from` is None). The table is taken as it is, also
    when the pages print something else. A label over 100 characters is left out. A file saved by 0.1.31 or earlier has no
    labels until the PDF is extracted again. More under [What is read](docs/LIMITS.md#what-is-read).
  - **Damaged tables:** a PDF whose label table cannot be counted (a Roman numeral for 0 or for 4,000 and more, a letter for
    0, or a tree of labels that holds itself or is thousands of levels deep) was refused as a whole ("extraction failed"); it
    is now read. This was seen on made-up PDFs only: none of the 83 documents below has such a table.
  - On 83 public PDFs not used before (30 Dec 2026, one pre-registered run), the page labels a PDF declares matched a
    second PDF reader on every page of all 22 documents that have a label table, and no existing output changed in any
    of the 83.
- **`tree.warnings` names pages on which 150 or more letters and digits come out one per line, one over the other.**
  Text printed sideways on an upright page (a wide table turned by 90 degrees, for example) is read as one letter per
  line: its words cannot be found, and some of the letters can be missing from the section bodies and the chunks.
  Nothing said so. Now a run on a PDF with such pages adds one line to `tree.warnings`, to `warnings` in `to_dict()` and
  the JSON output, and to the log: "text on 5 of 90 pages (pages 67-70, 81) comes out as single letters, one per line:
  ...". A Docling document never gets this line.
- **The text is not repaired.** The sections, the text, the chunks, the exports and saved files are as in 0.1.31.
- **No warning does not mean that a document has no sideways text.** A page is named only from 150 letters and digits
  on, counted in runs of four or more lines of one character. So pages with little turned text are not named: a form
  with short labels in boxes, for example, or charts where only the axis labels or numbers are turned. Dots, dashes,
  brackets and other signs do not count when the PDF gives them as signs. [Known limits](docs/LIMITS.md#what-is-read)
  says what else is missed and which pages can be named by mistake.
- **How well the warning finds pages with sideways text:** In one test on 100 new public PDFs (30 Dec 2026, against
  0.1.30) it named no page wrongly (0 of 416 named pages) and named 380 of 387 such pages (110 of 117 without one
  270-page timetable); 2 of the 32 documents with such pages got no warning, which failed the test's bar (30 of 32; 95
  in 100 needed). Not tested in it on real documents: scans, pages set from top to bottom, running text printed
  sideways, and dotted rules made of full stops.

### Changed

- **README:** the first screen now shows the install line, a short example with its real output, what the library is a
  good fit for and what it is not, and where to ask questions (GitHub Discussions). No behaviour changes with it.

## 0.1.31 (2026-12-30)

Two small steps for the modes that ask a model (`quick`, `standard`, `local`, and `auto` when it goes on to `quick`): one is
on by default, the other is a new option, off by default. Both work on the model's answer after it has come back: the
requests, the number of calls and the cost do not change. `free` gives the same output as before for every document, and so
does `Extraction.save`.

### Changed

- **A paper's title set as large as its headings gets the flag `doc_title`** when an Abstract is among the next five headings.
  Before, only a first heading at least 1 pt larger than every other heading got the flag. The other headings then stand
  beside the title, as for every flagged title, so `flags`, `level`, `parent` and `heading_path` can change. Not for a Docling
  document as the input. `SECTIONANY_TITLE_ON_TIE=false` or `Settings(title_on_tie=False)` turns it off.
- **One test on new documents** (29 and 30 December 2026): on 150 arXiv papers first submitted in December 2026 and not
  used before (READoc-style heading-tree TEDS, Claude Haiku 5.5, one answer per paper), marking the title when it is only
  as large as the section headings and an Abstract follows made the title the parent of the other headings on about one
  paper in six; the score rose by 0.8 points in `standard` (95% interval +0.5 to +1.1) and 0.9 in `quick` (+0.6 to +1.4),
  and no paper scored lower. No heading is found, lost or renamed by it.

### Added

- **Levels from the PDF's bookmarks, off by default** (`Settings(bookmark_levels=True)` or `SECTIONANY_BOOKMARK_LEVELS=true`).
  When a PDF has usable bookmarks (at least three, and at least 60 in 100 of them, are found in its text), a heading that a
  bookmark names takes the bookmark's level. A heading that no bookmark names moves by as many levels as the nearest named
  heading before it (before the first named one: as that one), but never above level 1. Which sections are found, their titles
  and where they start do not change; `level`, `parent`, `heading_path` and the check flag `end_mismatch` can. A printed contents
  page is not used, and nothing changes for a PDF without usable bookmarks or for a Docling document as the input.
  Known to go wrong when it is on:
  - Where the model lists a chapter's label and its title as two headings ("Chapter 2", then "Methods"), the title can move up
    beside its label, and the headings under it that no bookmark names move up with it.
  - A heading that no bookmark names can land too deep or too high when the named heading before it is a deeper one: a chapter
    without a bookmark takes the move of the subsection before it.
  - Bookmarks that are all at one level put every heading they name at level 1, unless their own labels ("Part", "Chapter")
    or numbers show the levels.
  - Bookmarks with wrong levels give wrong levels.

  No test on new documents has run for this option.

## 0.1.30 (2026-12-29)

### Fixed

- **Lines of figures inside the page stay in the section text of a PDF.** A line that holds only digits, dots, dashes
  or bars was left out as a page number wherever it stood, and other lines of figures when they came back at the same
  height from page to page. In the development documents, most such lines are cells of tables. A line of figures (a digit
  and no letter, or one to three dashes alone) now stays in the section bodies, the Markdown body, the chunks, the
  exports and the loaders when it stands further than 18% of the page's height from the top and the bottom edge, or
  when two or more other lines of figures stand beside it.
- **More than tables comes back:** line numbers of code listings, figures of charts, parts of formulas, footnote marks
  on a line of their own, page numbers in contents lists, and numbers of lists and exercises (not those that count in a
  document read as one with line numbers in its margin, see below).
- **What stays out, as in 0.1.28:**
  - page numbers near the edges, and numbers that go up by one with the pages at one place on three pages in a row or
    more, wherever they stand. Some of these are cells of a table;
  - lines of figures in the outer 6% of the page, unless they are larger than the body text, and in the outer 18% those
    of a table row with only one or two of them;
  - lines that are no figures: a row's name or a header word that repeats from page to page, "..", a bar;
  - lines that a tagged PDF marks as running heads or page numbers;
  - the figures of a page set sideways, when the page has 50 lines or more and more than 80% of them are one character
    long;
  - line numbers in the margin, when enough pages show a regular column of them. In such a document, a column of a
    table or a list that counts in the same way stays out too. The [known limits](docs/LIMITS.md#what-is-read) say
    how a document is read as such a one, and when line numbers are missed.
- **The sections do not change:** their titles, numbers, levels, starts and ends, the lines and boxes of their headings,
  `tree.text`, the possible misses and saved files are as in 0.1.28. A Docling document passed as the input does not
  change either.
- **The chunks of such documents change:** their text, and often their number and where they are cut. An index built from
  chunks needs building again to have the figures.
- Tables of a PDF are still not structured. Their figures come in the order in which the reader gives them, which can be
  column by column, so a figure can stand far from the name of its row.
- **One test on new documents** (29 December 2026, against 0.1.28): 53 public PDFs that the rule was not fitted to, from
  48 publishers, 20 of them not in English. 51 could be measured; two stop at the reader's time limit in both releases.
  In all 51, the sections, `tree.text`, the possible misses and the saved file are the same, and every line that 0.1.28
  prints stays, once and in order. In table areas marked before the run (27 documents, mostly tables drawn with rules),
  61,418 of the 62,923 words that 0.1.28 leaves out come back (97.6%; middle document 99.7%). Of 3,027 page numbers, 5
  come back, all in one thesis that prints them sideways beside turned tables; of 6,102 line numbers in the margin of 8
  documents, none. The section text grows by 10.0% and the chunks go from 7,823 to 8,106; one document holds 27%
  of the words that come back. Processor time over the 51 documents grows by 0.55%. The returned lines were checked on
  samples read page by page by one AI model, with no second reader.
- **Weak in that test:** a column of row numbers in a table of words stays out (5 of 409 words back in one document); in
  tables without rules (marked in 8 documents) 77% of the words come back; four more documents are between 81% and 90%.
- The rule was fitted to other documents, and these figures come from them: in 242 development
  PDFs (36,529 pages), 283,080 lines with 338,172 words come back, in 213 of the documents; the section text grows by
  1.7%, and the default chunks go from 72,772 to 73,545. No section differs in any of the 242, and no line that 0.1.28
  prints is lost. Of 29,908 lines found to count up with the pages, 223 come back; 40 of the 223 were read, and all 40
  were figures of a table or a formula. In 13 public PDFs with line numbers in the margin, from which the rule for them
  was made, none of the 8,679 margin numbers that 0.1.28 leaves out comes back, and 12 numbers of tables stay out with
  them.

### Loader packages

- `lightrag-section-anything` 0.1.4 builds its blocks from this section text, so they have the figures too. It takes a
  heading's printed lines as with 0.1.28 of the library. Its release 0.1.3 does not: with this version of the library, a
  figure between the lines of a wrapped heading can change which lines count as the heading. In the 242 development
  PDFs, that is so in 11 of 61,673 blocks, and 7 lines of text are missing from them.

## 0.1.29 (2026-12-28)

Small repairs to what 0.1.28 added. The sections found for a document are the same as in 0.1.28, and so are the files that
`Extraction.save` writes.

### Changed

- **`Extraction.load` warns of an old file with wrong heights.** A file saved by 0.1.27 or earlier holds wrong heights for a
  page whose box does not start at height zero (see 0.1.28). It loads as before, with those heights, and now logs a warning
  that says on how many pages and to make the file again from the PDF.

### Fixed

- **A backslash right before a bar in a table's cell is no longer lost when the Markdown is rendered**, but for code in
  backticks. The cell `a\|b` of a Docling table was printed `a\\|b`, which a Markdown reader shows as "a|b". Now each
  backslash right before a bar is written twice, as Markdown asks outside code: `a\\\|b`. Inside backticks a Markdown reader
  shows both: a cell that holds `` `p\|q` ``, backticks included, is shown as the code `p\\|q`, where 0.1.28 gave `p\|q`. A
  chunk does not end inside such a pair (unless it has room for one character only). Every other backslash, and every other
  cell, is printed as before. A table with such a cell is a little longer, so chunks can be cut or merged at other places.
- **Two slow cases with hand-made Docling JSON.** On one made-up file for each case and one laptop, 200,000 cells in one row
  and column of a table took about 9 s with 0.1.28 and take about 1 s now (about 0.7 s with 0.1.27); 3,000 cells that all
  refer to one group of 3,000 items took about 3 s and take about 0.1 s, as with 0.1.27. In a document without pages the
  second case took about 6.5 s (about 3 s with 0.1.27) and takes about 0.1 s. Other files and machines give other times.
  Such tables are known from JSON made by hand only. The output is the same.
- Two sentences of the entry for 0.1.28 below are more exact: on tables of one column, and on `separate_footnotes`.

## 0.1.28 (2026-12-26)

A Docling document's tables keep their rows and columns in the text exports. This changes neither PDFs read on their
own nor the sections found for a document.

`free` gives the same heading levels in every run. Before, a rare document with labelled headings could get one of two
or more sets of levels, although both READMEs, Known limits and the Stability page said that `free` gives the same
sections every time for the same file and version.

Right heights for PDF pages whose box does not start at zero. For a PDF in which every page's box starts at zero, every
output is as in 0.1.27, but for the version number in a file that `Extraction.save` writes and, in those rare documents,
the levels and what is made from them.

### Changed

- **A table in a Docling document is printed as a Markdown table**, with pages and without: in the section bodies
  (`section_bodies()`), the Markdown body (`to_markdown(body=True)`), the chunks, the exports
  (`to_unstructured_elements()` and `to_docling_document()`, where it is a paragraph of text that holds the Markdown
  table), and the LangChain, LlamaIndex and Haystack loaders, which read them. One line per row, the cells between
  bars ("| Day | Opens |"), a rule line under the first row, a bar inside a cell written `\|`. Before, a table was one
  paragraph of its cells' words ("Day Opens Monday 9"), so a reader could not tell which value sat in which column.
  Docling's own cells are used; nothing is guessed from the layout. `tree.text`, the sections and their character spans
  do not change. Neither does the output of the LightRAG loader, which builds its own blocks, or of a PDF read with
  Docling's labels as hints (`docling=`), whose lines are the PDF's own.
- **Some tables stay words, as before:** a table of one row or one column (one whose second column is empty has two, and is
  printed as a Markdown table), one with text in more than 50 columns, and one with a cell whose text stands in
  blocks of its own (a table used for layout). A cell that holds only a picture
  is an empty cell and does not turn its table into words. A table wider than 50 columns is printed without its
  columns that have no text. A table with a cell that has no usable row or column number (JSON edited by hand) is
  given as words, with a line in `tree.warnings`; so are all tables when their bars would take the document over its
  limit on characters of text (`section(max_chars=...)`). A tree pickled by 0.1.26 or 0.1.27 still loads, and its
  tables stay words.
- **Chunks cut such a table between its rows.** A chunk has room for the `max_chars` of `chunks()`, less
  `overlap_chars`. A table within that limit stays in one chunk, as any paragraph does. In a longer one, the header
  row, the rule line and the first row stay together when the three are within it, and only a row that is itself over
  it is cut: at the end of a sentence, as running text is, and a sentence over the limit at the end of a cell or at a
  space (anywhere, as a last resort), without the empty cells at the cut. With `overlap_chars`, the repeated tail
  starts at the start of a row, unless that row is itself cut. `Chunk.start` and `Chunk.end` give the place of the
  chunk's cells in `tree.text`, which has no bars. With `lead_in=True`, a table's rows are not read as list items: a
  chunk that starts at a row "(b)" no longer gets the line that introduces the rows. A list inside a cell is, as
  before: a chunk that starts at its "(b)" gets the words that introduce it in the same row; when nothing there does,
  it no longer gets a line of another row or from before the table. `chunk_sections` cuts a Markdown table in its input
  in the same way (a header row, a rule line, then rows, each between bars; a paragraph of its own, or under one line
  of text); before, such a paragraph was cut at sentence ends.
- **A later chunk of a long table starts with the table's header.** A chunk of `chunks()` that starts further down in a
  table starts with the rows at the top of the table that Docling marks as column headers, all of them, and the rule
  line. A table without such rows gets nothing: its first row stands over the rule line because Markdown asks for one,
  but is a row like the others. A table whose marked rows hold only titles gets nothing either: such a row has one
  text, in a cell over several columns. Docling sometimes marks a first row that names no column (the
  [known limits](docs/LIMITS.md#docling-input) say more); such a row is repeated too. The header counts in `max_chars`,
  so a long table can take more chunks than without it, and the text after it in the same section can be cut at other
  places; a row that does not fit in a chunk together with the header is cut, and each part stands under it. A header
  that is, with the rule line, longer than a third of `max_chars` less `overlap_chars` is not repeated. The header is
  repeated text, like the overlap, and stands before it: `Chunk.start` and `end`, `text_page_start` and
  `text_page_end`, `footnotes` and `lead_in` are those of the chunk's own text, while `referenced` goes by all that the
  chunk shows. `chunks(repeat_table_header=False)` turns it off. `chunk_sections` repeats nothing, as plain text does
  not say whether a table's first row is a header.

### Fixed

- **A table's rows are no longer taken for page numbers or running heads** in a Docling document with pages. A row of
  numbers alone ("2024 2025"), and a header row that repeats from page to page, were left out of the text exports while
  the rest of the table stayed. A table that is printed as a Markdown table is now left out as a whole or not at all:
  when it is a running head or foot itself, set as a table (the [known limits](docs/LIMITS.md#docling-input) say how one is
  known), or, as before, when it lies wholly in the top or bottom 6% of its page. Two kinds of small tables of data are
  still left out with the running heads, on three pages or more: one in the outer 14% of the page with the same words on
  each page, whatever its numbers, and one that is the first or last text on its page and the same on each but for the
  page's own number (one record on each page, say). The middle of the second kind can lie up to a sixth of the page's
  longer side from the edge: 17% of the height on an upright page, 24% on an A4 landscape page, 30% on a 16:9 slide.
  Every table that stays words, for whatever reason, still loses its rows of numbers alone on a page. The sections are
  found as before. With `separate_footnotes=True`, a note whose marker stands in a row that came back ("*", "(3)", or a
  number set at a word, "Loaf1") goes with that row when no other line of the page has the marker.
- **`free` no longer lets Python's hash seed decide a heading's level.** Python orders a set of strings differently
  from one process to the next (`PYTHONHASHSEED`), and two rules for documents with labelled headings ("Part 2",
  "Chapter 3") went by that order when two kinds of label tied. Now the kind that the document prints first wins, as
  in the tie that 0.1.9 settled:
  - a last heading without a label, set in the type of as many headings of one kind as of another ("Notes" after two
    Parts and two Chapters in the same type), takes the level of the first of the two kinds;
  - of two kinds that both have a third under them which usually stands above them ("Division" and "Section", with a
    "Part 1" under each), the one printed first normally goes on top. With 0.1.27, "Section 1" came out above
    "Division 1" in some runs.
- Only levels differed between such runs, and what is made from them, such as `parent`, `heading_path`, the number of
  "#" in Markdown, and the heading paths and merging of chunks. In the documents below, the headings found, their
  titles, pages and places, and the text were the same in every run. Free on Docling's output went by the same two
  rules, so the change covers it too.
- Such ties are rare. Of 3,000 random made-up documents, one came out in two ways with 0.1.27; of 1,000 made to be full
  of labelled headings, 25 did (4 to 32 seeds each). None of 110 development PDFs did (two seeds each). With the change,
  each of these 4,110 documents gives one result under every seed tried, and it is one that 0.1.27 could give.
- Known gap of this rule: which kind such a last heading belongs to often cannot be told from the page, and where a
  small difference in type size or its place on the line would tell, the rule does not use it. The rule makes the answer
  the same every time, not always right.
- **Heights are right on a page whose box starts above or below zero.** Every PDF page has a box (`/MediaBox`), and its
  lower edge need not be at height 0. When it was at 50, the page's `origin_y` was stored as -50, and the heights of
  its lines (`y0`, `y1`) came out 100 points too low, twice the 50. Both are now right, in `tree.extraction` and in a
  file that `Extraction.save` writes. Positions from left to right were right and are the same, and so are the
  `heading_bbox` values (to 0.01), which are measured from the page's own corner. On a page turned by 90 or 270
  degrees the same error came from the box's left edge, and is gone too.
- **A bookmark on such a page lands on its own line.** When a title is printed several times on a page and only the
  bookmark says which one is meant, the section could start at the wrong one. On made-up pages with three equal titles,
  not turned, with boxes at seven heights from -50 to 300, 234 of 756 bookmarks landed on the wrong one with 0.1.27, and
  none now.
- **Lines that come back from page to page are compared by their height above the page's lower edge.** They were
  compared by their stored height, so whether two lines counted as being at about the same height could turn on where
  the box starts, and a line repeated at the same place of pages whose boxes differ could be missed. On pages whose box
  does not start at zero, the section text can therefore gain or lose such lines, table cells among them, and a line can
  become a section or stop being one.
- **Saved extractions are now version 10** (`EXTRACTOR_VERSION`). The extracted text is the same, so character offsets
  from version 9 still hold (`TEXT_COMPATIBLE_SINCE` stays 9). A file saved by an earlier version loads as before, with
  the heights it was saved with. If a page in it has an `origin_y` other than 0, make the file again from the PDF:
  bookmarks on that page can still land on the wrong line, and the sections and their text can differ from those of
  0.1.27 and from those of the PDF read again.
- Of 333 PDFs collected for tests (62,553 pages), 9 have pages whose box does not start at zero (969 pages). In 4 of
  the 9 the sections, their text or the chunks change: 686 lines are dropped as repeated lines or no longer dropped,
  most of them single letters of text printed sideways, and most of the others cells of tables. Two false headings are
  gone from one PDF, and one table cell became a heading in another. Apart from the version number, nothing changes in
  one of the other 5; in the other 4 only the stored heights change, `origin_y` among them, and, in 3 of these, a few
  boxes measured from the page's own corner, by 0.01. The bookmark fix is shown on made-up pages only: in the 9 PDFs no
  bookmark lands on another line than before.
- Known gaps, as in 0.1.27: on a page turned by `/Rotate`, a bookmark can still land on the wrong one of several equal
  lines, wherever the box starts; when a page's box is written from another corner than its lower left one
  (`[612 792 0 0]`), the stored positions are wrong, lines can come in another order and section text can be missing; and
  when a page's whole text is drawn inside a form whose own box starts far below zero, or far to the left of it, the
  page comes out empty.

The tables were checked on made-up Docling JSON (the new tests, and random tables by the thousand) and on 1,464 saved
Docling conversions that were at hand while building, so not held out: 140 runs on 70 PDFs (two Docling settings), 612
README files read as Markdown and as HTML, 61 web pages and 39 Word files. Of their 2,429 tables of two or more rows and
columns, 2,324 are printed as Markdown tables, with every cell in its row and column. 83 stay words (63 have a cell with
blocks of its own, 19 have text in fewer than two rows, one has 61 columns in use), 16 stand before the first section,
in no section's text, as before, and 6 stay out: one document's running head, which Docling stored as a table on three
pages. In the 140 paged runs, 800 table rows that 0.1.27 leaves out are printed. The sections, `tree.text`, the
warnings, the possible misses and the references are the same as in 0.1.27 in all 1,464 (with `separate_footnotes=True`,
compared on 150 of them, one note in one document is found by its marker instead of by its position, `found_by`, and stays
in its section), and so is every text export of the 1,289 that have no such table. In the others the Markdown with bodies
is 1.01 to 1.06 times as long, by kind of document. The tables themselves are 1.3 times as long as their words at
the median and at most 6.4 times, 86 of them
more than twice: a cell adds two characters, an empty one three, a row two and the rule line six for each column, so
tables of single digits, or with few cells filled, grow most. With the default settings, 556 chunks of these conversions
start further down in a table: 301 of them start with its header, and 255 do not, 157 because Docling marks no header
there, 72 because the marked rows hold only a title, and 26 because the header is too long (development figures). 110
development PDFs were read without Docling, each with the code of this entry: the sections, the warnings, `tree.text`,
both Markdown exports, the section bodies and the default chunks are identical to 0.1.27 in all 110.

### Loader packages

- `lightrag-section-anything` gives its blocks' places from the stored heights, so with this version of the library they
  are right on these pages too, unless the page is turned: there they are places on the page as it is read.

## 0.1.27 (2026-12-25)

Two kinds of line end in section text: a long command option broken at the end of a line, and a word broken after a
glyph that the PDF gives no character for. The sections found for a document are the same as in 0.1.26.

### Fixed

- **A long command option broken at the end of a line is joined.** In section text, the Markdown body and the chunks:
  - Broken inside its name ("--max-wait-" / "ms"), an option is joined as the document prints it within its lines:
    whole ("--max-wait-ms", where 0.1.26 gave "--max-waitms"), or without that hyphen when the document prints that
    form more often. When it prints neither, or both as often, the join is as in 0.1.26. A name broken more than once
    ("--max-" / "wait-" / "ms") is looked up at its last break only; at the others the join is as in 0.1.26.
  - Broken right after its dashes ("--" / "keep-going"), an option is joined ("--keep-going", where 0.1.26 gave
    "-- keep-going") only when the page and the text both show that it is one:
    - the next line is printed right under the line that ends in "--";
    - that line is a full one: at least half as wide as the document's lines mostly are and a quarter as wide as its
      text, and with no room left for the first part of the name before the right edge of the text. Two other lines must
      show that edge: lines of the page that end about as far to the right or, for a line that reaches the margin, lines
      that end there on any page of that width;
    - the dashes follow a word on their line, and do not look like a cell of a table (a wide gap before them, or two
      other lines that start right where they stand);
    - the next line starts with a whole option name, and the document prints that option within its lines far more
      often than chance would put the word after a dash. One print is enough for most names, but not for a word that the
      text uses more than about ten times (in a text of more than 1,000 words: more than about once in a hundred words).
      "and" is used that often in most texts of more than about 500 words, but not in much shorter ones.
  - In every other case a "--" at the end of a line keeps the space after it, as in 0.1.26. Most dashes between words,
    empty cells of a table, comment marks and ends of a command's options are such cases; the known gap below names
    those that are not. Some broken options keep the space too:
    - one that the document never prints whole, or prints too rarely for so common a word or beside many dashes set
      apart, and one whose name has no letters;
    - one broken in a narrow column or table cell, at the foot of a column, at the end of a page, in the left column of
      a page where a line runs across both columns (a running head in the middle, a wide caption), or on a page or in a
      document with so few full lines that no two others show the edge of the text;
    - one whose name runs on to a third line or stands in brackets ("[no-]color"), and one followed right away by a
      mark that a line of code, a path or an address can have there (";", "(", "/", "@", or ":" or "." before a letter
      or a digit);
    - every one in a Docling document, whose items and table rows are never joined to the next one this way.
- **A word broken after a glyph without a character is joined.** Some PDFs give a ligature no character; it comes out
  as a code such as "(cid:14)". Since 0.1.25 a word broken right after one kept its hyphen, with a space
  ("e(cid:14)- ciently"). Now it is joined as any other broken word ("e(cid:14)ciently"), and as with any other word
  the hyphen stays when the document prints the compound whole within its lines ("o(cid:11)-peak"). A word broken
  right before such a glyph ("of-" / "(cid:12)cer"), and one whose first letters are the glyph ("(cid:12)-" / "nally"),
  still keep the hyphen and the space.
- On 150 development PDFs (45,766 pages) the sections are the same in all 150, and 123 line ends are joined in another
  way than in 0.1.26: 94 after the dashes of an option (in 8 of the documents, 35 of them in one), 22 inside an option's
  name and 7 after a glyph's code. Each was read by hand, and all are right now.
- Known gap: a "--" that is no broken option still loses the space after it when the next word happens to be the name of
  an option that the document prints often enough, and the line looks like a full one:
  - a dash between words at the end of a full line, unless the document sets many other dashes apart, and the "--" that
    ends a command's options there. A rare word typed once right after a dash ("--then") passes for an option, and in a
    short text a common one does ("--and");
  - an empty cell in a listing whose columns stand one space apart, or two spaces apart when its cells are one word
    each;
  - one of several lines of about the same length, which seem to show the edge of the text: rows of settings
    ("name = --"), commands, a comment banner in a listing ("-- the list of the beds --");
  - a line set flush right, which ends at the margin whatever its length, and one of three or more commands that run
    about as far past the margin.
- **Very long paragraphs are put together faster.** The time to join the lines of one paragraph grew with the square of
  their number, which shows when thousands of lines follow one another without a break (a long table from Docling). It
  now grows with their number, with two exceptions: thousands of lines of one word that each end in a hyphen, and
  thousands of lines on one page that end in "--". On a laptop, a made-up paragraph of 64,000 lines of about 100
  characters took 0.03 to 0.06 s in several runs, and 0.08 to 0.15 s with a hyphen at the end of every line; with
  0.1.26, 2,000 of these lines took 0.5 to 1.1 s, and 7 to 13 s. The text is the same.

### Loader packages

- `lightrag-section-anything` builds its blocks with the library's line joining, but without the document's word counts
  and the places of its lines. So its blocks get the faster join and the change for a word broken after a "(cid:N)"
  code, with the hyphen always dropped before a lower-case letter, as in any other word there ("o(cid:11)-" / "peak"
  gives "o(cid:11)peak"), and they do not get the change for command options. The other loader packages take the
  library's section text and get all of it.

### Docs

- Known limits, both READMEs and the Stability page now say that `quick`, `standard`, and `auto` when it calls
  `quick`, can give different sections from run to run for the same request, which the library does not remove,
  and that `free` gives the same sections every time for the same file and version. Measured in December 2026 on
  Claude Haiku 5.5 only: one document, the same `quick` request sent 10 times, gave 16 to 37 sections. The
  READMEs no longer say such results vary "slightly".

## 0.1.26 (2026-12-22)

Two small public names for the loader packages. Every output is as in 0.1.25.

### Added

- `section_anything.heading_text(section)` and `section_anything.markdown_heading(section)`: a section's heading as
  one line ("2.3 Cell Cycle") and as the Markdown line `to_markdown()` prints for it ("### 2.3 Cell Cycle"; "" for
  front matter), exactly as `to_markdown()` and `heading_path` print them, now public and stable, so the LangChain,
  LlamaIndex and Haystack packages no longer import private names. Nothing else changes: every output is as in
  0.1.25.
- `docs/STABILITY.md` now promises `section_anything.mcp_server.main`, the entry point of the
  `section-anything-mcp` command, which the `section-anything-mcp` package runs.

### Loader packages

- `langchain-section-anything` 0.1.4, `llama-index-readers-section-anything` 0.1.4 and `section-anything-haystack`
  0.1.2 use only public names of the library (`heading_text`, `markdown_heading`, `SectionTree.section_bodies()`)
  and need this release or newer: `section-anything>=0.1.26,<2`, so they also install beside 1.x. Their documents,
  text and metadata are as before.
- `section-anything-mcp` 0.1.2 allows the library's 1.x releases: `section-anything[mcp]>=0.1.10,<2`. It runs
  `section_anything.mcp_server.main`, which `docs/STABILITY.md` now promises.
- `lightrag-section-anything` 0.1.3 allows the library's 1.0 releases: `section-anything>=0.1.4,<1.1`. It still
  builds its blocks from private names of the library, so later 1.x releases wait until it moves to public ones.
  Its blocks are as before; unlike the library's own text since 0.1.25, they still drop a line-end hyphen before
  a lower-case letter ("self-" / "contained" gives "selfcontained").

## 0.1.25 (2026-12-21)

Line-end hyphens in section text are handled with more care. The sections found for a document are the same as in
0.1.24.

### Fixed

- **A hyphen at the end of a line is kept when it belongs to the word.** In section text, the Markdown body and
  the chunks, a line-end hyphen was dropped whenever the next line began in lower case, so a real compound broken
  at its hyphen lost it ("finite-" / "dimensional" became "finitedimensional"). Now the hyphen is kept when the
  document itself prints the compound within a line at least once and at least as often as the joined word (the
  rule headings already used), also before a capital ("Addison-" / "Wesley"). A hyphen after a digit is kept
  ("32-" / "bit" gives "32-bit"), and a dash or symbol before the hyphen is kept with a space after it. Words
  split for line breaking are still joined as before. Sections, levels, page ranges and counts are unchanged; only
  hyphens and spaces in the text differ, and a long section can split into one more chunk.
  - On 70 development PDFs, 15 of a random 200 dropped hyphens were wrong before the change. 1,320 joins change:
    every distinct changed word in each document was read by hand, and one join that was right is now wrong.
  - On 40 other public PDFs not used before (11,780 pages; books, manuals, reports, papers), the sections are the
    same in all 40 and 1,227 joins change. Of a random 400 read by hand, 357 are now right, 3 that were right are
    now wrong, 35 were wrong before and after, and 5 are unclear (the document prints both forms).
  - Known gaps: a compound the document never prints within a line is still joined (about 3 in 100 of the joins
    left, 6 of a random 200); a long option split after its "--" is still wrong (a space is added where a dash was
    lost before); and in a PDF whose ligatures come out as "(cid:N)" codes, a word broken after such a code is
    split.

## 0.1.24 (2026-12-20)

Body lines at the very top or bottom of a page come back in the section text, and a PDF in which no heading is
found says so in a warning. The sections found for a document are the same as in 0.1.23.

### Fixed

- **Body lines at the top or bottom edge of a page come back in the section text.** A line of body size whose box
  reaches into the top or bottom 6% of a page was left out of the section text, the Markdown body and the chunks as
  page furniture, also when it was the first or last line of the page's own text. Now, for a PDF's own lines, each
  edge of the document is read on its own: when lines there sit one body line pitch from the body text next to
  them, at the same height on at least three pages, the text column reaches into the band at that edge, and those
  lines come back, together with the other lines at that height (a first line followed by a gap, a code line or a
  list). A line whose text, digits aside, also sits in the same band on another page stays out, and so do page
  numbers, repeated lines and the other running heads and footers, as before. The sections are unchanged: they are
  still found without these lines, so headings, levels, page ranges and counts are the same; only the section text
  and the chunks gain lines, in the section they fall in.
  - On a 501-page public technical book, 226 lines of body text were left out (206 at the top of a page, 20 at the
    bottom); 225 now come back, each read by hand: body text, list items, contents and index entries, a table
    caption, a note title and body-size subheadings that are not sections, and no running head, footer or page
    number. The one still left out is a note title set in a smaller size.
  - On 30 other long documents (manuals, books, reports and novels, 33 to 703 pages), the sections are the same and
    only a 216-page statistical report changes: 61 lines come back, each read by hand: 29 lines of running text, 6
    contents entries, 3 table notes, 11 lines of a staff list and 12 author credit lines that close a two-page entry.
    The same credit line stays out when the same author closes more than one entry, because its text then comes
    back at that edge. In the other 29 documents nothing comes back. The lines the band test drops there are
    almost all running heads and footers that name a chapter, and page numbers in Roman numerals; they stay out.
    Still left out, as before: footnotes set smaller than the body at the foot of the page (78 lines in one
    manual) and a few single lines (a photo credit, a publisher's name, a figure title, a back-cover text).
  - One-time test on 40 public PDFs not used while building (9,517 pages: manuals, books, reports, theses and
    papers, textbooks; `free` mode, the rule for passing written down first): the sections, warnings and full text
    are the same on all 40 and no line is lost. Only 3 of the 40 gain lines, 941 in all (597 in a 995-page manual,
    332 in a 404-page textbook, 12 in a 76-page report), each read in context: 940 are body text (running text,
    list items, table header cells, contents and index entries, display maths, margin notes) and 1 is page
    furniture, a small imprint line on a back cover. With so few documents changing, this is thin evidence, and
    the rule did not fire on the 3 two-column papers in the set.
  - Known gap: a line that comes back and ends in a hyphen is joined to the next line like any other line end, so
    a real hyphen can be lost there (6 of the 12 joins in the test gave a wrong word, such as a hyphenated command
    name written as one word). Before, the whole line was missing at those places.
  - Chunks can change where text comes back: in the test, 7 chunks had a heading move from the chunk text to the
    heading path, and the number of chunks rose in 2 documents (1,671 to 1,697 and 644 to 651).
  - About 40 body lines in the test documents are still left out, most of them table header cells whose text also
    sits at the page edge on other pages.
  - The section trap set gives the same results as 0.1.22.
  - Not tested: two-column papers, scanned pages, Docling's output used as hints for a PDF (the rule applies there
    too, and leaves out what Docling labels a page header or footer), and the model modes, whose sections do not
    depend on this text. A body-size heading in the band is still not found as a heading.

### Changed

- **A PDF in which no heading is found now says so.** It still gives no sections, no chunks and empty Markdown, but
  `tree.warnings` (and the JSON output) now holds one line saying that no heading was found, so there are no
  sections, and that the full text is still in `tree.text`; the warning is logged like the others, so the command
  line shows it on stderr unless logging is set up otherwise. Nothing else changes: the sections, chunks and
  Markdown are the same as before, and the command line's exit code is still 0. Tested on small hand-made PDFs only.

## 0.1.23 (2026-12-20)

Interface work toward 1.0. Nothing here changes the sections found for any document: every old name, option, flag and
environment variable works as before, and the sections, JSON and Markdown for a given input are the same as 0.1.22's.

### Added

- **`Usage` is exported, with a public way to pass it.** `section_anything.Usage` (the same class as
  `section_anything.llm.Usage`) and a `usage=` argument on `section`, `asection`, `write_guidance` and
  `awrite_guidance`: ``section(pdf, "quick", usage=Usage(sink=record))`` hands every model call's record to
  `record` and leaves the run's totals in the `Usage`, as the README already described. The private `_usage`
  argument still works. The cap counts what the `Usage` already holds, so pass a new one for each document; when a
  reused one makes a run pass the cap, the downgrade note or the `CostCapExceeded` message says how much it held
  (the messages for a new `Usage` are as before). Passing two different `Usage` objects through both is refused
  with `ConfigError`, and so is `usage=` on `section_many` and `asection_many`, which keep one `Usage` per
  document. The LangChain, LlamaIndex and Haystack loaders' option check refuses `usage=` too (from their next
  releases): they call `section` once per file, and one `Usage` would count each file's cost against the next
  file's cap.
- **One name for a setting across Python, the command line and the environment.** `--extract-timeout` is the same
  flag as `--timeout`, named as the Python argument `extract_timeout` (it takes no shortened form, so a shortened
  flag such as `--extract 2` still means `--extract-workers 2`, as before); the environment variables
  `SECTIONANY_EXTRACT_TIMEOUT` and `SECTIONANY_MAX_USD` set the same settings as `SECTIONANY_EXTRACT_TIMEOUT_SECONDS`
  and `SECTIONANY_MAX_USD_PER_DOC`, named as `extract_timeout` and `max_usd`. The old names keep working, with no
  warning; when an old and a new environment name are both set, the old one is used (and a warning is logged, once
  per process, if their values differ). The shorter names are read from the process environment only, not from
  an env file, and a `Settings` subclass with its own `env_prefix` reads them with that prefix. An empty `SECTIONANY_MAX_USD` or `SECTIONANY_EXTRACT_TIMEOUT` counts as unset. A variable
  that 0.1.22 ignored now counts: if either is set in your environment for another reason, unset it, because a
  value that is not valid there is refused, as for the long names, also when a `section()` argument or a flag sets
  the same setting.
- `tree.summary()` has one more key, `section_count`, right after `sections` and equal to it: the number of sections,
  under a name that cannot be taken for the list of sections in `to_dict()`. The older `sections` count stays.
  `to_dict()`, `to_json()` and the command line's JSON output do not gain the key; code that writes the whole of
  `summary()` out does.
- **Saved extractions: a newer file still loads.** `Extraction.load` ignores keys it does not know (at the top of
  the file and in each page, line and bookmark), so a file that a later release writes with an added field loads
  here, without that field. Any unknown key is ignored, a misspelt optional key included (that field takes its
  default). A missing required key, or a page, line or bookmark that is not a JSON object, is still a `TypeError`. Files written by 0.1.22 load as before
  and save back to the same bytes (checked on the eight PDFs of the trap set). 0.1.22 itself still refuses a file
  with an added field.
- `AutoInfo` (the shape of `tree.auto`) and `ReferencedSection` (the shape of `Chunk.referenced`) are exported from
  `section_anything`; they stay importable from `section_anything.api` and `section_anything.chunking`.

### Changed

- **Command line: a model call that fails after its retries prints its message** (`section-anything: model call
  failed after ...`) in place of a Python traceback. The exit code stays 1, as before; folder mode still records
  the PDF as failed and exits 4, as before. The same for `section-anything guidance`.

### Python versions

- Python 3.11, 3.12 and 3.13 are the versions promised, and the CI workflow runs the library's tests on all three
  (3.11 only before). The package's classifiers name 3.13. `requires-python` stays `>=3.11`, so nothing that installs today
  stops installing.

### Documentation

- The package README lists every flag of the command line, exit code 1 among the exit codes, and every value of a
  section's `flags`; the `references` module's docstring names every `reason` value.
- [Known limits](docs/LIMITS.md) lists every known gap of the releases up to 0.1.22 in one place, in plain words:
  what is read, the sections `free` finds, time, the model modes, parallel work, cross-references and lookup, and
  Docling input. The READMEs' Limitations link to it in place of the list headed "known gaps in 0.1.18". No gap is
  fixed here.
- A [Stability](docs/STABILITY.md) page says what 1.0 will promise: which names, options, flags, environment
  variables and output keys are stable, which may change, and which are private, and that the sections found for a
  given document are not promised (they change as the rules improve). Both READMEs link to it.
- The README, the package README, the website and the heading-levels notebook add a re-check of Docling: on all
  905 held-out READoc arXiv papers (heading-tree TEDS, one run per paper, 13 to 19 December 2026), Docling 2.158.0
  with its heading hierarchy option scores 56.0, against 49.4 for the saved Docling 2.140 outputs on the same papers
  (+6.6, 95% CI +6.0 to +7.2), and the saved October `standard` outputs (not re-run) score 70.0 (+14.0 over Docling
  2.158.0, 95% CI +12.9 to +15.1). The rows of the 905-paper table are unchanged and were not re-run.

## 0.1.22 (2026-12-19)

A Docling document without page numbers works as the input: one that Docling made from a Word, HTML, Markdown,
AsciiDoc or plain-text file. 0.1.21 refused such a document with "the Docling document has no text". It is read
from Docling's body layer, and in `free` mode its sections are the headings that Docling's readers found in the
markup: this builds on Docling's own heading labels. For PDFs and Docling documents that have page numbers the
output is the same as 0.1.21's on every development document the release checks ran; the type of the page fields
and the JSON schema change for every input (see "Changed"). Only `free` mode was run on this code. Read the known
gaps below before relying on it; several are about web pages and Word files.

### Added

- **A Docling document without pages works as the input.** `section(doc)`, and the command line with the
  document's JSON, read Docling's body layer in Docling's order: the paragraphs, list items, tables and headings
  that Docling's own text export prints. A paragraph or list item that Docling stores as runs of bold, italic,
  linked or code text is one paragraph, and a Markdown heading with such runs is one heading. A table is read once;
  a cell whose own text is blank, or that holds a table, a picture or a heading (a table used for layout), is read
  after its row, and a heading inside such a cell is a section. A caption that Docling links to its table or
  picture is read once, where Docling's own text export puts it. Tested with Docling 2.158.
- **Its sections are Docling's headings.** In `free` mode every heading with text that Docling labels in the body
  layer is a section, except a contents list's own heading (how that is decided is under "Known gaps"): no rule
  adds, drops or joins one. Two headings in a row are two sections, and no body line is joined to the heading after
  it. A printed contents list is text, not a source of sections. Heading levels come from Docling's levels, the
  lowest level used as 1. When a document has more than one title (Markdown `#`, HTML `<h1>`, Word's Title
  style), or a title after other headings, each title is a top-level section with the other headings one level
  under it; in a Word file whose headings use two or more levels, a title is a top-level section and the headings
  keep Docling's levels, so they sit beside the titles. A single title before every other heading stays the
  document's title.
- **Front matter and no heading.** Text before the first heading is a front-matter section, however short. When no
  heading is found (as in a plain-text file, a web page without heading tags, or a Word file whose headings are
  bold paragraphs without heading styles), all the text is one front-matter section and `tree.warnings` says so;
  the same holds when the only headings are contents lists' own headings. Front matter and the document title keep
  their chunks to themselves. A PDF in which no heading is found gives no sections, as before.
- **What Docling keeps outside its body layer is not read**, not even into `tree.text`: a Word file's headers,
  footers, comments, hidden text, footnotes and endnotes; a web page's `<title>` and the text Docling's HTML reader
  sets apart before the first heading (unless its `infer_furniture` option is off). What Docling keeps in the body
  is read, page furniture included (see "Known gaps"). `tree.warnings` gives the number of footnotes and endnotes
  left out this way, and for a web page the number of words before the first heading. Like every other warning,
  these are logged too.
- **Nothing about pages is made up.** `tree.pages` is 0; each section's `page_start`, `page_end` and
  `heading_bbox`, each chunk's page fields, and the `page` of each reference, note and possible miss are None; the
  Unstructured export has no `page_number` or `coordinates` (its `filetype` is the source's type when Docling
  recorded one); `to_docling_document()` has no provenance; `tree.warnings` says so, and the command-line summary
  says "no pages". The running header and footer rules need pages and are off, and no hyphen at the end of a line
  is taken out to join a word. `possible_misses` keeps up to one entry per 11,500 characters of text (5 pages of
  2,300 characters), at least 3. In `to_markdown(body=True)` a paragraph that Markdown would read as a heading (a
  line from a code block that starts with "#") gets a backslash before its first "#".
- **A document without text is refused as before.** A Docling document whose body layer holds no text raises what
  0.1.21 raised ("the Docling document has no text", exit code 4 on the command line), so `section_many` and the
  command line record that file as failed and carry on with the others.
- `evaluate.score` matches a heading by its title alone when either side has no page.

### Changed

- `Section.page_start` and `page_end`, `Footnote.page` and the `page_start` and `page_end` of the MCP
  `read_sections` result are now typed `int | None`, and `SectionTree.json_schema()` allows null for them, for every
  input. PDFs and Docling documents with pages still always give whole numbers; code checked with a type checker
  may need a None check.

### Measured

"Not used while building" means the files were set aside before any of them was opened, and read once, after the
code was fixed and the pass marks were written down. "Made-up" means small files written for this test after the
code was fixed, by an author who saw neither the code nor any earlier test file. "Development" means files that
were used while building. All in `free` mode, no model, Docling 2.158.0. Every heading figure below leaves out the
headings named like a contents list (Contents, Content, Table of contents, TOC, Index), whether the library kept
them as sections or not, and headings without text; how many of those were kept is under "Known gaps".

- **README files, not used while building.** 612 README files of public GitHub repositories (the GitHub part of
  the READoc data set; the other 612 were used while building; PDF copies of 563 of the 612 were development files
  of earlier releases), converted by Docling's Markdown reader, and once more as HTML rendered from the same
  Markdown and converted by Docling's HTML reader (not real web pages). Markdown; HTML:
  - Docling's headings kept as sections, headings named like a contents list and headings without text not counted:
    9,725 of 9,725; 9,723 of 9,723. Files with a section that is not a Docling heading: 0; 0.
  - Docling's body-layer words in the section bodies: 653,079 of 653,079; 651,290 of 651,290. Files in which the
    library prints a word more often than Docling's body layer holds it: 0; 0.
  - Paragraphs and list items that Docling stores as runs, kept whole: 8,536 of 8,536; 7,911 of 7,911.
  - Files with a piece of text in the wrong section (each body-layer paragraph, list item, table and code block
    must stand in the section of the Docling heading before it): 0 of 612; 0 of 612.
  - Warning about words before the first heading: due in 0 and 40 files, given in exactly those. The no-pages
    warning: in 612 of 612 files of each kind.
  - Heading-tree score against the README's own headings (READoc's TEDS, 0 to 100, lines inside code blocks not
    read as headings), mean over 612 files: 98.18; 98.26. Docling's own Markdown export of the same conversions:
    97.69; 98.34. The sections are Docling's own headings, so the two are expected to be close.
  - Library errors: 0; 0. Longest single reading: 0.15 s; 0.02 s (one laptop).
- **Real web pages and Word files, not used while building.** 61 public web pages and 40 public Word files, set
  aside before any was opened (another 61 and 40 were used while building). Docling's Word reader could not load 1
  of the 40 Word files, so n is 39. Files failing each measure, web pages (n 61); Word files (n 39):
  - a Docling heading lost (headings named like a contents list and headings without text not counted), or a section
    that is not a Docling heading: 0; 0 (headings kept: 1,289 of 1,289; 316 of 316);
  - a paragraph or list item stored as runs not kept whole: 0; 0 (3,821 and 436 kept whole);
  - a body-layer word lost: 0; 0 (187,976 and 64,503 words);
  - a piece of text in the wrong section: 0; 0;
  - a warning missing or not due (no pages; no heading; footnotes and endnotes; words before the first heading):
    0; 0. The last three were due in 49 web pages (words before the first heading), 17 Word files (no heading)
    and 8 Word files (footnotes or endnotes), and given there, with the right number where it has one, and
    nowhere else;
  - library errors and empty results: 0; 0.
- **Made-up files.** 24 small files (6 Markdown, 6 Word, 6 HTML, 4 AsciiDoc, 2 plain text) with their headings,
  parents and text written down by their author, converted by Docling's own readers: 24 of 24 passed every check
  (headings found with the right parents: 1,344 of 1,344; each paragraph whole in one paragraph, runs included; each
  piece of text in its section; the exact words in `tree.text`, the section bodies, the chunks and
  `to_markdown(body=True)`; nothing from outside the body layer in any output; the warnings; only section headings as
  Markdown heading lines). Two limits: the contents lists in these files hold only entries that repeat a heading's
  words, the shape whose heading the library leaves out (other shapes are under "Known gaps"); and one Word file uses
  the Title style twice with two heading levels: its headings sit beside the titles, as the check, set before the run,
  expects for Word files; by the heading ranks the author gave, some of its headings would sit under a title instead
  (see "Word files that use the Title style more than once" under "Known gaps"). The longest file, 1,231 headings,
  took 0.1 s.
- **For information, Docling documents made from PDFs with their pages removed.** 70 development documents, each
  converted twice by Docling (with its heading-level stage and without it), then stripped of page numbers: 140
  runs, no error in 140, and Docling's body-layer words all in `to_markdown(body=True)` in 140 of 140. Such a
  document is not a supported input: a Docling document made from a PDF has pages, and on these copies Docling's
  headings are a layout model's guesses, which this reading trusts as they are.
- **Release checks against 0.1.21 (development, `free` mode, no model):**
  - Trees from the saved text of each PDF, 3,991 readings of 18 development sets: identical to 0.1.21's in 3,991
    of 3,991.
  - Read from the PDF files: 15 long PDFs, identical in every recorded output in 15 of 15. Trap set
    (`benchmarks/section-traps`, 8 made-up PDFs): the same rows as 0.1.21, and identical outputs in 8 of 8.
  - Docling JSON with pages as input: 70 development documents, each converted twice by Docling (140 runs):
    identical in 140 of 140 (`to_dict()`, Markdown, section bodies, chunks, references, the Unstructured export,
    warnings).
  - Copies of documents without pages with a page number added to every item: 75 development documents and the 24
    made-up files above, each with `separate_footnotes` off and on: identical to 0.1.21 in 150 of 150 and 48 of 48.
  - `SectionTree.json_schema()`: changed only by the `int | None` typing under "Changed".

### Known gaps

All for a Docling document without pages; PDFs and Docling documents with pages are not affected.

- **Contents lists: when a heading named Contents is left out.** A heading named Contents, Table of Contents or a few
  similar titles (Brief contents, Sommaire, Índice and the like; a closing colon or full stop is allowed) is left out
  as a section only when the lines right under it are contents entries and at least half of them equal a later heading
  once a leading number or label ("2.1", "Chapter 2"), dot leaders and a closing page number are taken off. Its
  heading is then no section, and its lines stay as text of the section before. Every other heading named this way
  stays a section that holds its list, and no word is lost: a contents list at the end of a document, in a table,
  worded differently from the headings, or with fewer than half its entries equal to later headings; a list under a
  title such as "Index", "Content", "Table of content" or "Outline". Entries with uneven labels ("Appendix A",
  "Step 3"), different accents, or a page number after a single space do not count as equal, and a few rarer shapes
  (two contents titles in a row, a contents entry that Docling labelled a heading whose heading comes before it, a
  heading such as "3D" that starts like a number) can go either way; no word is lost in them. The other way round, a
  list under "Contents" whose short lines equal later headings once numbers are taken off is read as a contents list
  even when it is not one (a parts list "2 Kettles", "4 Cups" in a document with the headings "Kettles" and "Cups").
  In the files not used while building, of 33 headings named like a contents list (Contents, Content, Table of
  contents, TOC or Index) in the 612 README files (the same in both forms), 23 were left out and 10 kept, and of 34 in
  the 100 real web pages and Word files, 16 were left out and 18 kept. The heading figures under "Measured" leave
  headings named this way out of the count either way, so they do not show this gap.
- **Page furniture that Docling keeps in the body is read.** A web page's navigation, sidebars, site header,
  on-page contents and a `<footer>` that holds a heading are read as sections and paragraphs: Docling keeps them
  in the body, and the JSON does not say what they were. A site name in a page's top heading becomes a top-level
  section that holds the navigation.
- **Text before a web page's first heading is left out.** Docling's HTML reader puts it outside the body layer by
  default; it is not read (convert with `infer_furniture` off to keep it), and `tree.warnings` counts its words.
- **Word footnotes, endnotes and comments are left out.** Docling 2.158 keeps footnotes and endnotes after the body,
  without their numbers or their markers in the text, so they cannot be placed: they are not read,
  `separate_footnotes` lists none of them, and `tree.warnings` gives their number. Word comments are left out too,
  without a warning.
- **Word files that use the Title style more than once.** Each title is a top-level section; the headings sit
  beside the titles when the file uses two or more heading levels, and under them when it uses one.
- **Bold paragraphs are not headings.** Without heading styles or Markdown or HTML heading marks, Docling labels no
  heading, and the document is one front-matter section with a warning. Docling labelled no heading in 17 of the 39
  real Word files above (each was one front-matter section with the warning); how many of them set their headings as
  bold paragraphs was not counted.
- **A Markdown heading underlined with `===` or `---` that holds italic, bold or code is not a heading.** Docling
  gives it no text.
- **Two headings stay two sections.** A chapter label and its title given as two headings ("Chapter 2", then "The
  hill path") are two sections, the first one empty; so are two Word heading paragraphs that make one heading.
- **Level numbers.** With one title and one heading level, the headings come out at level 2, though the title is not
  their parent (a document title never is); with more levels, at level 1 beside it. With one title and one heading
  level, a heading that starts with a number ("4. Frost guard") can be read one level higher and take the headings
  after it as its subsections. A heading that starts with "Chapter" and a word ("Chapter about crops") is split into
  the number "Chapter about" and a title; its words are kept, but a lookup by the full title does not find it.
- **Tables, code and lists lose some shape.** A table is one paragraph in the section bodies, the Markdown and the
  chunks (`tree.text` keeps one line per row); a code block is one paragraph without its line breaks and spacing;
  numbered list items lose their numbers (Docling keeps the number apart from the item's text).
- **Captions** are placed where Docling's own text export places them, also where the source shows them elsewhere.
- **Permalink signs stay in titles.** A ¶, § or # that a web page puts at the end of a heading stays in the
  section's title.
- **A `.txt` file is read by Docling's Markdown reader**: a line that starts with "#" becomes a heading without its
  "#", and wrapped or list-like lines can be joined.
- **Repeated text stays in the text.** Without pages no line is taken for a running header or footer; only what
  Docling itself labels as a page header or footer is left out.
- **Confidence is lower.** Free's confidence counts a heading style used on two or more pages, which cannot happen
  without pages, so it is lower and `auto` is more likely to call the model. Not measured on this code.
- **Partly paged documents.** A Docling document in which only some items carry a page reads as before: items
  without a page are left out, without a warning.
- **Older Docling JSON.** In JSON written by older Docling versions (schema older than 1.11.0) the runs of a
  paragraph are joined with a space, as docling-core joins them when it loads such a file. Tested on made-up files
  only.
- **Hand-built JSON.** A heading level that is not a whole number Docling would write (0, "2", True) can put the
  heading at the deepest level; a caption whose table stands inside a paragraph of runs is read at the end of the
  document. Docling's readers do not write these shapes. Control characters between words (form feed and the like)
  are taken out, which joins the two words, as with pages.
- **An empty body is refused.** A document whose body layer is empty is refused with "the Docling document has no
  text", also when it has text outside the body layer. The message of the character cap says "PDF" for a JSON file
  too, and the command line's summary of several files counts JSON files as PDFs.
- **Caps.** `max_pages` and `--max-pages` never refuse a document without pages; the character cap (`max_chars`,
  5,000,000 characters by default) applies.
- **Time with the outline check on for `quick` or `standard`.** When `demote_unlisted_headings` includes `quick` or
  `standard` (it is `free` only by default), that check compares each heading of Docling's heading list with every
  section of a document without pages that has two or more heading levels, so its time grows with the square of
  the number of headings. With the default settings no mode runs it without pages. A faster matching was built for
  this release and taken out before the final tests, because it could not be checked.
- **Spreadsheets and slides take the path with pages.** Docling gives XLSX and PowerPoint files pages, so they are
  read as Docling documents with pages, as in 0.1.21 (a slide's speaker notes are in `tree.text`). Not tested here.

### Not tested

- `quick`, `standard` and `auto` with a real model, and local models, on documents without pages (only the unit
  tests' stand-in model).
- The LangChain, LlamaIndex, Haystack and LightRAG loaders with such documents. They pass the None page fields on;
  LlamaIndex shows `page_start: None` among the metadata its model reads, and LightRAG's loader joins a word that a
  hyphen splits at a line end, which this reading does not.
- `section_many` and folder mode with such documents, beyond unit tests (the MCP server does not take Docling output);
  Docling versions other than 2.158.0; PowerPoint, ODT, EPUB, LaTeX, JATS, CSV, audio and e-mail conversions; memory
  on a very large JSON file; Windows.
- Web pages with headings inside header, navigation or side elements, and Word files with Word's own heading
  numbering, custom heading styles, text boxes or tracked changes, beyond what the real files above happen to hold;
  `separate_footnotes` on real Word notes.
- Chunk sizes, the section text of `to_json(text=True)`, the Unstructured element types, and references and possible
  misses beyond their page fields; `to_docling_document()` and partly paged documents beyond a few development
  files.
- Among the real files, the no-heading and notes warnings were due only in Word files.

### Documentation

- The package README describes Docling documents without pages, their warnings and their known gaps; the output
  tables say which fields are None for them. The root README names plain-text and AsciiDoc files among Docling's
  conversions.

## 0.1.21 (2026-12-18)

`free` mode (no model) only. A running head printed on a single page is no longer taken for a section of its own,
and the sections it held go back to the section it repeats. Documents without such a head are not changed. On 54
long public PDFs not used in development, 8 changed; two readers judged every changed reading better and none
worse, but the test could not show that the new parents are right, and some stay wrong as before (see "Measured"
and "Known gaps"). `quick`, `standard` and `auto` were not run on this code with a real model; they read `free`'s
result, so they can change too.

### Changed

- **`free` mode drops a running head printed on a single page.** A line at the top of a page, above the text, that
  repeats the number and title of a section starting on an earlier page in plainer type is no longer a section of
  its own; its text stays in the section it is printed in.
- **The sections under such a head go to the section it repeats.** The head shows that the repeated section is
  still open on its page. When a line between that section's heading and the head was set at the heading's level or
  above (a bold line of code, another running head), it is now placed inside the repeated section, so the sections
  the head held go back to that section. Nothing changes for that head when a line in between is numbered outside
  the repeated section, is set larger than its heading or in its heading's own size and weight (a sibling heading),
  or is the title or the front matter. The repeated section is the latest one before the head with the same words;
  when the head is not set plainer than that one, nothing changes for it. Documents without such a head are not
  changed.

### Measured

"Development" means the rule was built or checked on those documents; "unseen" means the documents were drawn
after the code was fixed and read once, with the pass rule written and hashed before the run. All in `free` mode,
no model.

- **Unseen, long PDFs:** 54 public PDFs of 100 to 1,500 pages (24 without bookmarks, 30 with three or more), checked
  against every earlier set, and the 30 with bookmarks read again with the bookmarks removed: 84 readings, 0
  errors. 11 readings changed, from 8 PDFs; the other 73 were the same as 0.1.19's. Two readers, who were not told
  which version was which, read every change:
  - section starts removed: 160, of which 0 were judged a real (or borderline) section start;
  - changed readings: 11 judged better, 0 the same, 0 worse;
  - sections given a new parent: 108, all decided by the readers. In 7 the new parent is still not right, and in
    all 7 the parent 0.1.19 gave was not right either. None of the 108 had a right parent in 0.1.19, so this test
    could not show whether the rule ever moves a section away from a right parent;
  - lines placed inside the section a head repeats: 9, none judged wrong. All 9 are keyword lines in figure boxes of
    one manual, so the guards that keep real headings where they are were not exercised by this test;
  - `possible_misses`: the same lists on all 11 changed readings;
  - heading F1 against reference keys, the 30 PDFs read without bookmarks: 0.5846 with 0.1.19 and 0.5892 with this
    release (+0.0047, interval 0.0000 to 0.0109).
- **Development, READoc arXiv papers (n 905):** heading trees identical to 0.1.19's (heading-tree TEDS difference 0).
- **Development, 4,053 readings of development documents** (20 sets, trees built from the saved text of each
  PDF): 44 changed against 0.1.19, 430 section starts removed and 0 added, 0 new errors, and the same
  `possible_misses` lists in all 44. Every removed start had been judged not a section start when the changed
  documents were read by hand earlier.
- An earlier version of this rule was not released: on other unseen long PDFs, many of the sections it moved got
  a wrong parent. The second change above is the repair, and the unseen test above is its first.
- **Release checks against 0.1.20 (development, `free` mode, no model):**
  - Trees from the saved text, 4,053 readings of the 20 sets above: identical to 0.1.20's in 4,009; the other 44
    are the 44 changed documents above, with the same `possible_misses` lists and warnings as 0.1.20.
  - Read from the PDF files: 3,741 development PDFs (3,730 of up to 500 pages, and 11 of 501 to 1,100 pages read
    with raised limits; 100 of them read a second time with the bookmarks removed: 3,841 readings). The extracted
    text was identical to 0.1.20's, byte for byte, in all 3,729 that were read, and the 12 that were refused or
    failed gave the same error. 22 readings (18 PDFs) changed; each has at least one running head printed on a
    single page that 0.1.20 kept as a section. `possible_misses` and warnings: the same on all 22.
  - Every change not read by hand before (6 long PDFs: a thesis, a report, a compiler manual and three textbooks;
    35 section starts removed, 14 sections given a new parent) was read in full: 34 of the removed starts
    are running heads and 1 is the report's title printed again over its first page of text; no removed start
    was judged a real section start; the 14 new parents are the numbered sections the heads repeated (before, the
    repeated head itself); 5 PDFs better, 1 the same, 0 worse.
  - `page_workers` 4 against 1, on the 15 changed or long PDFs of 34 to 493 pages and the 11 of 501 to 1,100 pages:
    the same extracted text and sections in 26 of 26.
  - Docling JSON as input: 70 development documents, each in Docling's two layouts (140 runs): the same result as
    0.1.20 in 140 of 140 (`to_dict()`, Markdown, chunks).
  - Time: whole `free` call, 6 PDFs (3 of 466 to 493 pages, and the 3 largest changed ones, 1,004 to 1,094 pages),
    median of 3 runs each: 0.98 to 1.04 times 0.1.20's time (the most, 1.04, on a 1,094-page PDF: 25.6 s against
    26.6 s). Only these PDFs, on one laptop (Apple M4, macOS), were timed.
  - Trap set (`benchmarks/section-traps`, 8 made-up PDFs): the same rows as 0.1.20.
- Not measured: `quick`, `standard` and `auto` with a real model; chunks beyond the trees they are built from;
  answer accuracy or retrieval with the new sections.

### Known gaps

- **Parents that were wrong before can stay wrong.** In 7 of the 108 unseen parent changes the parent is still not
  right, as in 0.1.19. The running head says nothing about these: the moved line is itself not a section (a chapter
  running head, the title half of a heading printed apart from its number), back matter or a chapter opener sits
  at a level inside the previous chapter, or an unnumbered paragraph heading is set at the level of the numbered
  subsection it belongs to. Only 8 unseen PDFs changed, and 5 of them carry all the parent changes, so the test is
  small.
- **Chapter running heads are not always removed.** When a chapter heading prints its label apart from its title
  ("CHAPTER 7" over the title), the running head that joins the two ("Chapter 7. ...") is not matched to it, stays
  a section and can still take real sections.
- **A chapter can be put inside an earlier section.** In a document without section numbers, when the only earlier
  copy of a head's words is in a previous chapter and the next chapter's heading is set in another weight and at
  most half a point larger than that copy, the chapter heading is placed inside the earlier section. Found on a
  made-up document; none of the changed development or unseen documents showed it.
- **A placed line goes one level under the held sections.** A placed line that is really a numbered subsection of
  the repeated section would sit one level too deep (none seen in development).
- **Time on many same-title sections.** The search for an earlier section with the same words grows with the
  square of the number of sections that share a title: made-up documents with one same-title section on every
  page took 0.20 s at 500 pages, 0.79 s at 1,000 and 2.99 s at 2,000 (one run each); with distinct titles, 4,000
  pages took 0.46 s. At the default page limit (500) it stays under a second.
- **The model modes change too.** `quick` and `standard` put back strong headings that `free` found (`keep_strong`,
  on by default), and `auto` reads `free`'s result. On a document with such a head they no longer put the head
  back, and headings they put back are placed by the new levels. This was not run with a real model.

## 0.1.20 (2026-12-15)

One new option for long documents, off by default: `page_workers` reads the pages of one long PDF in several
worker processes at once. With the option at its default, nothing changes: on 3,730 development PDFs the
extraction and the sections were identical to 0.1.19's. Nothing else changed in this release. Only macOS was
measured (see "Measured").

### Added

- **`page_workers` (`--page-workers`, `SECTIONANY_PAGE_WORKERS`), 1 by default: the pages of one long PDF read by
  several worker processes.** With `page_workers` 2 to 4, a PDF of 32 pages or more is read by that many extraction
  worker processes at once, each taking runs of pages from across the document, and their results are joined into
  the same text, lines, italics, artifact marks and bookmarks one worker gives, so the sections are the same; errors
  and refused PDFs are reported as with one worker. Each worker can take as much memory as one; they share the
  extraction time limit. Shorter PDFs and in-process extraction (`isolate_extraction=False`) use one worker. A
  damaged PDF whose pages pdfminer counts differently from PDFium is read by one worker instead. In
  `section_many`, `extract_workers` times `page_workers` is kept to at most 4 worker processes (`page_workers` is
  lowered, with a warning). It works in every mode; only the extraction step changes. With the option at 1,
  nothing changes.

### Measured

All on one laptop (Apple M4, 10 cores, 16 GB, macOS), `free` mode, no model. "Development" means PDFs that were
used while building the library, not a held-out test.

- **Same output with the option off:** 3,730 development PDFs of up to 500 pages (papers, software READMEs, RFCs,
  reports and books) and 11 long ones of 501 to 1,100 pages read with raised limits: with `page_workers` at 1, the
  extracted text (byte for byte) and the section tree were identical to 0.1.19's, or the PDF was refused or failed
  with the same error in both (12 PDFs), in 3,730 of 3,730 and 11 of 11.
- **Same output with the option on:** the same PDFs with `page_workers` 4 against 1: the same in 3,730 of 3,730 and
  11 of 11 (867 of them long enough to be split), with the same 12 errors. With a low text limit (`max_chars`
  100,000) on the 856 PDFs of the first set with 32 pages or more: 596 refused and 260 read, the same with 1 and 4
  workers.
- **Time and memory, 4 workers against 1:** 3 long PDFs of 466 to 493 pages, whole `free` call, median of 3
  runs: 4 workers took 0.35 to 0.49 of the time of one (for example 12.8 s to 4.5 s), with 1.60 to 1.63 times the
  peak memory of the process tree (largest 4-worker call 535 MB). On the 11 long PDFs above, one run each: 447 s
  with one worker and 184 s with four, summed. Only these PDFs were timed; other PDFs and machines may differ, and
  PDFs under 32 pages are not split at all.
- Not measured: Windows and Linux (only macOS was run); the Linux memory limit with several workers; a real PDF
  whose pages PDFium and pdfminer count differently (the fallback to one worker is tested with a forced split
  only); Ctrl-C on the command line with several workers; `section_many` with `extract_workers` and `page_workers`
  together beyond unit tests on made-up PDFs; `quick` and `standard` with a real model.

### Known gaps

- **Memory on Linux.** Each worker gets the memory limit (`SECTIONANY_EXTRACT_MEMORY_MB`) on its own, so four
  workers may use up to four times it, and a PDF that runs out of memory with one worker can be read with four.
  macOS sets no limit, as before.
- **Time limit.** The workers share `extract_timeout`, so a PDF that times out with one worker can finish with
  four. In the rare fall-back to one worker, that worker gets a time limit of its own (the whole extraction can
  take up to about twice `extract_timeout`), and progress starts again from page 1.
- **Error type.** A PDF with two pages broken in different ways can report a different error type with four
  workers than with one; it fails in both.
- **The 4-process limit is per `section_many` call.** Several threads that each call `section(page_workers=4)` can
  start more than 4 worker processes.

## 0.1.19 (2026-12-11)

`free` mode finds numbered headings set in small, italic or under-size type, and its structure step takes about
half as long on the long PDFs timed. Chunks say which pages their own text is printed on. A Docling document as
the input keeps the text near the top and bottom of its pages, and can have its footnotes set apart
(experimental). The paid modes gain options to run model calls at the same time (all off by default), wait before
they retry a rate limit, and count every prompt at its largest size against the per-document cost cap. The READMEs
now recommend `auto` when a model may be called. For a PDF with every new option off, `free` mode's sections and
text are the same as 0.1.18's except where the numbered-headings rule adds sections, and chunks gain new fields
(see "Measured"). `quick` and `standard` were not run on the released code with a real model; their new code is
covered by unit tests with a fake provider.

### Added

- **Chunks say which pages their own text is printed on.** Each `Chunk` from `tree.chunks()` has `text_page_start`
  and `text_page_end` (the pages of the chunk's own text, not of the heading path, the repeated overlap or the
  lead-in) and `start` and `end` (that text's character span in `tree.text`). `page_start` and `page_end` are
  unchanged: the pages of the chunk's sections, so every piece of a long section still gets the whole section's
  pages. A merged section's heading counts as printed on its heading lines; a heading whose section has no line of
  its own takes its section's pages, with no span. The new fields are None for `chunk_sections` on plain section
  dicts, whose text carries no positions.
- **`standard`: `parallel_windows` (`--parallel-windows`), off by default.** A long document is read in windows of
  about 120,000 characters, one after another. With the option, window 1 is read alone first, then the other windows
  are read at the same time, each told the sections of window 1, so a long document takes less time. It applies only
  to documents of three or more windows read by a hosted model; the windows are read one after another as before
  for shorter documents, with a local or browser model, with a custom `base_url`, and in `section_many` when
  `workers` above 1 reads several documents at once. The windows share the per-document cap: a window waits while
  the cap could not pay for it beside the ones already running. If a window fails, the windows after it are
  stopped, and calls already sent may be billed. Measured on one model only (Claude Haiku 5.5), on 14 long public
  documents of 3 to 7 windows, 2 runs each: 71.2 s a document one window after another, 37.4 s with the option
  (geometric mean of the ratios 0.65, 95% interval 0.53 to 0.79; one document was slower); section F1 against
  reference keys 0.829 and 0.841 (difference +0.012, 95% interval -0.003 to +0.030), heading-level agreement 0.947
  and 0.960; cost a document $0.0313 and $0.0314. These 14 documents were also used to choose the design, so this
  is not a held-out result; other models may differ.
- **`section_many`: `workers` and `extract_workers` (`--workers`, `--extract-workers`), both 1 by default.** With
  `workers` above 1 (at most 16), that many `quick` or `standard` documents wait on their model calls at the same
  time; results come in input order. Reading the PDFs still runs for `extract_workers` documents at a time (at most
  4; each runs a worker process that can take a lot of memory). A document's result is the same as one at a time
  unless one of its calls nears its time limit: another document's rule work pauses the reading of its answer, so
  the call can be cut and sent again (an extra attempt, which the provider may bill) or, with a short time limit,
  fail. Documents run one at a time anyway, with a warning, when `max_usd_total` or `llm_stall_seconds` is set and
  for local and browser models and a custom `base_url`. In `free` mode `workers` gains little.
- `Settings.llm_stall_seconds` (off by default): ends an attempt on a Claude stream when no data at all has
  arrived for that many seconds, then retries it. `Usage.attempt_stats` has each attempt's timings, waits and
  rate-limit headers.
- `write_guidance(parallel_reads=True)` reads two samples at a time (off by default; it needs up to twice the
  memory). A value other than True or False is refused.
- **Experimental: `separate_footnotes` (`--separate-footnotes`), off by default, for a Docling document as the
  input.** With `separate_footnotes=True` on `section`, `asection` and `section_many`, the items Docling labels as
  footnotes are taken out of the text that chunks, Markdown bodies and the exports use, so a sentence that runs
  over a page break is no longer cut by the notes printed between its two halves. Each note is kept once: in the
  `footnotes` list of the section whose text refers to it, and on the one chunk that holds that text
  (`Chunk.footnotes`; each note is a `section_anything.Footnote` with `text`, `page`, `marker` and `found_by`). A
  note goes to the place where its marker is found on its page; when no single place is found, it stays where
  Docling put it. A marker made of mixed symbols ("*†") is matched as printed. Sections, `tree.text`
  and character offsets do not change, and with the option off nothing changes except that `Chunk` has an empty
  `footnotes` list and the JSON schema lists the optional `footnotes` key. Limits:
  - It goes by Docling's labels alone. A note that Docling did not label as a footnote stays in the text, and text
    that Docling wrongly labels as a footnote is moved out of the text and listed as a note.
  - It works for a Docling document as the input. With a PDF as the input (with or without `docling=`) it changes
    nothing and adds a line to `warnings`.
  - Markdown output does not print the notes, and the Unstructured and Docling exports leave them out. The notes
    are in `to_dict()` / `to_json()` and on the chunks.
  - It was checked on documents converted by one Docling version; other versions may label notes differently.
- `SectionTree.section_bodies()`: each section's body as paragraphs, in the order of `sections`. It is the one
  place section text comes from: `to_markdown(body=True)`, `chunks()`, the Unstructured and Docling exports, the MCP
  server and the LangChain, LlamaIndex and Haystack packages all give this text (the LightRAG parser, which reads
  PDFs only, builds its blocks from the same lines). For a tree made with `separate_footnotes=True` it leaves the
  notes out, so those three packages' section and chunk text leaves them out too; their metadata does not carry
  the notes. The packages take this text from their new versions on: `langchain-section-anything` 0.1.3,
  `llama-index-readers-section-anything` 0.1.3 and `section-anything-haystack` 0.1.1 (`lightrag-section-anything`
  0.1.2 gives the same blocks as before). Their earlier versions still work with this release, but read the text
  as 0.1.18 did.

### Changed

- **A Docling document as the input: text near the top and bottom of pages is no longer left out.** Docling gives
  one box for a whole paragraph, list item or table, and a box that only reached into the top or bottom band of a
  page was taken for a running header or footer, so real paragraphs, list items and table rows near the page's edge
  were missing from the text. They are now in the text of chunks, Markdown bodies, the exports, the MCP server and
  the loader packages (from the new package versions named under `section_bodies()` above).
  A line is still left out when its whole box lies inside the band, when it is only a page number, or when Docling
  labels it a heading. The sections are unchanged: headings, levels, offsets and `to_dict()` are as before, because
  sections are still found without those lines; a returned piece that lies before the first section is in no
  section's text. Text that Docling places inside a picture stays out near the page's edge, where it is most often
  a scrap of a logo or a decoration (so a chart's or diagram's label there stays out too); a picture's caption
  comes back like a paragraph. A PDF as the input, with or without `docling=`, is unchanged.
- `free` mode: a numbered heading set in small capitals, in italics or in bold under the body size ("II. RELATED
  WORK" at 8 pt under a 10 pt body, "A. Datasets" in italics) is now a section when it stands alone over body text
  and continues a numbering run spread through the text. A line that a book's running head can be is left out: a
  copy of a larger heading, a line whose number and title are printed on two pages or more, a line at the top of a
  page where lines of its type stand at its height on many pages, and a line across which a sentence runs on from
  the page before. General signals only (type size, slant, weight, numbering, position, repetition); the
  extraction's furniture marks are not read. On the development sets: arXiv papers n 1,555 heading-tree TEDS
  71.602 -> 72.911 (+1.309, 95% interval +1.016 to +1.618; 109 papers higher, 2 lower); READoc arXiv n 905
  73.083 -> 73.748; the multi-genre test split (n 100, with and without bookmarks, heading F1) and READoc READMEs
  (n 1,124) unchanged. Of the long development PDFs, one changes: a survey paper read without its bookmarks gains 28
  real section headings. For the test on papers and long PDFs not used in development, see "Measured".
- **`free`: the structure step takes about half as long on three long PDFs, and its output is the same.** After the text
  is read, Free worked out the same things many times: each line's canonical form for every lookup, and the heading
  candidates and side notes several times per run. A few lookups also scanned a whole list for every line or
  bookmark, so on some inputs the time grew with the square of the document. These are now worked out once (two
  bounded caches) or found by bisection. On three PDFs of 466 to 493 pages the structure step took 51.5% to 55.4%
  less time (median of 3 runs, alternating with 0.1.18). With this change by itself, every tree of the development
  sets (3,729 trees in 15 sets) and every extraction checked (the worker's JSON for 948 PDFs) is byte-equal to
  0.1.18's. A made-up worst-case probe of 5 million characters takes under 5 s in this step, and 4 times the input
  takes 4.0 to 4.2 times as long. The whole `free` call (reading the text included) is timed under "Measured".
- The extractor tests each font name for bold and italic once, and writes its JSON without `dataclasses.asdict`
  (the same bytes). Reading the text is a little faster: 183 s against 209 s for the 100 PDFs of the multi-genre
  test split (one run each, on one laptop).
- The caches stay in memory after a run: up to 65,536 canonical strings of at most 200 characters (about 40 MB when
  full, up to about 60 MB with non-ASCII text), and 4,096 font names for each test. In a development run over 15
  sets, peak memory rose by about 45 MB.
- **Model calls wait before they retry a rate limit or an overload.** Rate limits, overload, server errors and
  dropped connections wait first (the server's `retry-after`, else a capped exponential backoff with jitter). A
  request the provider turned away with 429, 503 or 529 is not billed and does not use up one of the call's
  attempts. A failure that cannot succeed on a second try (invalid request, authentication, permission, unknown
  model, no credit or a spend cap) fails at once. Timeouts, refusals and unparsable answers are retried at once, as
  before. Attempts and waits together never run longer than the call's attempts at their full time limit, and no
  attempt starts with less than half a time limit left.
- Opening a connection to the model's server is given at most 10 s; each read keeps the whole
  `llm_timeout_seconds`. An OpenAI answer cut off at its length limit is counted and reported like Claude's.
- `write_guidance`: the model calls that write from different parts of the samples run at the same time (at most
  four) when the cap could pay for all of them at once; their results are merged in sample order. Local models and a
  custom `base_url` get one call at a time. If one of these calls fails, the ones after it that are still running
  are cancelled; the provider may still bill a cancelled call.
- The call record of an attempt stopped by the caller's cancel now says `cancelled` as its error.
- The warning logged when `heading_guidance` is set for quick check no longer names an internal note; it ends
  "With sheets, quick check dropped real sections in tests."
- The text of `LlmCallFailed` now reads "model call failed after N attempt(s): ...", N being the attempts actually
  made (turned-away ones included). Code that matched the old text may need a change. The module-level
  `llm.CHARS_PER_TOKEN` is gone and `llm.fits_together` takes token counts; neither was part of the public API.
- `section_many` with `workers`: calls to `progress` stay one at a time and run outside the lock that a finishing
  document takes, so a slow callback does not hold up the batch.
- **The per-document cost cap counts every prompt at its largest size.** Before a model call the library used
  to estimate the prompt's tokens from its characters (3 characters per token, 1.5 for Claude models). A
  provider that counted more tokens than that (text in other scripts, tables of numbers, and for OpenAI-style
  models some ordinary English documents) could take the last call of a run past the cap: by the cost of that
  call's extra prompt tokens, and with `parallel_windows` by that much for every window in flight. The check now
  counts 1.13 tokens for every UTF-8 byte of the prompt (the densest made-up text measured against the provider's
  own token counter, made only of combining marks, counted 1.10), plus the bytes of the answer format and 1,024
  tokens, and prices that count (for Claude Haiku 5.5 at the dearer rate when it is over 100,000 tokens). The output limit of
  each call, the amount held while it runs, the windows gate of `parallel_windows`, the read-ahead beside a
  coverage re-read and the sample-tuning writers all use the same count. The estimate made before a run is
  unchanged, so which runs are downgraded before they start is unchanged.
- **What it costs.** The check now holds about two to three and a half times the prompt tokens an ordinary
  document is billed (English prose, a `standard` window and a `quick` batch counted 0.33 to 0.52 tokens per byte
  on Anthropic's token counter), so a call needs more room in the cap before it runs, and near the cap a call
  gets a lower output limit or is refused earlier than before (the run then goes on in a cheaper mode, or stops with `over_budget="fail"`). At
  the default cap ($0.50) this changed no request in a replay of `standard` on 200 development documents, on
  gpt-6-luna and on Claude Haiku 5.5. It shows under small caps (a few cents) and with dearer models.
- **Claude models: one free request for a prompt's real size, when the byte count would cost something.** Claude
  Haiku 5.5 costs five times more per token for prompts over 100,000 tokens, and a full window of a long
  document is over 100,000 bytes, so the byte count alone would hold every such window at the dearer rate. For
  Claude models on Anthropic's own API the library therefore asks Anthropic's token-count endpoint (free: no
  model runs) for the prompt's real size, and holds that number plus 1% and 64 tokens, when the call fits in the
  cap at its byte count but that count is over the model's price step, would lower the call's output limit, or
  would keep a window waiting with `parallel_windows`. A call that does not fit at its byte count is refused
  without asking. The request goes to the same API with the same key as the model call and carries what the call
  carries except the output limit: the model id, the instructions, the document text of that call, the answer
  format and the effort. At most one request per prompt, and only for a prompt that is then sent (the next window
  read beside a coverage re-read is not asked about before it starts); a prompt asked about can still go unsent
  when the run stops first (an earlier window failed or the run was cancelled) or when calls running at the same
  time use up the room while the request is answered. None when the byte count costs nothing, none for other
  providers, none with a custom `base_url`. If the endpoint cannot be reached, errors or takes more than 20
  seconds, the byte count stays (then long documents on Claude Haiku 5.5 need about $0.15 of room in the cap for
  each full window, and with `parallel_windows` at the default cap such windows are read one at a time). Each
  request is handed to a `Usage(sink=...)` as a call record of its own (status `counted` or `count_failed`,
  attempt 0, no tokens, cost 0); `Usage.count_requests` counts these requests.
- **A watch on the count.** If a provider reports more prompt tokens for a call than the check counted, the
  library logs one warning for the run, `Usage.undercounted` counts such calls and the run's usage summary gains
  `undercounted_calls`. It is not expected to happen; when it does, the run may have passed its cap.

### Documentation

- The package README and the `docling_input` module said that a Docling document works as the input "for any format
  Docling reads". That was wrong. A Docling document made from a PDF or from scanned pages works; a Docling document
  without page information (one that Docling made from a Word, HTML or Markdown file) is not supported yet, and is
  refused with "the Docling document has no text". The entry for 0.1.6 below made the same claim and is left as it
  was written.
- **Wording.** The README no longer calls the cap "hard". It says how the cap is checked, that costs are worked
  out from the provider's token counts and the library's price list, and that a request which breaks off before
  the provider answers is not counted.
- **The READMEs recommend `auto` when a model may be called.** In a test on 145 arXiv papers first drawn for it
  (release 0.1.18, Claude Haiku 5.5, one run per paper, heading-tree TEDS x100), `free` scored 68.60, `auto` 72.56
  and `quick` 73.23. `auto` scored 3.95 above `free` (95% interval 2.19 to 5.97) and called the model on 22 of the
  145 papers, 11.2% of `quick`'s spend; against `quick` it was -0.67 (95% interval -3.24 to +1.90), so it is not
  shown to be as good as `quick`. Limits: arXiv papers only, one model (not the default `quick` model), one run,
  and a score of heading titles and levels. The code of `auto` is unchanged.
- The package README describes `parallel_windows`, `workers` and `extract_workers`, `llm_stall_seconds`,
  `write_guidance(parallel_reads=True)` and `SectionTree.section_bodies()`.

### Measured

"Development" means the rules were built or checked on those documents; "unseen" means the documents were drawn
after the code was fixed and scored once, with the pass rule written and hashed before the run.

- **Unseen, numbered headings:** 150 arXiv papers first submitted in August 2026, heading-tree TEDS 71.263 with
  0.1.18 and 72.461 with the new rule (+1.198, 95% paired bootstrap interval +0.408 to +2.159; 9 papers changed, 8
  higher and 1 lower). On 40 long public PDFs (105 to 592 pages) and the 22 of them with bookmarks read again
  without, one PDF changed, a 592-page book, with and without its bookmarks; both trees were judged better by
  their section boundaries when read by hand (but see the known gap on heading paths below).
- **Unseen, speed:** the extraction of 190 PDFs (those 150 papers and 40 long PDFs) was byte-equal to 0.1.18's in
  189, and one failed in both alike; every one of the 211 trees built was equal.
- **Unseen, chunk pages:** on the same sets, 22,502 of 22,502 default chunks have their text on the pages they
  claim; on 39 of the long PDFs the mean number of pages a chunk claims fell from 3.31 (`page_start` to `page_end`)
  to 1.42 (`text_page_start` to `text_page_end`); 30 page claims a stricter search could not confirm were read by
  hand: 0 wrong.
- **Development, release checks against 0.1.18 (no model):** trees rebuilt from saved extractions of 14 development
  sets, n 3,708: 3,588 identical, 8 refused by both, 112 changed, every change the numbered-headings rule (877
  sections added in all, every 0.1.18 heading kept in the 44 changed papers checked from the PDFs). From the PDFs,
  2,708 documents: extraction identical 2,708 of 2,708. Chunks on the 2,664 with identical trees, three settings:
  the 0.1.18 fields identical; the page check on 719 PDFs (179,285 chunks): 0 failures.
- **Development, Docling documents as the input:** 70 documents, each run with Docling's heading levels and with
  its default output (140 runs): sections and `to_dict()` identical to 0.1.18 in 140 of 140; the text changed in
  46 runs, all 1,036,652 words of 0.1.18 kept in order and 35,762 words added from near the pages' edges.
- **Development, time of a whole `free` call:** 40 PDFs, 3 rounds alternating with 0.1.18, on one laptop: median
  ratio 0.84 (0.69 to 0.98), 40 of 40 faster; the largest (617 pages) 11.10 s with 0.1.18 and 8.86 s with 0.1.19 (medians).
- **`separate_footnotes` (experimental):** on 77 public documents held out from development and converted by one
  Docling version (43 of them hold 688 note pieces): with the option off nothing changed (154 of 154 runs); with
  it on, 84 notes labelled blind by readers sat under the section that refers to them in 97.6% and on the chunk
  that refers to them in 94.0%, against 83.3% and 54.8% where Docling places them; 1 of 688 note pieces was lost,
  and body text was 1.0% of the 686 pieces moved out. The test's rule for sentences cut by a note was not met:
  57 of 61 joined (93.4%, against 95%), because four cases the readers could not decide counted as failures.
- Not measured on the released code: `quick`, `standard` and `auto` with a real model (so `parallel_windows`,
  `workers` with a model, `llm_stall_seconds`, `write_guidance(parallel_reads=True)`, the retry waits and the
  token-count request run only in unit tests with a fake provider); `to_docling_document()`; answer accuracy or
  retrieval with the new sections or chunks.

### Known gaps

- **A small cap can now cut an answer short that used to fit.** Because the check counts every prompt at its
  largest size, less of the cap is left for the answer near the cap. At a cap far below the default, a run that
  used to finish can now have one answer cut short: in a replay of `standard` on development documents with
  gpt-6-luna at a $0.05 cap, 1 of the 89 runs that finished within that cap before had one answer cut short.
  At the default cap ($0.50) no run in that replay was refused or cut, and Claude Haiku 5.5 had no such run at
  any cap tested.
- **Numbered headings: levels.** No fix for the new sections' levels was attempted. In papers where no title is
  found they sit one level too high (the 2 development papers that scored lower). In the 592-page book read without its bookmarks, the four
  new sections sit at level 1 above chapters the tree had put much deeper, so more sections get a heading path that
  reaches into another chapter (156 of 304 against 81 of 300); its section boundaries are better, its heading paths
  worse.
- **Numbered headings: running heads.** A running head printed once, over a new paragraph, and not in one place on
  many pages can still be taken for a numbered heading. A real heading whose title repeats (the same subsection
  title under two sections) joins no run and is not added.
- **Numbered headings: time.** The check for lines of one type at the top of many pages grows with the square of
  the pages when many pages start with such a line: made-up pages with six such headings each took 0.48 s at 800
  pages and 4.39 s at 3,200 (one run each). At the default page limit (500) it stays well under a second.
- **Chunk pages follow the text.** A running head that Free failed to remove sits in the chunk's text, so the
  chunk's `text_page_end` can name a page that holds only that line (2 of the 30 hand-read claims above).
- **`tree.references()` still reads the text as 0.1.18 did.** For a Docling document, a reference printed in the
  paragraphs brought back near the pages' edges is not found; with `separate_footnotes=True`, a reference printed
  in a note still counts for its section.
- **`separate_footnotes` on the command line:** a folder is searched for PDFs only, so Docling JSON files have to
  be named one by one.
- **The token-count request.** For a long document the windows' requests go out at once, each on its own
  connection; when the endpoint turns them away, each call falls back to the byte count without a warning (and
  with `parallel_windows` at the default cap, long Claude Haiku 5.5 windows are then read one at a time). Whether
  the endpoint's count equals the billed count was last checked in October 2026 (402 of 402 calls); if it counts
  lower, the warning above fires and the run may pass its cap.
- **Spend of cancelled calls.** A call cancelled mid-answer (a failed window with `parallel_windows`, a stopped
  batch, a failed tuning writer) may be billed but is not counted in `cost_usd`; when a run then goes on in a
  cheaper mode, that mode's room is worked out from the lower figure.
- **`parallel_windows`:** measured on one model and 14 development documents of 3 to 7 windows only. Later windows
  are shown window 1's sections, not the ones just before them, so a kind of heading first met after window 1
  (appendices, an index) can get a different level than in series. Documents of three windows gain least.

## 0.1.18 (2026-12-06)

`free` mode (no model) only. Two changes: many more PDFs' bookmarks can be used, and the author and date lines
under a title on page 1 are no longer sections. The measured gain is on arXiv papers. On long PDFs with bookmarks
that are not papers the result was read by hand, and the bar set for that reading (no real heading lost) was not
met: read "Known gaps" before relying on this release for such documents.

### Changed

- **`free`: bookmarks are matched to heading lines with the section numbers set aside.** A PDF's bookmarks and its
  printed headings often number a heading differently: the bookmark reads "Results" and the page "IV. RESULTS", or
  the bookmark "III-B Computational load" and the page "B. Computational load". Such a bookmark named no line
  before, and when fewer than 60% of a PDF's bookmarks named a line the whole outline was left unused. A bookmark
  now also names a line when the two agree once the number of either side, or of both, is left out; two numbers
  left out must be able to be the same heading's ("III-B" and "B.", not "3.1" and "4.1"). Because a title without
  its number is short, the place has to agree too: the line stands at the bookmark's position on the page, or it
  is the only such line on the page when the bookmark gives no usable position. A line without a number has to be
  the title and nothing more, and a bookmark that points at a contents entry or a running head is not moved to
  another line. The section shows the number as printed and the title as the bookmark writes it. Of the 254 READoc
  arXiv papers (of 905) whose bookmarks went unused in 0.1.17, 200 had them used with this rule alone.
- **`free`, with an outline: where a heading starts, and its level.** A heading whose label stands on the line
  above the line the outline names starts at its label and carries it as its number. The label can be a full one
  ("Chapter 2" over "Methods"), a number word ("ONE", "CHAPTER TWO", "TWENTYONE"), or the kind alone ("Appendix"
  over "A Data tables", which becomes "Appendix A"). A dotted-numbered heading that the outline does not list
  takes the depth the outline gives such numbers (where the outline has "2.1" at level 3, an unlisted "2.1.4" goes
  to level 4, not 3).
- **`free`, with an outline: a heading directly above a heading the outline names is kept in more cases.** Such a
  line was taken as the named heading's label, number or first line, and dropped. It now stays a section when it
  is:
  - a numbered heading printed directly above its own first subsection ("3 Methods" above "3.1 Sampling"), unless
    it stands where a running head stands (the first text on its page, above the text block);
  - a numbered heading that a bookmark without a line of its own names, as it stands or with the section numbers
    set aside ("7.3.1 Global Properties" over "7.3.2 Format", where the words of the upper heading also stand
    elsewhere on the page);
  - a heading with a title of its own (not a bare label such as "Part III" or "ONE") that stands beside the named
    heading, level with it in another column ("Abstract" in the left column, "1 Introduction" in the right);
  - a heading with a title of its own set at least one point larger than a named heading whose bookmark was
    matched with the numbers set aside (a part title over the part's first section).
- **Outline check: a numbered heading the bookmarks list under a title that cannot match is kept.** A bookmark's
  title can differ from the printed heading beyond matching (a broken reference in the bookmark for the printed
  "III. Comparison with Ref. [25]"). When such a bookmark matches no section and stands, in the outline, between
  the bookmarks of the sections numbered just before and just after ("II." and "IV."), the one unmatched section
  between them that carries the missing number, on the bookmark's page or the next, is the bookmark's and is not
  dropped. In `free`, such a heading also takes the level of its two neighbours in the outline's numbering.
  Whether the check acts at all, and what it does with headings no bookmark stands for, is as before.
- **`free`: a heading under a contents list keeps its number.** The number of the first heading under a contents
  list, when the extraction splits it off its title ("1" and "Introduction"), is no longer read as the last line
  of that list, and a heading the outline names never starts on a contents line.

### Fixed

- **Lines of the first page's title block no longer open sections in `free` mode.** A byline, a list of names, a
  date or a subtitle set larger than the body text under a document's title was taken as a heading. Free now drops
  a section when all of this holds: it starts on page 1 below a heading set at least 0.5 pt larger; its line is in
  regular weight and has no number or label, and its name is not one a first page's headings carry ("Abstract",
  "Summary", "Contents"); no section after page 1 is set in its size, weight and slant; and neither it nor any
  other section in that type has 40 words or more under it before the next heading. Bold headings, numbered or
  labelled headings, a heading with a paragraph under it and the other headings in its type, a heading whose type
  comes back on a later page, and the document's title all stay. A section that starts on a line the document's
  own outline names (its bookmarks or its contents page, when Free uses them) is never dropped by this step. It is
  a last step in Free, after the outline check; the lines stay in the text of the section before them. Not
  covered: a byline in bold, a byline at body size, a byline above which no larger heading was found, and a title
  block whose type comes back in a later heading. The `quick` and `standard` modes choose their own sections; they
  change only in that such a line is no longer put back as a strong heading the model left out.

### Measured

Scores are READoc heading-tree TEDS with READoc's scorer unless another metric is named. "Development" means the
rules were built or repaired on those documents, so the figure says what changed there and not what to expect on
new documents. "Unseen" means the documents were drawn after the code was fixed and scored once, with the pass
rule written and hashed before the run.

- **Development, READoc arXiv papers, n 905:** 62.43 with 0.1.17, 73.08 with 0.1.18. The bookmark change alone
  gives 71.74 and the title-block fix alone 64.30; the two overlap, since a usable outline already removes some
  page-1 lines.
- **Development, READoc READMEs, n 1,124:** 81.60 and 81.62 (4 trees changed).
- **Development, multi-genre test split, n 100, this repository's heading F1:** 0.7913 and 0.7911 with bookmarks
  (precision 0.7357 and 0.7349, recall 0.9095 and 0.9108), 0.7614 and 0.7616 without.
- **Development, other sets:** the trap set (`benchmarks/section-traps`) gives the same rows as 0.1.17. Of the
  641 RFC trees of the lookup benchmark 26 change; its headline count of right answers is 1,700 of 1,705, as
  before. Over all 2,900 development trees, 419 differ from 0.1.17.
- **Unseen, arXiv papers, four separate draws.** Answer keys were built by READoc's method from arXiv's own HTML.
  Each draw was scored once and then became development data for the repairs that followed, so only the fourth
  draw was scored on the released code; the first three were measured before later repairs in this release.
  Differences are the code as it stood at that time minus 0.1.17, with a 95% paired bootstrap interval (10,000
  resamples).

  | Draw | n | 0.1.17 | New | Difference | 95% interval | Measured |
  |---|---|---|---|---|---|---|
  | papers first submitted in September 2026 | 200 | 61.12 | 70.72 | +9.60 | +6.92 to +12.47 | before all repairs |
  | November 2026 | 150 | 60.51 | 69.96 | +9.45 | +6.31 to +12.83 | after three repairs |
  | November 2026, a second draw | 150 | 55.54 | 67.47 | +11.93 | +8.61 to +15.60 | after four repairs |
  | October 2026 | 150 | 57.49 | 69.45 | +11.96 | +8.65 to +15.55 | on the released code |

  On the fourth draw 123 of the 150 trees change: 67 papers score higher and 6 lower, the largest fall 4.62
  points. Matched by title against the answer keys, 453 headings are gained and 3 are lost, all three the paper's
  own title (gap (a) below). On the released code the first three draws, now development data, give 70.79, 69.99
  and 67.51.
- **Unseen, long PDFs with bookmarks, read by hand.** Three sets of 40 long public PDFs each: software
  manuals, LaTeX package manuals, open textbooks, long arXiv documents and a few other long documents. No answer keys
  exist for them, so every tree that differs from 0.1.17's was read once, from the extracted lines with their
  type and position, the bookmarks and both trees; the pages were not rendered. The bar written beforehand was:
  no real heading of the 0.1.17 tree lost for a reason other than the outline leaving it out, and at least 9 in
  10 changed documents better or equal. Of 95 changed documents (33, 33 and 29), 62 were judged better, 31 equal
  and 2 worse on balance; the second part of the bar was met in each set and the first in none (gap (b)). As
  with the papers, each set was read once and then used for repairs, so only the third set was read on the
  released code (29 changed: 19 better, 9 equal, 1 worse). An earlier hand read before the repairs, on 51 long
  PDFs of mixed kinds, found 10 changed documents and 19 real headings lost in 3 of them; the first three repairs
  came from it.
- Not measured: answer accuracy or retrieval with the new trees; `quick` and `standard` with this release; long
  documents that are not papers against an answer key.

### Known gaps

- **(a) Headings the bookmarks do not list are dropped.** When Free can use a PDF's bookmarks, it drops a detected
  heading that the bookmarks do not list, and that heading's text joins the section before it. This check is not
  new and is not changed here, but many more PDFs reach it now that more bookmarks are matched. It removes mostly
  bylines and table or algorithm lines; it also removes real headings: a paper's title when the bookmarks start at
  "Introduction" (3 of 150 papers in the fourth draw, 2 of 150 in the second; the title's lines become front
  matter), bold run-in paragraph headings (8 in one long paper of the last hand read, which gained 117 listed
  headings; 13 in two papers of the earlier read of 51 PDFs), and headings of note boxes or small unlisted
  headings in manuals (8 in three manuals across the hand reads). `SECTIONANY_DEMOTE_UNLISTED_HEADINGS='[]'`
  turns the check off.
- **(b) In each hand read one real heading was still lost for another reason.** Each was a heading directly above
  a heading the outline names, taken as that heading's first line: a part title in a long paper, then a numbered
  heading in the GNU GRUB manual, both repaired in this release after they were found. The last one is not
  repaired: an unnumbered part heading ("Appendices", alone on its page) in a textbook, whose bookmark points two
  pages before the heading, so the bookmark finds no line (it is looked for on its own page and the next) and the
  heading is dropped. Other shapes of this defect may exist that the reads did not meet.
- **(c) A bookmark with a very short or repeated title can land on a line of running text and add a false
  section.** A bookmark "If" placed on the word "If" in a sentence; a title the outline lists twice, whose second
  copy lands on a definition term. In the last hand read 5 false sections were added in 4 of the 40 documents,
  four of them this way (the fifth is a line of code; cause not traced).
- **(d) Levels can follow a misread number.** In one textbook, 21 bold list items ("3. Vocabulary words: ...") that
  were already false sections in 0.1.17 moved from level 3 to level 1, where each cuts its chapter: the depth rule
  above reads the item's "3." as a top-level section number. This is the one document judged worse in the last
  hand read.
- **(e) The bar of no lost heading was not met in any of the four hand reads** (19 lost in 3 documents before the
  repairs, then one in each of the three sets). The release goes out with that known: on a long PDF with
  bookmarks, expect a better tree in most cases and check the top-level headings where a missing part or chapter
  would matter.
- Also: a section's title now comes from the bookmark where one is matched, and the bookmark can spell it
  differently from the page (typewriter quotes, a symbol or a number left out); a PDF whose own outline nests a
  chapter wrongly is followed into that mistake.

## 0.1.17 (2026-12-04)

### Added

- **`is_named_section` in the lookup result.** When the cited section is not in the tree, the lookup returns a
  nearby section, such as the stored 4.1 for a cited "4.1.2". The result now says so in one field: True when the
  one section returned is the section the citation names itself, False when a nearby section answers instead (the
  parent of the cited number, the section before a lettered number in its series, a title match after the number
  was not found) and when several sections or none are returned. Which section is returned, `step` and every
  other field are as in 0.1.16, except `note` (next entry).
- **`note` says when a nearby section answers.** When the lookup returns one section that is not the named one,
  `note` now carries the sentence "section 4.1.2 is not in the tree; nearest is 4.1", after any text it already
  had (a lettered number placed in its series keeps its "not stored: ..." text, then the sentence). It was empty in
  that case before. Which section is returned does not change. A section that `choose` picked from every section
  (step ``fallback``) gets no such sentence. When the cited number is stored and only a part below it is not a
  section ("section 2.1, paragraph 2"), the note does not call the section missing: it reads "paragraph 2 of
  section 2.1 is not a section in the tree; section 2.1 holds it", or "... section 2.1 is returned" when the part
  was not found in the section's text. The note never names one number as both missing and nearest.
- **`strict=True`** in `lookup_section`, `SectionIndex.lookup` and `SectionTree.lookup`: no nearby section is
  returned. `sections` is empty, `step` is ``none``, `note` carries the same sentence ("... section 2.1 is the
  nearest" where the default says "is returned")
  and `candidates` lists the nearby sections first; `choose` is asked only to pick among several sections that carry
  the cited number. A part deeper than any heading looks the same to the lookup as a missing section. Off by
  default for that reason: a reference with a part deeper than any heading, such as "4.1(b)", is answered by
  section 4.1 today and would return nothing under `strict`.
- Checked on the RFC errata benchmark (0.1.16 trees, 1,999 numbers): default results equal to 0.1.16 in which
  sections are returned, in `step` and in every other field, except the new field and `note`, which gains the
  sentence on the 28 results where one nearby section answers (27 parents of the cited number, one title match);
  the benchmark's output file is byte-identical. With the right section deleted from the
  section list (1,701 numbers), 1,700 lookups were marked False or returned nothing and `strict=True` returned
  nothing; one returned another section as the named one, a heading the tree had put under the wrong parent ("6.1"
  under "7", read as 7.6.1). That case and a tree that stores another heading under the cited number are not
  caught.

### Fixed

- **A running head that repeats a heading no longer opens a section in `free` mode.** A page header that names the
  current chapter or section passes the furniture rules when it is bold or numbered and heads only a page or two,
  alternate pages, or sits below the margin zone; Free then started a section at every one, and the section before
  it lost the text under the header. Free now drops a section when all of this holds: its heading is one line, the
  first text on its page and above the text block (higher than running text starts on any page of that size); it
  is set no more than 1 pt over the body size; no section in the same size, weight and slant starts further down
  a page; and another section has the same number and title set at least 1 pt larger. A heading that comes back
  in its own size, or in a type that also heads sections inside pages, stays. It is Free's last step, after the
  outline check, so every other section and level is as before; the line itself stays in the text. Measured on
  about 2,900 documents (909 READoc arXiv papers, 1,124 READoc READMEs, the 641 RFCs of the lookup benchmark and
  two mixed sets of 26 and 100): 7 documents change, 48 sections go, each read by hand and each a running head, and
  no other section changes except where the one before it ends. READoc arXiv 62.41 to 62.43 (905 papers, one
  changed); READMEs 81.60, unchanged (1,124). On 52 further long public PDFs that the rule had not been developed
  on, no tree changed. In the trap set (`benchmarks/section-traps`) the eight false sections
  of `03_header_bold` and `07_all_three` are gone; in `03_header_bold` two page spans now run a page too far, as in
  `02_header_plain` (the header that opens the next page lies in the section before it, a gap that stays open).
  The `quick` and `standard` modes choose their own sections; they change only in that such a line is no longer
  put back as a strong heading the model left out.

## 0.1.16 (2026-12-03)

### Fixed

- **Text in a page-sized form inside a page-sized form is read.** Stamping and re-wrapping tools draw a page as a
  form that only draws another form holding the text. Page-sized forms were lifted one level, so such pages came out
  with no lines and the document as a few characters. They are now followed up to eight levels deep, in drawing
  order; smaller forms (logos, charts) stay figures at every depth, so their labels still do not become lines. On a
  15-page public PDF written this way: 71 characters and 1 section before, 63,020 characters and 27 sections after,
  with text on 15 of 15 pages; four other PDFs (Word, Google, Aspose and pdfTeX output) give the same text and
  section count as before. `EXTRACTOR_VERSION` and `TEXT_COMPATIBLE_SINCE` are now 9: documents written this way
  gain their text, so character offsets saved for them by an older version no longer fit.

### Added

- **`tree.warnings`: what a run could not read.** A PDF where some pages gave no text passed silently as long as
  one page had some (only a PDF with no text at all was an error, and still is). The result now says "no readable
  text on 3 of 40 pages (pages 2, 17-18)" in `tree.warnings`, in `warnings` of `to_dict()` and the JSON output, and
  as a logged warning. Blank and image-only pages are named too. It reads a flag the extraction already keeps;
  sections and everything else are unchanged. `TreeDict` and the JSON Schema gain `warnings` (an empty list when
  there is nothing to say).
- **`--max-mb` and `--max-chars`**, beside `--max-pages` and `--timeout`, and `max_mb=` and `max_chars=` in
  `section()`. The file-size and character limits could be set only as `SECTIONANY_MAX_MB` and
  `SECTIONANY_MAX_CHARS` or through a `Settings` object. No default changes (100 MB, 500 pages, 5,000,000
  characters, 120 seconds). `section-anything guidance` and `write_guidance` take the two new limits as
  well, beside `--max-pages`.
- `section_anything.evaluate.score_sections(gold, sections)`: for each section of an answer key, whether it was found
  and whether its parent path and its first and last page are right, plus the false sections. A small trap set uses
  it: eight generated PDFs with repeated page headers, captions set like headings and headings stranded at the bottom
  of a page (`benchmarks/section-traps`; four known gaps of Free are kept there as expected test failures, one of them a
  page span that runs a page too far when the next page opens with a running header).

### Changed

- **A refusal for size, pages or characters names the limits still to come.** The four input limits are checked in
  the order file size, pages, characters, extraction time, and a PDF of several thousand pages usually passes all
  four, which meant four refusals in a row. Each refusal now gives the flag, the Python argument and the
  environment variable for its own limit, with a value that would fit, and names the limits checked after it. The
  size check still runs before the file is opened.
- **More than 5,000 bookmarks: the cut is reported.** The outline was cut at 5,000 entries without a word. The
  extraction now records it (`Extraction.outline_cut`), and the run logs a warning and adds a note to
  `tree.warnings`: the pages after the last bookmark read have none to go by, so sections there can be missing. The
  limit itself is unchanged.

### Documentation

- The `auto` paragraph of the package README says which run its scores come from: one comparison made on 2 November
  2026, before `auto` shipped in 0.1.9, with `quick`'s scores from the saved runs of releases 0.1.0 to 0.1.2. That is
  why it gives `quick` 68.0 and 70.8 where the benchmark tables (release 0.1.11) give 69.9 and 76.3. No number
  changed; `auto` has not been measured since.
- `docs/rag-qasper.md` gains a table of where the misses of the Qasper comparison come from (section detection,
  retrieval or the reader), computed from the saved per-question files of the 21 October 2026 run with no new model
  calls. On 653 questions from 200 papers, 88% to 91% of misses at a 6,000-token context are reader misses in every
  arm, and the total number of misses at 2,400 tokens is about the same with fixed chunks (340) as with section
  chunks (339 Standard, 342 Quick check).
- The docstrings of `section_anything.lookup` and `lookup_section` use the same examples as the README ("Part II" is
  not "Chapter II", "Section 18(2)", "Appendix B, item 3"). Text only; no code changed.
- Both READMEs list the four input limits with their flag, Python argument and environment variable.

## 0.1.15 (2026-12-01)

### Changed

- **Section lookup is no longer experimental.** `tree.lookup()`, `lookup_section()` and `SectionIndex` keep their
  API, fields and step names. Held-out check, pre-registered, with targets drawn and frozen before the 0.1.15
  release candidate existed: 400 older RFCs rendered to PDF from their text, none used in any earlier lookup test or
  in development, with 510 section references from their errata (bare numbers such as "4.1" or "Appendix A.2" from a
  form field, not written references). Of the 456 targets whose printed heading and errata quote were checked, the
  0.1.15 trees give 440 a section of their own (0.965; 0.1.14: 0.726), and the lookup returns all 440 with their
  printed number and title (1.000, Wilson 95% interval 0.991 to 1.000), so 0.965 end to end (cluster bootstrap 0.946
  to 0.982; 0.1.14: 0.719). On the same 440 targets, Claude Haiku 5.5 choosing from the full section list returns 434
  (0.986) and a naive first-number match 435 (0.989): with the section in the tree a bare number is easy, and the
  tree changes below are most of the gain. The public benchmark `benchmarks/rfc-errata-lookup` (1,999 errata targets
  in 641 RFCs) is rerun on 0.1.15, with 0.1.14's pre-registered run kept beside it: 0.997 of 335 targets in the
  publisher's PDFs (0.1.14: 0.988) and 0.997 of 1,370 in RFCs rendered from their text (0.1.14: 0.973 of 1,176);
  0.981 of the rendered RFCs' 1,396 checked sections are in the tree (0.842), 0.979 end to end (0.819). Not held
  out: the changes below were developed partly on that benchmark's misses. One limit: when the named section is
  missing from the tree, the lookup can still return a nearby section instead of saying it is absent, so check
  `step` and `candidates`.
- **Free (no model) builds better trees for documents set in one type, for headings after the section sign, for
  contents lists and for label headings.** Gaps that the section-lookup tests found, fixed as general rules:
  - A document set in one type (a plain-text file printed to PDF, where numbers are a heading's only mark) keeps its
    single-number headings ("3.  Message Format") when they start at the margin, stand apart and run on from the
    numbers before them; a title that wraps keeps its next lines; lettered ("A.1.") and colon-closed ("2.1.4:")
    numbers count there too, an appendix's lettered sections nest under it, and a numbered line packed between
    others (a list's or a table's row) is not a heading.
  - A heading printed after the section sign ("§ 4.12 Calibration intervals.") has its number, read the way
    "Section 4.12" is, in contents entries and bookmarks too; such a line starts a heading of its own instead of
    wrapping the title above it.
  - A title that wraps inside a word ("calibra-" / "tion bench") is joined without the hyphen; a compound's hyphen
    ("self-" / "contained") is kept, by the form the document prints more often.
  - A line that goes on with the sentence of the full row above it is not a heading, even when it starts with a
    number or a reference ("Section 4 (2), the ...", "2.1. One identifier is ...").
  - A line with no letters or digits (a figure's border) no longer anchors a contents entry or a bookmark, which gave
    the heading a second, empty section with the same number.
  - Contents lists: the body's first heading ends an open list; a list without page numbers that runs onto the top
    of the next page stays one list; a part's own list of its sections (no page numbers, no contents title), or a
    short one in body type whose numbers headings print again further on, is no longer a second copy of each
    section; entries numbered "Appendix B.1." or "2.1.4:" keep their number; an entry shorter than its printed
    heading shows the printed title.
  - Label headings: a label at the top of a page with its own title under it is no longer taken for a running head;
    an italic label heading keeps its own number over a numbered paragraph; a title read before its label stays with
    it and the label's type ranks it; a label line is not counted among its title's wrapped lines.
  On RFCs printed from their text files (398 documents), 0.981 of 1,396 checked headings now have a section of their
  own (0.842 before). Held-out checks in Free mode: READoc arXiv papers 61.86 -> 62.41 (+0.55, 95% CI +0.38 to
  +0.75; 905 papers); READMEs 81.38 -> 81.60 (+0.22, +0.03 to +0.47; 1,124); F1 on the multi-genre test split
  0.795 -> 0.810 with bookmarks (+0.014, +0.006 to +0.026) and 0.768 -> 0.774 without (+0.006, +0.003 to +0.008; 97
  documents). Quick check and Standard: their model input changes where the shared contents-list and running-head
  detection changes (Quick's candidate rows) and where Free's headings feed keep-strong questions and Standard's
  coverage re-reads; they were not re-measured.
- **Free (no model) reads the page furniture a tagged PDF marks itself.** Tagged PDFs mark
  their running heads, page numbers and watermarks as pagination artifacts. Those lines now count as page furniture
  next to the existing rules: never a heading, left out of section bodies and of the reference finder. Untagged PDFs
  keep the rules alone. Guards: marks are read only in a PDF that says it is tagged; only pagination artifacts count
  (other artifact kinds held body text, captions and headings in the test documents); marks are ignored on a page or
  in a document where artifacts hold more than half of the text; and a line that a bookmark or a contents entry
  names as its heading is never dropped. The extractor (version 8) records the artifact lines; the extracted text is
  unchanged, so saved character offsets stay valid. On 2,909 test PDFs (100 tagged) the rules already caught 99.9%
  of the pagination-marked lines; the marks add 41 lines (page numbers in roman numerals, appendix page numbers,
  running heads) in 8 long documents. No heading moved: READoc, the multi-genre test split, the corpus set and the
  section-lookup sets score the same, every other tree is byte-identical, and extraction time is unchanged. It helps
  most in short tagged documents, where a running head on two pages escapes the repetition rules.
- **Lookup: fixes for the misses found on later lookup tests.** Developed on test sets that had already been
  seen, the RFC errata benchmark among them, so their scores there are not held out; the held-out check is in the
  first item. The `Lookup` fields and step names are unchanged.
  - A label word the document's headings print is held to its kind: "Part II" is no longer "Chapter II" in a
    document with parts (nothing is returned when no Part II is stored). Words the headings never print are still
    not matched by name, and "section" still names any heading.
  - A bracketed part stays in the heading that prints the cited word: "Section 18(2)" and "Section 2, item (2)"
    are Section 18 and Section 2 with the remainder, not headings "18.2." or "2.2" printed elsewhere (an
    appendix), unless such a heading sits inside the section (under it, or after it before the next labelled
    heading). A part-level number in brackets after the unit is a part of it: "subsection 1.2.3(2) (table item 1)"
    stays in 1.2.3 rather than landing on "Chapter 1" ("(see section 14)" is still read as a cross-reference).
  - The depth a word usually names no longer moves a citation that names no back-matter part into back matter,
    and "Section 38(1), item (a)" no longer lands on a "Section 47a" that the tree nests under Section 38.
  - More numbers are read from titles with an empty number field: "2.2.4: Calls", "Appendix A.2. Forms" (was read
    as Appendix A), "§ 4.2 Scope." (the section sign is the label word "section", in headings as in citations, so
    "§ 4.2(b)" is § 4.2 with the remainder (b), not "Part 4" with (2)(b)), "Section 8ab Arrays", lettered numbers
    whose predecessor is printed ("11A. Backups" after "11", "11B Restores" after "11A"; "5G: Networks" stays a
    title), and appendix letters printed without a dot when three or more run on from A ("A Dataset
    Construction", "B Evaluation Protocol", "C Prompts").
  - More citations are read: "appendix b" in lower case and two lower-case letters after a label word ("Section
    8ab(14)"; "2nd" and "4th" are still not numbers). An inserted unit that is not stored lands on the one it
    follows when its series is printed in lower case ("27da" on 27d, "8b" on 8ab); a series printed in upper case
    still runs on after Z.

### Fixed

- **The reference finder no longer runs for hours on a long run of capitalised words.** `tree.references()` and its
  callers (`to_dict(references=True)`, the CLI's `--references`, the MCP server's `read_sections`, `tree.chunks()` with
  `expand_references`) had not finished after 36 minutes on a 128-page public report; they now take 0.05 s. The
  references found are byte-identical on 876 documents, and the pattern's matches on 1.6 million random strings.
  Affects 0.1.12 to 0.1.14.

## 0.1.14 (2026-11-29)

### Added

- **Looking a section up from an instruction, experimental (the API may change): `tree.lookup(instruction)`
  and `lookup_section()` (research findings F178 and F179).** Given a line that cites a part of the document ("Refer to section
  2.2.4.1(b) paragraph 3", "In chapter 2: see item 4", "sec. 3A", "Check the 'Storage conditions'
  section"), the stored section it means, as a `Lookup`: the section (several when ambiguous, none when
  nothing fits), the `step` that answered, the cited `number`, the `remainder` deeper than the stored
  section with its character span in the section's own text, and ranked `candidates`. Rules only, no
  model, no new dependency (new module `section_anything.lookup`; `SectionIndex` builds the table once).
  The number is read with one generic pattern and looked up by its exact printed form first ("298C"
  is not "298(c)" when both exist), then normalised ("2a", "2A", "2(a)" are one form), then the
  longest stored parent; label words are not matched by name, the document's own headings say which
  word names which depth ("section 3 paragraph 2" is 3.2; "Division 3" is not "section 3"); several
  matches are narrowed by the stated context ("Division 3 of Part 2"), the heading's label and depth,
  and a number unique in the document wins; a reference with no number is found by its title (a quoted
  phrase equal to a title first; of two titles found in the line, the longer wins). What is still
  ambiguous is returned as candidates, not guessed. An optional `choose(instruction, candidates)`
  callable (the place for a model call) is given the few candidates, or every section when nothing was
  found; `context=` is text that scopes the number and is never the answer.
  Measured on a fresh held-out set (46 public documents, 1,152 generated references, gold known by
  construction; pre-registered rule): rules only 0.992 (95% interval 0.985 to 0.996), 99.6% answered,
  against 0.920 (0.903 to 0.934) for a Claude Haiku 5.5 call over the whole section list; with the
  callable answering the few open cases, 0.994; 154 Haiku-written instructions 0.974 against 0.942. On
  F178's earlier held-out set, where the two weak-spot fixes were found, 0.990 (not held out for them).
  - Three weak spots found on real instructions over public long documents (research finding F189) are
    fixed, all general: letter-prefixed numbers ("S1.3.1", "A1.2", "B12") are read as numbers; a chain
    joined by "of" is read from the outer end inward ("item (e) of paragraph (1) of section 8" is 8, then
    (1), then (e)); and when a section's `number` is empty the lookup recovers one its heading carries
    elsewhere, from the start of the title ("Section 7b Monitoring" is 7b, found before the parent 7)
    or from the start of the first body line when the siblings show the same run of increasing numbers
    ("Training" / "24.—(1) ..."; a body that starts with a numbered list is not one). Lookup side only:
    the tree does not change. `Lookup` gains `section_number` and `section_title` (the found section as
    the lookup sees it) and `section_numbers(sections)` gives that number for every section. On F179's
    fresh and development sets no answer changed (0.992 and 0.996); on F189's labelled sample, a
    development check since the fixes were designed from it, the right section rose from 0.641 to 0.884.
  - Back matter and sub-numbers (research finding F200), all general. Schedules, annexes, appendices,
    exhibits, attachments, forms and enclosures often repeat the main text's numbers; when several
    sections still carry the cited number, a citation that names such a part ("Schedule 2, item 3",
    "First Schedule, item 1") keeps the ones inside it, and one that names none keeps the one in the
    main text, answering only when exactly one is left and never with a heading that prints another
    label word. A section is in back matter when it or a heading above it opens a part ("SCHEDULE 2",
    "Appendix B", "FIRST SCHEDULE"), or, in a flat tree, when it comes after the first top-level heading
    that opens a numbered schedule, annex or appendix (else a numbered form, exhibit, attachment or
    enclosure). A part the `context` names scopes the tie the same way. Plural label words are read as
    their singular ("points (47)" was read as the label "s"). A path matched only through a part's number ("6(1)" as paragraph 1 of Schedule 6)
    gives way to the main text when the citation names no part. A part after a comma stays in the unit
    before it ("section 2(1), item (26)" is in section 2, not section 26); an "of" chain keeps an inner
    number that already carries the outer one ("Part 2.4 of Chapter 2" is 2.4, not 2.2.4) and joins a
    chain under its scope before trying its members one at a time; a unit the tree keeps beside the part
    the citation names is looked up inside that part; a lettered number that is not stored ("19T") lands
    on the stored number before it in its series ("19M") when the document stores others of the series.
    On F179's three sets (1,152 generated references, 280 development, 154 Haiku-written) no answer
    changed. Development checks on the labelled samples of F189 and F200, whose misses the changes were
    designed from (not held out): right section 0.884 to 0.961 (F189, n=259) and 0.738 to 0.842 (F200,
    n=221), no row that was right became wrong.
  - **Why experimental.** On a held-out test of 239 references taken from 9 public change documents that
    were not used during development, the lookup returned the right section with its printed number and title for
    85.8% of them. A Claude Haiku 5.5 call choosing from the full section list scored 78.7% on the same references
    (both figures are per reference). That is below the 90% bar set before the test, hence experimental. The 239
    references cite only 102 distinct sections, and references to the same section mostly succeed or fail together,
    so they are not 239 independent tries: counted once per section, the lookup scores 80.8%, and, allowing for that
    grouping, the 95% interval for the 85.8% is about 78.5% to 90.9% (about 67.6% to 94.6% when each document
    counts as one unit).

### Documentation

- The README's first example runs `free` mode, which needs no API key, and then shows `quick` with the
  key it needs. "Where others win" adds papers without PDF bookmarks: on the 161 of the 905 held-out
  READoc arXiv papers whose PDFs have none, `free` scores 48.7 against Docling's 51.1 (heading-tree TEDS;
  release 0.1.11, Docling 2.140 from October).

## 0.1.13 (2026-11-29)

### Added

- **Opt-in lead-in carry: `tree.chunks(lead_in=True)` and `chunk_sections(..., lead_in=True)`.** A
  chunk that starts inside a list then carries, in `Chunk.lead_in`, the line that introduces the
  list when that line is in an earlier chunk of the same section ("Apply the following changes to
  Method 2:" for a chunk that starts at "(ii) Record the result of step 5 in the log."), and
  `prefixed_text` shows it on its own line under the heading path, so the chunk's items read on their
  own. Chunks whose own text (after any repeated overlap) starts with a list item get one, and so do
  chunks that start inside an item: at a later sentence or paragraph of it, or at its words when the
  marker is printed on a line of its own. The line is the last sentence ending in ":", a dash, "as
  follows" or "the following" (or running into the list's first item, also a bullet or "1.") whose
  list has items of the same kind as the chunk's item, found by looking back over list items within
  the chunk's own section, past a marker alone on its line and past paragraphs that continue an item
  (a fragment starting in lower case, an equation, a quoted insertion); at most 300 characters, not
  counted in `max_chars`. `text` does not change.
  - **Off by default.** `Chunk` gains a `lead_in` field, "" unless asked for; with the default,
    every chunk's `text`, `heading_path`, indexes, pages and `prefixed_text` are what 0.1.12 gave
    (checked on the same 2,512 public documents, 112,053 chunks, 0 differ). The LangChain loader
    and LlamaIndex reader (0.1.2) take `lead_in` among their `chunk` options, also off by default,
    and put the line in each chunk record's `lead_in` metadata (and, with their default `prefix`,
    in the text).
  - **Measured ($0, no model).** On 2,512 public long documents (Free sections, default chunks), with
    `lead_in=True`, 2,626 of 112,053 chunks (2.3%) get a lead-in, a median 75 characters. Hand checks
    of 30 chunks drawn at random, a fresh draw for each version: the first build reached 24 of 30 and
    was fixed three times to 29 (research finding F151); the coverage rules were then built against
    a second pass rule and reached 30 of 30 newly carried and 29 of 30 of all carried lead-ins on
    their final draws (F168). The lead-ins cover 1,207 of the 1,913 chunks (63%) that a separate
    line-based count marks as starting inside a list after its lead-in; about 470 of the rest are
    that count's own false positives.
  - **Search (F169 and F177, pre-registered pass rules, $0 apart from the question writing):** on
    questions a reader asks after reading a list's lead-in (written by a model; search within each
    document over `prefixed_text`), carrying the lead-in finds the right chunk more often. First run
    (F169; 191 questions over 153 of those documents): BM25 MRR 0.622 -> 0.667 (+0.045, 95% CI +0.027
    to +0.068; 27 better, 4 worse), no change on 192 control chunks that do not start in a list; the
    small embedding model bge-small-en-v1.5 was not settled at that n. Replication at four times the
    size (F177; 757 reader-style questions over 417 public documents, fresh draw, this shipped
    version compared with the lead-in off): bge-small-en-v1.5 MRR +0.047 (CI +0.031 to +0.065; 139
    better, 61 worse), BM25 +0.031 (CI +0.022 to +0.042), all-MiniLM-L6-v2 +0.029; questions that
    quote only an item's own words (780) and controls (766) show no measurable change (bge-small
    +0.001 and -0.003, every CI within about +/-0.013). It stays off by default so the default output
    is unchanged; turn it on with `lead_in=True`.

## 0.1.12 (2026-11-27)

### Added

- **Internal cross-references: `tree.references()` and `find_references()` (research finding F095).**
  Phrases in a section's text that point at another part of the same document ("see Section 4.2",
  "Sections 3 to 5", "paragraphs (a) to (c)", "Appendix B", "this chapter") are found by a small
  grammar and each is linked to the section it names. Rules only (new module
  `section_anything.references`): no model, no new dependency, the same result every time.
  Detection (`detect`: the expression, its character span, its list members, range ends and nested
  path) is separate from resolution.
  - The vocabulary is the document's own: the labels its headings carry ("Part 2", "Appendix B",
    "Lesson 3") and its bare numbering, which the unit words (section, clause, article, paragraph,
    chapter; "Sec.", "§", "ss.") refer to. No rule depends on the type of document.
  - Lists give one link per member; a range has its two ends (`range_start`, `range_end`) and
    every covered section in `targets`; relative references ("this Part", "subsection (2)",
    "paragraph 3 of Appendix B") are resolved from the referring section outwards.
  - Every reference has a `status`: `resolved`, `ambiguous` (several sections carry the number:
    `candidates`, never the first match), `unresolved` (with a `reason` such as `no_such_number`)
    or `external` ("Section 3.1 of [RFC7230]", "Section 2 of RFC 7841": never linked). A path
    deeper than the tree ("section 12(3)(a)") is a `partial` link to the nearest section that
    exists, with the rest in `remainder`. Unresolved references stay in the list.
  - Headings, contents lists, running headers and footers and label lines are not read; quoted
    text and text that says it changes another document are reported, not linked.
  - Read as printed: pieces of one printed line that a PDF draws apart (a link's words) are put
    back in order, a keyword hyphenated at a line end is joined, a wrapped number alone on its line
    is read, and a number printed in a heading's title ("H.1. Finding Z") is a target. The name in
    the running head is the document's own ("Section 4 of RFC 9716" inside RFC 9716); a name that
    is missing or not capitalised after "of" is another document's; a section can be named by its
    quoted title.
  - `tree.references_from(i)` and `tree.references_to(i)` give a section's outgoing and incoming
    references. `to_dict(references=True)` / `to_json(references=True)` add `references` (new
    `Reference` type, in the JSON Schema as an optional key); `section-anything doc.pdf
    --references` prints them as JSON with each target's number, label and title.
  - Optional expansion, off by default: `tree.chunks(expand_references=N, reference_chars=500)`
    and `chunk_sections(...)` list up to N referenced sections on each chunk (`Chunk.referenced`),
    and the MCP tool `read_sections(..., referenced=N, referenced_max_chars=2000)` returns them
    beside the requested sections.
  - Additive: the default output of `to_dict()`, `to_json()`, `chunks()`, the command line and the
    MCP tools is unchanged (`Chunk` gains a `referenced` field, empty unless asked for). English
    wording only. Free regression: 3,060 / 3,060 document-modes identical.
  - Measured on xref-bench, text-only track (research findings F094 and F095): link-stripped copies
    of the PDFs, references and their targets taken from the publishers' source markup (RFCXML,
    Texinfo), the benchmark's scorer unchanged; technical documents only (RFCs and GNU manuals).
    Test split, one pre-registered run (resolver at commit 57d924a, sections from `free` mode, no
    model): 130 documents (116 RFCs, 14 GNU manuals), 8,242 scored references. End-to-end F1
    (reference found and resolved correctly, micro-averaged over references) 0.905 (precision
    0.864, recall 0.950) against 0.709 (0.735, 0.683) for the benchmark's regex baseline:
    difference +0.197, paired bootstrap over documents 95% interval +0.152 to +0.253, 115 documents
    higher, 4 same, 11 lower. By genre: RFCs 0.908 against 0.671 (+0.236, 95% interval +0.185 to
    +0.300); GNU manuals 0.898 against 0.830 (+0.068, +0.009 to +0.151). Of the resolver's links
    matched to a scored gold reference, 99.6% (RFCs) and 100% (manuals) name the gold section. The
    gain is on RFCs and comes mostly from telling references to other RFCs apart from internal ones.
    Conditions to read with the numbers: the benchmark and the resolver come from the same project;
    the original PDFs carry a link under about 99% of these references, so the link-stripped
    condition is constructed; only RFCs and GNU manuals were measured, and the figures say nothing
    about other kinds of document.

### Fixed

- **Section titles read from the printed line kept the start of the paragraph, cut titles that wrap and kept
  ligature characters (research finding F145).** Since 0.1.11, `standard` takes each title from the line where
  the model says a section starts. On a run-in heading ("2.1. Xibor rates. The underlying quantities of ...")
  the title kept the paragraph's first words, a title wrapped onto a second line lost that line when it was not
  a `free` heading line, and "ﬁ" or "ﬃ" stayed as printed. Now, in the title the result shows:
  - a run-in heading is cut at its first sentence end when its line runs on to the paragraph's right edge and
    into the paragraph; when that first dot follows a number, an initial, a Roman numeral or a common
    abbreviation ("Model 2.", "Fig."), the title is left whole;
  - a title that has not ended takes the lines set right under it in its own size, weight and slant (never body
    type, a numbered line, a caption or another section's start);
  - ligatures are spelled out ("ﬁ" to "fi"), in every mode. The document text and every character offset are
    unchanged; chunking, Markdown export, heading boxes and references find a heading's printed line whatever
    its ligatures.

  Section starts, ends, levels, numbers and every other field are unchanged, and the checks inside the
  pipeline (`keep_strong`, the outline check, `free`'s confidence and so mode `auto`'s choice, the headings
  shown to the model for its next window) still read the title as before. `free` regression on 3,060 saved
  document-modes: 518 differ, in titles only (286 run-in cuts, 1,018 wrapped titles completed, 490 with
  ligatures). Where a run-in title no longer covers its whole line, that line's paragraph text stays in the
  section's body, chunks and Markdown (before, it was dropped with the heading), and references in it are found.
  Re-scored at $0 on the saved 13 November outputs (READoc heading-tree TEDS, the model's sections and levels
  unchanged, paired 95% bootstrap): 905 arXiv papers `standard` +0.83 (+0.64 to +1.03), `free` +0.18 (+0.13
  to +0.24), `quick` +0.09 (+0.08 to +0.11); 1,124 READMEs unchanged in every mode (`standard` +0.01, +0.00
  to +0.03). Section numbers keep the printed separator dot ("2.1."): dropping it
  helps the papers but lowers the READMEs slightly, so it is left for a later decision. Not yet confirmed by
  a run with model calls on papers outside these 905.

### Documentation

- **READoc held-out scores measured again on 0.1.11** (13 November 2026, end to end from the PDFs with the
  published package, gpt-6-luna, one run, no failed document; research finding F106): 905 arXiv papers
  `quick` 69.9, `standard` 68.0, `free` 61.7; 1,124 READMEs `free` 81.4, `quick` 76.3, `standard` 76.3.
  On the papers `standard` is 1.9 lower than its October run (95% CI −2.5 to −1.3; the cause, found afterwards, is how
  0.1.11 reads titles from the printed line: see Fixed) and `quick` is 1.9 ahead of `standard` (95% CI +1.2 to +2.6). Measured cost per 1,000
  pages: `quick` about $0.07, `standard` about $0.12. The README, the package README, the website, the demo
  Space and the agent skill now give these numbers; Docling's and MinerU's rows are still their October
  measurements.

## 0.1.11 (2026-11-13)

### Changed

- **`standard` asks the model for a compact answer**: per section only its start line, level, whether
  its title is printed, and a title of its own when it is not. The number, the printed title and the
  start marker are read from the start line by Free's heading reading (`rules.headings_at`: a number
  split off its title, a title that wraps, a bare label with its title line), and a section ends where
  the next starts, as it already did. The model no longer copies 8-15 words at each section's start
  and end, so Standard's output tokens (what its time goes on) fall; the cost estimate is recalibrated
  (0.75 answer tokens per line of text). In short: about 10x fewer output tokens and about 9x faster
  on long documents, section F1 level. Claude Haiku 5.5 on 36 of the 40 F069 test documents (UK Acts,
  RFCs, theses, GNU manuals; n = 36, one run per arm; research finding F079): output tokens per
  document 99,274 -> 9,779 (ratio 0.10, 36 of 36 documents lower), wall time 350 -> 39 s per document
  (14 long documents 709 -> 73 s), cost $0.068 -> $0.016, no 32,000-token cut-offs (67 in the old
  answer's runs); section F1 on keys v3 +0.016 (95% CI -0.010 to +0.041; 19 documents higher, 8 same,
  9 lower), level agreement 0.967 -> 0.974. This change on its own leaves Free unchanged (3,060 of 3,060 saved outputs identical); the Free level change below is separate.
- **`free`: levels follow the document's running section numbers (research finding F092).** Without
  an outline or clear labels, a heading could close a numbered section that the next numbered heading
  shows to be still open: an unnumbered heading between 3.2.1 and 3.2.2 ranked by its type alone, a
  list item "1." between 1.2 and 1.3 read as chapter 1, and "Chapter 3" set at the level of "3.1".
  Now a heading there goes under the numbered heading before it (unless it is set exactly like that
  heading), a single number inside a chapter is not a chapter, and a label is the numbering's top
  level when the numbers under it say so ("Chapter 3" over "3.1"). Only levels change: sections,
  titles and offsets are the same. Our keys v3 and strict scorer, no bookmarks, one run: on the 10
  theses the rule was developed on, level agreement 0.597 -> 0.949 (section F1 0.837 both); on 28
  other theses 0.709 -> 0.897 (17 documents higher, 11 same, none lower); on the 325 keyed documents
  outside the development set (ten document types) 0.820 -> 0.839 (27 higher, 297 same, 1 lower),
  section F1 identical on every one. Free regression: 102 of 3,060 saved outputs change, levels
  only. READoc arXiv papers (905, heading-tree TEDS): 61.66 -> 61.68 with bookmarks, 49.18 -> 49.30
  without; the rule rarely applies to short papers.

### Fixed

- **A model call past its deadline failed with `ModuleNotFoundError: No module named 'httpx'` on a
  fresh install (research finding F091).** openai 3 and anthropic 2 are built on httpx2 and no longer
  install httpx, which the deadline added in 0.1.10 imported to build its timeout error. The attempt
  was still stopped and retried, but logs, call records and the final `LlmCallFailed` named
  `ModuleNotFoundError` in place of `APITimeoutError`. The timeout error is now built with the HTTP
  library of the SDK in use (httpx for openai 1 and 2, httpx2 for openai 3 and anthropic 2). Checked
  with openai 2.54.0 and 3.50.0.

## 0.1.10 (2026-11-11)

### Added

- **`heading_bbox` on every section: where its heading is printed (research finding F081, gap G3).**
  `{"page", "x0", "y0", "x1", "y1"}` in PDF points from the page's bottom-left corner, the union box
  when a heading wraps onto several lines, `None` for front matter and for a title a model wrote
  (flag `generated_title`). A Docling-document input keeps Docling's own provenance box. It is in
  `tree.sections`, `to_dict()` / `to_json()` and the JSON Schema (new `HeadingBox` type), in the
  LangChain loader's metadata, and flat in the LlamaIndex reader's (`heading_page`, `heading_bbox`
  as `"x0,y0,x1,y1"`). Additive: every other field, and Free's section output, is unchanged (Free
  regression: 3,060 / 3,060 document-modes identical). With `heading_path`, `page_start` /
  `page_end` and `text`, this is the section record that docling#2147, unstructured#3996 and
  llama_index#21213 ask for; `examples/section_records.py` prints it.
- **Section-aware chunks with a size cap: `tree.chunks()` and `chunk_sections()` (research finding
  F081, gap G4).** A section over `max_chars` (2,000) is split on paragraph breaks, then sentence
  ends, then cut, packed greedily; consecutive sections under `min_chars` (200) merge with the
  following siblings under the same parent, never across a parent; a heading with no body is one
  chunk of its own, so a headings-only PDF gives chunks rather than none; `overlap_chars` repeats
  the previous chunk's tail; `length` takes a token counter in place of `len`. Each `Chunk` has
  `text`, `heading_path`, `section_index`, `chunk_index`, `page_start`, `page_end` and
  `prefixed_text` (`"3 Safety > 3.2 Storage\n\n..."`). Pure Python, deterministic, no new
  dependency. The LangChain loader and LlamaIndex reader take `chunk=True` or
  `chunk={"max_chars": ...}` and put `heading_path` and `chunk_index` in each chunk's metadata.
  `examples/section_chunks.py` prints the chunks of a PDF.
- **MCP: `outline_pdf`**, a PDF's outline as text, one line per section (`index: heading (pages)`),
  for an agent to read before fetching one section with `read_sections`; about a fifth of the
  tokens of `section_pdf`'s JSON (median 848 against 4,773 on 20 public documents, finding F086).
  `section_pdf` is unchanged.
- **Notebooks** (`notebooks/`, all in Free mode): a quickstart, heading trees from Section Anything,
  Docling and pymupdf4llm side by side, and Markdown chunking through LangChain's and LlamaIndex's
  Markdown splitters (research finding F081).

### Changed

- **`standard` reads the next window while a window is read again for coverage.** The coverage
  re-read of window k now runs at the same time as window k+1's first reading; window k+1's
  PREVIOUS SECTIONS come from window k's first answer, and the kept answer (first, re-read or
  halves) is still what the result and `usage.coverage_retries` hold. Off for local and browser
  models, and when the cost cap could not pay for both calls at their full output limit. Calls in
  flight hold their worst-case cost against `cost_cap_usd` (`Usage.reserved_usd`), so calls made at
  the same time cannot together pass the cap; with one call at a time nothing changes. Same
  sections as the sequential reading.

### Fixed

- **A streamed model call could hang past `llm_timeout_seconds` (research finding F078).** The setting
  reached the OpenAI and Anthropic clients as a per-read HTTP timeout, and Claude calls stream: the API
  sends keep-alive pings while an answer is pending, so a stalled call never went 300 s without a read.
  In one paid run a Claude Haiku 5.5 call stalled for more than 10 minutes. Every model call attempt now
  has a total wall-clock deadline, response streaming included: `llm_timeout_seconds` (default 300) for
  cloud models, `local_timeout_seconds` (default 600) for local ones. A call past it is stopped, its
  connection closed, and it is retried once and then fails with `LlmCallFailed`, as a client timeout
  always was. A stopped attempt adds no tokens or cost to the run's totals, as for any failed call whose
  usage never arrived; the provider may still bill the part it generated.

## 0.1.9 (2026-11-08)

0.1.7 and 0.1.8 were never published; this release holds everything since 0.1.6. Each entry's numbers
compare the build with that change against the build just before it, on the data set, document count
and metric given there, with the research finding that holds the evidence. No single comparison of
0.1.9 against 0.1.6 over all of these changes has been run.

### `free`: fewer missed and fewer false headings

- **Fewer missed headings in `free`, measured together (research finding F064, pre-registered held-out
  check).** With the 0.1.8 changes (italic headings, the four candidate-rule fixes, wrapped bold titles,
  `keep_strong` and possible misses, all below) in one build, on the 300 held-out documents of the miss
  audit (nine genres; answer keys v2) `free` without bookmarks misses 65.3 reference headings per 1,000
  instead of 204.0 (-138.7, CI -180.9 to -95.9), with precision 0.528 -> 0.560 and F1 +0.043 (CI +0.031
  to +0.057); one document of 300 misses one heading more. With bookmarks 79.9 -> 69.6 (CI -25.3 to
  -1.8) at level precision (-0.0015, CI -0.0067 to +0.0038); with Docling hints 120.6 -> 61.3 and 113.5
  -> 60.9. UK Acts 456.9 -> 30.4, German laws 141.3 -> 46.9, OASIS standards 134.5 -> 34.7, reports
  224.2 -> 160.8. Precision falls in EU regulations (0.780 -> 0.750, CI -0.051 to -0.011) and theses
  (0.521 -> 0.510), and slightly outside UK Acts with Docling hints (-0.004 and -0.006). UK Acts'
  heading levels hold (level agreement 0.905 -> 0.898 without bookmarks, CI -0.025 to +0.011). On READoc
  held-out, `free` is level on 905 arXiv papers (60.57 -> 60.57, CI -0.23 to +0.22) and 0.13 lower on
  1,124 READMEs (81.46 -> 81.33, CI -0.33 to -0.00): four READMEs lost, three of them by taking
  benchmark figures ("95.2 MB/s") or lines under a list as headings (the rule-drop fixes below) and one
  a bold two-line note (the run-on fix). `quick` (Claude Haiku 5.5, one run per document, without
  bookmarks) against a same-day 0.1.7 run on 99 held-out documents (9 or 10 per genre): misses per 1,000
  84.9 -> 49.6 (CI -68.9 to -11.2) and F1 +0.021 (CI +0.001 to +0.047), UK Acts 313.4 -> 100.2. Theses'
  F1 fell 0.011 there (CI -0.022 to -0.002, 10 documents, one run each); with three runs per thesis and
  version it is -0.011 (CI -0.030 to +0.002): one thesis takes 12 italic lines as extra headings in
  every run, and one 0.1.8 run of another left five headings out. `standard` (14 documents, same day) is
  level: F1 -0.003 (CI -0.010 to +0.005). Each change's own numbers follow.
- **Headings set in italics at body size are found.** The extractor records which lines are set in
  italics, from the font name or the italic flag of a text font's descriptor (extractor version 7; the
  text is unchanged, so saved runs still map onto the page, and extractions saved earlier load without
  italics). A line in italics at body size that is set apart like a heading is now a candidate in
  `free` and `quick`: it starts with a capital, does not end like a sentence, has its row to itself,
  has most of a blank line above and below to text that is not italic, is not followed by a lowercase
  continuation and is not in a contents list. With Docling hints it is kept even where Docling calls it
  body text, and such headings rank below every other heading style. UK Acts set their cross-headings
  this way. Designed on development documents only; on 300 held-out documents (answer keys v2,
  research finding F061) `free` without bookmarks misses 88.4 reference headings per 1,000 instead of
  204.0 and precision rises from 0.528 to 0.553. UK Acts: 456.9 -> 34.3 misses per 1,000, precision
  0.493 -> 0.608. The other genres: 109.8 -> 108.6, precision 0.536 -> 0.534 (EU regulations -0.012 and
  theses -0.009, from italic article labels and reference-list lines). With bookmarks, 79.9 -> 72.6.
  `quick` on Claude Haiku 5.5, one run per document: 15 held-out UK Acts 448.9 -> 119.8 misses per
  1,000 (precision 0.710 -> 0.772), 11 EU regulations 111.1 -> 87.5. READoc development set, `free`:
  arXiv papers 55.20 -> 55.39 TEDS, READMEs 79.70 unchanged. In a short Act without Parts or Chapters,
  where no labels set the levels, the italic style ranked below the sections, so the cross-headings came
  out one level below the sections they head; an italic heading set directly above two or more numbered
  headings in bold or larger type now takes the level just above them. Development documents only (the
  8 development Acts with their Part and Chapter headings taken out; research finding F064): level
  agreement of the one Act this changes 0.724 -> 0.980, and of one Act with Docling hints 0.728 -> 0.942;
  no other development document and no READoc development document changes.
- **`free` and `quick` keep real headings that four candidate rules threw away.** A bare "§ 97"
  set bold or larger is a candidate although it has no letters (an untitled or repealed section of
  a German law); a multi-level number no longer counts against a capitalised title in the
  letter-share test ("13.3.11 Hint", "10.3 AVCs – JPS 2015"); a section number the extractor split
  off a title set in body type ("2.3" | "Data sources", "A." | "The Glucoamylase") counts when the
  pair stands as a heading: a gap below it, at most one wrapped line, no sentence ending, and, in
  `free`, a multi-level number; and with Docling hints, Docling's body-text label no longer removes
  the title line under a bare label ("Teil 4" / "Datenbanken ..."). On 300 held-out documents
  (research finding F062, answer keys v2), `free` without bookmarks misses 184.2 reference headings
  per 1,000 instead of 204.0 (-19.8, CI -34.6 to -7.8; precision 0.528 -> 0.532): German laws 141.3
  -> 62.7, OASIS standards 134.5 -> 34.7, reports 224.2 -> 169.0. With bookmarks 79.9 -> 78.2
  (precision 0.577 -> 0.575); with Docling hints 113.5 -> 104.8 and 120.6 -> 110.4 (UK Acts -44 and
  -52), at a small precision cost (-0.005 and -0.002). EU regulations lose 0.018 precision without
  fewer misses: numbered annex points ("2.1 Sécurité des personnes") that their keys do not list.
  READoc development papers 55.16 -> 55.28 heading-tree TEDS, READMEs unchanged. `quick` (Claude
  Haiku 5.5, one run on each of the 49 held-out documents whose candidates changed, against earlier
  saved runs): 298.9 -> 236.8 misses per 1,000 (CI -119.8 to -21.9), precision 0.740 -> 0.753;
  German laws 180.3 -> 24.5, reports 329.9 -> 157.9; UK Acts, RFCs and OASIS standards level.
  The outline check, Docling's body label for other lines and the caption rule are unchanged.
- **`free` keeps a wrapped bold title whole.** The run-on rule (a bold term that runs on into a
  lowercase line opens a paragraph, not a heading) dropped the first line of a bold title that wraps
  onto a lowercase line ("Remuneration policy for executive" / "directors"), leaving only the tail
  as a heading. A block of two or three lines in one size and weight, set at a wrapped title's line
  spacing (at most 1.65 font sizes apart) and followed by text set otherwise, is now a wrapped title
  and kept whole; a bold paragraph runs on for longer and is still left out. Alone, on development
  documents only (94 documents, answer keys v2, research finding F063; held out only together with the
  other changes, first entry): `free` without bookmarks misses 7.1 fewer reference headings per
  1,000 (CI -13.0 to -2.1) with precision
  +0.0045 (CI +0.0007 to +0.0091) and F1 +0.0035 (CI +0.0013 to +0.0063); with bookmarks -4.2, F1
  +0.0020 (CI +0.0004 to +0.0041). F063's other part, a layout test that keeps headings stacked in
  one style apart in the merge stage, is not in this release: with both parts, held-out `free`
  precision fell 0.528 -> 0.514 without bookmarks, and on development documents that cost came from
  the layout test.
- **A UK Act's schedules come out as its own outline in `free` (research finding F065, pre-registered
  held-out check).** Four changes, found in a review of a revised UK Act (the Modern Slavery Act 2015)
  and designed on it and the development documents only:
  - a schedule paragraph's own italic title, set close above the paragraph whose number stands alone
    at the margin ("Power to stop, board, divert and detain" over "2" | "(1) This paragraph applies
    ..."), is a heading and takes the paragraph's number (a contents entry under an italic
    cross-heading is not taken: a paragraph's first line fills its line or ends like a clause);
  - a line in body type that opens with a reference ("section 4 (soliciting murder)" in a list,
    "Part 7 of the Sentencing Code" wrapped from a sentence) is no longer a heading: a label in body
    type counts when it is capitalised and its line does not run on in lower case;
  - Parts and paragraph titles nest under their schedule (Schedule, Part, paragraph: 1, 2, 3, or
    Schedule, paragraph: 1, 2), and an Act with schedules is read by its labels even where its
    sections carry bare numbers;
  - a schedule's label opens its heading when an amendment mark is run into it ("[F76SCHEDULE 4A") or
    when its title is read before it ("PUBLIC AUTHORITIES ..." | "SCHEDULE 3").

  On the Modern Slavery Act, the 12,520-character "PART 1 ENGLAND AND WALES" of Schedule 2 becomes
  ten paragraph sections, the 88 offence-list entries of Schedule 4 are gone, and SCHEDULE 4A and
  Schedule 5's PART 2 are found. On the 300 held-out documents of the miss audit (answer keys v2),
  `free` without bookmarks misses 63.5 reference headings per 1,000 instead of 65.3 (CI -2.7 to -1.0),
  precision 0.560 -> 0.578 and F1 +0.012 (CI +0.010 to +0.015); 24 documents better, none worse; no
  genre's F1 is lower in any of the four `free` modes. UK Acts: precision 0.610 -> 0.676, F1 +0.043,
  level agreement 0.900 -> 0.923 (CI +0.010 to +0.037); EU regulations 84.0 -> 69.6 misses per 1,000.
  READoc held-out: arXiv papers 60.57 -> 60.81 (CI +0.15 to +0.33), READMEs unchanged (81.33).
- **The rest of a revised UK Act's schedules, and its title block, in `free`; its italic headings kept
  in `quick` and `standard` (research finding F065, second pre-registered held-out check).** Checked
  against a full reference key of the Modern Slavery Act 2015 (194 headings): a paragraph title wrapped
  over two or three centred italic lines is one heading; a paragraph number with an amendment mark run
  into it ("[F8115") still marks its title; in a schedule, the italic headings of groups in a list of
  bodies ("Local government") are headings; a line that opens a quotation it does not close ("“Slavery
  etc") quotes another text's heading; the Act's citation ("2015 CHAPTER 30") and long title ("An Act to
  ...") are not headings, and the document title no longer pushes the Parts to level 2. `free` on the
  key: 182 -> 194 of 194 headings, precision 0.968 -> 0.995. With `keep_strong` (the default `ask`), a
  document that titles three or more schedule paragraphs in italics gets Free's italic headings back
  without a call, placed under the model's own levels: Standard on Claude Haiku 5.5 had left out all 103
  (the text it reads has no italics); replayed on that saved answer, 91 -> 194 of 194, precision 0.989 ->
  0.995. On the 300 held-out documents, `free` without bookmarks: precision 0.578 -> 0.587, F1 +0.006 (CI
  +0.004 to +0.008), UK Acts F1 +0.034; misses 63.5 -> 63.7 (4 UK Acts each lose a heading of a quoted
  amendment that their answer keys list); no genre's F1 lower in any `free` mode. READoc held-out
  unchanged. The keep_strong change fires on none of the 300 held-out documents or the 2,033 READoc
  held-out documents.
- **Fewer false headings in `free` across document types (research findings F067 and F068,
  pre-registered held-out check).** An error audit of `free` on 300 held-out documents found false
  headings, not misses, to be the largest error (17,604 false against 1,705 missed). Six general
  changes, designed on development documents only:
  - a contents page under its title ("Contents", "Table of provisions", "Arrangement of sections",
    "Inhaltsübersicht", "Table des matières", ...) is a contents list whatever its entries' styles
    (labels on lines of their own, titles split from their leaders and page numbers, letter-spaced
    labels, two pages with a repeated entry), up to the body's first heading;
  - running heads that name the current part or section ("Section 16A", "Part 1 Preliminary",
    "CHAPTER 4. OPTIMIZATION OF ...") are furniture: the same words, section numbers masked, in the
    page's top or bottom margin zone on three or more pages, or a plainer copy of a heading on two;
  - the entries of definition lists and reference manuals are not headings: a defined term's line
    ("Australian entity means:"), a definition's header with its category at the right ("[Function]"),
    a glossary term over its indented definition;
  - a sparse cover page's lines below its title (authors, dates, "Compilation date:") and a long title
    without a citation line ("An Act to require ...") are not headings;
  - the short last lines of a paragraph set above the body size, and numbered paragraphs in body type
    ("7.64 For effective competition, consumers need ..."), are not headings;
  - in labelled documents, an inserted section's number ("16A") counts as a section number, and back
    matter after the last section (endnotes) takes the level of the kind set in its style.

  On the 300 held-out documents (answer keys v2.2), `free` without bookmarks: precision 0.591 -> 0.647,
  F1 +0.034 (CI +0.027 to +0.042), misses 58.0 -> 59.2 per 1,000; every genre's F1 higher (GNU manuals
  +0.146, Python docs +0.153, theses +0.107), none lower in any of the four `free` modes or answer-key
  versions. On four families of legislation never used before (Australian, Irish, Canadian Acts, US CFR
  parts; 38 documents), F1 +0.047 (CI +0.032 to +0.063), none lower. READoc held-out: arXiv papers 60.81
  -> 61.66 (CI +0.55 to +1.17), READMEs 81.33 -> 81.38 (CI -0.02 to +0.14). The UK Modern Slavery Act
  stays at 194 of 194 headings; the Australian one goes from 59 to 67 of 67, precision 0.509 -> 0.931,
  its deepest level from 9 to 5.
- **`free` sets label levels the same way in every process.** When two kinds of label head the same
  number of sections, which kind became the deeper level depended on the order of a Python set of
  strings, so on Python's hash seed (`PYTHONHASHSEED`): a US CFR part with 17 "§ 165.x" sections and
  17 "Section A:" form headings got one of two outputs from run to run. The tie now goes to the kind
  seen first. On that part, F1 against its answer key is 0.410 either way and level agreement 0.875
  (0.812 with the other kind); one document, so the choice rests on it (research finding F065). Of
  3,060 saved extractions rerun (the multi-genre test and development documents in four `free` modes,
  913; 40 unseen legislation documents; 74 sample-tuning documents; 2,033 READoc held-out documents),
  it is the only output that changes.
- **Free on laws, standards and reports: more text read, fewer false headings, levels from labels.**
  Tested on a new multi-genre set of public documents (RFCs, German, EU and UK legislation, NIST and
  GOV.UK reports, GOV.UK annual reports, arXiv PhD theses; split frozen before any change; research
  findings F042 and F045). On its
  100 held-out documents Free's mean F1 went from 0.710 to 0.739 with the PDFs' bookmarks and from
  0.660 to 0.699 without, up in every genre; heading levels from 0.895 to 0.925 and 0.905 to 0.919.
  READoc held-out: 905 arXiv papers 60.10 to 60.57 (95% CI +0.25 to +0.70; 25 papers worse, 7 of
  them by more than 5 points), 1,124 READMEs 81.44 to 81.46.
  - The extractor (version 6, so saved extractions are redone) reads text drawn inside a form that
    covers the page, which printed UK Acts of 2011-2016 use for every page (they came out with no
    text: "needs OCR"), and CID fonts whose encoding is a CMap embedded in the PDF (Official Journal
    of the EU body text came out as symbols). Both change the text of the PDFs concerned, in every
    mode.
  - A table of contents whose title is on its first page only is followed onto the next pages, and
    the same line at the same height on three pages in a row (a running header that changes with
    each part, a table's repeated header row) is furniture. Both apply in every mode.
  - Free: cells of table rows ("Total", "£ million") are no longer headings; a bare label on its own
    line ("CHAPITRE I", "Article premier", "T e i l 1", now also German and French label words) is
    joined with the bold, larger or capitalised title under it; a bookmark glued to its number
    ("Teil 1Gemeinsame Bestimmungen") is matched; and when an outline is flat, or typography ranks
    the labels upside down, the labels set the levels (parts above chapters above sections above
    articles, corrected by where the numbering starts again).
    On a two-column page a numbered heading that shares its row with an equation, its number or a
    table in the other column is not a cell, and neither is the abstract's heading.
  - Known cost: with fewer stray numbered lines the outline check now demotes headings that a
    partial outline leaves out on some annual reports.
- **Free no longer trusts an outline that skips most of the document.** The outline check (Free
  only, by default) drops headings a complete-looking PDF outline does not list. A long EU
  regulation bookmarked only at its title and annexes passed as complete, so Free returned 13
  sections and none of its articles. The check now also needs no long run of pages without a
  bookmark (more than half the document and at least 10 pages) holding three or more of the
  headings it would drop. On READoc this changes 6 of 2,262 documents, all with outlines that cover
  a small part of the document: held-out papers 59.97 -> 60.10 (3 changed, each +35 or more),
  held-out READMEs 81.42 -> 81.44 (2 changed: +32.6 and -5.8), development READMEs 79.59 -> 79.70
  (1 changed), development papers and the 29-document public corpus unchanged. Quick check and
  Standard do not run the outline check by default and are unaffected (research finding F036).

### `quick` and `standard`

- **`quick` finds structural headings set small or plain.** A bare division label (Part, Chapter,
  Schedule, Annex, Appendix, Title, Book and their German and French forms) is now a candidate
  with the title line under it, however small or plain it is set; `free` already took it. A short
  reference printed smaller beside a label (a UK Act's "Section 5" next to "SCHEDULE 1") is passed
  over, so a schedule's heading starts at its label in both modes. On held-out legislation, Claude
  Haiku 5.5, 3 runs each (research finding F052): UK Acts heading F1 0.623 -> 0.677 (15 documents,
  +0.054, CI +0.024 to +0.085), with recall of Parts 0.20 -> 0.96, Chapters 0.01 -> 0.96 and
  Schedules 0.03 -> 0.87; EU regulations 0.819 -> 0.875 (11 documents, +0.057, CI +0.027 to
  +0.087), Chapters 0.27 -> 0.85. `free` gains schedule headings on UK Acts (recall 0.83 -> 0.88)
  and is unchanged on five other genres; `quick` is level on the 15 documents of those genres whose
  candidates changed (theses, reports, German laws; no RFC changed).
- **Quick and Standard put back strong headings the model left out (`keep_strong`, on by default).**
  Free's headings with evidence that needs no model (the PDF's bookmarks or printed contents list
  them, their numbering follows the previous numbered heading, or a standard name such as References)
  are compared with the model's answer. With `keep_strong="ask"` (`SECTIONANY_KEEP_STRONG=ask`), the
  ones it left out that the outline lists are put back, and the others are shown to the model once
  more, in one call per document, between the headings it listed before and after; it keeps or rejects
  each with a short reason. `"restore"` puts every one back without a call. Each decision is in
  `tree.usage["kept_strong"]`, and a section put back has the flag `kept_strong`. Claude Haiku 5.5,
  held-out F042 documents (research finding F059): Quick on PDFs with bookmarks, missed headings per
  1,000 206 -> 155 (100 documents, -51, CI -86 to -23; precision -0.011, CI -0.032 to +0.012); without
  bookmarks 200 -> 198 (-1.9, CI -3.4 to -0.7); Standard without bookmarks 219 -> 215 (21 documents, 2
  runs, -3.6, CI -7.0 to -0.9). The extra call cost at most $0.0005 a document on average. Known cost:
  German federal laws bookmark every footnote ("Fußnote"), and those come back as headings (Quick
  precision on them 0.90 -> 0.81). Most misses are lines with no heading signal at all (research
  finding F056), which this step cannot reach. The default is `ask` (`SECTIONANY_KEEP_STRONG=off`
  restores the earlier behaviour), by a rule fixed before the run (research finding F064): on a random
  980 of the 2,033 held-out READoc documents, Claude Haiku 5.5, Quick's heading-tree TEDS 72.56 ->
  74.32 with `ask` (+1.76, CI +1.36 to +2.18; 127 documents better, 9 worse) and missed headings per
  1,000 191.6 -> 174.6; papers +2.21 (CI +1.59 to +2.89), READMEs +1.39 (CI +0.90 to +1.92). The ask
  calls cost $0.0095 in all (35 documents asked). Local mode runs Quick's strategy and asks too.
  Without bookmarks it changes little: on the 300 held-out multi-genre documents (one `quick` run
  each) misses per 1,000 101.1 -> 99.4 (CI -3.4 to -0.6) and precision -0.003 (CI -0.006 to -0.001);
  RFCs lose 0.036 of precision (CI -0.082 to 0.000) to numbered lines their answer keys do not list.
- **`quick` and `standard` number levels as `free` does around the document title.** Asked to set
  the document's own title at level 1, the model often nests every other heading under it, so a UK
  Act's Parts came out at level 2 in `standard` and at level 1 in `free`. When every heading sits below
  the title (flag `doc_title`), they now move up together so the top division is level 1 beside the
  title; their relative depths, the sections and their text do not change. Replayed at $0 on saved
  Claude Haiku 5.5 answers (research finding F065): exact level agreement with the Modern Slavery Act
  2015's reference key 0.361 -> 0.639 (`standard`, fresh run); on the 300 held-out documents, the 29
  `quick` answers it changes go from 0.062 to 0.910 exact agreement with their answer keys (28 better,
  1 worse), with F1 and relative level agreement unchanged; READoc heading-tree TEDS unchanged on the
  38 `standard` and 65 `quick` held-out answers it changes.
- **`quick` reads an amendment-marked section number as printed.** In a revised UK Act an inserted or
  omitted section's number has the amendment note's mark run into it ("[F1111A Enforcement by ...": note
  F11, section 11A; "F5755 Gangmasters Licensing Authority": note F57, section 55). The lines were among
  Quick's candidates, but in a fresh run Claude Haiku 5.5 left all three such sections of the Modern
  Slavery Act 2015 out, and `keep_strong` had no evidence to put them back with (Free gives them no
  number). Quick's candidate row now shows the number that continues the previous section number set in
  the same style ("11A Enforcement by ...", "55 Gangmasters ..."); the section still starts at its
  printed line. Of the Act's 390 candidate rows, the five amendment-marked section headings change; no
  row of any other saved extraction does (2,541 checked). Not yet confirmed with a paid run (research
  finding F065).
- **A downgrade keeps the model you chose.** A `standard` run with `--model claude-haiku-5-5` (or
  `model=`) that was over its per-document cap went to `quick` on Quick's configured model
  (gpt-6-luna), and with no OpenAI key it skipped `quick` and ended in `free`. A model you pass now
  stays with the run: `standard` over the cap goes to `quick` on the same model, and only a mode that
  model cannot run (no price, no key) is skipped (research finding F065).
- **Standard reads a window again when its answer leaves many headings out.** gpt-6-luna sometimes
  stops listing early or skips a run of headings: asked the same thing six times, it once listed
  none of the 83 sections in the first part of a 75-page act, and in 3 of 6 runs left 70 to 100
  headings of a 125-page manual out. When a window's answer leaves at least 10 heading-like lines
  unlisted, and at least 30% of them (rule candidates after its last section, or lines set in the
  style of its own larger headings that it skipped), Standard reads that window once more and keeps
  the answer that lists more of them. Replayed on 60 saved Standard runs of 26 corpus documents, the
  check fired on all 4 runs that had this problem, on none of the 52 runs with heading recall of
  0.80 or more, and on the 2 runs of a manual whose index letters Standard always leaves out.
  In a paid check (gpt-6-luna, 5 new runs per document), the check fired in 3 of 5 runs of the
  manual and each re-read listed the skipped headings: recall 0.955 to 0.965 in all 5 runs, against
  0.32 to 0.955 in the 6 earlier runs; a re-read cost $0.005 to $0.009. It does not catch every miss:
  on the act, runs that skipped some section titles set in bold at body size were not flagged
  (F1 0.74 to 0.90 over 5 runs). At most one extra call per window, only while the per-document
  cap still covers it and the windows after it (it is not in the up-front estimate). Each re-read
  is listed in `tree.usage["coverage_retries"]`; `SECTIONANY_COVERAGE_RETRY=false` turns the check
  off. Standard only: Quick check, and mode `auto` when it escalates, make one review call as before.
  Development documents only (research finding F043).
- **Standard swings less from run to run.** Three more causes of runs that differ on the same input:
  - **Contents lists without page numbers** ("CONTENTS OF ACT") were listed as sections. They are now
    recognised because their entries come back later, in the same order, as headings spread over the
    document, and Standard treats them like a table of contents.
  - **Section titles in bold at body size** were skipped without the coverage check noticing. With
    contents lists left out, it now counts them too; labels repeated through a document
    ("Parameters", "Returns") are not counted.
  - **A cut-off answer** at the model's output limit, whether a window's first read or its coverage
    re-read, used to fail the document. That window is now read as two halves, split at the page
    break nearest its middle. Each split is listed in `tree.usage["window_splits"]`.

  With Claude Haiku 5.5:
  - South Africa's POPIA act: F1 0.68 to 0.89 over 4 runs plus 1 failed, now 0.87 to 0.90 over 5
    runs.
  - The 125-page Requests manual: 4 of 5 runs failed and the fifth found 15% of the known headings;
    now recall 0.955 to 1.00 in all 5 runs.
  - 7 other public documents, 3 runs each: the worst run's F1 averaged 0.635, now 0.710. Two
    documents are better, three the same and two worse by 0.025.

  Development data and one model (research finding F051). A cut-off answer is paid for before the
  split, and splits are not in the up-front estimate.

### Optional collection tuning

- **Optional collection tuning for `standard` (`heading_guidance`, off by default).** A short text on
  what the sections of one type of document look like (`Settings(heading_guidance=...)` or
  `SECTIONANY_HEADING_GUIDANCE`) is appended to the model's instructions on every `standard` call;
  without it the instructions are byte-identical to before, and the cost estimate counts
  its length. `write_guidance` (below) writes it. In pre-registered tests a model read the full text of
  two to five sample documents of one type and wrote a sheet of at most about 1,400 words, and section
  F1 was scored against section keys with the default `keep_strong` (research finding F069): Claude
  Haiku 5.5 with its own sheets +0.081 (95% CI +0.037 to +0.127) on 39 test documents of four types (UK
  Acts, RFCs, theses, GNU manuals), gpt-6-luna with its own sheets +0.028 (CI +0.006 to +0.053) on 40.
  On 12 regulations of six publishers' formats, two test documents each, Claude Haiku 5.5 went from
  0.836 to 0.931 (+0.096, CI +0.008 to +0.204; research finding F075, regulatory review), almost all of
  it numbered provisions printed without titles. A sheet can also hurt: there an EU sheet written from
  samples unlike the test regulation's annex made the model skip numbered annex groups (that group's
  recall -0.084), and in F069's first round gpt-6-luna's own sheets lowered its heading F1 (-0.034, CI
  -0.064 to -0.006, 40 documents). `quick` ignores the guidance (so do `auto`'s quick step and
  `local:<model>`, which run the same strategy) and logs one warning when it is set, and its cost
  estimate no longer counts it: with sheets, Quick check gained nothing and lost real sections. Claude
  Haiku 5.5 with its own sheets was level overall (-0.012, CI -0.046 to +0.020, 40 documents) but lost
  real sections on UK Acts (-0.134, CI -0.214 to -0.059; F069 round 2), and gpt-6-luna was level (21
  documents, -0.022, CI -0.063 to +0.003). Write sheets from samples that represent the documents they will be used on, and
  check them on a few known documents first.
- **`write_guidance(samples)` and `section-anything guidance samples/*.pdf -o sheet.md` write the sheet.**
  A model reads the full text of two to five sample PDFs of one type, in the form `standard` shows its
  model, and writes a sheet of at most about 1,400 words for `heading_guidance`. The prompts are the
  ones measured in research finding F069's round 2 (writer prompt "docs2", byte-identical): they always
  include two rules, that a numbered paragraph or provision is a section even without a title, and that
  index letter groups, running headers and contents entries are not. Samples over about 90,000
  characters per call are read in parts and the partial sheets merged; a sheet over 1,700 words is
  shortened once; headings copied from one sample (found by `free` on the samples) are replaced with
  placeholders. Default model: the `standard` model; works with OpenAI-compatible and Claude models.
  The whole job is estimated before any call and refused when the estimate is over `max_usd`
  (`--max-usd`; default the per-document cap); calls run one at a time and each is checked against
  the cap. Fewer than two samples log a warning. The samples must represent the documents the sheet
  will be used on (research finding F075: an EU sheet written from samples whose annexes were
  templates and tables made the model skip numbered annex groups in another regulation).

### New modes, inputs and outputs

- **Mode `auto`, and a confidence for each Free heading.** Every `free` section now has `confidence`
  (0 to 1): how much of Free's own evidence backs it (the PDF's outline lists it; its style is used
  on several pages and for little else; its number follows the previous one; a standard name; ten
  words or fewer). It is `None` for front matter and in the model modes; nothing else in any mode's
  output changes. Mode `auto` runs `free`, then `quick` only when Free found fewer than three
  headings or their mean confidence is below `auto_threshold` (0.72, `SECTIONANY_AUTO_THRESHOLD`);
  `tree.auto` (and `auto` in `to_dict()`) gives the mode taken, the reason, the confidence and the
  threshold. It needs `quick`'s API key and keeps the per-document cap (over it, Free's result
  stands). The weights and threshold were chosen on development documents only (200 READoc, 21
  public corpus documents; an earlier version was also scored once on the held-out documents
  before the threshold was fixed). On held-out READoc: 905 arXiv papers 68.4 with 28% sent to
  `quick` (`quick` 68.0, `free` 60.1); 1,124 READMEs 81.6 with 3.5% sent (`free` 81.4, `quick` 70.8).
  Other genres are not yet tested on held-out documents (research finding F044). With `docling=`,
  Free runs with Docling's
  hints and auto judges that result (the confidence weights do not use Docling's labels). On a
  Docling document, `section(doc, "auto")`, Docling's own heading levels are not counted as outline
  evidence for its own headings.
- **Possible missed headings.** `tree.possible_misses` (also in `to_dict()` and the command line's
  JSON) lists, best first, the lines with heading evidence that the result does not have as
  headings: page, text, the evidence in words ("its number fills a gap in the headings' numbering",
  "set like other headings", "Docling labels it a heading", ...) and a score from 0 to 1, at most one
  entry per 5 pages (at least 3). The weights were fitted on development documents only; after a
  model mode only stronger evidence is listed. The result itself is unchanged. On held-out documents
  (the F042 test split, 100 documents, and 165 more documents frozen on 3 Nov, with and without
  bookmarks) the list held 1% to 4% of the headings Free missed, at 0.2 to 0.5 wrong entries per 10
  pages, and 8% to 10% with Docling's hints (0.5 to 0.7 wrong entries per 10 pages). Most missed
  headings are set like body text and carry no evidence the list can use (research finding F057).
- **Contents check (opt-in).** With `SECTIONANY_CONTENTS_CHECK='["free","quick","standard"]'` (or
  some of those modes), every entry of the PDF's bookmarks (else its printed table of contents) and
  of contents lists without page numbers that no section covers is looked for in the body near its
  page, by its text or its label and number, and added as a heading flagged `from_contents`; an
  entry that is not found is listed in `possible_misses`, never guessed. Off by default: on the
  held-out documents Free's missed headings per 1,000 went from 152.0 to 151.2 (F042 test, with
  bookmarks) and from 233.9 to 232.1 (the 165 documents, without), with F1 down 0.001, and one PDF
  whose 736 bookmarks list far more than its headings got 283 extra headings. Free already follows a
  usable outline; applied offline to saved Quick check runs it removed 0.6% to 5% of their missed
  headings at level F1.
- **Docling's output as input (opt-in).** `section("report.pdf", docling=doc)` takes Docling's
  layout labels as hints for the PDF's own lines: its section headers and titles become heading
  candidates whatever their style, its page headers and footers are treated as running headers and
  footers, and in `free` mode styled lines it labels as body text are not taken as headings. A bare
  label and the title line under it ("Article 3" / "Subject matter") stay one heading even when
  Docling gives each its own item, as it often does in EU regulations. The PDF's fonts, bookmarks
  and printed table of contents still count. `section(doc)` sections a
  `DoclingDocument` itself, for scanned PDFs or any format Docling reads: its text items become the
  lines, and heading levels come from Docling's levels or the heights of the heading boxes. Both
  take the `DoclingDocument` object, its JSON as a dict or a saved `.json` file, and neither needs
  docling-core. Hints from another PDF are refused with `ConfigError`. On the command line:
  `--docling FILE.json` for hints, or a Docling `.json` file in place of the PDF. Not in
  `section_many`, folder mode or the MCP server yet. The hints were designed on development documents
  (research finding F041). Heading F1 on 99 of the 100 held-out multi-genre test documents, with
  bookmarks (research findings F046 and F054): `free` with Docling's hints 0.800, `free` alone 0.741,
  Docling's own headings 0.750.
- **Many PDFs with a total budget.** `section_many(pdfs, mode, max_usd_total=...)` (and
  `asection_many`) sections PDFs one at a time and yields a `DocumentResult` for each: path, tree or
  error, cost, and the cap it ran with. Each PDF's cap is the smaller of the per-document cap and
  what is left of the total, so paid runs are downgraded (or refused with `over_budget="fail"`) as
  the total runs out; spending on PDFs that then failed counts too. Errors are recorded and the run
  goes on (`on_error="raise"` stops at the first); configuration errors are always raised, before any
  PDF is read. On the command line, a folder or several PDFs write one output per PDF into
  `-o DIR`, with `--recursive`, `--skip-existing` (resume a stopped run) and `--max-usd-total`, one
  line per PDF and a total on stderr. Folder mode exits 4 when one or more PDFs failed, 0 when all
  were done or skipped. A single file works as before.
- **Use Docling's or Unstructured's chunkers on our headings.** `tree.to_unstructured_elements()`
  returns Unstructured's element dicts (a `Title` per heading with `category_depth` and
  `parent_id`, a `NarrativeText` per body paragraph, page numbers and boxes) for its
  `chunk_by_title`; it needs no new dependency. `tree.to_docling_document()` returns a Docling
  `DoclingDocument` (`TitleItem`, `SectionHeaderItem` at each level, text items under their
  heading, page provenance) for its `HybridChunker`; it needs the new `docling` extra
  (`pip install "section-anything[docling]"`, docling-core 2.x). Tests run both chunkers on the
  exports: every chunk starts at one of our headings (Unstructured) or carries our heading path
  (Docling).
- **PDFs as bytes.** `section`, `asection` and `extract_pdf` also take the PDF itself as `bytes`,
  `bytearray`, `memoryview` or a binary file-like object (an open file, `io.BytesIO`), for data
  platforms and serverless functions that hand over bytes, not paths. The size cap is checked before
  anything is written to disk, and data without a `%PDF-` header is refused with `PdfError`. The bytes
  then go to a private temporary file, removed afterwards, so the other limits and the extraction
  worker apply unchanged. A file object is read once and left open. `section_anything.PdfInput` types
  the accepted inputs.

## 0.1.6 (2026-10-31)

- **The same PDF now gives the same text every time.** pdfminer's layout analysis breaks ties
  between equally distant text boxes (table cells, for example) by `id()`, a memory address, so
  such lines could come out in a different order in each process: one arXiv paper gave 3 different
  texts in 6 extractions. Extraction now breaks those ties by the boxes' order (a copy of pdfminer's
  `group_textboxes` with that one change, used for our pages only; pdfminer itself is not patched).
  On the 200 READoc development documents, 25 (22 papers, 3 READMEs) now extract to a different line
  order than before: the same lines with the same total length, 2 to 45 of them moved. `free` finds
  the same headings on all 25; `quick`'s candidate lines are unchanged on 21. No held-out score was
  re-measured. `EXTRACTOR_VERSION` and `TEXT_COMPATIBLE_SINCE` are now 5: character offsets saved
  from earlier versions may not match the new text for such documents.
- **Every section has `parent` and `heading_path`.** `parent` is the index of the nearest enclosing
  section (or `None`); `heading_path` lists the headings from the outermost enclosing section down to
  this one (`["1 Introduction", "1.1 Scope"]`). The document title and front matter are outside the
  hierarchy, as in the LangChain and LlamaIndex loaders. They are in `tree.sections`, `to_dict()`,
  `to_json()` and the command line's JSON.
- **Section text in the JSON:** `to_dict(text=True)`, `to_json(text=True)` and
  `section-anything paper.pdf --format json --body` add each section's `text`, exactly
  `tree.text[start:end]`.
- **Typed output:** `section_anything.Section` and `TreeDict` (TypedDicts) describe the sections and
  `to_dict()`; `SectionTree.json_schema()` gives the JSON Schema of the JSON output, for tool
  definitions and validation. New dependency: `typing-extensions>=4.6` (already installed with
  pydantic).

- **MCP server:** `pip install "section-anything[mcp]"` adds `section-anything-mcp` (stdio, `mcp>=2.3,<3`)
  with three read-only tools: `section_pdf` (the heading tree), `read_sections` (chosen sections'
  text, reflowed) and `estimate_cost`. Free mode by default; paid modes use the server's API keys and
  are capped per document by `--max-usd` (a call can lower it, not raise it); `--root` limits the
  folders it may read.
- **Safety limits say how to raise them.** Every limit's error (pages, file size, text size,
  extraction time, the worker's memory, the per-document cost cap) now says it is a safety limit and
  gives the command-line flag, Python setting and environment variable that raise it, set to a value
  that would fit this PDF (the page count, the file size, an estimate from the pages read so far), for
  example `PDF has 5000 pages; the limit is 500 (a safety limit; to allow more, use --max-pages 5000,
  max_pages=5000 in Python, or SECTIONANY_MAX_PAGES=5000)`. The MCP server adds that its limits are set
  in its environment.
- A folder given as the PDF is refused with a `PdfError` instead of a pypdfium2 traceback.
- **Agent skill:** `skills/section-anything/SKILL.md` teaches an agent the command-line workflow
  (outline first, then only the sections it needs, and when a paid mode is worth asking for).

## 0.1.5 (2026-10-28)

- **`free`: back matter and appendices sit beside the numbered sections** (the cause left open in
  0.1.2). Without a usable PDF outline, `free` gave numbered headings their numbering depth as
  level and unnumbered ones the rank of their font style, where the paper title takes the top
  rank. References, Acknowledgements, Appendix and appendix sections lettered without a dot ("A
  Broader Impact") therefore came out one level below "1 Introduction", and "A.1" subsections one
  level below "2.1". A style that two or more numbered headings share, on two or more pages, now
  takes their numbering depth, and the other styles fit in around it by size, as they already did
  around an outline. Without such a style holding top-level numbers (1, 2, 3), the levels are the
  style ranks as before, so documents without numbered headings are unchanged. Pre-registered
  held-out test, READoc heading-tree TEDS, `free` 0.1.4 vs this change, paired (95% bootstrap CI):
  905 arXiv papers 57.9 -> 60.0, +2.05 (CI +1.70 to +2.42; 136 better, 765 the same, 4 worse at
  +-0.5 points); 1,124 GitHub READMEs 81.4 -> 81.4, +0.00 (one README changed). `quick` and
  `standard` are unchanged: they do not use `free`'s levels and their prompts are byte-identical. A
  run downgraded to `free` gets the same change.

## 0.1.4 (2026-10-28)

- **Claude models on Anthropic's own API**, as a provider next to OpenAI: `pip install
  "section-anything[anthropic]"` (`anthropic>=2.0,<3`), then `ANTHROPIC_API_KEY` and a Claude
  model, for example `SECTIONANY_STANDARD_MODEL=claude-haiku-5-5` or `model="claude-haiku-5-5"`.
  Requests stream through `messages.stream` with the JSON schema in `output_config.format` and
  `output_config.effort="medium"` (at `"low"`, Claude Haiku 5.5 skipped thinking and returned one
  section where there were 21); refusals and answers cut off at `max_tokens` are retried once and
  counted against the cost cap. The defaults are unchanged (`gpt-6-luna` for `quick` and
  `standard`), and OpenAI requests are sent exactly as before. `standard` on development documents
  only (98 READoc papers and 100 READMEs, same code): `claude-haiku-5-5` tied `gpt-6-luna` (papers
  -0.2, 95% CI -3.2 to +2.4; READMEs +0.0, CI -3.8 to +4.0) at about 3 times the cost;
  `claude-sonnet-5-5` scored lower (papers -4.5, CI -7.8 to -1.7; READMEs -8.4, CI -14.0 to -3.4)
  at about 26 times the cost. Not confirmed on held-out documents; `quick`, Opus and Fable were
  not tested.
- **Provider selection**: `SECTIONANY_PROVIDER` / `provider=` / `--provider` (`openai` or
  `anthropic`); unset, `claude-*` model ids go to Anthropic and all others to OpenAI-compatible
  endpoints. A `claude-*` model served by an OpenAI-compatible gateway now needs
  `SECTIONANY_PROVIDER=openai`.
- **Keys never cross providers**: for Claude models the key is `api_key=`, then
  `SECTIONANY_API_KEY`, then `ANTHROPIC_API_KEY` (only while requests go to Anthropic's own
  endpoint). `OPENAI_API_KEY` is never sent to Anthropic, nor `ANTHROPIC_API_KEY` to OpenAI, and a
  key that is plainly the other provider's is refused before anything is sent.
  `SECTIONANY_BASE_URL` works for both, so a gateway or local relay can sit in front of either.
- **Prices**: `claude-haiku-5-5` ($0.10 / $0.50 per 1M tokens; $0.50 / $2.50 for prompts over
  100,000 tokens), `claude-sonnet-5-5` ($2 / $10), `claude-opus-5-5` ($4 / $20) and
  `claude-fable-5-1` ($10 / $50), with cache-read and cache-write prices. `Price` gains optional
  `cache_write`, `cache_write_1h`, `long_prompt_tokens` and `long_prompt`.
- A downgrade (standard -> quick -> free) skips a mode whose model has no key configured, for
  example a Claude `standard` with no OpenAI key for `quick`.
- `lightrag-section-anything` 0.1.1: `ANTHROPIC_API_KEY` also makes the `quick` and `standard`
  engines ready; it now needs `section-anything>=0.1.4`.
- **Up-front estimate for Claude models**: the cost estimate checked against `max_usd` before a
  run now counts Claude prompts at 1.5 characters per token (OpenAI models: 3.6, unchanged) and adds
  an allowance for thinking at the effort sent (half the prompt's tokens at `"medium"`, capped at each
  call's 32,000-token output limit). Before, a Claude estimate could be about half the real cost, so
  the per-document cap and the downgrade could let an over-budget Claude run start.

## 0.1.3 (2026-10-27)

- **`standard` now defaults to `gpt-6-luna`** (was `gpt-6.1-sol`). Every published `standard`
  score (held-out READoc: 70.0 on 905 arXiv papers, 75.5 on 1,124 GitHub READMEs) and its cost
  (about $0.16 per 1,000 pages) was measured on `gpt-6-luna`, so the default now matches them.
  `gpt-6.1-sol` (about $2.90 per 1,000 pages, roughly 18 times the cost) is still priced and can be
  chosen with `SECTIONANY_STANDARD_MODEL=gpt-6.1-sol`, `model="gpt-6.1-sol"` or `--model
  gpt-6.1-sol`. On development documents only (98 READoc papers and 100 READMEs, same code) it scored
  5.8 points higher on READMEs (95% CI +2.1 to +9.6) and 0.9 higher on papers (CI -0.3 to +2.1,
  not significant); this is not confirmed on held-out documents. `quick` (`gpt-6-luna`) and `free` are unchanged.
- The command line's `--model` help names the default models.

## 0.1.2 (2026-10-26)

- **Section numbers split off their titles are kept.** The PDF extractor (pdfminer) splits a line
  where a space is wider than twice the letters beside it, which happens after a section number
  when the title starts with a narrow letter: "1" | "Introduction". The bare "1" looked like a page
  number and was dropped, so the heading lost its number and, in `free`, its level ("###
  Introduction" next to "## 2 Related Work"). Such a number (same baseline, size and weight as the
  title right after it) is now joined to its title in `free` and `quick`, also when a bookmark
  names only the title. Pre-registered held-out test on 905 READoc arXiv papers: `free` +0.7 (95%
  CI +0.5 to +1.0); `quick` +1.7 (95% CI +1.2 to +2.3) on the 291 papers it changes, +0.5 (95% CI
  +0.4 to +0.8) on all; GitHub READMEs unchanged. Held-out scores are now `free` 57.9 (was 57.2) and
  `quick` 68.0 (was 67.4). `standard` is unchanged.
- Not fixed: in `free`, unnumbered headings that share the section style (References, appendices
  lettered without a dot) can still come out one level below the numbered sections when the paper
  title takes the largest style. This is a separate cause.

## 0.1.1 (2026-10-26)

- **Abstract headings are found.** Journals often set "Abstract" bold but smaller than body text,
  or run it into the abstract's first line ("Abstract—We study…", "Abstract. Let…"), so the rules
  never offered it as a heading. On pages 1-2 it is now a candidate whatever its size, in `free`
  and `quick`; `free` gives it the level of the section that follows. Pre-registered held-out test
  on 905 READoc arXiv papers: `free` +2.4 (95% CI +2.0 to +2.7), `quick` +3.7 (95% CI +3.3 to
  +4.1); GitHub READMEs unchanged (-0.02). Held-out scores are now `free` 57.2 (was 54.8) and
  `quick` 67.4 (was 63.9). `standard` does not use the candidates and is unchanged.
- Docs: a Providers section in the package README (tested and untested endpoints, requirements,
  setup).
- Release workflow: `pypa/gh-action-pypi-publish` v1.13.0.

## 0.1.0 (2026-10-25)

- First release on PyPI: `pip install section-anything`. Modes `free`, `quick`, `standard` and
  `local:<model>`, a command line, Markdown and JSON output, and a hard cost cap on every paid run.
- `free` drops headings that a complete-looking PDF outline does not list (the outline check, on by
  default for `free`).
