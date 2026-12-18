# Section traps: eight small generated PDFs with parent paths and page spans

A small test set for three things that go wrong when a long document is split into sections: a page header that
repeats on every page, a numbered caption that looks like a heading, and a heading stranded on the last line of a
page with its text on the next one. Each file has an answer key that gives, for every section, its parent path and
its first and last page, and the score is reported per section.

## Read this first

- **The PDFs are made up.** One invented four-page pump manual, written by `make_pdfs.py`, in eight variants. One
  layout, one PDF writer, numbered headings only, no bookmarks and no contents page.
- **The set shows that a trap can bite, not how often it does on real documents.** No rate can be read from eight
  files. Two of them (`06_stranded_low`, `08_captions_other_labels`) were added after reading Free's rules and each
  aims at the edge of one rule.
- **It is a regression set, not a reason to change Free's defaults.** A change to a rule needs a check on real,
  held-out documents; this set only says whether these eight cases moved.

## The files

Every file has the same 11 sections on three levels ("2 Routine maintenance" > "2.2 Lubrication" > "2.2.1 Grease
points"). Body text is 10 pt Helvetica; headings are bold at 16, 12 and 10 pt; the page is US Letter.

| PDF | Trap |
|---|---|
| `01_control` | none |
| `02_header_plain` | a plain 8 pt running header on every page and a "Page n" footer |
| `03_header_bold` | a running header that repeats the chapter title in bold 11 pt, and a "Page n" footer |
| `04_captions` | bold 11 pt captions "Figure 1: Pump assembly" and "Table 2.3 Torque settings" |
| `08_captions_other_labels` | the same with "Diagram 1: Pump assembly" and "Photo 2: Gland nut positions" |
| `05_stranded` | "1.2 Safety notes" (12 pt) is the last line of page 1 and "2.2.1 Grease points" (10 pt) the last line of page 2, above a 72 pt bottom margin |
| `06_stranded_low` | the same with a 36 pt bottom margin, so both headings sit in the bottom 6% of the page |
| `07_all_three` | the bold chapter header, the Figure and Table captions and the stranded headings (72 pt margin) together |

`gold.json` holds, per file, the trap in words and one row per section: `title` (with its number), `level`,
`parent_path` (the titles above it, outermost first), `page_start` and `page_end`. The page span is the section's
own text: its heading up to the line before the next heading of any level. The spans are written by hand in
`make_pdfs.py`, which checks them against the page it drew each line on.

## The score

`section_anything.evaluate.score_sections(gold, tree.sections)` reports for each gold section:

- **found**: a predicted section has the same number and title (letter case and spacing aside);
- **parent path right**: its `heading_path` without its own title equals the gold parent path;
- **page span right**: its `page_start` and `page_end` both equal the gold pages.

A predicted section that matches no gold section, or is a second match for one, is a **false section**. When the
bold header and the real chapter heading have the same text on the same page, the first one in reading order
counts as the match and the other as false, so "found" does not say which of the two was matched.

## Results

Free mode (no model, no API key), 11 gold sections per file, one run (Free is deterministic). Each cell is found /
parent path right / page span right, then the number of false sections.

| PDF | 0.1.15 and 0.1.16 | 0.1.17 to 0.1.22 |
|---|---|---|
| `01_control` | 11 / 11 / 11, 0 false | 11 / 11 / 11, 0 false |
| `02_header_plain` | 11 / 11 / 9, 0 false | 11 / 11 / 9, 0 false |
| `03_header_bold` | 11 / 11 / 10, 4 false | 11 / 11 / 9, 0 false |
| `04_captions` | 11 / 11 / 11, 0 false | 11 / 11 / 11, 0 false |
| `08_captions_other_labels` | 11 / 11 / 11, 2 false | 11 / 11 / 11, 2 false |
| `05_stranded` | 11 / 11 / 11, 0 false | 11 / 11 / 11, 0 false |
| `06_stranded_low` | 10 / 10 / 9, 0 false | 10 / 10 / 9, 0 false |
| `07_all_three` | 11 / 11 / 9, 4 false | 11 / 11 / 10, 0 false |

Every row and every false section is in `results/0.1.15.json`, `results/0.1.16.json` (the two releases give the
same results), `results/0.1.17.json`, `results/0.1.18.json` (0.1.18 gives the same rows as 0.1.17: its changes
are about bookmarks and first-page title blocks, which these PDFs do not have), `results/0.1.19.json`,
`results/0.1.20.json`, `results/0.1.21.json` and `results/0.1.22.json` (the same rows again; the files differ only in the
version they name).

How often each gap occurs was counted on about 2,900 real documents before any rule was changed (909 READoc arXiv
papers, 1,124 READoc READMEs, the 641 RFCs of `benchmarks/rfc-errata-lookup`, and two smaller mixed sets of 26 and
100 documents), with one detector per gap written before the count and a hand check of the hits. The counts are
given with each gap below; they are what the detectors could see, not rates.

**Closed in 0.1.17: a bold page header that repeats the chapter title is a section on every page**
(`03_header_bold`, `07_all_three`: four false sections each in 0.1.16, none in 0.1.17). Free removes a running header
that repeats on three pages or sits in the page margin in small type; this one changes with the chapter, is larger
than body text and is bold, and Free keeps bold lines at the top of pages on purpose, because real bold
subheadings open pages too. Free now drops a section when all of this holds: its heading is one line, the first
text on its page and above the text block (higher than running text starts on any page of that size); it is set
no more than 1 pt over the body size; no section in the same size, weight and slant starts further down a page;
and another section has the same number and title set at least 1 pt larger. The line stays in the text.
- On the real documents the bold form was not found (of 30 sampled sections that repeat an earlier title at the top
  of a page, 19 were bold and none of those was a header: they were subheadings used again, table header cells and
  title pages), but the same failure with a header in plain or italic type was (9 of the 30, in 5 documents). The
  rule is written for both.
- With the rule, 7 of the 2,900 documents change: 48 sections go, each read by hand and each a running head, and no
  other section changes except the end of the section before each one. READoc heading-tree TEDS: arXiv 62.41 to
  62.43 (905 papers, one changed), READMEs 81.60 unchanged (1,124).
- In `03_header_bold` two page spans are now a page too long ("1.2 Safety notes" pages 1-2, "2.3 Seal replacement"
  pages 3-4), as in `02_header_plain`: the header that opens the next page lies in the section that ended at the
  page break (gap 3 below). In 0.1.16 the false section that started at the header hid this, and took the page-3
  text of "2.2 Lubrication" instead, which is now right. `07_all_three` goes from 9 right spans to 10.

Three gaps are open, and the library's tests keep them visible as expected failures
(`packages/section-anything/tests/test_trap_set.py`):

1. **A bold caption whose first word is not a known caption word is a section** (`08_captions_other_labels`: two
   false sections). "Figure 1:" and "Table 2.3" are recognised by their first word; "Diagram 1:" and "Photo 2:"
   are not. On the real documents, 13 sections in 7 documents open with one capitalised word, a number and a colon
   or full stop where the word is neither a caption word nor a structural one ("Chapter", "Step"), and none is a
   caption: 9 are headings that the READoc answer keys list ("Series 1: ...", "Update 2024: ...") and 4 are bold
   labels over their own paragraph. A rule that read this shape as a caption would have removed headings only, so
   none was written.
2. **A body-size bold heading in the bottom 6% of a page is dropped** (`06_stranded_low`: "2.2.1 Grease points"
   is missing and "2.2 Lubrication" keeps its text, so its span is a page too long). Small lines in the top or
   bottom 6% of a page are read as page furniture. The 12 pt heading at the same height is found. On the real
   documents 3 bold numbered lines were dropped this way at the bottom of a page and none is a heading (a footer
   that names the chapter, two dates under signatures); at the top of a page there are 2, both real headings that
   open the right-hand column of a two-column paper. Too few to shape a rule on.
3. **A running header that opens the next page stretches the page span** (`02_header_plain`: "1.2 Safety notes"
   is given pages 1-2 and "2.3 Seal replacement" pages 3-4; the same two in `03_header_bold`, and "2.3 Seal
   replacement" in `07_all_three`). A section's text runs to the next heading, so the header line at the top of
   the next page lies inside the section that ended at the page break, and `page_end` is the page of the section's
   last line. Leaving out lines read as page furniture was tried and not shipped: on real documents those lines
   include body text that repeats word for word (a table that continues over several pages, a paragraph repeated
   under many headings), and whole pages of a section's own text fell out of its range.

Not covered: bookmarks or a contents page (Free would take its outline from them), unnumbered headings, headers
with a page number in the same line, italic headers, two columns, scanned pages, other PDF writers, the model
modes (`quick`, `standard`).

## Run it

Score (any environment with `section-anything` installed; a few seconds, no model, no network):

```bash
python benchmarks/section-traps/score.py
python benchmarks/section-traps/score.py --out benchmarks/section-traps/results/my-run.json
```

The scorer ships in the library from 0.1.16. For 0.1.15 and earlier, run the script from a checkout of this
repository: it loads `score_sections` from the repository's source file and scores the installed release's
sections with it.

Regenerate the PDFs and the answer key (the only step that needs `reportlab`, a development-only dependency that
the library does not use):

```bash
pip install -r benchmarks/section-traps/requirements.txt
python benchmarks/section-traps/make_pdfs.py --check   # compares a fresh build with the files kept here
python benchmarks/section-traps/make_pdfs.py           # rewrites pdfs/ and gold.json
```

The PDFs carry no dates and no random ids; reportlab 4.5.1 and 5.1.2 write the same bytes.

Tests (from `packages/section-anything`): `pytest -q tests/test_trap_set.py tests/test_evaluate.py`.

## Licence

The PDFs and the answer key are generated from made-up text written for this set. They are under the repository's
Apache-2.0 licence, like the scripts.
