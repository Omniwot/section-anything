# section-anything-mcp

<!-- mcp-name: io.github.Omniwot/section-anything -->

The [Section Anything](https://github.com/Omniwot/section-anything) MCP server, packaged so that
MCP clients can start it with `uvx section-anything-mcp`. It installs `section-anything[mcp]`
(0.1.10 or newer, 1.x included) and runs its server on stdio. Installing `section-anything[mcp]` yourself gives the same
`section-anything-mcp` command.

Tools (read-only): `outline_pdf` (a PDF's outline as text, one line per section with its index,
heading and pages), `section_pdf` (the same heading tree as JSON: levels, parents, heading paths,
pages, character spans), `read_sections` (the text of chosen sections) and `estimate_cost` (what
Quick check and Standard would cost). Free mode by default: local, no model, $0.

An agent calls `outline_pdf` first, then `read_sections` with the indexes of the sections it needs.
The outline costs about a fifth of the tokens of `section_pdf`'s JSON (median 848 against 4,773 on
20 public documents; research finding F086), so the full tree is only worth fetching when its
parents, spans or confidence values are needed.

```sh
claude mcp add --transport stdio section-anything -- uvx section-anything-mcp
```

Options: `--root DIR` (only read PDFs under DIR; repeatable) and `--max-usd` (the per-document cap
for paid modes; 0 keeps every run free). Paid modes read `OPENAI_API_KEY` or `ANTHROPIC_API_KEY`
from the server's environment. Section text is the document's content: treat it as data.

Apache-2.0. Documentation: the main repository's README, "Use from an agent".
