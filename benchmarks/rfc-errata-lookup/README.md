# Section lookup on RFC errata: 1,999 references into 641 standards documents

People who report an error in an RFC (an IETF standards document) fill in a form field that names the section the error
is in: "4.1", "Appendix A.2". This benchmark gives those references to Section Anything's section lookup and checks
whether it returns that section of the document, with its number and title as printed. The lookup is rules only: no
model, no API key. The answer key comes from the publisher's own records and is checked by script.

Result with section-anything 0.1.15 (Free mode, installed from its wheel, unchanged), scored per family of PDFs,
cluster bootstrap over RFCs (95%):

| Family | Targets (RFCs) | Lookup, right section with printed number and title | Naive first-number script | Sections present in the tree | End to end |
|---|---|---|---|---|---|
| 1a: publisher's PDFs (RFC 8650 and later) | 335 (215) | **0.997** (0.991 to 1.000) | 0.904 (0.861 to 0.942) | 335 of 335 | 0.997 |
| 1b: our monospace rendering of the official text (earlier RFCs) | 1,370 (395) | **0.997** (0.992 to 1.000) | 0.974 (0.963 to 0.984) | 1,370 of 1,396 (0.981) | **0.979** (0.969 to 0.988) |

**Not held out.** The first run of this benchmark was pre-registered on 0.1.14 (below and in
[`runs/0.1.14/`](runs/0.1.14/)): 0.988 on family 1a and 0.973 on family 1b, with 0.842 of the rendered RFCs' sections in
the tree and 0.819 end to end. The tree and lookup changes in 0.1.15 were developed after that run, partly on its
misses, so the 0.1.15 numbers above show those misses fixed, not how the code does on new documents. Claude Haiku
5.5 was not rerun on the 0.1.15 trees (it scored 0.970 and 0.953 on the 0.1.14 trees). For new documents, see the
held-out check of 0.1.15 on 400 other RFCs, next.

## Held-out check of 0.1.15: 400 other RFCs

Before the 0.1.15 release candidate was built, a second set of the same kind was drawn and frozen, pre-registered
with its own pass bars: 400 RFCs earlier than RFC 8650, none of them among this benchmark's 641 or in any earlier
lookup test or development set (a random draw, fixed seed, from the 1,239 eligible RFCs), with 510 targets from their
Verified or Held errata. The PDFs are rendered from the official text as in family 1b, and the answer key is made by
this folder's `gold/` scripts (the hand step replaced by a rule, the longer text of two candidates, which no target
needed). Labels and pass bars were fixed before the release candidate existed; it arrived later as a hashed wheel.
0.1.15 differs from that candidate only in a speed fix to the reference finder, whose results are unchanged, and in
its version number. The target list and outputs of this check are kept by the author, like the pre-registration
files.

Of the 510 targets, 456 have a printed heading and a checked errata quote; the scores below are on those.

| Score, right section with printed number and title | 0.1.14 | 0.1.15 |
|---|---|---|
| Sections present in the tree | 331 of 456 (0.726) | **440 of 456 (0.965)** |
| Lookup, on the targets whose section is in the tree | 328 of 331 (0.991) | **440 of 440 (1.000; Wilson 0.991 to 1.000)** |
| End to end (a target without a section counts as wrong) | 0.719 (0.673 to 0.763) | **0.965 (0.946 to 0.982)** |

On the 440 targets in the 0.1.15 trees, Claude Haiku 5.5 choosing from the full section list returned 434 (0.986,
cluster 0.975 to 0.996), and the naive first-number script 435 (0.989); lookup minus Haiku +0.014 (cluster +0.004 to
+0.025; the lookup alone right on 6 targets, Haiku alone on none). The pass bars, all met: lookup at least 0.90 with a
cluster lower bound of at least 0.85, and lookup minus Haiku with a lower bound above −0.03. End to end, 112 targets
are right only with 0.1.15 and none only with 0.1.14.

What it shows and what it does not: with the section in the tree, a bare section number is easy to match (the naive
script is close), so most of the change is the tree's, 0.726 to 0.965 of the named sections. With no lookup miss, the
cluster interval cannot fall below 1.000; the Wilson interval (0.991 to 1.000) is the honest width. Older RFCs rendered
from text only, bare numbers only, labels by the author, and one run of each model arm (US$0.08).

## Read this first: what this benchmark can and cannot tell you

- **The references are bare section numbers.** Errata name their section in a form field, so the input is "Section 4.1"
  or "Appendix A.2" (the word "Section" is added when the field is a bare number, as RFCs themselves write it). This
  tests whether the tree holds the numbered section and whether the lookup matches the number. It does not test
  written references such as "the second paragraph of Section 4.1" or "Sections 7.8 and 7.9".
- **The headline counts targets whose section is in the tree.** Tree coverage is reported beside it: complete on the
  publisher's PDFs, 0.981 on the rendered text with 0.1.15 (0.842 with 0.1.14), where the end-to-end figure is
  0.979 (0.819).
- **Family 1b's PDFs are ours, not the publisher's.** The RFC Editor publishes PDFs only from RFC 8650 on. For earlier
  RFCs, `render_txt.py` draws the official .txt unchanged in Courier at the RFC's own page breaks: no fonts, no bold
  headings, no bookmarks. Scans and other layouts of the same documents are not tested.
- **The answer keys and the scorer are ours.** The gold section is the printed heading that the erratum names, kept
  only when the erratum's quoted original text is found inside that section by script. Targets whose quote could not
  be checked (no usable quote, or the quote not found or found more than once) are scored separately as a secondary
  set; 8 targets whose quote sat in another section are left out.
- **RFCs are a familiar genre for Section Anything, and 0.1.15 was developed on this benchmark.** The lookup was first
  developed partly on references generated for other RFCs, and the tree builder on RFCs among other families. None of
  the 641 documents here is in this repository's corpus or in `rival-section-trees`; 51 of the 243 family-1a RFCs were
  in the reference benchmark used while the lookup was being developed (17 in its development split). Leaving those 51
  out, family 1a scored 0.985 on 0.1.14 (post hoc). After the 0.1.14 run, the 0.1.15 changes were developed partly on
  this benchmark's misses: its 0.1.15 numbers are not held out.
- **One run of each model arm.** Model answers vary from run to run; the rules arms are deterministic.

## Pre-registration

The first run, on 0.1.14: the selection rule, the rendering method, the input form, the gold rule, the arms, the scores
and the pass bars were written down and hashed (SHA-256) on 30 Nov 2026 at 03:03 UTC, before any RFC was downloaded.
The answer keys, the scripts that made them and the scorer were hashed at 04:17 UTC, after the trees were built and
before any lookup, baseline or model call. The installed package was checked file by file against the PyPI wheel
(sha256 `e211c024298f2565123bf543cac9f1c461e6ed707342d755f4db25d871ff5749`) before the trees and after the last lookup.
The pre-registration files are kept by the author; their content is summarised here. The 0.1.15 rerun used the same
documents, answer key, mapping script, runners and scoring rules, on trees built by the candidate; no model was called.

## Documents and targets

`documents.tsv`: 641 RFCs with the source URLs, SHA-256 of each file and the page count. `targets.jsonl`: 1,999 targets.

- **Source of the targets:** the RFC Editor's errata file (https://www.rfc-editor.org/api/v1/errata.json), in a copy
  taken on 29 Nov 2026 and used as a frozen snapshot (gzip sha256 `a9d9adad5bae83c4d1a819d3e5a305316a7860d3fcffdb4f56f56eb35abf617e`).
  Errata with status Verified or Held for Document Update whose section field names exactly one section or appendix.
- **One row per distinct (RFC, target)**, "Appendix A.2" and "A.2" being one target. At most 5 targets per RFC, drawn
  with `random.Random(f"202611290225:{rfc}")` when an RFC has more. The row's erratum (id, link and the field that
  becomes the input) is the lowest erratum id on the target.
- **Family 1a:** RFC 8650 and later, the publisher's PDF: 397 targets on 243 RFCs.
- **Family 1b:** earlier RFCs with at least 3 targets, PDF rendered from the official .txt: 1,602 targets on 398 RFCs.
  Every rendered PDF's text was checked against its .txt page by page (397 identical; RFC 1812 carries a backspace
  character that the text extractor reads as a box).

The labels failed and noheading depend only on the RFC's text; the others depend on the tree, so they are given for
both versions (0.1.14 / 0.1.15).

| Label | 1a | 1b | Used for |
|---|---|---|---|
| gold: quote checked, section in the tree | 335 / 335 | 1,176 / 1,370 | headline |
| gold_unverified: quote could not be checked, section in the tree | 60 / 60 | 152 / 179 | secondary set |
| missingtree: quote checked, no section of its own in the tree | 0 / 0 | 220 / 26 | coverage, end to end |
| missingtree_unverified | 0 / 0 | 31 / 4 | coverage |
| failed: the quote sits in another section | 2 | 6 | left out |
| noheading: no printed heading carries the number | 0 | 17 | left out |

## Answer key

1. **Printed heading.** In the RFC's official .txt, page headers, footers and the table of contents set aside, the
   body heading line that starts with the target's number (an appendix may print "Appendix" first). Its number and
   title, as printed, are `printed_number` and `printed_title`. Its span runs to the next heading that is not below it.
2. **Quote check.** Each erratum quotes the original text. Lines of 25 characters or more, longest first, each cut to
   80 characters, are searched in the RFC; the first one found exactly once says whether the quote is inside the named
   section's span. A target is verified when one of its errata is inside, failed when none is inside and one is
   outside, unverifiable otherwise. Failed targets are never relabelled: the input names the target's number, so no
   other section can be the right answer for it.
3. **Mapping to the tree.** The gold section is the tree section that is the printed heading's own: same number and
   title; else same title, or same number, and standing where the heading stands (its text holds the heading's first
   body text). Contents entries are never gold. On the 0.1.14 trees, 15 targets had two candidates and were settled by
   the body text, one by hand (a bookmark stub beside the real appendix). On the 0.1.15 trees every gold section is
   the single one with the printed number and title. No lookup output was read.
4. **Scores.** (a) the lookup returns exactly one section and it is the gold one. (b) HEADLINE: (a), and the number
   Section Anything reports for that section and its tree title equal the printed ones (after Unicode NFKC, lower
   case, punctuation to spaces; one leading label word such as "Section" or "Appendix" dropped from numbers). The
   reported number is the same for every arm, so (b) differs between arms only through the section chosen. Per family:
   Wilson intervals on targets, and a cluster bootstrap over RFCs (10,000 draws, seed 7), which decides.

`gold/` holds the scripts. Rerunning them needs the errata file, which is not stored here because it holds the
submitters' and verifiers' names; `targets.jsonl` keeps only erratum ids and links.

## Arms

| Arm | What it does |
|---|---|
| L | Section Anything (0.1.15 here, 0.1.14 in `runs/0.1.14/`), `SectionIndex(sections).lookup(reference)`, defaults, no model |
| N0 | Naive: the first dotted number or appendix id in the reference, matched exactly against the tree's stored numbers |
| B0 | Claude Haiku 5.5 (`claude-haiku-5-5`) picks the section from the document's full section list ("[i] number  title"); 0.1.14 run only |
| S9 | L's top 15 candidates, then Haiku picks; 0.1.14 run only |
| S9g | L's own answer when its step is exact, parent or context, else S9; 0.1.14 run only |

Trees: `section(pdf, mode="free", max_pages=2000, extract_timeout=900)`; the two caps are raised from 500 pages and
120 s so that the longest RFCs (up to 617 pages) are not refused. In the 0.1.14 run the model arms ran on the 1,723
targets labelled gold or gold_unverified: 3,446 calls, US$0.33.

## Results

Headline (b) with Wilson and cluster-bootstrap 95% intervals: 0.1.15 from `results/tables.txt`, 0.1.14 from
`runs/0.1.14/results/tables.txt`.

**Family 1a, publisher's PDFs** (335 targets on 215 RFCs, in the tree with both versions)

| Version | Arm | (a) | (b) | Wilson | Cluster bootstrap |
|---|---|---|---|---|---|
| 0.1.15 | L | 0.997 | **0.997** | 0.983 to 0.999 | 0.991 to 1.000 |
| 0.1.15 | N0 | 0.904 | 0.904 | 0.868 to 0.932 | 0.861 to 0.942 |
| 0.1.14 | L | 0.988 | **0.988** | 0.970 to 0.995 | 0.975 to 0.997 |
| 0.1.14 | N0 | 0.896 | 0.896 | 0.858 to 0.924 | 0.851 to 0.934 |
| 0.1.14 | B0 | 0.970 | 0.970 | 0.946 to 0.984 | 0.951 to 0.987 |
| 0.1.14 | S9 | 0.988 | 0.988 | 0.970 to 0.995 | 0.972 to 1.000 |
| 0.1.14 | S9g | 0.994 | 0.994 | 0.978 to 0.998 | 0.985 to 1.000 |

Paired, on (b), 0.1.15: L − N0 +0.093 (+0.055 to +0.136; L alone right on 32 targets, N0 alone on 1). 0.1.14: L − B0
+0.018 (+0.000 to +0.037; 8 and 2); L − S9g −0.006 (−0.015 to +0.000; 0 and 2); L − N0 +0.093 (+0.055 to +0.136). The
naive script's misses are appendix subsections: in the publisher's PDFs a heading such as "C.2. AEAD Encryption" keeps
its number in the title, and the naive script reads only the number field (0 of 32 such targets; the lookup 32 of 32).

**Family 1b, rendered from the official text** (0.1.15: 1,370 targets on 395 RFCs; 0.1.14: 1,176 on 375)

| Version | Arm | (a) | (b) | Wilson | Cluster bootstrap |
|---|---|---|---|---|---|
| 0.1.15 | L | 0.998 | **0.997** | 0.993 to 0.999 | 0.992 to 1.000 |
| 0.1.15 | N0 | 0.974 | 0.974 | 0.964 to 0.981 | 0.963 to 0.984 |
| 0.1.14 | L | 0.986 | **0.973** | 0.962 to 0.981 | 0.962 to 0.983 |
| 0.1.14 | N0 | 0.967 | 0.955 | 0.942 to 0.965 | 0.941 to 0.968 |
| 0.1.14 | B0 | 0.968 | 0.953 | 0.940 to 0.964 | 0.941 to 0.965 |
| 0.1.14 | S9 | 0.992 | 0.978 | 0.968 to 0.985 | 0.969 to 0.987 |
| 0.1.14 | S9g | 0.993 | 0.979 | 0.969 to 0.986 | 0.969 to 0.987 |

Paired, on (b), 0.1.15: L − N0 +0.023 (+0.012 to +0.035; 35 and 3). 0.1.14: L − B0 +0.020 (+0.008 to +0.031; 33
and 10); L − S9g −0.006 (−0.011 to −0.002; 0 and 7); L − N0 +0.018 (+0.005 to +0.031); Haiku and the naive script
level (B0 − N0 −0.002, −0.016 to +0.013).

**Coverage and end to end (1b).** With 0.1.15, 1,370 of 1,396 checked targets (0.981, Wilson 0.973 to 0.987) have a
section of their own in the tree (0.1.14: 1,176, 0.842), and the lookup gets 1,366 of the 1,396 end to end (0.979,
cluster 0.969 to 0.988; 0.1.14: 1,144, 0.819). Target by target (post hoc): 194 checked targets gained a section of
their own and none lost one; top-level numbered headings ("3.  NTP Timestamp Format") are in the tree for 272 of 280
(0.1.14: 119), appendix subsections for 65 of 65 (26); RFCs with no checked target in the tree went from 21 to 1. The
26 still missing are all merged into another section's text. No target that 0.1.14's lookup got right is wrong with
0.1.15, in either family.

**Secondary set** (gold plus gold_unverified), L (b): 0.992 (1a, 395 targets) and 0.997 (1b, 1,549) with 0.1.15;
0.975 (395) and 0.974 (1,328) with 0.1.14.

## Where the lookup misses

With 0.1.15, 5 misses on the headline sets (`results/miss_classes.jsonl`), all of them also missed by 0.1.14:

| Family | Misses | Class |
|---|---|---|
| 1a | 1 | an index entry kept as a section, "Section 12.5.1 Section 8.3.1 ...", preferred on its exact printed form |
| 1b | 3 | the RFC repeats its own numbering (RFC 3647's outline of provisions), so the reference is ambiguous in the document itself |
| 1b | 1 | right section; the printed title repeats its own number ("Appendix A - Sample Implementation"), the scoring rule's artefact |

With 0.1.14, 36 misses, classed after the run by reading each one (`runs/0.1.14/results/miss_classes.jsonl`):

| Family | Misses | Class |
|---|---|---|
| 1a | 3 | a second section with the same number, left ambiguous: a contents line kept as a section (2), a bookmark stub (1) |
| 1a | 1 | an index entry kept as a section, "Section 12.5.1 Section 8.3.1 ...", preferred on its exact printed form |
| 1b | 15 | right section, title not as printed: the heading wraps onto a second line and the tree keeps the first (11), the tree title comes from the shorter contents entry (3), the printed title repeats its own number (1, the scoring rule's artefact) |
| 1b | 11 | a second section with the same number, left ambiguous: a figure's last line before the heading copied as a stub section (5), a body line that starts with the number (4), a list or reference line (2) |
| 1b | 3 | the RFC repeats its own numbering (RFC 3647's outline of provisions), so the reference is ambiguous in the document itself |
| 1b | 3 | lookup: "2.2.4:" with a colon in a title-only heading not read; "Appendix A.2." in a title read as "Appendix A"; a lower-case "appendix b" in the reference not read |

So 29 of the 36 came from the tree (a duplicate section or a cut title), 3 from the lookup's reading of the number, 3
from the documents, and 1 from the scoring rule; 0.1.15 fixed 31 of them, the 3 lookup ones among them.

## How to rerun

```
python score.py                                   # rescore the saved outputs; standard library only
python runs/0.1.14/score.py                       # the same for the 0.1.14 run
python fetch.py RFC_DIR                           # 884 downloads from rfc-editor.org, hashes checked; renders family 1b
python runners/build_trees.py RFC_DIR TREE_DIR    # Free mode, no model (0.1.15: about 13 minutes on a laptop)
python runners/run_lookup.py TREE_DIR             # arm L -> outputs/L.jsonl
python runners/naive.py TREE_DIR                  # arm N0
ANTHROPIC_API_KEY=... python runners/haiku_arms.py TREE_DIR    # arms B0, S9, S9g (paid, about US$0.35)
```

`targets.jsonl` names gold sections by their index in the trees of the version in `requirements/section-anything.txt`;
the runners read it, so arms run on trees of another version need the answer key mapped to those trees first
(`gold/map_gold.py`, which needs the errata file). The rendering needs reportlab 5.1.2 for byte-identical PDFs;
`requirements/` lists the exact packages of the run. `score.py` was checked on Python 3.12, which reproduces `results/`
byte for byte, and on Python 3.9, which gives the same tables; there only the last digits of the ICC and design-effect
values in `results.json` differ, because Python 3.12 changed how floats are summed.

## Files

| Path | What |
|---|---|
| `documents.tsv` | 641 RFCs: family, .txt URL and SHA-256, PDF URL (1a) or rendering note (1b) and SHA-256, pages, licence |
| `targets.jsonl` | 1,999 targets: erratum id and link, the section field and the input, label, quote-check result, printed number and title, the gold section's index in the 0.1.15 Free tree with its tree number, tree title and reported number |
| `outputs/<arm>.jsonl` | each arm's answer per target (tree section index; L also its step and candidates), 0.1.15: L and N0 |
| `results/` | `tables.txt` and `results.json` from `score.py`; `miss_classes.jsonl` |
| `runs/0.1.14/` | the pre-registered 0.1.14 run, as published: its targets (mapped to the 0.1.14 trees), all five arms' outputs, results, scorer and requirements |
| `score.py` | scorer and tables (standard library only) |
| `fetch.py`, `render_txt.py` | download, hash check, and the family-1b rendering |
| `runners/` | tree builder and the arms |
| `gold/` | the answer-key scripts (printed heading, quote check, mapping to the tree) and the one decision by hand (0.1.14 trees) |
| `requirements/` | pip freeze of the environments used: `section-anything.txt` (0.1.15; 0.1.14's is in `runs/0.1.14/`), and the rendering and model arms |

## Licence and data

The RFCs are not stored here. They are published under the IETF Trust Legal Provisions 5.0 (BCP 78), which allow
copies in full without changes and attributed excerpts; `targets.jsonl` holds short unmodified excerpts (section
numbers and titles) attributed to their RFCs. The errata file is not stored here: it holds the names of the people who
filed and verified each erratum. Only erratum ids, links and the section field are kept.
