# Benchmarks you can rerun

Each folder holds one benchmark: the document list (source, SHA-256, licence), a script that downloads the
documents, the scripts that ran it and the saved results. Section Anything runs in Free mode in both: no model, no
API key, $0. The PDFs are not stored here.

| Folder | Question | Result (section-anything 0.1.12) | Read before quoting |
|---|---|---|---|
| [`outline-token-budget/`](outline-token-budget/) | How many tokens does an agent get when it reads a PDF's outline and then one section, instead of the whole text? | median 18.4x fewer (1.7x to 35.4x; 17 of 20 documents at 10x or more), 20 public long documents from DocBench and LongDocURL | token counts only, no accuracy test; `cl100k_base`, not Claude's tokenizer; 20 documents picked by page count and domain |
| [`rival-section-trees/`](rival-section-trees/) | How complete and correct are the section trees that five open-source tools build with no model? | section F1 without bookmarks: Section Anything Free 0.792, PageIndex Flash 0.686, pdfstructx 0.568, SectionMiner heuristic 0.409; 40 documents in four families | not a held-out test for Section Anything (its rules were developed on these families); the answer keys and scorer are ours; PageIndex was not run as it ships |

Each folder's README has the method, every limitation next to its numbers, and the commands to rescore or rerun.
Data licences: each folder's `documents.tsv` and README, and [`corpus/DATA-LICENSES.md`](../corpus/DATA-LICENSES.md).
