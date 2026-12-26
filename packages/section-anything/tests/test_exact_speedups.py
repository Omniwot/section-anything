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


def _old_save_bytes(ext) -> bytes:
    """`Extraction.save` as it was, with `dataclasses.asdict`."""
    import json
    from dataclasses import asdict

    raw = {"version": ext.version, "pages": [asdict(p) for p in ext.pages], "lines": [asdict(ln) for ln in ext.lines],
           "outline": [asdict(o) for o in ext.outline]}
    if ext.artifacts:
        raw["artifacts"] = sorted([i, kind] for i, kind in ext.artifacts.items())
    if ext.outline_cut:
        raw["outline_cut"] = True
    return json.dumps(raw, separators=(",", ":")).encode()


def _sample_extraction(rng: random.Random):
    from section_anything.extract import Extraction, Line, OutlineItem, Page

    texts = ["".join(rng.choice(TRICKY + list("abc XYZ")) for _ in range(rng.randint(1, 30))) for _ in range(200)]
    lines, cursor = [], 0
    for i, t in enumerate(texts):
        words = [v for k in range(rng.randint(0, 4)) for v in (k, k + 1, round(rng.uniform(0, 600), 2), rng.choice([1, 2.5]))]
        lines.append(Line(i=i, page=i // 40 + 1, text=t, x0=rng.choice([72, 72.5]), y0=700.25, x1=500.0, y1=710,
                          size=rng.choice([10, 10.5, 12.0]), bold=rng.random() < 0.2, start=cursor, end=cursor + len(t),
                          words=words, italic=rng.random() < 0.1))
        cursor += len(t) + 1
    pages = [Page(n=k, width=612, height=792.0, origin_x=0, origin_y=-0.5, rotation=90 * (k % 2), has_text=k != 3)
             for k in range(1, 6)]
    outline = [OutlineItem(level=1, title="Intro ﬁ", page=1, y=None), OutlineItem(level=2, title="Ä", page=2, y=700.5)]
    return Extraction(pages, lines, "\n".join(texts), outline=outline, artifacts={3: "Pagination", 1: ""}, outline_cut=True)


def test_save_writes_the_bytes_asdict_wrote(tmp_path):
    from section_anything.extract import Extraction

    for seed in range(5):
        ext = _sample_extraction(random.Random(seed))
        ext.save(tmp_path / "x.json")
        assert (tmp_path / "x.json").read_bytes() == _old_save_bytes(ext)
        back = Extraction.load(tmp_path / "x.json")
        back.save(tmp_path / "y.json")
        assert (tmp_path / "y.json").read_bytes() == _old_save_bytes(ext)


def test_save_of_unusual_values_is_as_before(tmp_path):
    from dataclasses import dataclass

    from section_anything.extract import Line

    @dataclass
    class Box:
        x: float

    @dataclass
    class MarkedLine(Line):
        mark: str = "m"

    class Size(float):
        pass

    ext = _sample_extraction(random.Random(9))
    ext.lines[0].words = (0, 3, 1.5, 2.5)  # a tuple: written as a list, as asdict did
    ext.lines[1].size = Size(11.0)  # a float subclass
    ext.lines[2].words = [Box(1.0)]  # a dataclass inside a list: asdict turns it into an object
    ext.lines[3] = MarkedLine(**{k: getattr(ext.lines[3], k) for k in Line.__dataclass_fields__})
    ext.save(tmp_path / "x.json")
    assert (tmp_path / "x.json").read_bytes() == _old_save_bytes(ext)
    ext.lines[4] = {"text": "not a Line"}
    for writer in (lambda: ext.save(tmp_path / "z.json"), lambda: _old_save_bytes(ext)):
        try:
            writer()
        except TypeError as e:
            assert "dataclass" in str(e)
        else:
            raise AssertionError("a record that is not a dataclass was written")


def _every_code_point() -> list[str]:
    return [chr(c) for c in range(0x110000)]


def test_fast_canon_equals_the_character_loop_on_every_code_point():
    from section_anything.markers import _canon_text

    chars = _every_code_point()
    # Each character alone between letters, and next to itself; then after a line-break hyphen of both kinds.
    for text in (" ".join(f"a{c}b" for c in chars), "".join(c + c for c in chars),
                 " ".join(f"x-\n{c}" for c in chars), " ".join(f"x\xad\n{c}y" for c in chars)):
        assert _canon_text(text) == _canon(text)[0]
    for c in chars:
        if len(c.casefold()) != 1 or c in markers.LIGATURES:  # the characters that fold to more than one
            for text in (c, c + "a", "a" + c, f"-\n{c}", c * 3):
                assert canon(text) == _canon(text)[0], repr(text)


def test_fast_canon_equals_the_character_loop_on_mixed_text():
    from section_anything.markers import _canon_text

    for text in _strings(11, 20000, longest=60) + ["", "-", "\n", "-\n", "-\na", "a-\n", "a-\nb-\nc", "-\n-\nx", "x-\n\n-\ny",
                                                  "ﬁ-\nnal", "İstanbul", "MASSE ß ẞ", "x_y", "a\xad\nb"]:
        assert _canon_text(text) == _canon(text)[0], repr(text)
        assert canon(text) == _canon(text)[0], repr(text)


def test_page_ref_end_check_never_skips_a_match():
    from section_anything.structure import PAGE_REF, PAGE_REF_END

    rng = random.Random(5)
    alphabet = list("ivxlcIVXLCabz019 .…·_\n\t") + ["٣", "²", "Ⅻ", "ı", "İ", "K", " "]
    texts = ["".join(rng.choice(alphabet) for _ in range(rng.randint(0, 14))) for _ in range(200_000)]
    texts += ["Scope ..... 4", "Intro 12\n", "Preface vii", "Preface VII\n\n", "1", "\n5", "x\n", "Part ٣"]
    for t in texts:
        if PAGE_REF.match(t):
            assert PAGE_REF_END.search(t, len(t) - 2), repr(t)


def _page_number_runs_before(ext):
    """`structure._page_number_runs` as it was, without the end check."""
    import re

    from section_anything.structure import PAGE_REF

    runs, cur = [], []
    for ln in ext.lines:
        m = PAGE_REF.match(ln.text)
        entry_like = m and len(ln.text.split()) <= 18 and re.search(r"[A-Za-z]", m.group("body"))
        if entry_like:
            cur.append(ln.i)
            continue
        if cur:
            runs.append(cur)
        cur = []
    if cur:
        runs.append(cur)
    out = []
    for run in runs:
        ms = [PAGE_REF.match(ext.lines[i].text) for i in run]
        leaders = sum(bool(m.group("lead")) for m in ms)
        nums = [int(m.group("page")) for m in ms if m.group("page").isdigit()]
        rising = sum(b >= a for a, b in zip(nums, nums[1:], strict=False))
        if leaders >= 3 or (len(run) >= 6 and rising >= 0.8 * (len(nums) - 1)):
            out.append(run)
    return out


def _lines_ext(texts, per_page=40, **style):
    from section_anything.extract import Extraction, Line, Page

    lines, cursor = [], 0
    for i, t in enumerate(texts):
        st = style.get("of", lambda i: {})(i)
        row = i % per_page - (1 if st.get("beside") and i % per_page else 0)  # "beside": on the previous line's row
        lines.append(Line(i=i, page=i // per_page + 1, text=t, x0=st.get("x0", 72.0), y0=700.0 - 14 * row,
                          x1=st.get("x1", 400.0), y1=710.0 - 14 * row, size=st.get("size", 10.0),
                          bold=st.get("bold", False), start=cursor, end=cursor + len(t), italic=st.get("italic", False)))
        cursor += len(t) + 1
    pages = [Page(n=k, width=612.0, height=792.0, origin_x=0.0, origin_y=0.0, rotation=0, has_text=True)
             for k in range(1, (len(texts) - 1) // per_page + 2)]
    return Extraction(pages, lines, "\n".join(texts))


def test_page_number_runs_unchanged():
    from section_anything.structure import _page_number_runs

    rng = random.Random(8)
    for _ in range(30):
        texts = []
        for _ in range(400):
            kind = rng.random()
            if kind < 0.4:
                texts.append(f"{rng.choice(['1.2', '3', 'A', ''])} Entry {rng.randint(1, 99)} {'.' * rng.randint(0, 9)} {rng.choice(['12', 'iv', 'x', '7a', '1000'])}")
            else:
                texts.append(" ".join(rng.choice(["word", "Text", "of", "the", "4", "iv", "..."]) for _ in range(rng.randint(1, 12))))
        ext = _lines_ext(texts)
        assert _page_number_runs(ext) == _page_number_runs_before(ext)


def _act_like_texts(rng: random.Random) -> tuple[list[str], dict]:
    """Lines of a made-up Act or manual: labels with references beside them, numbered and bold headings, contents
    entries, body text."""
    texts, style = [], {}
    for _ in range(rng.randint(150, 400)):
        r = rng.random()
        if r < 0.06:
            texts.append(rng.choice(["SCHEDULE 1", "PART 2", "Chapter 3", "§ 4", "Article 5", "ANNEX II"]))
            style[len(texts) - 1] = {"size": 11.0, "bold": rng.random() < 0.5, "x1": 160.0}
            if rng.random() < 0.5:
                texts.append(f"Section {rng.randint(1, 40)}")  # a reference printed beside the label
                style[len(texts) - 1] = {"size": 8.0, "x0": 420.0, "x1": 480.0, "beside": True}
        elif r < 0.15:
            texts.append(f"{rng.randint(1, 9)}.{rng.randint(1, 9)} {rng.choice(['Scope', 'Methods', 'Results', 'Notes'])}")
            style[len(texts) - 1] = {"size": rng.choice([10.0, 12.0]), "bold": rng.random() < 0.7}
        elif r < 0.2:
            texts.append(f"{rng.choice(['Introduction', 'Scope', 'Index'])} {'.' * rng.randint(2, 8)} {rng.randint(1, 300)}")
        else:
            texts.append(" ".join(rng.choice(["the", "text", "of", "Act", "4", "applies", "to", "(a)", "and"])
                                  for _ in range(rng.randint(3, 16))))
    return texts, style


def test_side_notes_are_worked_out_once_and_unchanged():
    from section_anything.strategies import rules

    found = 0
    for seed in range(12):
        rng = random.Random(seed)
        texts, style = _act_like_texts(rng)
        fresh = lambda texts=texts, style=style: _lines_ext(texts, per_page=30, of=lambda i: style.get(i, {}))  # noqa: E731
        ext = fresh()
        side = rules.side_notes(ext)
        assert side == rules._side_notes(fresh())
        found += len(side)
        side.add(-1)  # a caller's changes stay with its copy
        assert -1 not in rules.side_notes(ext)
    assert found  # the made-up documents do have side notes



def test_candidates_are_worked_out_once_and_unchanged():
    from section_anything.strategies import rules

    for seed in range(12):
        rng = random.Random(seed)
        texts, style = _act_like_texts(rng)
        fresh = lambda texts=texts, style=style: _lines_ext(texts, per_page=30, of=lambda i: style.get(i, {}))  # noqa: E731
        ext = fresh()
        for loose in (False, True):
            got = rules.candidates(ext, loose=loose)
            again = rules.candidates(ext, loose=loose)
            want = rules._candidates(fresh(), loose=loose)
            assert [(ln.i, num) for ln, num in got] == [(ln.i, num) for ln, num in want]
            assert got == again and got is not again


def _old_listings_module():
    import re

    from section_anything.structure import (LISTING_MAX_GAP, LISTING_MIN_AHEAD, LISTING_MIN_APART, LISTING_MIN_ENTRIES,
                                            LISTING_MIN_SHARE, LISTING_MIN_SPREAD, NUMBER, canon, furniture_of)

    def _listings_before(ext):
        """`structure._listings` as it was at 1938a0b (a scan of a key's copies per line)."""
        furniture = furniture_of(ext)
        body = ext.body_size()
        keys: dict[int, str] = {}
        for ln in ext.lines:
            if ln.i in furniture:
                continue
            t = ln.text.strip()
            m = NUMBER.match(t)
            t = t[m.end():] if m else t
            if re.search(r"[^\W\d_]{2}", t):
                keys[ln.i] = canon(t)
        heading_like = {
            ln.i for ln in ext.lines if ln.bold or ln.size >= body + 0.8 or NUMBER.match(ln.text.strip())
        }
        copies: dict[str, list[int]] = {}
        for i, k in keys.items():
            if i in heading_like:
                copies.setdefault(k, []).append(i)

        lines: set[int] = set()
        pairs: list[tuple[int, int]] = []
        entries: list[int] = []
        later: list[int] = []
        gap = 0

        def close() -> None:
            if len(entries) < LISTING_MIN_ENTRIES:
                return
            span = sum(1 for i in keys if entries[0] <= i <= entries[-1])
            apart = 1 + sum(b - a > 3 for a, b in zip(later, later[1:], strict=False))
            if not (len(entries) >= LISTING_MIN_SHARE * span and later[-1] - later[0] >= LISTING_MIN_SPREAD * len(ext.lines)
                    and apart >= LISTING_MIN_APART * len(entries)):
                return
            # The first entries of a short list sit closer than LISTING_MIN_AHEAD to their copies: take the
            # lines before the list whose copies come after it and before the copies already matched.
            first, end, missed = entries[0], later[0], 0
            for i in sorted((x for x in keys if x < entries[0]), reverse=True):
                x = next((c for c in copies.get(keys[i], ()) if entries[-1] < c < end), None)
                if x is None:
                    missed += 1
                    if missed > LISTING_MAX_GAP:
                        break
                    continue
                first, end, missed = i, x, 0
                pairs.append((i, x))
            lines.update(range(first, entries[-1] + 1))
            pairs.extend(zip(entries, later, strict=True))

        for i in sorted(keys):
            k = keys[i]
            j = next((x for x in copies.get(k, ()) if x > i + LISTING_MIN_AHEAD), None) if len(k) >= 4 else None
            if j is not None and (not entries or (j > later[-1] and i < later[0])):
                entries.append(i)
                later.append(j)
                gap = 0
            elif entries:
                gap += 1
                if gap > LISTING_MAX_GAP:
                    close()
                    entries, later, gap = [], [], 0
        close()
        return lines, sorted(pairs)

    return _listings_before


def test_listings_unchanged():
    from section_anything.structure import _listings

    before = _old_listings_module()
    found = 0
    for seed in range(25):
        rng = random.Random(seed)
        titles = [f"{rng.choice(['Scope', 'Method', 'Result', 'Notes', 'Annex', 'Review'])} of part {k}" for k in range(30)]
        texts, style = [], {}
        listed = rng.sample(titles, rng.randint(6, 25))
        texts += listed  # a contents list without page numbers
        heads = iter(listed if seed % 3 else [])  # most documents print the listed titles again, in order, as headings
        for _ in range(rng.randint(200, 600)):
            r = rng.random()
            if r < 0.05 and (head := next(heads, None)) is not None:
                texts.append(head)
                style[len(texts) - 1] = {"bold": True}
            elif r < 0.08:
                texts.append(rng.choice(titles))
                style[len(texts) - 1] = {"bold": True}
            elif r < 0.12:
                texts.append("Example")  # a repeated bold label
                style[len(texts) - 1] = {"bold": True}
            elif r < 0.15:
                texts.append(f"{rng.randint(1, 9)}. {rng.choice(titles)}")
            else:
                texts.append(" ".join(rng.choice(["body", "text", "of", "the", "part"]) for _ in range(rng.randint(2, 12))))
        ext = _lines_ext(texts, per_page=45, of=lambda i, style=style: style.get(i, {}))
        got = _listings(ext)
        assert got == before(_lines_ext(texts, per_page=45, of=lambda i, style=style: style.get(i, {})))
        found += len(got[0])
    assert found  # some documents do have listings


OLD_ANCHOR_BOOKMARKS = 'def _anchor_bookmarks(ext: Extraction) -> tuple[list[Anchored], list[OutlineItem]]:\n    toc = toc_of(ext).lines | furniture_of(ext)\n    index = name_index(ext)\n    out: list[Anchored] = []\n    missed: list[OutlineItem] = []\n    used: set[int] = set()\n    for it in ext.outline:\n        title = it.title\n        want = canon(title)\n        if not want:\n            continue\n        found = index.lines_naming(want)\n        if not found and GLUED.search(title):\n            # "Teil 1Allgemeine Hinweise": the label and title lines were joined without a space.\n            title = GLUED.sub(r"\\1 \\2", title)\n            found = index.lines_naming(canon(title))\n        aside = _numbers_aside(ext, title)\n        # A line under a line that names the bookmark as it stands is that heading\'s title line ("CHAPTER 3" over\n        # "Sampling methods", bookmarked "Chapter 3 - Sampling methods"), not another place for it.\n        loose = sorted(i for i in set(aside) - set(found) if i - 1 not in found and i - 2 not in found)\n        best = None\n        for p in (it.page, it.page + 1):\n            a, b = index.page_range(p)\n            named = [ext.lines[i] for i in found[bisect.bisect_left(found, a):bisect.bisect_left(found, b)]]\n            hits = [ln for ln in named if ln.i not in toc and ln.i not in used]\n            more = [ext.lines[i] for i in loose[bisect.bisect_left(loose, a):bisect.bisect_left(loose, b)]\n                    if i not in toc and i not in used]\n            more = _placed_aside(it, p, more, hits, [ln for ln in named if ln.i in toc or ln.i in used])\n            if more and hits:\n                # Both kinds stand at the bookmark. A bookmark points at the top of its heading or just above it,\n                # so a line that starts at or under the bookmark\'s position goes before one it points into.\n                best = min(hits + more, key=lambda ln: (it.y < ln.y1, abs(ln.y1 - it.y)))\n                break\n            if hits or more:\n                best = min(hits + more, key=lambda ln: abs(ln.y1 - it.y) if it.y is not None else ln.i)\n                break\n        if best is None:\n            missed.append(it)\n            continue\n        used.add(best.i)\n        if best.i in aside and best.i not in found:\n            out.append(Anchored(best.i, it.level, *aside[best.i], aside=True))\n            continue\n        m = NUMBER.match(title)\n        num = m.group("num").strip() if m else ""\n        out.append(Anchored(best.i, it.level, num, title[m.end():].strip() if m else title))\n    return out, missed\n'

OLD_FEATURES = 'def features(sections: list[dict], ext: Extraction) -> list[dict[str, Any]]:\n    """Heading-like lines no section starts at, each with its line, page, text and the evidence\n    `WEIGHTS` scores."""\n    if not ext.lines:\n        return []\n    lines = ext.lines\n    body = [s for s in sections if "front_matter" not in s["flags"] and 0 <= s.get("first_line", -1) < len(lines)]\n    starts = sorted(s["first_line"] for s in body)\n    hints = hints_of(ext)\n    side = side_notes(ext)\n    strict = {ln.i for ln, _ in candidates(ext)}\n    loose = _merge_wrapped(candidates(ext, loose=True), hints, side, ext)\n    size = ext.body_size()\n    furniture = furniture_of(ext)\n    style_lines = Counter((ln.size, ln.bold) for ln in lines if ln.i not in furniture)\n    style_heads = Counter((lines[s["first_line"]].size, lines[s["first_line"]].bold) for s in body)\n    above = _space_above(ext)\n    numbered = [(s["first_line"], _numbers(s.get("number") or "")) for s in body]\n    numbered = [(i, n) for i, n in numbered if n is not None]\n    # Short lines set apart from the text above them, which no candidate rule took, join the pool.\n    taken = {x.i for ln, _, text in loose for x in lines[ln.i:ln.i + text.count("\\n") + 1]}\n    skip = furniture | toc_of(ext).lines | side | taken\n    pool = list(loose) + [\n        (ln, (m.group("num").strip() if (m := NUMBERING.match(ln.text)) else ""), ln.text) for ln in lines\n        if ln.i in above and ln.i not in skip and len(ln.text.split()) <= STANDALONE_WORDS\n        and len(re.findall(r"[^\\W\\d_]", ln.text)) >= 3 and not CAPTION.match(ln.text)\n    ]\n    loose_lines = {ln.i for ln, _, _ in loose}\n    out = []\n    for ln, num, text in pool:\n        last = ln.i + text.count("\\n")\n        if any(ln.i - 1 <= i <= last + 1 for i in starts[_lo(starts, ln.i - 1):_lo(starts, last + 2)]):\n            continue\n        cur = _numbers(num)\n        prev = next((n for i, n in reversed(numbered) if i < ln.i), None)\n        nxt = next((n for i, n in numbered if i > last), None)\n        in_seq = cur is not None and _in_sequence(prev, cur)\n        fills = (cur is not None and prev is not None and nxt is not None and in_seq and _in_sequence(cur, nxt)\n                 and not _in_sequence(prev, nxt))\n        style = (ln.size, ln.bold)\n        flat = " ".join(text.split())\n        k = _lo(starts, ln.i) - 1\n        since = ln.page - lines[starts[k]].page if k >= 0 else ln.page - 1\n        letters = [c for c in flat if c.isalpha()]\n        out.append({\n            "line": ln.i, "page": ln.page, "text": flat,\n            "f": {\n                "candidate": float(ln.i in loose_lines),\n                "strict": float(ln.i in strict),\n                "label": float(_label_key(flat) is not None),\n                "numbered": float(bool(num)),\n                "fills_gap": float(fills),\n                "in_sequence": float(in_seq),\n                "heading_style": float(style_heads[style] >= 2),\n                "style_share": min(1.0, style_heads[style] / max(1, style_lines[style])),\n                "larger": float(ln.size >= size + 0.8),\n                "bold": float(ln.bold),\n                "docling": float(hints is not None and ln.i in hints.headers),\n                "long": float(len(flat.split()) > 10),\n                "bookmarked": float(len(ext.outline) >= 3),\n                "space_above": float(ln.i in above),\n                "caps": float(bool(letters) and all(c.isupper() for c in letters)),\n                "short": float(len(flat.split()) <= 5),\n                "sentence": float(flat.endswith((".", ",", ":", ";")) and not (num and flat == num)),\n                "long_gap": float(since >= 2),\n            },\n        })\n    return out\n'


def _old(module, source: str, name: str):
    """A function as it was at 1938a0b, run with the module's names (the code it calls is unchanged)."""
    space = dict(vars(module))
    exec(compile(source, f"<old {name}>", "exec"), space)  # noqa: S102 — the library's own earlier code
    return space[name]


def _bookmarked(rng: random.Random):
    from section_anything.extract import OutlineItem

    texts, style, outline = [], {}, []
    for p in range(1, rng.randint(8, 30)):
        for row in range(30):
            r = rng.random()
            if row == 0 or r < 0.06:
                title = rng.choice(["Exercises", "Summary", "2 Methods", "Results", "III-B Load", "Chapter 3"])
                text = rng.choice([title, title.split(" ", 1)[-1], f"{rng.randint(1, 4)}. {title.split(' ', 1)[-1]}", "B. Load"])
                texts.append(text)
                style[len(texts) - 1] = {"bold": True, "size": 12.0}
                if rng.random() < 0.8:
                    outline.append(OutlineItem(level=rng.randint(1, 2), title=title, page=p,
                                               y=rng.choice([None, 710.0 - 14 * row + 2, 780.0])))
            else:
                texts.append(" ".join(rng.choice(["body", "text", "load", "methods", "of"]) for _ in range(rng.randint(3, 10))))
    return texts, style, outline


def test_anchor_bookmarks_unchanged():
    from section_anything import structure

    before = _old(structure, OLD_ANCHOR_BOOKMARKS, "_anchor_bookmarks")
    placed = 0
    for seed in range(40):
        rng = random.Random(seed)
        texts, style, outline = _bookmarked(rng)

        def fresh(texts=texts, style=style, outline=outline):
            ext = _lines_ext(texts, per_page=30, of=lambda i: style.get(i, {}))
            ext.outline = list(outline)
            return ext

        got, want = structure._anchor_bookmarks(fresh()), before(fresh())
        assert got == want
        placed += len(got[0])
    assert placed


def test_possible_miss_features_unchanged():
    import asyncio

    from section_anything import pipeline, possible_misses

    before = _old(possible_misses, OLD_FEATURES, "features")
    rng = random.Random(4)
    seen = 0
    for _ in range(25):
        texts, style = _act_like_texts(rng)
        ext = _lines_ext(texts, per_page=30, of=lambda i, style=style: style.get(i, {}))
        sections = asyncio.run(pipeline.run(ext, "rules", "", 0.0))[1]
        for secs in (sections, list(reversed(sections))):  # in order (bisection) and out of order (the old scan)
            assert possible_misses.features(secs, ext) == before(secs, ext)
        seen += len(sections)
    assert seen


OLD_FURNITURE = 'def _furniture(ext: Extraction) -> set[int]:\n    """Running headers/footers and page numbers: text that repeats (digits\n    masked) at about the same height on many pages, or the same text at the\n    same height on three pages in a row (a header that changes with each part,\n    a table\'s repeated header row), or a running head in the margin zone that\n    names the current part or section (`_zone_heads`)."""\n    seen: dict[tuple[str, int], set[int]] = {}\n    exact: dict[tuple[str, int], set[int]] = {}\n    for ln in ext.lines:\n        band = round(ln.y0 / 12)\n        seen.setdefault((re.sub(r"\\d+", "#", ln.text.lower()), band), set()).add(ln.page)\n        exact.setdefault((ln.text.strip().lower(), band), set()).add(ln.page)\n    threshold = max(3, int(len(ext.pages) * 0.3))\n    repeated = {k for k, pages in seen.items() if len(pages) >= threshold}\n    in_a_row = {k for k, pages in exact.items() if len(pages) >= 3 and any(p + 1 in pages and p + 2 in pages for p in pages)}\n    body = ext.body_size()\n    heights = {p.n: (p.origin_y, p.height) for p in ext.pages}\n    out = set()\n    for ln in ext.lines:\n        masked = re.sub(r"\\d+", "#", ln.text.lower())\n        oy, h = heights[ln.page]\n        # Running headers whose wording changes per section ("10.1 • Cell\n        # Division") don\'t repeat, but they sit in the margin in small type.\n        in_margin = (ln.y1 - oy) > h * 0.94 or (ln.y0 - oy) < h * 0.06\n        if (\n            (masked, round(ln.y0 / 12)) in repeated\n            or (ln.text.strip().lower(), round(ln.y0 / 12)) in in_a_row\n            or re.fullmatch(r"[#\\s\\-–—|.]*(page\\s*#)?[#\\s]*", masked)\n            or (in_margin and ln.size <= body)\n        ):\n            out.add(ln.i)\n    out |= _zone_heads(ext, body, heights)\n    # A heading\'s number split off its title looks like a page number; it is furniture only\n    # when its title line is.\n    out = {i for i in out if i + 1 in out or not split_number(ext, ext.lines[i])}\n    hints = ext._derived.get("docling")  # Docling\'s page headers and footers (docling_input)\n    out = out | hints.furniture if hints is not None else out\n    return out | _marked_furniture(ext, out)\n'


def test_furniture_unchanged():
    from section_anything import structure

    before = _old(structure, OLD_FURNITURE, "_furniture")
    marked = 0
    for seed in range(20):
        rng = random.Random(seed)
        texts, style = [], {}
        for p in range(1, rng.randint(4, 40)):
            texts.append(rng.choice(["Annual report 2026", f"Chapter {p // 5 + 1} Methods", "Draft"]))  # a running head
            style[len(texts) - 1] = {"size": rng.choice([8.0, 10.0])}
            for _ in range(rng.randint(5, 27)):
                texts.append(" ".join(rng.choice(["Body", "text", "12", "of", "Table", "x"]) for _ in range(rng.randint(1, 9))))
            texts.append(rng.choice([f"{p}", f"Page {p} of 40", f"- {p} -", "iv"]))  # a page number
            while len(texts) % 30:
                texts.append("Total 12 34")  # a repeated table row
        mk = lambda texts=texts, style=style: _lines_ext(texts, per_page=30, of=lambda i: style.get(i, {}))  # noqa: E731
        got = structure._furniture(mk())
        assert got == before(mk())
        marked += len(got)
    assert marked


OLD_ASSIGN = 'def _assign(raw: list[RawSection], ext: Extraction, loc: Locator, toc: Toc) -> tuple[list, dict]:\n    """Give each proposal one start offset no other proposal holds."""\n    cands = [_candidates(r, ext, loc, toc) for r in raw]\n    dropped = {"toc": 0, "duplicate": 0, "unanchored": 0}\n    claimed: list[int] = []\n    placed = []\n    for i in sorted(range(len(raw)), key=lambda k: (len(cands[k]) or 10**9, k)):\n        if not cands[i]:\n            dropped["unanchored"] += 1  # nothing to anchor on: drop rather than guess\n            continue\n        free = [(s, f) for s, f in cands[i] if not toc.contains(s)]\n        if not free:\n            dropped["toc"] += 1\n            continue\n        pick = next(((s, f) for s, f in free if all(abs(s - c) > 3 for c in claimed)), None)\n        if pick is None:\n            dropped["duplicate"] += 1\n            continue\n        claimed.append(pick[0])\n        placed.append((pick[0], raw[i], list(pick[1]) + list(raw[i].flags)))\n    placed.sort(key=lambda t: t[0])\n    return placed, dropped\n'


def test_assign_unchanged():
    from section_anything import pipeline
    from section_anything.markers import Locator
    from section_anything.strategies.base import RawSection
    from section_anything.structure import toc_of

    before = _old(pipeline, OLD_ASSIGN, "_assign")
    rng = random.Random(6)
    for _ in range(40):
        texts = [rng.choice(["Scope", "Scope of work", "1 Scope", "Methods", "Results", "Notes", "Contents",
                             "Scope ..... 4", "Methods ..... 7"]) + rng.choice(["", " a", " b"]) for _ in range(rng.randint(20, 120))]
        ext = _lines_ext(texts, per_page=25)
        loc, toc = Locator(ext.text), toc_of(ext)
        raw = [RawSection(title=t, level=rng.randint(1, 3), start_marker=rng.choice([t, t[:4], "", "Nothing here"]),
                          start_line=rng.choice([None, rng.randrange(len(texts))]))
               for t in rng.choices(texts, k=rng.randint(1, 60))]
        got, want = pipeline._assign(raw, ext, loc, toc), before(raw, ext, loc, toc)
        assert got == want


OLD_LABEL_TEXT = 'def _label_text(text: str) -> str:\n    """The line\'s text with letter spacing removed ("T e i l 1" -> "Teil 1") and without an amendment mark\n    run into it ("[F12ANNEX 3B" -> "ANNEX 3B"), for label matching."""\n    t = AMENDMENT_MARK.sub("", text.strip())\n    tokens = t.split()\n    if len(tokens) >= 4 and all(len(x) == 1 for x in tokens):\n        t = re.sub(r"(?<=[^\\W\\d_]) (?=[^\\W\\d_])", "", t)\n    return t\n'

OLD_DESPACED = 'def _despaced(text: str) -> str:\n    """A letter-spaced line read as its words ("I n h a l t s ü b e r s i c h t", "K a p i t e l 4")."""\n    t = text.strip()\n    tokens = t.split()\n    if len(tokens) >= 4 and all(len(x) == 1 for x in tokens):\n        t = re.sub(r"(?<=[^\\W\\d_]) (?=[^\\W\\d_])", "", t)\n    return t\n'

OLD_ENTRY_KEY = 'def _entry_key(text: str) -> str:\n    """An entry\'s words without its label or number, leaders and page number, in canonical form."""\n    t = LEADERS.split(_despaced(text))[0]\n    t = re.sub(r"\\s+\\d{1,4}\\s*$", "", t)\n    m = ENTRY_LABEL.match(t)\n    rest = t[m.end():] if m else t\n    return canon(rest if rest.strip() else t).replace(" ", "")\n'


def test_label_text_despaced_and_entry_key_unchanged():
    from section_anything import structure
    from section_anything.strategies import rules

    old_label = _old(rules, OLD_LABEL_TEXT, "_label_text")
    old_despaced = _old(structure, OLD_DESPACED, "_despaced")
    space = dict(vars(structure))
    exec(compile(OLD_DESPACED + OLD_ENTRY_KEY, "<old _entry_key>", "exec"), space)  # noqa: S102
    old_entry = space["_entry_key"]
    rng = random.Random(12)
    alphabet = list("TeilKAPITEL14 .\t") + ["\xa0", "\u2003", "[F", "[F76", "§", "...", " 12", "x", "ö"]
    texts = ["".join(rng.choice(alphabet) for _ in range(rng.randint(0, 16))) for _ in range(100_000)]
    texts += ["T e i l 1", " K a p i t e l 4 ", "a b c", "a b c d", "a\xa0b c d", "[F76APPENDIX 4A", "[F64Orchard Footpaths",
              "[F1 x", "PART 2 ..... 14", "Scope 4", "I n h a l t s ü b e r s i c h t"]
    for t in texts:
        assert rules._label_text(t) == old_label(t), repr(t)
        assert structure._despaced(t) == old_despaced(t), repr(t)
        assert structure._entry_key(t) == old_entry(t), repr(t)


OLD_LABEL_LEVELS = 'def _label_levels(texts: list[str], *, numbers_count: bool, min_share: float,\n                  styles: list[Style] | None = None) -> list[int] | None:\n    """Levels implied by the headings\' structural labels, or None when the labels don\'t say enough:\n    at least two kinds besides annexes, schedules and appendices (plain section numbers count as a\n    kind only with `numbers_count`), and at least `min_share` of the headings labeled or numbered.\n    A paper\'s numbered sections and "Appendix A" are therefore left to the other rules.\n\n    Kinds are ranked by their usual nesting (part, chapter, section, article), corrected by the\n    document itself: a kind whose numbering starts again at 1 after another kind\'s entry sits below\n    that kind. A dotted number goes one level deeper per dot, annexes and schedules take the top\n    kind\'s level, and an unlabeled heading sits just above the kind of the next labeled one (a\n    handbook\'s group heading above its sections, a report\'s part title above its first chapter), or, when\n    the next one is of the top kind, just below the kind of the previous labeled one. Given the headings\' `styles`, an\n    unlabeled heading that no labeled one follows (a handbook\'s endnotes, back matter) takes the level of the labeled\n    kind set in its style, when there is one, instead of going under the last labeled heading."""\n    parsed = [_label_kind(t) for t in texts]\n    # A label that occurs once ("PART 385 OF THE BOOK ...", a cross-reference that opens a line) says\n    # nothing about the structure; its line counts as unlabeled.\n    once = {k for k, _, _ in parsed if k not in TOP_KINDS and sum(x == k for x, _, _ in parsed) == 1}\n    parsed = [(None, "", 0) if k in once else (k, n, d) for k, n, d in parsed]\n    kinds = [k for k, _, _ in parsed]\n    labeled = [k for k in kinds if k is not None]\n    # A document with schedules is set in labels even where its sections carry bare numbers ("1 Orchard paths ..."\n    # under "PART 1"): its numbered sections are a kind of their own.\n    numbers_count = numbers_count or "schedule" in labeled\n    if (len({k for k in labeled if (numbers_count or k != "#") and k not in TOP_KINDS}) < 2\n            or len(labeled) < min_share * len(kinds)):\n        return None\n    first = {k: kinds.index(k) for k in set(labeled)}\n    order: list = sorted(set(labeled) - TOP_KINDS, key=lambda k: (LABEL_RANK.get(k, 7), labeled.count(k), first[k]))\n    if not order:\n        return None\n    # Numbering that starts again after another kind\'s entry puts that kind above it. The most\n    # common kind is the innermost one and is never put above another (its last entry before a\n    # restart only means the label in between was missed). On a tie, the kind seen first wins, so the\n    # result does not depend on PYTHONHASHSEED (it did on one long document).\n    leaf = max(set(labeled) - TOP_KINDS, key=lambda k: (labeled.count(k), -first[k]))\n    below: set[tuple[str, str]] = set()\n    prev = None\n    for i, (k, n, _) in enumerate(parsed):\n        if k in TOP_KINDS:\n            prev = None  # a schedule numbers its own Parts from 1: no sign of where they rank\n        if k is None or k in TOP_KINDS:\n            continue\n        if prev is not None and prev not in (k, leaf) and n in ("1", "i", "a") and i != first[k]:\n            below.add((prev, k))\n        prev = k\n    for _ in range(len(order)):\n        moved = False\n        for upper, lower in below:\n            if (lower, upper) not in below and order.index(upper) > order.index(lower):\n                order.remove(upper)\n                order.insert(order.index(lower), upper)\n                moved = True\n        if not moved:\n            break\n    # An unlabeled heading ranks just above the kind of the next labeled one (a cross-heading above\n    # its sections); when that is the top kind, just below the kind of the previous labeled one.\n    outer = order[0]\n    slot: list = []\n    for i, k in enumerate(kinds):\n        if k is not None:\n            slot.append(None)\n            continue\n        b = next((x for x in kinds[i + 1:] if x is not None and x not in TOP_KINDS), None)\n        p = next((x for x in reversed(kinds[:i]) if x is not None and x not in TOP_KINDS), None)\n        if b is None and styles is not None:\n            same = [kinds[j] for j in range(len(kinds)) if kinds[j] is not None and kinds[j] not in TOP_KINDS\n                    and abs(styles[j][0] - styles[i][0]) <= 0.5 and styles[j][1] == styles[i][1]]\n            if same:\n                slot.append(("same", max(set(same), key=same.count)))\n                continue\n        slot.append(("before", b) if b is not None and (b != outer or p is None) else ("after", p) if p else None)\n    for sl in sorted({x for x in slot if x is not None and x[0] != "same"}, key=lambda x: (order.index(x[1]), x[0] == "after")):\n        order.insert(order.index(sl[1]) + (sl[0] == "after"), sl)\n    rank = {k: r + 1 for r, k in enumerate(order)}\n    top = rank[outer]\n    out = []\n    for (k, _, d), sl in zip(parsed, slot, strict=True):\n        if k in TOP_KINDS:\n            out.append(top)\n        elif k is not None:\n            out.append(rank[k] + d)\n        else:\n            out.append(1 if sl is None else rank[sl[1]] if sl[0] == "same" else rank[sl])\n    # The headings inside an annex or schedule (from its label to the next one) nest under it, in the order\n    # the ranks give them: a schedule\'s Part one level below the schedule, the paragraphs\' titles under\n    # the Part, or under the schedule itself when it has no Parts. The levels outside them close up first,\n    # so the body and the schedules count their levels alike (Part, cross-heading, section: 1, 2, 3).\n    tops = [i for i, k in enumerate(kinds) if k in TOP_KINDS]\n    if tops:\n        inside = {i for a, b in zip(tops, [*tops[1:], len(out)], strict=True) for i in range(a + 1, b)}\n        outer_levels = {lv: r + 1 for r, lv in enumerate(sorted({out[i] for i in range(len(out)) if i not in inside}))}\n        top = outer_levels[top]\n        for i in range(len(out)):\n            if i not in inside:\n                out[i] = outer_levels[out[i]]\n        for a, b in zip(tops, [*tops[1:], len(out)], strict=True):\n            inner = {lv: r for r, lv in enumerate(sorted(set(out[a + 1:b])))}\n            for i in range(a + 1, b):\n                out[i] = top + 1 + inner[out[i]]\n    return out\n'


# Ties that the old function left to the order of a set, so to the hash seed; the kind seen first wins now.
OLD_LABEL_TIES = {
    "for upper, lower in below:": "for upper, lower in sorted(below, key=lambda p: (first[p[0]], first[p[1]])):",
    "max(set(same), key=same.count)": "max(set(same), key=lambda k: (same.count(k), -first[k]))",
}


def test_label_levels_unchanged():
    from section_anything.strategies import rules

    old = OLD_LABEL_LEVELS
    for tie, settled in OLD_LABEL_TIES.items():
        assert old.count(tie) == 1
        old = old.replace(tie, settled)
    before = _old(rules, old, "_label_levels")
    rng = random.Random(21)
    labels = ["PART {}", "Chapter {}", "Section {}", "SCHEDULE {}", "Article {}", "§ {}", "{}.{} Scope", "{} Title",
              "Annex {}", "Kapitel {}", "Teil {}", "Notes", "Introduction", "PART 385 OF THE BOOK"]
    decided = 0
    for _ in range(300):
        texts = [rng.choice(labels).format(rng.randint(1, 4), rng.randint(1, 3)) for _ in range(rng.randint(1, 80))]
        styles = [(rng.choice([10.0, 12.0, 14.0]), rng.random() < 0.5) for _ in texts]
        for kw in ({"numbers_count": False, "min_share": 0.3}, {"numbers_count": True, "min_share": 0.5, "styles": styles}):
            got = rules._label_levels(texts, **kw)
            assert got == before(texts, **kw)
            decided += got is not None
    assert decided


OLD_ZONE_KEY = 'def _zone_key(text: str) -> str:\n    """A running head\'s words with its section numbers masked ("Section 16A", "Part III") and a page number at either\n    end left out ("12 | Annual report"): `part # preliminary`, `section #`."""\n    t = text.strip().lower()\n    t = re.sub(rf"\\b({HEAD_LABELS})\\s+[ivxlc]+\\b", r"\\1 #", t)\n    t = re.sub(r"\\d+[a-z]{0,3}\\b", "#", t)\n    if len(re.sub(r"[#|•·.\\-–—\\s]+", " ", t).split()) >= 2:\n        t = re.sub(r"^#[\\s|•·.\\-–—]+", "", t)\n        t = re.sub(r"[\\s|•·.\\-–—]+#$", "", t) if len(re.sub(r"[#|•·.\\-–—\\s]+", " ", t).split()) >= 2 else t\n    return t.strip()\n'


def test_zone_key_unchanged():
    from section_anything import structure

    before = _old(structure, OLD_ZONE_KEY, "_zone_key")
    rng = random.Random(33)
    alphabet = ["Part ", "Section ", "III", "iv ", "12", "16A", " | ", "•", "—", "-", ".", " ", "Annual", "report", "#",
                "Chapter 4. ", "OPTIMIZATION", "\n", "x"]
    texts = ["".join(rng.choice(alphabet) for _ in range(rng.randint(0, 8))) for _ in range(50_000)]
    for t in texts + ["12 | Annual report", "Part 3A Preliminary", "Section 16A", "CHAPTER 4. OPTIMIZATION OF X 12"]:
        assert structure._zone_key(t) == before(t), repr(t)


OLD_LISTED_BY_SEQUENCE = 'def listed_by_sequence(body: list[dict], matched: dict[int, OutlineItem], ext: Extraction) -> set[int]:\n    """Indexes (into ``body``) of numbered sections that a bookmark with a different title lists, shown by the\n    outline\'s own numbering.\n\n    A bookmark\'s title can differ from the printed heading beyond matching (a citation key in place of "[25]", a\n    formula written out), and a bookmark without a section number frees no number. Such a bookmark that matched no\n    section still has a place in the outline: between the bookmark before it and the bookmark after it at its own\n    level, with no bookmark of a higher level in between. When those two matched sections numbered N-1 and N+1 in\n    one sequence ("II." and "IV.", "2.3" and "2.5", "B" and "D") and exactly one unmatched section between them, on\n    the bookmark\'s page or the next, is numbered N, that section is the bookmark\'s."""\n    marks = ext.outline\n    section_of = {id(bm): k for k, bm in matched.items()}\n    numbers = [_ordinals(section_number(heading_text(s))) for s in body]\n    out: set[int] = set()\n    for j, bm in enumerate(marks):\n        if id(bm) in section_of or not _variants(bm.title):\n            continue\n        before = next((m for m in reversed(marks[:j]) if m.level <= bm.level), None)\n        after = next((m for m in marks[j + 1:] if m.level <= bm.level), None)\n        if (before is None or after is None or before.level != bm.level or after.level != bm.level\n                or id(before) not in section_of or id(after) not in section_of):\n            continue\n        a, b = section_of[id(before)], section_of[id(after)]\n        fits = []\n        for k in range(a + 1, b):\n            if k in matched or int(body[k].get("page_start") or 0) not in (bm.page, bm.page + 1):\n                continue\n            for kind, (head, n) in numbers[k].items():\n                if numbers[a].get(kind) == (head, n - 1) and numbers[b].get(kind) == (head, n + 1):\n                    fits.append(k)\n                    break\n        if len(fits) == 1:\n            out.add(fits[0])\n    return out\n'


def test_listed_by_sequence_unchanged():
    from section_anything import outline_check
    from section_anything.extract import OutlineItem

    before = _old(outline_check, OLD_LISTED_BY_SEQUENCE, "listed_by_sequence")
    rng = random.Random(44)
    listed = 0
    for _ in range(300):
        n = rng.randint(1, 40)
        body = [{"number": f"{k}.", "title": rng.choice(["Scope", "Methods", "Load", "[25]"]), "page_start": k,
                 "flags": []} for k in range(1, n + 1)]
        ext = _lines_ext(["x"] * (n + 2), per_page=1)
        ext.outline = [OutlineItem(level=rng.choice([1, 2, 2, 3]), title=rng.choice([f"{k}. {b['title']}", "Formula x", "Load"]),
                                   page=k + rng.choice([0, 0, 1])) for k, b in enumerate(body, 1)]
        matched = {k: ext.outline[k] for k in range(n) if rng.random() < 0.6}
        got = outline_check.listed_by_sequence(body, matched, ext)
        assert got == before(body, matched, ext)
        listed += len(got)
    assert listed
