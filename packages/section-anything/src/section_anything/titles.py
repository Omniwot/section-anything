"""How a section's title is written in the result, the same in every mode.

- A title spells out the ligature characters a PDF's text layer keeps ("ﬁnite" -> "finite"). Only the title
  changes: the document text and every character offset stay as extracted.
- `run_in_end`: where a run-in heading ends on a line that goes on into its paragraph ("2.1. Xibor rates. The
  underlying quantities of" -> "Xibor rates"). The caller decides from the layout whether the line goes on into
  body text (`rules._finish_title`).
"""

from __future__ import annotations

import re

LIGATURES = str.maketrans({"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st"})

# Words that end with a dot without ending a sentence ("Fig. 2", "Sec. 3", "et al. The").
ABBREVIATIONS = frozenset(
    "al app approx art ca cf ch chap co corp cor def dept dr ed eds eq eqn eqns eqs est et etc ex fig figs inc jr "
    "lem ltd mr mrs ms no nos nr op pp par para prof prop ref refs resp rev sec sect secs sr st tab thm viz vol "
    "vols vs".split()
)
# A dot, then the next sentence: white space and a capital letter.
_SENTENCE_END = re.compile(r"\.\s+(?=[^\W\d_])")


def tidy_title(title: str) -> str:
    return title.translate(LIGATURES)


def fold(text: str) -> str:
    """Letters and digits only, lower case, ligatures spelled out: how a title is compared with the line that prints
    it (chunking, export, references), whichever of the two spells out its ligatures."""
    return re.sub(r"\W+", "", text.translate(LIGATURES).lower())


def _ends_sentence(word: str) -> bool:
    """`word` (the text before a dot, up to the white space before it) can end a sentence: not an initial or a
    single letter ("A.", "U.S.", "e.g."), not a number or a Roman numeral ("2.1.", "Lemma 2.", "Part II."), not a
    common abbreviation ("Fig.", "vs.")."""
    w = word.lstrip("([{\"'“‘")
    letters = [c for c in w if c.isalpha()]
    if len(letters) < 2 or any(c.isdigit() for c in w):
        return False
    if re.fullmatch(r"[IVXLC]+", w) or re.fullmatch(r"(?:[^\W\d_]\.)+[^\W\d_]", w):
        return False
    return w.lower() not in ABBREVIATIONS


def run_in_end(text: str, frm: int = 0) -> int | None:
    """Where the heading ends in `text` when a sentence follows it on the same line: the index of the first dot at
    or after `frm` followed by white space and a capital letter, when that dot ends a sentence (`_ends_sentence`)
    and has a title of at least two letters before it. None otherwise: a first dot that does not end a sentence
    ("Model 2. We now ...", "state of the art. We ...") means the line is not cut at all, never at a later one."""
    for m in _SENTENCE_END.finditer(text, frm):
        if not text[m.end()].isupper():
            continue
        before = text[:m.start()]
        word = before.rsplit(None, 1)[-1] if before.strip() else ""
        return m.start() if _ends_sentence(word) and sum(c.isalpha() for c in before) >= 2 else None
    return None
