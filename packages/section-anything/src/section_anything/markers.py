"""Find a model-quoted marker in the document text.

The model quotes markers "verbatim", but quotes rarely survive byte-for-byte:
curly vs straight quotes, dashes, ligatures (ﬁ), soft hyphens, words split by a
line-break hyphen, and stray spacing all differ between what a PDF stores and
what a model types back. Both sides are therefore reduced to a canonical form
— case-folded letters and digits separated by single spaces — while keeping a
map from every canonical character back to its position in the original
text. Matching happens in canonical space; results are mapped back so the
section boundary lands on the exact original character.

The map is an ``array('i')`` (4 bytes per character) rather than a list of ints (about 36 bytes
per character), so a 500-page document's locator stays in the tens of megabytes.

`canon` keeps its results for short strings (`CANON_CACHE_SIZE` strings of up to `CANON_CACHE_MAX_LEN`
characters): the structure step asks for the same lines' canonical form several times over (name indexes,
running heads, contents entries, the outline check).
"""

from __future__ import annotations

import bisect
import functools
import re
from array import array
from dataclasses import dataclass

from rapidfuzz import fuzz

LIGATURES = {"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl"}
FUZZY_MIN = 85.0
# `canon`'s cache: at most this many strings, each at most this long (a few megabytes for typical lines). Longer
# strings (section windows, whole texts) are worked out each time.
CANON_CACHE_SIZE = 65_536
CANON_CACHE_MAX_LEN = 200


def _canon(text: str) -> tuple[str, array]:
    out: list[str] = []
    origin = array("i")
    pending_space = False
    n = len(text)
    i = 0
    while i < n:
        ch = text[i]
        # "infor-\nmation" → "information": a hyphen ending a line before a
        # lowercase continuation is a typesetting artifact, not punctuation.
        if ch in "-­" and i + 2 < n and text[i + 1] == "\n" and text[i + 2].islower():
            i += 2
            continue
        for c in LIGATURES.get(ch, ch).casefold():
            if c.isalnum():
                if pending_space and out:
                    out.append(" ")
                    origin.append(i)
                out.append(c)
                origin.append(i)
                pending_space = False
            else:
                pending_space = True
        i += 1
    return "".join(out), origin


_LIGATURE_TABLE = str.maketrans(LIGATURES)
# Runs of letters and digits: `[^\W_]` matches exactly the characters `str.isalnum` accepts (`\w` is those and "_").
_ALNUM_RUN = re.compile(r"[^\W_]+")
# A hyphen or soft hyphen ending a line, with the character after the line break.
_LINE_BREAK = re.compile(r"[-\xad]\n(?=(.))", re.S)


def _joined_break(m: re.Match[str]) -> str:
    """`_canon`'s rule: a line-break hyphen before a lowercase letter goes with the break; any other stays."""
    return "" if m.group(1).islower() else m.group(0)


def _canon_text(text: str) -> str:
    """`_canon(text)[0]` for a string, without the map: line-break hyphens joined, ligatures spelled out, case-folded
    (folding is per character, so the whole string folds as its characters do), runs of letters and digits joined by
    single spaces."""
    if "\n" in text:
        text = _LINE_BREAK.sub(_joined_break, text)
    return " ".join(_ALNUM_RUN.findall(text.translate(_LIGATURE_TABLE).casefold()))


_canon_cached = functools.lru_cache(maxsize=CANON_CACHE_SIZE)(_canon_text)


def canon(text: str) -> str:
    """The canonical form of `text` (`_canon` without its map back to the original)."""
    if type(text) is not str:
        return _canon(text)[0]
    return _canon_cached(text) if len(text) <= CANON_CACHE_MAX_LEN else _canon_text(text)


@dataclass
class Hit:
    start: int  # original-text char offsets
    end: int
    score: float
    method: str  # "exact" | "fuzzy"


class Locator:
    def __init__(self, text: str) -> None:
        self.text = text
        self.s, self.origin = _canon(text)

    def _to_canon(self, pos: int) -> int:
        return min(bisect.bisect_left(self.origin, pos), len(self.s))

    def find_all(self, marker: str, lo: int = 0, hi: int | None = None, limit: int = 50) -> list[Hit]:
        """Every exact (canonical) occurrence of `marker` in [lo, hi), in order."""
        m = canon(marker)
        if len(m) < 3:
            return []
        hi = len(self.text) if hi is None else hi
        clo, chi = self._to_canon(lo), self._to_canon(hi)
        out: list[Hit] = []
        k = self.s.find(m, clo, chi)
        while k != -1 and len(out) < limit:
            out.append(Hit(self.origin[k], self.origin[k + len(m) - 1] + 1, 100.0, "exact"))
            k = self.s.find(m, k + 1, chi)
        return out

    def find(self, marker: str, near: int | None = None, lo: int = 0, hi: int | None = None) -> Hit | None:
        """Locate `marker` within original-text range [lo, hi), preferring the
        occurrence closest to `near`."""
        m = canon(marker)
        if len(m) < 3:
            return None
        hi = len(self.text) if hi is None else hi
        clo, chi = self._to_canon(lo), self._to_canon(hi)
        target = self._to_canon(near) if near is not None else clo

        best = None
        k = self.s.find(m, clo, chi)
        while k != -1:
            if best is None or abs(k - target) < abs(best - target):
                best = k
            k = self.s.find(m, k + 1, chi)
        if best is not None:
            return Hit(self.origin[best], self.origin[best + len(m) - 1] + 1, 100.0, "exact")

        # Fuzzy fallback, bounded so a 500-page document stays fast.
        span = max(4000, len(m) * 40)
        wlo, whi = max(clo, target - span), min(chi, target + span)
        if whi - wlo < len(m):
            return None
        al = fuzz.partial_ratio_alignment(m, self.s[wlo:whi], score_cutoff=FUZZY_MIN)
        if al is None:
            return None
        a, b = wlo + al.dest_start, wlo + al.dest_end
        return Hit(self.origin[a], self.origin[max(a, b - 1)] + 1, round(al.score, 1), "fuzzy")
