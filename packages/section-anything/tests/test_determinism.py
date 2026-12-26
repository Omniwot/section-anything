"""Layout analysis gives the same reading order on every run (research finding F029).

pdfminer breaks ties between equally distant text boxes by `id()`, so table cells could come out
in a different order in each process. `extract` uses a copy of its grouping that breaks ties by
the boxes' order instead. And Free sets the same levels under every hash seed: ties between two kinds of label
go to the kind seen first, not to the order of a Python set."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import body, write_pdf
from pdfminer.layout import LTTextBoxHorizontal, LTTextGroup

from section_anything.extract import _stable_group_textboxes, extract

# A 3 x 3 table: equal cells, equal gaps, so many box pairs are exactly as far apart.
CELLS = [(72 + 100 * c, 600 - 30 * r, 72 + 100 * c + 80, 600 - 30 * r + 12) for r in range(3) for c in range(3)]
PAGE = SimpleNamespace(bbox=(0, 0, 612, 792))


def _leaves(obj) -> list[tuple]:
    if isinstance(obj, LTTextGroup):
        return [leaf for child in obj for leaf in _leaves(child)]
    return [obj.bbox]


def _grouped(allocation_order: list[int]) -> list[tuple]:
    """Group the table's boxes, given to the function in table order but created in another order
    (so their ids, which pdfminer uses for ties, are in another order too)."""
    made = {}
    for k in allocation_order:
        box = LTTextBoxHorizontal()
        box.set_bbox(CELLS[k])
        made[k] = box
    groups = _stable_group_textboxes(PAGE, None, [made[k] for k in range(len(CELLS))])
    assert len(groups) == 1
    return _leaves(groups[0])


def test_ties_do_not_depend_on_object_ids():
    forward = _grouped(list(range(9)))
    assert sorted(forward) == sorted(CELLS)
    assert _grouped(list(reversed(range(9)))) == forward
    assert _grouped([4, 0, 8, 2, 6, 1, 7, 3, 5]) == forward


def test_extraction_is_repeatable(table_pdf):
    first = extract(table_pdf)
    assert first.text.startswith("Results")
    assert all(extract(table_pdf).text == first.text for _ in range(3))


# Two kinds of label tie: "Notes" is set like as many Parts as Chapters; Divisions and Sections both hold Parts.
TIED = {
    "a last heading set like two kinds": (
        ["Part 1 Tools", "Chapter 1 Spades", "Chapter 2 Rakes", "Part 2 Seeds", "Notes"], [1, 2, 2, 1, 1]),
    "two kinds above a third": (
        ["Division 1 Beds", "Part 1 Paths", "Section 1 Soil", "Part 1 Water", "Section 1 Peas", "Division 2 Sheds",
         "Part 1 Doors"], [1, 3, 2, 3, 2, 1, 3]),
}

EVERY_OUTPUT = """
import json, sys
from section_anything import Settings, section

tree = section(sys.argv[1], settings=Settings(isolate_extraction=False))
tree.seconds = 0.0
print(json.dumps({"probe": hash("a string"), "levels": [s["level"] for s in tree.sections],
                  "outputs": [tree.to_json(text=True, references=True), tree.to_markdown(), tree.to_markdown(body=True),
                              [vars(c) for c in tree.chunks()], tree.to_unstructured_elements()]}))
"""


@pytest.mark.parametrize("name", TIED)
def test_levels_do_not_depend_on_the_hash_seed(tmp_path, name):
    """Each document in fresh processes with six values of PYTHONHASHSEED: the same bytes in every output."""
    import section_anything

    headings, levels = TIED[name]
    pdf = write_pdf(tmp_path / "tied.pdf", [[line for h in headings for line in [(h, 14, True), *body(2)]]])
    src = str(Path(section_anything.__file__).resolve().parent.parent)
    runs = [json.loads(subprocess.run(
        [sys.executable, "-c", EVERY_OUTPUT, str(pdf)], capture_output=True, text=True, check=True,
        env={**os.environ, "PYTHONHASHSEED": seed, "PYTHONPATH": src}).stdout) for seed in "012345"]
    assert len({run["probe"] for run in runs}) == 6  # the seeds were in force
    assert [run["levels"] for run in runs] == [levels] * 6
    assert len({json.dumps(run["outputs"]) for run in runs}) == 1
