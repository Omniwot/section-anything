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


FONT_NAMES = [
    "ABCDEF+CMR10", "ABCDEF+CMBX12", "ABCDEF+CMSSBX10", "ABCDEF+CMBSY10", "ABCDEF+CMTI10", "ABCDEF+CMBXTI10",
    "ABCDEF+CMSL10", "ABCDEF+CMMI10", "ABCDEF+CMSY10", "ABCDEF+SFBX1200", "ABCDEF+SFTI1000", "ABCDEF+ECBX1000",
    "QWERTY+LMRoman10-Regular", "QWERTY+LMRoman10-Bold", "QWERTY+LMRoman10-Italic", "Helvetica", "Helvetica-Bold",
    "Helvetica-Oblique", "Helvetica-BoldOblique", "TimesNewRomanPS-ItalicMT", "TimesNewRomanPS-BoldMT",
    "Arial-ItalicMT", "Arial-BoldItalicMT", "XYZABC+NimbusRomNo9L-Regu", "XYZABC+NimbusRomNo9L-Medi",
    "XYZABC+NimbusRomNo9L-ReguItal", "MinionPro-BoldIt", "MinionPro-It", "AdvTT21fb76a9", "AdvOT8608a8d1.I",
    "DejaVuSans", "DejaVuSans-Oblique", "SourceSansPro-Semibold", "Roboto-Black", "Inter-Heavy", "Futura-Demi",
    "Verdana-Italic", "Garamond-Kursiv", "Univers-Obl", "unknown", "", "+", "A+B+C-BoldIt", "It", "Ital", "cmbx10"]


def _old_bold(name):
    from section_anything.extract import BOLD_FONT

    return bool(BOLD_FONT.search(name))


def _old_italic(name, by_descriptor):
    from section_anything.extract import ITALIC_FONT

    return name in by_descriptor or bool(ITALIC_FONT.search(name.split("+")[-1]))


def test_font_name_tests_are_cached_and_unchanged():
    from section_anything.extract import _is_bold, _is_italic

    rng = random.Random(3)
    names = FONT_NAMES + ["".join(rng.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+-,_ ")
                                  for _ in range(rng.randint(0, 30))) for _ in range(3000)]
    by_descriptor = {"AdvTT21fb76a9", "Helvetica"}
    for name in names + names:  # the second pass is served from the cache
        assert _is_bold(name) == _old_bold(name), name
        assert _is_italic(name, by_descriptor) == _old_italic(name, by_descriptor), name
    # The descriptor set is read each time, not cached: a name added later counts from then on.
    later: set[str] = set()
    assert not _is_italic("DejaVuSans", later)
    later.add("DejaVuSans")
    assert _is_italic("DejaVuSans", later)


def test_font_names_that_are_not_strings_fail_as_before():
    from section_anything.extract import _is_bold, _is_italic

    for bad in (b"Helvetica-Bold", 7, None):
        for new, old in ((lambda n: _is_bold(n), _old_bold), (lambda n: _is_italic(n, set()), lambda n: _old_italic(n, set()))):
            try:
                old(bad)
            except Exception as e_old:  # noqa: BLE001
                try:
                    new(bad)
                except Exception as e_new:  # noqa: BLE001
                    assert (type(e_new), str(e_new)) == (type(e_old), str(e_old))
                else:
                    raise AssertionError(f"{bad!r} did not fail") from None
            else:
                assert new(bad) == old(bad)
