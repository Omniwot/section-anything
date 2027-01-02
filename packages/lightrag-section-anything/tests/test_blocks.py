import sys
from dataclasses import dataclass
from types import ModuleType

import pytest
from section_anything import structure
from section_anything.extract import Extraction, Line, Page

from lightrag_section_anything.blocks import _heading_lines, _reflow, build_blocks


@dataclass
class L:  # minimal stand-in for app.sectioning.extract.Line
    i: int
    page: int
    text: str
    y1: float
    size: float = 10.0
    x0: float = 72.0
    x1: float = 540.0

    @property
    def y0(self) -> float:
        return self.y1 - self.size


@dataclass
class Ext:
    lines: list


def _ext(texts):
    lines, y, page = [], 760.0, 1
    for _i, t in enumerate(texts):
        if t == "<page>":
            page, y = page + 1, 760.0
            continue
        lines.append(L(len(lines), page, t, y))
        y -= 12.0
    return Ext(lines)


def sec(first, level, title, number="", flags=()):
    return {"first_line": first, "level": level, "title": title, "number": number, "flags": list(flags)}


def test_parents_are_ancestors_only_and_title_block():
    ext = _ext(["My Paper", "intro text", "1 Introduction", "body a", "1.1 Scope", "body b", "2 Methods", "body c"])
    blocks, title = build_blocks(ext, [sec(0, 1, "My Paper", flags=["doc_title"]), sec(2, 1, "Introduction", "1"),
                                       sec(4, 2, "Scope", "1.1"), sec(6, 1, "Methods", "2")])
    assert title == "My Paper"
    by = {b["heading"]: b for b in blocks}
    assert by["My Paper"]["level"] == 0 and by["My Paper"]["is_title_block"]
    assert by["1 Introduction"]["parent_headings"] == []
    assert by["1.1 Scope"]["parent_headings"] == ["1 Introduction"]
    assert by["2 Methods"]["parent_headings"] == []
    assert by["1.1 Scope"]["content"].startswith("## 1.1 Scope\n")
    assert "body b" in by["1.1 Scope"]["content"] and "Scope\n1.1" not in by["1.1 Scope"]["content"]


def test_preface_and_wrapped_heading():
    ext = _ext(["Copyright notice", "Article 9", "Freedom of association", "All Germans shall have the right"])
    blocks, _ = build_blocks(ext, [sec(1, 2, "Article 9 Freedom of association")])
    assert blocks[0]["session_type"] == "preface" and blocks[0]["level"] == 0
    body = blocks[1]["content"].split("\n")
    assert body[0] == "## Article 9 Freedom of association" and body[1] == "All Germans shall have the right"


def test_run_in_heading_keeps_its_line():
    ext = _ext(["Short title. This Act may be cited as the Example Act."])
    assert _heading_lines(ext.lines, "Short title.") == 0


@pytest.fixture
def heading_line(monkeypatch):
    """The one function that `build_blocks` takes from LightRAG, so that these tests run without it."""
    for name in ("lightrag", "lightrag.parser", "lightrag.parser._markdown"):
        monkeypatch.setitem(sys.modules, name, ModuleType(name))
    sys.modules["lightrag.parser._markdown"].render_heading_line = lambda level, text: "#" * level + " " + text


def _figures_ext():
    """A heading on two lines with a figure between them, a figure in the text and a page number."""
    rows = [(72.0, 600.0, "The beds of the"), (400.0, 595.0, "17"), (72.0, 584.0, "lower garden"), (72.0, 560.0, "Roses and peas grow here."),
            (400.0, 540.0, "18"), (300.0, 30.0, "1")]
    lines = [Line(i, 1, t, x, y, x + 5.0 * len(t), y + 10.0, 10.0, False, 0, len(t)) for i, (x, y, t) in enumerate(rows)]
    return Extraction([Page(1, 612.0, 792.0, 0.0, 0.0, 0, True)], lines, "\n".join(ln.text for ln in lines))


@pytest.mark.parametrize("known", [True, False])
def test_figures_of_the_text_are_no_heading_lines(heading_line, monkeypatch, known):
    """The section text has figures that the sections were found without. Between a heading's lines they go to the
    block's text. A release of the library that does not name them works as before."""
    ext = _figures_ext()
    hidden = structure.text_furniture_of(ext)
    assert hidden == {5}
    if not known:
        monkeypatch.delattr(structure, "returned_figures")
    [block], _ = build_blocks(ext, [sec(0, 1, "The beds of the lower garden")], hidden)
    text = " ".join(block["content"].split("\n")[1:])
    assert text == ("17 Roses and peas grow here. 18" if known else "17 lower garden Roses and peas grow here. 18")
    assert block["positions"] == [{"type": "bbox", "anchor": "1", "range": [72.0, 610.0, 410.0, 540.0]}]


def test_blocks_of_a_set_that_is_not_the_texts(heading_line):
    ext = _figures_ext()
    heading = [sec(0, 1, "The beds of the lower garden")]
    for furniture in (None, set()):  # every line is kept, and may be a heading's
        [block], _ = build_blocks(ext, heading, furniture)
        assert "lower garden" in " ".join(block["content"].split("\n")[1:])
    [block], _ = build_blocks(ext, heading, structure.furniture_of(ext))
    assert block["content"].split("\n")[1:] == ["Roses and peas grow here."]


def test_reflow_joins_lines_and_dehyphenates():
    ext = _ext(["The quick brown fox jumps over the lazy dog and keeps run-", "ning until the end of the line.",
                "<page>", "Next paragraph starts here."])
    paras = _reflow(ext.lines)
    assert paras[0] == "The quick brown fox jumps over the lazy dog and keeps running until the end of the line."
    assert paras[1] == "Next paragraph starts here."


def test_private_library_names_are_the_known_ones():
    """The private section-anything names this package uses are the ones its pin (below 1.2) and blocks.py name;
    a new one needs the same care."""
    import ast
    import inspect

    import section_anything
    from lightrag_section_anything import blocks, core, parser

    private = set()
    for module in (blocks, core, parser):
        for node in ast.walk(ast.parse(inspect.getsource(module))):
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("section_anything"):
                private |= {f"{node.module}.{a.name}" for a in node.names
                            if node.module != "section_anything" or a.name not in section_anything.__all__}
    assert private == {"section_anything.export.heading_lines", "section_anything.export.heading_text",
                       "section_anything.export.reflow", "section_anything.structure"}
