// Section Anything website data. The page renders ONLY these numbers; update them here after new runs.
// Every number below was measured with this project's own scripts (to be moved into the
// public repo as benchmarks/) unless marked "published".
window.SA_DATA = {
  updated: "2026-12-31",
  repoUrl: "https://github.com/Omniwot/section-anything",
  appUrl: "https://huggingface.co/spaces/Omniwot/section-anything",  // the demo app's address; empty hides the "Try it" buttons
  tryIt: {
    intro: "Try it in the browser on the Hugging Face Space: Free mode on any PDF (no key; up to 100 pages and 20 MB; don't upload confidential documents), plus saved Quick check and Standard runs on three example papers. Or install the library and run it on your own PDFs (Python 3.11 or newer).",
    steps: [
      "Install: pip install section-anything (latest from GitHub: pip install \"git+https://github.com/Omniwot/section-anything#subdirectory=packages/section-anything\")",
      "Free mode, no model and no key: section-anything paper.pdf",
      "Quick check with a model: set SECTIONANY_API_KEY (or OPENAI_API_KEY), then section-anything paper.pdf --mode quick --max-usd 0.5",
      "Fully local: install Ollama and a small model (for example ollama pull qwen3:4b), then section-anything paper.pdf --mode local:qwen3:4b"
    ],
    privacy: "Free and local modes send nothing anywhere. Quick check and Standard send text to the model provider you configure, with a hard cost cap per document."
  },
  status: "Version 1.0. What the Stability page lists as stable is not removed, renamed or given another meaning in any 1.x release; the sections found can still improve.",
  modes: [
    { id: "free", name: "Free", model: "none", sends: "nothing leaves your machine",
      how: "PDF bookmarks or the printed table of contents as the skeleton, then typography and numbering rules for the rest.",
      costPer1000Pages: 0 },
    { id: "quick", name: "Quick check", model: "a small LLM (tested with gpt-6-luna)", sends: "only the candidate heading lines",
      how: "The rules propose candidate lines; a small model keeps the real headings and sets their levels.",
      costPer1000Pages: 0.07 },
    { id: "standard", name: "Standard", model: "an LLM (gpt-6-luna by default, as in every READoc table here; gpt-6.1-sol optional)", sends: "the document text",
      how: "The model reads every line, with font hints, and marks where each section starts and ends.",
      costPer1000Pages: 0.12, costPer1000PagesStrong: 2.9 },
    { id: "local", name: "Local", model: "a local model through Ollama", sends: "nothing leaves your machine",
      how: "Quick check run on your own hardware. Slower; quality depends on the model.",
      costPer1000Pages: 0 }
  ],
  readoc: {
    about: "READoc (ACL Findings 2025; dataset MIT-licensed on Hugging Face) converts real PDFs to Markdown and scores the heading tree " +
           "with tree edit distance similarity (Heading Tree TEDS, 0-100, higher is better). The scores come from READoc's own scoring code. " +
           "Docling and MinerU convert whole documents (layout, tables, figures, formulas, OCR); these tables compare only the heading tree.",
    link: "https://github.com/icip-cas/READoc",
    heldout: {
      title: "arXiv papers not used while developing the method",
      date: "2026-11-13", docs: 905, subset: "READoc-arXiv",
      rows: [
        { system: "Section Anything Quick check (gpt-6-luna)", score: 69.9, ours: true },
        { system: "Section Anything Standard (gpt-6-luna)", score: 68.0, ours: true },
        { system: "Section Anything Free (no model)", score: 61.7, ours: true },
        { system: "Docling 2.158.0 (heading hierarchy on; measured December 2026; details in the note)", score: 56.0 },
        { system: "Docling 2.140 (heading hierarchy on; measured October 2026)", score: 49.4 }
      ],
      note: "The Section Anything rows are release 0.1.11, run end to end from the PDFs on 13 November 2026 (one run); the Docling 2.140 row was measured in October 2026 and the Docling 2.158.0 row in December 2026. Docling's heading levels have improved since October. Re-checked on all 905 of these papers, scored the same way (one run per paper, 13 to 19 December 2026), Docling 2.158.0 with its heading hierarchy option on (HeadingHierarchyOptions(enabled=True), what the CLI's --heading-hierarchy sets; every other option at its default; its own Markdown export scored) scores 56.0, against 49.4 for the saved Docling 2.140 outputs in the table: +6.6 (paired bootstrap 95% CI 6.0 to 7.2; higher on 515 papers, lower on 45, by more than 0.5 points). With its default settings (heading hierarchy off, so every section heading comes out at one level), Docling 2.158.0 scores 42.7 on a random 100 of these papers; that setting was not run on the rest. On all 905 papers the saved October Standard outputs (gpt-6-luna, 21 October 2026, the run behind the earlier 70.0; saved outputs, not re-run; not release 0.1.11 in this table and not the current release) score 70.0, 14.0 above Docling 2.158.0 with the option (95% CI 12.9 to 15.1; higher on 730 papers, lower on 128). Free and Quick check were not scored in this re-check, and the table's other rows were not re-run. Paired per paper, Quick check (release 0.1.11) minus Docling 2.140 (measured October 2026) is +20.5 points on these 905 papers (95% CI 19.3 to 21.7); Quick check scored higher on 774 papers and Docling 2.140 on 79 (by more than 0.5 points). Docling 2.158.0 was not compared paper by paper with Quick check. Quick check is 1.9 points ahead of Standard (95% CI 1.2 to 2.6), and Standard is 1.9 lower than its October run (95% CI 1.3 to 2.5). The cause is how 0.1.11 reads section titles from the printed line (paragraph text left in run-in titles, wrapped titles cut, ligatures, number dots); 0.1.12 fixes the first three, and re-scored at no cost on the saved outputs Standard gains 0.83 on these papers (95% CI 0.64 to 1.03). Before 0.1.11 this table read Standard 70.0 (October), Quick check 68.0 (release 0.1.2) and Free 60.0 (release 0.1.5). Release 0.1.1 found the abstract's heading (journals often set it small, bold or run into the first line): in a pre-registered held-out test it added 2.4 points to Free (95% CI 2.0 to 2.7) and 3.7 to Quick check (95% CI 3.3 to 4.1) on these papers (0.1.0: 54.8 and 63.9). Release 0.1.2 keeps a section number that the PDF extractor split off its title (\"1\" | \"Introduction\"): in a second pre-registered test it added 0.7 to Free (95% CI 0.5 to 1.0) and 0.5 to Quick check (95% CI 0.4 to 0.8; 1.7 on the 291 papers it changes) (0.1.1: 57.2 and 67.4). Release 0.1.5 gives back matter (References, Acknowledgements, Appendix) and appendix sections the level of the numbered sections: in a fourth pre-registered test on these papers it added 2.1 points to Free (95% CI 1.7 to 2.4; 136 papers better, 4 worse) (0.1.4: 57.9), with READMEs unchanged. Standard uses none of these. Free includes the outline check (52.0 before it)."
    },
    heldoutMinerU: {
      title: "The same held-out papers with MinerU (every tool on the same papers)",
      date: "2026-11-13", docs: 905, subset: "READoc-arXiv",
      rows: [
        { system: "Section Anything Quick check (gpt-6-luna)", score: 69.9, ours: true },
        { system: "Section Anything Standard (gpt-6-luna)", score: 68.0, ours: true },
        { system: "MinerU cloud + its LLM title levels (gpt-6.1-sol)", score: 64.8 },
        { system: "MinerU cloud + its LLM title levels (gpt-6-luna)", score: 62.7 },
        { system: "MinerU cloud (3.4.4, vlm)", score: 53.9 },
        { system: "Docling 2.140 (heading hierarchy on)", score: 49.4 }
      ],
      note: "The Section Anything rows are release 0.1.11 (13 November 2026); the MinerU and Docling rows were measured in October. Paired per paper, Quick check minus MinerU + LLM (gpt-6.1-sol) is +5.1 points (95% CI 4.1 to 6.1) and Standard minus MinerU + LLM is +3.2 (95% CI 2.2 to 4.2). MinerU's cloud processed all 905 held-out papers. I ran its LLM title-level step through my own relay; with gpt-6.1-sol it returned no parsable levels for 154 of them after three tries and kept MinerU's raw levels (failures in the first 313 papers were not logged; with gpt-6-luna none of the 592 logged papers failed); without those 154 papers Quick check, which sends only candidate lines, is 3.0 points above MinerU + LLM (95% CI 1.9 to 4.0) and Standard is about level with it (+1.0, 95% CI 0.0 to 1.9)."
    },
    sample: {
      title: "Every tool on the same READoc sample (200 documents drawn; 198 have headings in the answer key)",
      date: "2026-10-21", docs: { arxiv: 98, github: 100 },
      rows: [
        { system: "Section Anything Standard (gpt-6-luna)", arxiv: 69.5, github: 71.3, ours: true },
        { system: "MinerU cloud + its LLM title levels (gpt-6.1-sol)", arxiv: 69.3, github: 56.5 },
        { system: "MinerU cloud + its LLM title levels (gpt-6-luna)", arxiv: 65.2, github: 52.5 },
        { system: "Section Anything Quick check (gpt-6-luna)", arxiv: 64.5, github: 70.1, ours: true },
        { system: "MinerU cloud (3.4.4, vlm)", arxiv: 56.0, github: 48.2 },
        { system: "PyMuPDF4LLM (pymupdf 2.0)", arxiv: 52.1, github: 57.5 },
        { system: "Docling 2.140 (heading hierarchy on)", arxiv: 48.4, github: 73.2 },
        { system: "Section Anything Free (no model)", arxiv: 45.7, github: 71.5, ours: true }
      ],
      note: "These 200 documents were also used while improving the method, so the held-out table above is the fairer test for Section Anything's settings."
    },
    full: {
      title: "Full READoc, latest measured version of every setting",
      date: "2026-10-28", docs: { arxiv: 1003, github: 1224 },
      rows: [
        { system: "Section Anything Standard (gpt-6-luna)", arxiv: 69.9, github: 75.2, ours: true },
        { system: "Section Anything Quick check (gpt-6-luna, 0.1.0)", arxiv: 63.9, github: 74.3, ours: true },
        { system: "Section Anything Free (no model)", arxiv: 59.4, github: 81.3, ours: true },
        { system: "Docling 2.140 (heading hierarchy on)", arxiv: 49.3, github: 75.0 }
      ],
      note: "All documents with headings in READoc's arXiv and GitHub sets. Free is release 0.1.5 (0.1.4: 57.3 / 81.3; 0.1.1: 56.6 / 81.3; 0.1.0: 54.2 / 81.3; 51.3 / 75.0 before the outline check). Quick check is 0.1.0 (its 0.1.1 and 0.1.2 gains were measured on the 905 held-out papers above). On the 1,124 GitHub READMEs not used during development, with release 0.1.11 (13 November 2026), Standard and Quick check are about level with Docling (each +1.1, 95% CI -0.0 to +2.2) and Free scores 6.2 higher (95% CI 5.2 to 7.1). Over all 1,224 READMEs, Standard's heading text is a little closer to the answer key than Docling's (READoc heading edit similarity 77.8 vs 73.9)."
    },
    published: {
      title: "Published READoc results (older tool versions, from the READoc paper, arXiv 2409.05137)",
      rows: [
        { system: "Nougat-base", arxiv: 88.5, github: 37.0 },
        { system: "GOT-OCR 2.0", arxiv: 57.7, github: 50.1 },
        { system: "MinerU", arxiv: 42.0, github: 47.2 },
        { system: "Marker", arxiv: 39.4, github: 37.5 },
        { system: "Docling", arxiv: 38.3, github: 22.8 }
      ],
      note: "Not comparable to the runs here: tools have changed since (Docling 2.140, run here in October 2026, scores 49.3 on the full arXiv set against 38.3 published; on the 905 held-out papers Docling 2.158.0 scored 6.6 points above 2.140, 56.0 against 49.4, see the note under the held-out table). Nougat, trained on arXiv papers, has the highest published arXiv score."
    }
  },
  where_others_win: [
    "On the 1,124 READoc GitHub READMEs not used in development, quick and standard are only about level with Docling (76.3 vs 75.2 Heading TEDS; release 0.1.11), five points below Free (81.4). In October, Free scored 81.9 vs Docling's 75.5 on the 1,112 of them that had bookmarks, and Docling reached 79.7 with the same outline idea, proposed upstream in docling#5002.",
    "MinerU with its own LLM title levels on gpt-6.1-sol scores 64.8 on the 905 held-out arXiv papers, about level with Standard (68.0) once the 154 papers where that step failed are set aside (+1.0, 95% CI 0.0 to 1.9), and was level with Standard on the 98 arXiv papers of the development sample in October (69.3 vs 69.5).",
    "Nougat, an OCR model trained on arXiv, has the highest published Heading TEDS on READoc's arXiv papers (88.5 in the READoc paper, older versions; I have not run it).",
    "Free mode depends on PDF bookmarks: on the 905 held-out READoc arXiv papers (release 0.1.11, 13 November 2026, split by bookmarks with that version's extraction), Free is weaker than Docling 2.158.0 with its heading hierarchy option on for the 161 papers without bookmarks: 48.7 against 56.0 (heading-tree TEDS; paired difference -7.4, 95% CI -10.5 to -4.2, from the saved per-paper scores of the two runs: release 0.1.11 of 13 November 2026 and Docling of 13 to 19 December 2026; Docling 2.140 in October: 51.1). On the 744 papers with bookmarks Free scored 64.5, against 49.0 for Docling 2.140 (its saved October scores, not re-run). Quick check scored 68.2 and 70.3, Standard 64.4 and 68.8.",
    "Docling and MinerU also read scanned pages with OCR; Section Anything needs a PDF text layer."
  ],
  rag: {
    title: "Do better headings give better RAG answers?",
    date: "2026-10-19",
    about: "FinanceBench pilot: 27 public SEC filings, 51 questions. Same text, embeddings, context size and models in every arm; only the headings change.",
    rows: [
      { arm: "Fixed-size chunks, no headings", evidence: 27, correct: 25 },
      { arm: "Chunks split at MinerU's headings", evidence: 34, correct: 31 },
      { arm: "Chunks split at Section Anything's headings (Quick check)", evidence: 34, correct: 30, ours: true }
    ],
    of: 51,
    note: "Heading-aware chunks retrieved the right page more often than fixed chunks (a pilot; not significant at 51 questions). On these 10-K filings Section Anything's headings tied MinerU's. " +
          "A larger test on Qasper (200 NLP papers, 707 questions, official answer F1) found the same pattern: section-aware chunks found the " +
          "evidence more often (96.5% vs 93.3%, and 64.9% vs 49.6% with a small context), mostly because their chunks were smaller, but answer " +
          "quality did not change (F1 0.534 vs 0.541), and better headings (ours, the papers' own, Docling's) made no difference on these short papers."
  },
  examples: [
    { id: "arXiv 0908.3175", title: "The Impact of Stellar Populations on the Dynamics of Merger Remnants",
      problem: "Structure: the title should contain the sections, and References belongs at section level.",
      key: ["# The Impact of Stellar Populations…", "###### Abstract", "## 1 Introduction", "## 2 Sample Selection & Observations", "## 3 The Fundamental Plane and Stellar Populations", "## References"],
      docling: ["## The Impact of Stellar Populations… (same level as the sections)", "(Abstract missing)", "## 1 Introduction", "## 2 Sample Selection & Observations", "## 3 The Fundamental Plane and Stellar Populations", "#### References (nested inside section 3)"],
      ours: ["## The Impact of Stellar Populations…", "### Abstract", "### 1 Introduction", "### 2 Sample Selection & Observations", "### 3 The Fundamental Plane and Stellar Populations", "### References"],
      scores: { docling: 33, ours: 98 } },
    { id: "arXiv 2212.03174", title: "A class of naturally generalized special generic maps",
      problem: "Missed subsections and a false heading.",
      key: ["2. Preliminaries", "  2.1 A short exposition on cell complexes…", "  2.2 Differentiable maps and singular points", "  2.3 Diffeomorphisms and bundles", "  2.4 Special generic maps", "  2.5 Fundamental classes…"],
      docling: ["NAOKI KITAZAWA (author name as a heading)", "2. Preliminaries", "  2.4 Special generic maps", "(2.1, 2.2, 2.3, 2.5 and Abstract missing)"],
      ours: ["Abstract", "2. Preliminaries", "  2.1 … 2.5 (all five)", "(also adds 'Conflict of interest' and 'Data availability', which the key does not count)"],
      scores: { docling: 7, ours: 66 } },
    { id: "GitHub 139609621", title: "RCAN image super-resolution README",
      problem: "Sentences and list steps turned into headings.",
      key: ["Contents", "Introduction", "Train / Prepare training data / Begin to train", "Test / Quick start / The whole test pipeline", "Results / Quantitative Results / Visual Results", "Citation", "Acknowledgements"],
      docling: ["… 14 real headings, plus:", "You can use scripts in file 'TrainRCAN_scripts'…", "1. Prepare test data.", "2. Conduct image SR.", "See Quick start", "underlined"],
      ours: ["All 14 answer-key headings, at the right levels, nothing extra"],
      scores: { docling: 51, ours: 100 } }
  ],
  examplesNote: "Examples from the 200-document development sample (Section Anything Standard with gpt-6.1-sol, an earlier version, 2026-10-19; Docling 2.140 with heading hierarchy on). Answer keys are READoc's. They were chosen to show common heading errors, not typical scores: on the 905 held-out papers Docling 2.140 (measured October 2026) scored higher than Standard on 103, and on the sample READMEs Docling scored highest of all tools (73.2).",
  integrations: [
    { name: "LightRAG", status: "on PyPI",
      detail: "pip install lightrag-section-anything. A parser plugin: engines sectionany_free, sectionany_quick, sectionany_standard and sectionany_local write LightRAG's .blocks.jsonl, so its heading-aware chunker works on PDFs without a MinerU or Docling service." },
    { name: "LangChain", status: "on PyPI",
      detail: "pip install langchain-section-anything. SectionAnythingLoader returns one Document per section, with the heading path, pages and character span as metadata." },
    { name: "LlamaIndex", status: "on PyPI",
      detail: "pip install llama-index-readers-section-anything. SectionAnythingReader returns one Document per section, with the heading path, pages and parent/child links; it also works as the .pdf reader of SimpleDirectoryReader." },
    { name: "RAG-Anything", status: "planned", detail: "Converter to its content-list format." },
    { name: "Docling", status: "proposed upstream", detail: "An opt-in option that demotes headers a complete PDF outline does not list: +5.6 Heading TEDS on 796 bookmarked READoc papers, +4.2 on 1,210 READMEs (Docling 2.140, option off vs on, same conversion). Issue docling-project/docling#5002 (open)." }
  ],
  limitations: [
    "Scanned PDFs need OCR first; Section Anything reads the PDF's text layer.",
    "Quick check and Standard send text to the model provider you configure (or to a local model with Ollama).",
    "Every paid run has a hard cost cap per document; models without a known price are refused.",
    "Free drops headings that a complete-looking PDF outline does not list; when the bookmarks stop at the top levels, real deeper headings are lost (about 6% of READMEs lose more than 5 points). SECTIONANY_DEMOTE_UNLISTED_HEADINGS='[]' turns this off.",
    "Free in release 0.1.18 uses the bookmarks of many more PDFs (READoc arXiv, 905 papers, heading-tree TEDS 62.4 with 0.1.17 and 73.1 with 0.1.18, a development figure because the rules were built on these papers; on four draws of 200, 150, 150 and 150 arXiv papers never used in development, +9.6, +9.5, +11.9 and +12.0 points over 0.1.17, the first three measured before later repairs in the release). Known gaps: headings the bookmarks do not list are dropped (paper titles, bold run-in paragraph headings, note boxes); in each of three hand reads of 40 long PDFs with bookmarks one real heading was lost, the last an unnumbered part heading whose bookmark points to the wrong page; a bookmark with a very short or repeated title can add a false section on a line of running text (5 seen in 4 of 40 documents). The tables on this page are older releases and do not include 0.1.18.",
    "Section Anything's rows in the two held-out tables are release 0.1.11 (13 November 2026); every other row measured for this page is from an October 2026 run, except the Docling 2.158.0 row, which is from December 2026."
  ]
};
