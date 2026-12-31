# langchain-section-anything

A LangChain document loader for [Section Anything](https://github.com/Omniwot/section-anything):
it finds the sections of a PDF (every heading, its level, its pages and its exact text) and
returns **one `Document` per section**, with the heading path in the metadata. The default mode
runs locally with rules only, calls no model and costs nothing.

## Install

```sh
pip install langchain-section-anything
# latest from GitHub:
pip install "git+https://github.com/Omniwot/section-anything#subdirectory=packages/langchain-section-anything"
```

Python 3.11+. Depends on `section-anything` (1.0 or newer, below 2) and `langchain-core` only. It uses
only the library's public names ([STABILITY.md](https://github.com/Omniwot/section-anything/blob/main/docs/STABILITY.md)).

## Example

```python
from langchain_section_anything import SectionAnythingLoader

loader = SectionAnythingLoader("paper.pdf")  # mode="free": rules only, no model, $0
docs = loader.load()  # or loader.lazy_load(), await loader.aload()

doc = docs[2]
print(doc.page_content[:59])         # '### 1.1 Scope\n\nSectioning splits a long document into parts'
print(doc.metadata["heading_path"])  # ['1 Introduction', '1.1 Scope']
print(doc.metadata["page_start"], doc.metadata["page_end"])  # 1 1
```

Sections vary in length; to cap chunk size, pass `chunk=True` (or a dict of `SectionTree.chunks`
options, see below), or split the Documents further (for example with
`RecursiveCharacterTextSplitter.split_documents`), which keeps the metadata on every chunk.

## Options

`SectionAnythingLoader(file_path, mode="free", *, include_heading=True, chunk=False, **opts)`

- `file_path`: a path, or a list of paths.
- `mode`: `free` (bookmarks, table of contents and typography rules; nothing leaves the machine),
  `quick` (a small model reviews candidate heading lines, about $0.07 per 1,000 pages),
  `standard` (a model reads every line), `auto` (free, then quick when Free is unsure) or
  `local:<ollama model>`. Over the per-document cost cap (default $0.50) a run is downgraded
  (standard → quick → free) or refused.
- `include_heading`: start each Document with its heading as a Markdown line (`## 1 Introduction`).
  With `False`, sections with no text of their own (a heading directly followed by a subheading)
  are skipped.
- `chunk`: size-capped chunks instead of whole sections (`SectionTree.chunks`): `True` for its
  defaults (at most 2,000 characters, sibling sections under 200 merged), or a dict of its options
  (`max_chars`, `min_chars`, `overlap_chars`, `length`, `prefix`, `lead_in`). Each Document's text
  then starts with the chunk's heading path (`3 Method > 3.1 Data`) unless `prefix` is `False`, and
  its metadata adds `chunk_index` and `lead_in` and has no `start` and `end`. `lead_in` is off by default; with
  `True` a chunk that starts inside a list carries the line that introduces the list, for example "Apply the
  following changes to Method 2:", in its `lead_in` metadata and, with `prefix`, in its text under
  the heading path.
- `**opts` go to `section_anything.section`: `api_key`, `base_url`, `model`, `max_usd`, `prices`,
  `over_budget`, `max_pages`, `extract_timeout`, `progress`, `settings`. Anything not given falls
  back to the `SECTIONANY_*` environment variables; see the
  [library README](https://github.com/Omniwot/section-anything/tree/main/packages/section-anything#configuration).
  Keys are never logged or put in metadata.

## Text and metadata

A Document's text is the section's own text, from its heading to the next heading, reflowed into
paragraphs with running headers and footers removed (the same text as `section-anything --body`).
Text before the first heading is a Document of its own (flag `front_matter`).

| Key | Meaning |
|---|---|
| `source` | the PDF path |
| `section_index` | position in the document's section list (0-based) |
| `title`, `number`, `level` | heading text, numbering as printed (`"3.1"` or `""`), 1 = top level |
| `heading_path` | list of headings from the outermost section down to this one |
| `page_start`, `page_end` | 1-based pages |
| `heading_bbox` | where the heading is printed: `{"page", "x0", "y0", "x1", "y1"}`, in PDF points from the page's bottom-left corner (None when nothing is printed) |
| `start`, `end` | character range in the library's extracted text |
| `flags` | for example `doc_title`, `front_matter`, `generated_title` |
| `document_title` | the document's title, if found |
| `mode`, `model`, `document_cost_usd` | how the document was sectioned (after any downgrade) and what the whole document cost |

`heading_path` and `flags` are lists, and `heading_bbox` is a dict. For a vector store that accepts only
scalar metadata, join the lists (`" > ".join(...)`), or drop all three with `filter_complex_metadata` from
`langchain_community.vectorstores.utils` before indexing.

## Stability

From 1.0 on, the loader, its parameters and methods and the metadata keys in this README are not removed,
renamed or given another meaning in any 1.x release; that waits for 2.0. New ones can be added. `load`
and `aload` are LangChain's (`BaseLoader`) and follow it. As in the library, the sections found for a
document are not promised, and neither are default values, except that the default mode stays `free`.
What the library's [Stability](https://github.com/Omniwot/section-anything/blob/main/docs/STABILITY.md)
page lists under "may change", such as `separate_footnotes` or `page_workers`, may change here too.

## Licence

Apache-2.0. See `LICENSE` and `NOTICE`.
