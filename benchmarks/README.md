# Benchmarks you can rerun

Each folder holds one benchmark: the document list (source, SHA-256, licence), a script that downloads the
documents, the scripts that ran it and the saved results. Section Anything runs in Free mode in all of them: no model,
no API key, $0 (the RFC errata benchmark also has paid model arms for comparison). The PDFs are not stored here.

| Folder | Question | Result | Read before quoting |
|---|---|---|---|
| [`outline-token-budget/`](outline-token-budget/) | How many tokens does an agent get when it reads a PDF's outline and then one section, instead of the whole text? | section-anything 0.1.12: median 18.4x fewer (1.7x to 35.4x; 17 of 20 documents at 10x or more), 20 public long documents from DocBench and LongDocURL | token counts only, no accuracy test; `cl100k_base`, not Claude's tokenizer; 20 documents picked by page count and domain |
| [`rival-section-trees/`](rival-section-trees/) | How complete and correct are the section trees that five open-source tools build with no model? | section-anything 0.1.12, section F1 without bookmarks: Section Anything Free 0.792, PageIndex Flash 0.686, pdfstructx 0.568, SectionMiner heuristic 0.409; 40 documents in four families | not a held-out test for Section Anything (its rules were developed on these families); the answer keys and scorer are ours; PageIndex was not run as it ships |
| [`rfc-errata-lookup/`](rfc-errata-lookup/) | Given a reference such as "Section 4.1" or "Appendix A.2", does the section lookup return that section of a long standards document, with its printed number and title? | section-anything 0.1.14: 0.988 (0.975 to 0.997) on 335 targets in 215 publisher PDFs, 0.973 (0.962 to 0.983) on 1,176 targets in 375 RFCs rendered from text; Claude Haiku 5.5 over the full section list 0.970 and 0.953; references from 1,999 RFC errata, pre-registered | bare section numbers from a form field, not written references; on rendered text 0.842 of the sections are in the tree (0.819 end to end); the answer keys and scorer are ours |

Each folder's README has the method, every limitation next to its numbers, and the commands to rescore or rerun.
Data licences: each folder's `documents.tsv` and README, and [`corpus/DATA-LICENSES.md`](../corpus/DATA-LICENSES.md).
