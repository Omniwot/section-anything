"""The MCP server, driven in process through the SDK's own client (no network, free mode only)."""

from __future__ import annotations

import asyncio

import pytest

pytest.importorskip("mcp")

from mcp import Client  # noqa: E402

from section_anything import SectionTree, section  # noqa: E402
from section_anything.api import LABEL_KEYS  # noqa: E402
from section_anything.mcp_server import build_server, main  # noqa: E402

from test_page_box import _write  # noqa: E402


def _call(server, tool: str, args: dict):
    async def go():
        async with Client(server) as client:
            return await client.call_tool(tool, args)

    return asyncio.run(go())


def test_tools_are_listed_read_only_with_output_schemas():
    async def go():
        async with Client(build_server()) as client:
            return (await client.list_tools()).tools

    tools = {t.name: t for t in asyncio.run(go())}
    assert set(tools) == {"outline_pdf", "section_pdf", "read_sections", "estimate_cost"}
    for t in tools.values():
        assert t.annotations.read_only_hint is True
        assert bool(t.output_schema) == (t.name != "outline_pdf")  # the outline is plain text
    assert "heading_path" in str(tools["section_pdf"].output_schema)
    assert "Call this first" in tools["outline_pdf"].description


def test_outline_then_read_sections(paper_pdf):
    server = build_server()
    res = _call(server, "section_pdf", {"path": str(paper_pdf)})
    assert not res.is_error
    data = res.structured_content
    assert data["mode"] == "free" and data["cost_usd"] == 0.0
    assert [s["heading_path"] for s in data["sections"]][2] == ["1 Introduction", "1.1 Scope"]
    assert all("text" not in s for s in data["sections"])

    res = _call(server, "read_sections", {"path": str(paper_pdf), "indexes": [1, 3], "max_chars": 60})
    got = res.structured_content["sections"]
    assert [s["heading_path"] for s in got] == [["1 Introduction"], ["2 Methods"]]
    assert got[0]["text"].startswith("Sectioning splits a long document")  # body only, heading left out
    assert got[0]["truncated"] is True and len(got[0]["text"]) == 60


def test_section_pdf_leaves_out_page_labels(tmp_path):
    """The result and its declared schema are those of 0.1.31, also for a PDF with page labels of its own."""
    pages = [[(72, 700, f"{k} {word}", False, 14), (72, 670, "Some plain words here.", False)] for k, word in ((1, "Opening"), (2, "Closing"))]
    pdf = _write(tmp_path / "a.pdf", pages, [(0, 0)] * 2, labels=b"<< /Nums [0 << /S /r >>] >>")
    tree = section(pdf)
    assert tree.page_labels == ["i", "ii"] and len(tree.sections) == 2
    res = _call(build_server(), "section_pdf", {"path": str(pdf)})
    assert not res.is_error
    data = res.structured_content
    assert set(data) == {"section_anything", "mode", "model", "pages", "sections", "flagged", "calls", "input_tokens",
                         "output_tokens", "cost_usd", "seconds", "downgraded", "usage", "possible_misses", "warnings"}
    assert all(set(s) == {"number", "title", "level", "page_start", "page_end", "start", "end", "flags", "confidence", "parent",
                          "heading_path", "heading_bbox"} for s in data["sections"])
    assert [s["heading_bbox"] for s in data["sections"]] == [s["heading_bbox"] for s in tree.sections]
    assert not any(key in res.content[0].text for key in LABEL_KEYS)

    async def go():
        async with Client(build_server()) as client:
            return {t.name: t for t in (await client.list_tools()).tools}["section_pdf"].output_schema

    declared, whole = asyncio.run(go()), SectionTree.json_schema()
    assert not any(key in str(declared) for key in LABEL_KEYS)
    for part in (whole, whole["$defs"]["Section"]):
        for key in LABEL_KEYS & set(part["properties"]):
            del part["properties"][key]

    def untitled(schema):
        # The "title" notes on a schema: some releases of the MCP package leave them out of the declared schema.
        if isinstance(schema, dict):
            return {k: untitled(v) for k, v in schema.items() if not (k == "title" and isinstance(v, str))}
        return [untitled(v) for v in schema] if isinstance(schema, list) else schema

    assert untitled(declared) == untitled(whole)


def test_bad_requests_come_back_as_tool_errors(paper_pdf, tmp_path):
    server = build_server(roots=[tmp_path / "elsewhere"])
    res = _call(server, "section_pdf", {"path": str(paper_pdf)})
    assert res.is_error and "outside the folders" in res.content[0].text

    server = build_server()
    for args, message in [
        ({"path": "paper.pdf"}, "absolute path"),
        ({"path": str(tmp_path / "notes.txt")}, "only .pdf"),
        ({"path": str(tmp_path / "missing.pdf")}, "no such file"),
        ({"path": str(paper_pdf), "mode": "turbo"}, "unknown mode"),
        ({"path": str(paper_pdf), "mode": "quick"}, "API key"),
    ]:
        res = _call(server, "section_pdf", args)
        assert res.is_error and message in res.content[0].text, (args, res.content[0].text)
    res = _call(server, "read_sections", {"path": str(paper_pdf), "indexes": [99]})
    assert res.is_error and "sections 0 to 4" in res.content[0].text


def test_cost_estimate_and_free_only_ceiling(paper_pdf):
    res = _call(build_server(max_usd=0.0), "estimate_cost", {"path": str(paper_pdf)})
    est = res.structured_content
    assert est["pages"] == 2 and est["max_usd"] == 0.0
    by_mode = {m["mode"]: m for m in est["modes"]}
    assert by_mode["free"]["cost_usd"] == 0.0 and not by_mode["free"]["over_cap"]
    assert by_mode["quick"]["model"] == "gpt-6-luna" and by_mode["quick"]["cost_usd"] > 0
    assert by_mode["standard"]["over_cap"] is True
    # A call cannot raise the server's ceiling.
    res = _call(build_server(max_usd=0.1), "estimate_cost", {"path": str(paper_pdf), "max_usd": 5.0})
    assert res.structured_content["max_usd"] == 0.1


def test_main_without_the_extra(monkeypatch, capsys):
    import section_anything.mcp_server as m

    monkeypatch.setattr(m, "MCPServer", None)
    assert main([]) == 2
    assert "pip install 'section-anything[mcp]'" in capsys.readouterr().err


def test_main_is_the_command_entry_point(capsys):
    """`section_anything.mcp_server.main` is promised: the command runs it, and so does the section-anything-mcp
    package."""
    import tomllib
    from pathlib import Path

    project = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text())["project"]
    assert project["scripts"]["section-anything-mcp"] == "section_anything.mcp_server:main"
    with pytest.raises(SystemExit) as exit_:
        main(["--help"])
    assert exit_.value.code == 0 and "--max-usd" in capsys.readouterr().out
