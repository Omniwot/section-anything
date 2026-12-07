"""Speed changes that must not change any output: each is compared with the code it replaced."""

from __future__ import annotations

import random

from section_anything import markers
from section_anything.markers import CANON_CACHE_MAX_LEN, CANON_CACHE_SIZE, _canon, canon

# Characters whose canonical form is not one lowercase letter or digit: ligatures, letters that case-fold to more
# than one character or to a letter with a combining mark, a combining mark that folds to a letter, hyphens, soft
# hyphens, line breaks, the underscore, digits of other scripts, CJK and symbols.
TRICKY = list("ﬀﬁﬂﬃﬄﬅﬆßẞİıŉǰΐΰᾳῼ̇́ͅσςΣ_-\xad\n\r\t ‐–—·…'\"()[]0123456789٣०Ⅻ²½") + [
    "a", "b", "Z", "é", "É", "ǅ", "中", "\U0001d400", "\ud800"]


def _strings(seed: int, n: int, longest: int = 40) -> list[str]:
    rng = random.Random(seed)
    alphabet = TRICKY + list("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ")
    return ["".join(rng.choice(alphabet) for _ in range(rng.randint(0, longest))) for _ in range(n)]


def test_canon_cache_gives_the_uncached_form():
    texts = _strings(1, 3000) + ["infor-\nmation", "infor\xad\nmation", "infor-\nMation", "-\n", "x-\n", "ﬁnal ﬂow"]
    for text in texts + texts:  # the second pass is served from the cache
        assert canon(text) == _canon(text)[0], repr(text)
    long = "Chapter 1 " * (CANON_CACHE_MAX_LEN // 5)
    assert canon(long) == _canon(long)[0]


def test_canon_cache_is_bounded_and_keeps_only_short_strings():
    info = markers._canon_cached.cache_info()
    assert info.maxsize == CANON_CACHE_SIZE
    markers._canon_cached.cache_clear()
    canon("x" * (CANON_CACHE_MAX_LEN + 1))
    assert markers._canon_cached.cache_info().currsize == 0
    canon("Short title")
    assert markers._canon_cached.cache_info().currsize == 1


def test_canon_of_other_types_is_as_before():
    # Only plain strings are cached; anything else takes the old path, with the old result or error.
    assert canon(["ab", "-", "Cd"]) == _canon(["ab", "-", "Cd"])[0]

    class Text(str):
        pass

    assert canon(Text("Ab ﬁ")) == "ab fi"
    for bad in (None, 3, b"ab"):
        try:
            _canon(bad)
        except TypeError as old:
            try:
                canon(bad)
            except TypeError as new:
                assert type(new) is type(old)
            else:
                raise AssertionError(f"canon({bad!r}) did not fail")
