# Known limits

Every known limit of Section Anything, in one place. Each was found in the tests of a release and is described in
more detail in that release's entry of the [changelog](../CHANGELOG.md). None of them is promised to be fixed;
the [Stability](STABILITY.md) page says what the 1.x releases promise.

## What is read

- **The PDF's text layer only.** A scanned PDF needs OCR first, or Docling's output of it as the input.
- **Tables, figures and equations are not structured.** Their text stays in the section text. Only the tables of a
  Docling document passed as the input come out as Markdown tables, with the limits given under
  [Docling input](#docling-input).
- **Lines at the top and bottom edge of a page are page furniture.** In a PDF, any line of body size or smaller
  whose box reaches into the top or bottom 6% of its page is left out when sections are found, bold or not, so
  `free` does not take it for a heading (a body-size heading there is lost). It is also left out of the section
  text, the Markdown body and the chunks, unless the document's text column reaches that edge: one body line pitch
  from the body text next to it, at a height such lines reach on at least three pages, with text that sits in that
  band on no other page. A body line at the edge of a short document (fewer than three such pages), or one whose
  text also sits at that edge on another page, is still left out. It stays in the full text, `tree.text`. For a Docling document with pages, the section text and chunks leave such a
  line out only when it lies wholly inside that band or holds nothing but a page number in Roman numerals.
- **Lines of figures in a PDF can be taken for page numbers, and the other way round.** Sections are found without a
  line that holds only digits, dots, dashes or bars. The section text, the Markdown body and the chunks keep a line of
  figures (a digit and no letter, or one to three dashes alone) that stands further than 18% of the page's height from
  the top and the bottom edge, or beside two or more other lines of figures. The limits were set on development
  documents. In one test on 53 new public PDFs (51 measured, December 2026), 61,418 of the 62,923 words that 0.1.28 left
  out of marked table areas came back (97.6%), with 5 of 3,027 page numbers and none of 6,102 margin line numbers.
  - Still left out of the text (`tree.text` has them): in the outer 18% of the page, the figures of a table row that has
    only one or two such lines; in the outer 6%, all figures of body size or smaller; a row's name or a table's header
    word that repeats at the same height from page to page, and a row read as one line of words and figures that repeats
    in the same way; dots or bars alone (".." for an empty cell); a number that goes up by one with the pages at one
    place on three pages in a row, which loses cells of tables too (at least 63 of the 88 lines it takes in 242
    development PDFs); and the figures of a page of 50 lines or more of which over 80% are one character long, as the
    reader gives text set sideways.
  - In the text although they are no table: line numbers of code listings, figures of charts, parts of formulas, footnote
    marks on a line of their own, page numbers in contents lists; a page number further in than 18% that does not stand
    at one place on three pages in a row (left and right in turn on facing pages, say); between 6% and 18% from the edge,
    the parts of a running foot that holds three or more figures side by side and no letters (a date, a page number and a
    version, say), but for a number that goes up with the pages; and loose digits of text set sideways on a page with
    fewer lines than 50, or with a fifth or more of its lines longer than one character.
  - A document is read as one with line numbers in its margin when on at least three pages, and on 30% of the pages, ten
    or more numbers stand in one column at one place and go up by one, or five or more go up by five, with no other text
    on their side of the page. Then two kinds of numbers stay out on every page: each such run, wherever it stands; and,
    at the place of any such run, the longest series of numbers that go up down the page, also when it is short or has
    gaps, of those with no other text further out in their row.
  - So line numbers are still in the text, often in the middle of a sentence: in a draft with line numbers on fewer than
    three pages or on under 30% of its pages; where gaps, or numbers that the reader joins to their text line, leave no
    such run on enough pages; where they stand between two columns of text; and, when the numbering starts again inside a
    page, those of a run of fewer than ten beside a longer series. A number joined to its text line, or given right
    before the words of its line, was in the text before and still is.
  - And in such a document some numbers are lost that are no line numbers: a column of a table, or the numbers of a list,
    that counts in the same way, also at a place of its own; and the numbers of a table that stand at the place of the
    line numbers and fit the series.
- **At most 5,000 bookmarks** are read from one PDF. A longer outline is cut there, with a logged warning and a
  note in `tree.warnings`; sections on the pages after the cut can be missing.
- **Text printed sideways in a PDF comes out as single letters.** On an upright page, a table or a page of text turned
  by 90 degrees gives one letter per line: its words cannot be found, and some of the letters can be missing from the
  section bodies and the chunks. A page stored with `/Rotate` that shows its text upright is read normally. Text set from
  top to bottom, one letter under the other, comes out as single letters too. `tree.warnings` names a page only from 150
  such letters and digits on, counted in runs of four or more lines of one character. No warning does not mean that a
  document has no sideways text.
  - Not named: pages with little turned text, for example a form with short labels in boxes, or charts where only the axis
    labels or numbers are turned (a number of three digits makes a run of three lines, which does not count). A page of
    charts is named when its turned labels hold 150 or more in such runs. Text turned by another angle is, as a rule, not
    named.
  - Not named: letters set from top to bottom when the step from the foot of one to the foot of the next is one and a half
    times the letter's width or more. For Latin letters, which are narrow, it usually is.
  - Counted short: turned text in which many signs come out as two characters, such as an "fi" printed as one sign, or a
    letter and its accent given as two. Only lines of a single character count, and such a sign ends the run. A page
    of such text can be missed.
  - Dots, dashes, brackets and other signs do not count when the PDF gives them as signs, so a dotted rule down the page or
    a tall bracket built from pieces does not have its page named. The signs of a symbol font that the PDF gives as letters
    or digits (a check box given as "o") do count.
  - Named by mistake: a page of upright tables with 150 or more cells of one letter or digit, when the rows are less than
    one and a half times the character's width apart. Most Latin letters and digits are too narrow for this at usual row
    heights; a wide capital such as "M" is not. Chinese, Japanese and Korean characters and full-width digits are as wide
    as they are high, so tables with one of them in a cell can be named at usual row heights. The count cannot tell them
    from text set from top to bottom.
  - How well the warning finds pages with sideways text: In one test on 100 new public PDFs (30 Dec 2026, against
    0.1.30) it named no page wrongly (0 of 416 named pages) and named 380 of 387 such pages (110 of 117 without one
    270-page timetable); 2 of the 32 documents with such pages got no warning, which failed the test's bar (30 of
    32; 95 in 100 needed). Not tested in it on real documents: scans, pages set from top to bottom, running text
    printed sideways, and dotted rules made of full stops.
- **Turned pages and unusual page boxes in a PDF.** On a page turned by `/Rotate`, a bookmark can land on the wrong one
  of several equal lines. When a page's box (`/MediaBox`) is written from another corner than its lower left one
  (`[612 792 0 0]`), the stored positions are wrong, lines can come in another order and section text can be missing.
  When a page's whole text is drawn inside a form whose own box starts far below zero, or far to the left of it, the
  page comes out empty. When the boxes of a document's pages start at different heights, and one of these has more than two
  decimals (30.7187), a repeated line that stands at the same place of its pages can, rarely, stay in the text.
- **Page labels.** The PDF's own table is taken as it is, also when it only counts 1, 2, 3 and the pages print something else. A
  label over 100 characters is left out, and so are control characters, line breaks and tabs inside a label. A PDF without
  a table, or with one that gives only empty labels, has no labels. A label tree that is damaged so that it holds itself or
  is thousands of levels deep gives none.
- **A saved extraction of 0.1.31 or earlier** has no page labels, also when the PDF has a table, and does not say that they are
  missing: `page_labels` is then empty. Extract the PDF again for its labels.

## Sections found by `free` (PDFs)

- **A PDF in which no heading is found gives no sections**: no chunks and empty Markdown. `tree.warnings` says so,
  and its text is still in `tree.text`.
- **Bookmarks or a printed contents list give the best results.** Without them `free` is weaker than `quick` on
  papers.
- **Headings the bookmarks do not list are dropped** when the bookmarks look complete, and their text joins the
  section before. This removes mostly bylines and table lines, but also real headings: a paper's title when the
  bookmarks start at "Introduction", bold run-in paragraph headings, headings of note boxes. Bookmarks that stop at
  the top levels lose real deeper headings (about 6% of READMEs lose more than 5 points of heading-tree score).
  `SECTIONANY_DEMOTE_UNLISTED_HEADINGS='[]'` turns this off.
- **A heading directly above a bookmarked heading can be lost**, taken as that heading's first line (one in each of
  three hand reads of 40 long PDFs). The last one found is not repaired: an unnumbered part heading alone on its
  page whose bookmark points to another page.
- **A very short or repeated bookmark title can add a false section** where it lands on a line of running text (5
  false sections in 4 of 40 long PDFs read by hand, four of them this way).
- **Titles follow the bookmarks.** Where a bookmark is matched, the title is spelled as in the bookmark, which can
  differ from the page; an outline that nests a chapter wrongly is followed.
- **Some real headings are still lost.** The aim of losing none was not met: in each of four hand-read rounds of
  long PDFs with bookmarks, at least one real heading was lost. Check the top-level headings where a missing part or
  chapter would matter.
- **Levels can follow a misread number.** Bold list items such as "3. Words: ..." can be read as top-level numbered
  sections (seen in one textbook).
- **Headings found by their numbering** can sit one level too high (papers where no title is found, and
  one long book). A running head printed once over a paragraph can still be taken for a numbered heading, and a
  real heading whose title repeats elsewhere is not added.
- **Parents can be wrong.** Some sections stay under the wrong parent (7 of 108 parent changes on unseen PDFs in the
  0.1.21 tests): a line that is not a real section (a chapter running head, the title half of a heading printed
  apart from its number), back matter or a chapter opener set inside the previous chapter, an unnumbered paragraph
  heading at the level of a numbered subsection. When a chapter heading prints its label apart from its title
  ("CHAPTER 7" over the title), the running head that joins them is not always removed. In a document without
  section numbers a chapter can be put inside an earlier section (seen on a made-up document), and a line placed
  under a repeated section can sit one level too deep (not seen in tests).
- **Levels where two kinds of label tie** go to the kind printed first: a last heading without a label ("Notes") set in
  the type of as many Parts as Chapters takes the level of the first of the two, and of two kinds that both have a third
  under them the first normally goes on top. The level is the same in every run, but it can be the wrong one (seen
  on made-up documents only).
- **Captions with an unknown first word are sections.** "Figure 1:" and "Table 2.3" are recognised; "Diagram 1:"
  and "Photo 2:" are not.
- **A running header that opens the next page makes `page_end` one page too far** for the section that ended at the
  page break: its text runs to the next heading, so the header line lies inside it.
- **Section numbers keep the printed separator dot** ("2.1.").
- **Chunk pages follow the text.** A running head left in a chunk's text can make its `text_page_end` name a page
  that holds only that line.

## Time

These grow with the square of a count. At the default page limit (500) each stays under a second.

- Many sections that share a title: 2.99 s at 2,000 made-up pages with one same-title section on each.
- Many pages that start with a numbered heading line: 4.39 s at 3,200 made-up pages.
- For a Docling document without pages, when `demote_unlisted_headings` includes `quick` or `standard` (not the
  default): the outline check compares every heading with every section.

## The model modes: `quick`, `standard`, `auto` and `local`

- **Text goes to the provider** you configure.
- **The same request can give different sections from run to run.** `quick`, `standard`, and `auto` when it sends
  a document to `quick`, depend on a model's answer, and a model can answer the same request differently from one send to the next.
  This is how such models normally work, and the library does not remove it: it sends no `temperature` setting to
  cloud models, and Claude Haiku 5.5 does not accept one. Measured in December 2026 on Claude Haiku 5.5 only, in
  `quick`:
  - One document, the same request sent 10 times unchanged: 16, 17, 20, 33, 34, 35, 35, 35, 35 and 37
    sections. In 3 of the 10 answers a group of 17 real headings was left out whole.
  - 20 documents used in development, 6 answers each: two answers for the same document differed on about 6.2
    section start lines on average. On 3 of the 20 all six answers were the same; on one manual the count ranged
    from 56 to 164 sections.
  - Asking three times and keeping a heading that at least two of the answers keep cut that difference to about
    3.7 lines on the same 20 documents, but did not raise section F1 against their answer keys (0.855 for one
    answer; +0.0025 with the vote, 95% interval -0.0040 to +0.0102) and cost three times as much, so the library
    does not do it.

  Other models were not measured. Differences between runs are expected: before concluding that a release changed
  a document's sections, compare several runs of each. `free` calls no model and gives the same sections every time
  for the same file, release, Python version and installed packages; use it when a repeatable result is needed.
- **Little tested with a real model on recent releases.** 1.0.0 comes without a new test of the model modes. The
  published `quick` and `standard` scores with the default model, `gpt-6-luna`, date from 0.1.11, and `auto` was last
  scored with 0.1.18 on Claude Haiku 5.5. Later releases changed `free`, and `quick`, `standard` and `auto` also
  change where they use `free`'s result (`keep_strong`, `auto`'s choice). The test of 0.1.31 (`quick` and
  `standard`, 150 arXiv papers, Claude Haiku 5.5) measured only what its change to a paper's title does.
- **`bookmark_levels` (off by default) can set wrong levels when it is turned on.** Where the model lists a chapter's
  label and its title as two headings, the title can move up beside its label, with the headings under it. A heading
  that no bookmark names takes the move of the named heading before it, also when that one is deeper. Bookmarks that
  are all at one level put every heading they name at level 1, unless their own labels ("Part", "Chapter") or numbers
  show the levels.
- **`local`** uses Ollama's OpenAI-compatible endpoint, whose default context is small (4k tokens on most laptops)
  and truncates silently; give the model a larger context for long documents. Quality with local models has not
  been measured.
- **A small cost cap can cut an answer short.** Each prompt is counted at its largest size, so less of the cap is
  left for the answer. At caps far below the default this can cut an answer that used to fit (1 of 89 runs in a
  replay at $0.05); none at the default $0.50.
- **Claude's token-count request falls back silently** to the byte count when the endpoint turns it away. Its
  match with the billed count was last checked in October 2026 (402 of 402 calls).
- **Cancelled calls may be billed but are not counted** in `cost_usd` (a failed window with `parallel_windows`, a
  stopped batch, a failed guidance writer); a cheaper mode that the run then falls back to works out its room from
  that lower figure. The cap is a limit on what this library sends, not a spending limit on your provider account.
- **`parallel_windows`** was measured on one model and 14 development documents of 3 to 7 windows. Later windows
  see only window 1's sections, so a kind of heading first met after window 1 can get a different level.
- **`model_call` (your own function for the model calls)** has not been measured with any model. A function that returns no
  token counts gets an estimated cost, usually far too high, so a long document can reach the cap early and step down to
  a cheaper mode. Its calls cannot be stopped: one that is given up or cancelled goes on in its thread, and is counted at
  the most it could cost ([Your own model call](MODEL-CALL.md)).
- **`auto` on a Docling document without pages** calls the model more often: `free`'s confidence is lower without
  pages. Not measured.

## Several PDFs or processes at once

- **`workers` in `section_many`:** results are the same as one at a time unless a call nears its time limit while
  another document's rule work runs; the call can then be cut and sent again (possibly billed) or fail.
- **`page_workers`:** on Linux each worker gets the memory limit on its own, so four can use four times it. The
  workers share the time limit, and the rare fall-back to one worker can take up to about twice `extract_timeout`.
  A PDF broken in two ways can report a different error type with four workers than with one. The limit of 4
  worker processes is per `section_many` call, not per Python process. Measured on macOS only.

## Cross-references and lookup

- **Cross-references:** English wording only, measured on RFCs and GNU manuals only. References by title alone, to
  the next or previous section, and to tables, figures and equations are not read. `tree.references()` reads the
  text as 0.1.18 did: for a Docling document it misses references in paragraphs near the page edges, and with
  `separate_footnotes` a reference inside a note still counts for its section.
- **Lookup:** when the tree stores another heading under the cited number, or has put a heading under the wrong
  parent (so that its number reads as the cited one), the lookup cannot tell. `strict` is off
  by default, so a missing section can be answered by its parent (`is_named_section` says which).

## Docling input

- **`separate_footnotes` (experimental):** only Docling's `footnote` labels count, so notes Docling did not label
  stay in the text and text it wrongly labels is moved out. It does nothing for a PDF input. Notes are not printed
  in Markdown and are left out of the exports. One Docling version was checked, and the bar for joining sentences
  over page breaks was not met (57 of 61). On the command line, a folder is searched for PDFs only: name Docling
  JSON files one by one.
- **Tables of a Docling document**, with pages or without, as the section bodies, the Markdown body, the chunks and
  the exports give them:
  - The first row with text is printed as the header row, also when Docling marks none. So is the first row of each
    part of a table that goes on over pages, when Docling stores the part on each page as a table of its own, and the
    first row after a section that starts inside a table.
  - A cell over several columns or rows is printed once, in the first column and row it covers; the others are empty.
    A row without text is left out.
  - A backslash right before a bar in a cell is printed twice, as Markdown asks outside code. In a cell with code in
    backticks (`` `p\|q` ``), a Markdown reader shows both backslashes.
  - A table stays words, not a Markdown table, when it has one column or only one row with text; when more than 50 of
    its columns have text; and when a cell's text stands in blocks of its own (paragraphs, a heading, another table, text
    beside a picture), as in a table used for layout: those blocks are read after the words of the cell's row, or with
    pages after the table. A table wider than 50 columns is printed without its columns that have no text.
  - Also words, with a line in `tree.warnings`: a table with a cell that has no usable row or column number (JSON that
    was edited by hand), and every table when their bars would take the document over its limit on characters of
    text (`section(max_chars=...)`, 5,000,000 unless set).
  - With pages, every table that stays words, for any of these reasons, loses its rows of numbers alone (digits, full
    stops and dashes; "1,200" stays), as page numbers are left out, and a header row that repeats at the same height
    from page to page. `tree.text` has them.
  - With pages, a running head or foot that Docling stores as a table is left out of the text, as other running heads
    are, when the rules for page furniture leave out each of its rows, read as a line, and three or more pages show
    that it is one, in one of two ways. (1) The middle of the table lies in the margin (the outer 14% of the page's
    height, at the head or the foot), and each row, bare figures and page numbers aside, stands in that margin on
    three or more pages with the same words, whatever its numbers. (2) The table is the first or the last text on its
    page, other page furniture aside, in that margin, and each row stands there on three or more pages with the same
    numbers or with one that goes up with the pages, or holds just the words of a heading, such as the current
    chapter's name. When the only number that goes up is the page's own, counted from the first page of the file, such
    a table can stand further in, its middle up to a sixth of the page's longer side from the edge. A table of bare
    figures is one only when a figure goes up like that. A table that lies wholly in the top or bottom 6% of its page
    is left out in any case.
  - Any other running head or foot set as a table stays in the text of every page, as a table: one further in without
    the page's own number, or one with a row whose words change in another way (a page number in Roman numerals beside
    a word, the name of a chapter of one page, a chapter's name with the page number beside it in chapters of one or
    two pages).
  - So two kinds of small tables of data are left out as running heads or feet, on three or more pages. (1) One in that
    margin with the same words on each page, whatever its numbers. (2) One that is the first or the last text on its page
    and the same on each page but for one number that goes up with the pages, such as a record on each page with its
    running number. In that margin it can be any such number. When it is the page's own, its place in the file, the table is
    left out further in too, with nothing else at the page's edge: its middle can lie up to a sixth of the page's longer side
    from the edge. That is 17% of the page's height on an upright page, 22% on a 4:3 slide, 24% on an A4 landscape page,
    30% on a 16:9 slide and 50% on a page three times as wide as it is high. As only the middle counts, a tall table of
    this kind can reach past the middle of a wide slide.
  - A table of kind (2) is the first or the last text on its page also when lines stand before or after it that the rules
    for page furniture know by their words or numbers (a line that only its place in the outer 6% leaves out counts as
    text). The rows of another table are such lines when they are bare figures or the same on every page: that table
    can be printed while one of kind (2) right under it, or over it at the foot of the page, is left out.
  - A running head or a page number that Docling puts inside a larger table is printed with that table.
  - Chunks: a table longer than the `max_chars` of `chunks()`, less `overlap_chars`, is cut between its rows. A row over
    that limit is cut at the end of a sentence, and a sentence over it at the end of a cell or at a space (anywhere, as
    a last resort). When the header row and the rule line do not fit in one chunk, the rule line is left out.
  - The later chunks of such a table start with its header (`repeat_table_header`, on by default) only when Docling marks
    the table's first row as a header; the rows it marks from there on without a gap are repeated together. Docling
    sometimes marks a first row that names no column: the first line of a contents list or an index set as a table, a
    form's top rows, a row of data. Such a row is repeated all the same. A title is not repeated when it is the only text
    of its row and stands in one cell over two or more columns, unless another marked row holds more than such a title. A
    single column name that stands over several columns is taken for a title.
  - Nothing is repeated when Docling marks no row or every row, for a header longer than a third of that limit, for the
    part of a table on a later page that Docling stores as a table of its own without a marked row, or for the rest of a
    table in which a section starts. A row that fits only without the header is cut. The rest of a row that is cut starts
    where the cut is, so its cells do not stand under their own column names. A repeated tail of rows (`overlap_chars`)
    before the text after the table has no header.
  - With `lead_in=True`, rows are not read as list items: a chunk that starts at a row "(b)" does not get the line that
    introduces the rows, and the last cell of a table introduces no list after it. A list inside a cell is read as one: a
    chunk that starts at its "(b)" gets the words that introduce it in the same row, "Do this in order:". When nothing
    there does, it gets none; the words of another cell of the row, which introduce another list, can still be taken.
  - Without pages, a cell whose block in the JSON holds a picture, a heading or another table is read from that block:
    words that stand only in the cell's own text are lost.
  - `tree.text`, `to_dict(text=True)` and a saved extraction hold the words of a table, a line for each row, so
    `chunk_sections` on a tree loaded back from JSON gives words. In the exports to Unstructured and Docling a table is a
    paragraph of text that holds a Markdown table; read back as a Docling document it is one line.
- **A Docling document without pages** (from a Word, HTML, Markdown, AsciiDoc or plain-text file) was tested with
  Docling 2.158 in `free` mode only. Its limits:
  - A heading named Contents (or a similar title) is left out only when at least half the lines under it equal
    later headings; other contents lists keep their heading as a section, and a list that happens to match later
    headings can be taken for a contents list.
  - Page furniture that Docling keeps in the body (a web page's navigation, sidebars, site header, a footer that
    holds a heading) is read as text and sections; a site name in a page's top heading becomes a top-level section
    that holds the navigation. Text before a web page's first heading is left out by Docling's
    HTML reader; `tree.warnings` counts its words.
  - Word footnotes, endnotes and comments are left out (`tree.warnings` counts the notes, not the comments).
  - Bold paragraphs without heading styles or heading marks are not headings: such a document is one front-matter
    section, with a warning. A Markdown heading underlined with `===` or `---` that holds italic, bold or code is
    not a heading.
  - Two headings in a row stay two sections ("Chapter 2", then its title), and so do two Word heading paragraphs
    that make one heading; a Word file that uses the Title style
    more than once puts each title at the top level, with the headings beside or under them.
  - Levels: with one title and one heading level, the headings sit at level 2; a heading that starts with a number
    can be read one level higher; a heading that starts with "Chapter" and a word is split into a number and a
    title.
  - A code block is one paragraph; numbered list items lose their numbers; captions go where Docling's own text
    export puts them; permalink signs (¶, §, #) stay in titles; repeated text is not taken for a running header or
    footer.
  - A `.txt` file is read by Docling's Markdown reader, so a line that starts with "#" becomes a heading.
  - A document in which only some items have a page reads as one with pages: the items without a page are left out,
    without a warning.
  - JSON from older Docling versions joins a paragraph's runs with a space (tested on made-up files only); hand-built
    JSON with shapes Docling does not write can misplace a heading or a caption.
  - A document whose body layer is empty is refused, also when it has text elsewhere. The page cap never refuses
    such a document; the character cap does. Some messages and the command line's summary say "PDF" for a JSON file.
  - Spreadsheets and slides have pages in Docling and take the path with pages.
  - Not tested: the model modes and local models on such documents; the LangChain, LlamaIndex, Haystack and LightRAG
    loaders with them; `section_many` and folder mode beyond unit tests; memory on a very large JSON file; Word's own
    heading numbering, custom heading styles, text boxes and tracked changes; Docling versions other than 2.158.0;
    PowerPoint, ODT, EPUB, LaTeX, JATS, CSV, audio and e-mail conversions; Windows.

## Python and platforms

- Python 3.11, 3.12 and 3.13 are tested; newer versions are not.
- The extraction memory limit applies on Linux only; macOS sets none. The tests in CI run on Linux; Windows is not
  tested.
