"""Answer key, steps 1 and 2 of README.md (Answer key): find each target's printed heading in the RFC's official .txt, its span, and
check the errata quotes against that span. Reads the .txt files and the errata snapshot only (no tree, no lookup, no
model). Writes no names and no quote text: ids, line numbers, statuses.
usage: python gold_check.py <targets.jsonl> <errata.json.gz> <txt_dir> <out.jsonl>
(errata.json.gz: https://www.rfc-editor.org/api/v1/errata.json, gzipped; it holds submitter names, so it is not stored here)

Lines. The .txt is read page by page (form feeds). Page header lines (the first block of non-empty lines on every page
after the first, at most 4 lines) and footer lines (a last non-empty line holding "[Page ...]") are set aside; in a file
without form feeds, lines that end in "[Page N]" or look like "RFC nnnn ... <year>" are. Contents lines are lines with
dot leaders before a page number, or a numbered title followed by three or more spaces and a page number.

Numbered heading line: optional indent, optional "Appendix"/"Annex"/"Section", a number (4, 4.1.2, A, A.2), an optional
period or colon, then the title (or the line end). "Standalone": the line before it (headers and footers skipped) is
blank or starts the page, and the next line is blank, or the next line continues the title and the one after it is
blank. A bare letter ("A") counts only with the word Appendix/Annex or a period or colon after it, so that a sentence
starting "A summary ..." is not a heading; a "-" or "--" between number and title is a separator ("9 - History ...");
a title that starts like a figure line ("...", "-", "<--", "|", "+", "=", "*", "/", "~") is not a heading
("3.   ... <SEQ=400>"). The document's heading indent is the most common indent of standalone,
non-contents headings with dotted numbers (4.1 and deeper).

Heading of target T: the first candidate (a numbered heading line whose number is T, not a contents line) in the first
non-empty tier: (1) standalone, at the heading indent (+1), after the table of contents (the last contents line in the
first 40% of the file); (2) standalone, after the table of contents; (3) standalone anywhere; (4) the line before it is
blank. Within the tier, the least indented candidate, then the first. None: `noheading`. The tier is recorded, and `multihead` when the chosen tier holds several candidates.
printed_number = T as printed, with "Appendix"/"Annex" when the line prints it; printed_title = the rest of the line
(the next non-empty line when the number stands alone), plus a continuation line that ends the heading block.

Span: from the heading to the next standalone, non-contents numbered heading that has a title, is not T or below it,
comes later than T in numbering order (appendices after numbers; first component at most 3 on), and is indented no
more than T's own heading or is a centred top-level heading in capitals (indent over 10); or to a standalone back-matter
heading at column 0 (Authors' Addresses, Acknowledgments, Index, References ...); else to the end of the file.

Quote check (README.md, Answer key, step 2): probes of 25+ characters, longest first, cut to 80; the first probe found exactly once
decides inside or outside; else multi, notfound or noquote; target verified / failed / unverifiable."""
import bisect
import collections
import gzip
import json
import re
import sys

BACK = re.compile(r"^(?:authors?'? ?addresses?|authors?' addresses|author's address|editors?'? ?addresses?|editor's address|"
                  r"acknowledg(?:e)?ments?|contributors|full copyright statement|copyright notice|intellectual property(?: statement)?|"
                  r"index|references|normative references|informative references)[.:]?$", re.I)
TOC_DOTS = re.compile(r"(?:\.{2,}|(?:\.\s){2,}\.?)\s*\d{1,4}\s*$")  # dot leaders, then a page number
TOC_GAP = re.compile(r"^\s*(?:(?i:appendix|annex|section)\s+)?(?:\d+(?:\.\d+)*|[A-Z](?:\.\d+)*)[.:]?\s+\S*[A-Za-z].*\S\s{3,}\d{1,4}\s*$")
GEN = re.compile(r"^(?P<ind>\s*)(?:(?P<word>(?i:appendix|annex|section))\s+)?(?P<num>\d+(?:\.\d+)*|[A-Z](?:\.\d+)*)"
                 r"(?P<p>[.:]?)(?:\s+(?P<rest>\S.*?))?\s*$")
PAGE = re.compile(r"\[\s*page\s+[\divxlc]+\s*\]\s*$", re.I)
HEADER_INLINE = re.compile(r"^RFC\s*\d+\s.*\b(?:19|20)\d\d\s*$")


def load(path):
    raw = open(path, "rb").read()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    text = text.replace("\r\n", "\n").replace("\r", "\n").expandtabs(8)
    lines, hf, page_start = [], [], []
    pages = text.split("\f")
    for pi, page in enumerate(pages):
        pl = page.split("\n")
        if pi > 0 and pl and pl[0] == "":
            pl = pl[1:]  # the newline right after the form feed
        flags = [False] * len(pl)
        ne = [i for i, l in enumerate(pl) if l.strip()]
        if ne and len(pages) > 1:
            if pi > 0:
                i, block = ne[0], []
                while i < len(pl) and pl[i].strip():
                    block.append(i)
                    i += 1
                if len(block) <= 4:
                    for i in block:
                        flags[i] = True
            if PAGE.search(pl[ne[-1]]):
                flags[ne[-1]] = True
        if len(pages) == 1:
            for i, l in enumerate(pl):
                if PAGE.search(l) or HEADER_INLINE.match(l.strip()):
                    flags[i] = True
        first = next((k for k in range(len(pl)) if not flags[k]), 0)
        for i, l in enumerate(pl):
            page_start.append(i == first)
            lines.append(l)
            hf.append(flags[i])
    return lines, hf, page_start


def tkey(num):
    return tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in num.split("."))


DASH_SEP = re.compile(r"^-{1,2}\s+(?=\S)")  # "1 - Terminology", "Appendix B -- Examples ..."
BAD_START = re.compile(r"^(?:[.\-|+=*/\\~]|<[-=\s])")  # figure and diagram lines: "...", "<--", "|", "+--"


def clean_title(rest):
    return DASH_SEP.sub("", rest or "")


def is_heading_form(m):
    """A bare letter needs the word Appendix/Annex or a period or colon after it; a title (after a "-" or "--"
    separator) does not start like a figure line ("...", "-", "<--", "|", "+", "=", "*", "/", "~")."""
    num, rest = m.group("num"), clean_title(m.group("rest"))
    if rest and BAD_START.match(rest):
        return False
    if len(num) == 1 and num.isalpha():
        return bool(m.group("word")) and m.group("word").lower() != "section" or bool(m.group("p"))
    return True


class Doc:
    def __init__(self, path):
        self.lines, self.hf, self.page_start = load(path)
        n = len(self.lines)
        self.toc = [bool(TOC_DOTS.search(l) or TOC_GAP.match(l)) for l in self.lines]
        early = [i for i in range(int(n * 0.4)) if self.toc[i] and not self.hf[i]]
        self.toc_end = early[-1] if early else -1
        inds = collections.Counter()
        for i, l in enumerate(self.lines):
            if self.hf[i] or self.toc[i] or not l.strip():
                continue
            m = GEN.match(l)
            if m and m.group("rest") and "." in m.group("num") and self.standalone(i)[0]:
                inds[len(m.group("ind"))] += 1
        self.head_ind = inds.most_common(1)[0][0] if inds else 0
        buf, starts, cline, pos = [], [], [], 0
        for i, l in enumerate(self.lines):
            if self.hf[i]:
                continue
            s = " ".join(l.split())
            if not s:
                continue
            buf.append(s)
            starts.append(pos)
            cline.append(i)
            pos += len(s) + 1
        self.full, self.starts, self.cline = " ".join(buf), starts, cline

    def prev_line(self, i):
        j = i - 1
        while j >= 0 and self.hf[j]:
            j -= 1
        return j

    def next_line(self, i):
        j = i + 1
        while j < len(self.lines) and self.hf[j]:
            j += 1
        return j

    def blank(self, j):
        return j < 0 or j >= len(self.lines) or not self.lines[j].strip()

    def standalone(self, i):
        p = self.prev_line(i)
        if not (self.blank(p) or self.page_start[i]):
            return False, 0
        nx = self.next_line(i)
        if self.blank(nx):
            return True, 0
        nn = self.next_line(nx)
        if self.blank(nn) and not self.toc[nx] and not GEN.match(self.lines[nx]):
            return True, 1  # the title continues on one line
        return False, 0

    def heading(self, t):
        pat = re.compile(r"^(?P<ind>\s*)(?:(?P<word>(?i:appendix|annex|section))\s+)?(?P<num>" + re.escape(t) +
                         r")(?P<p>[.:]?)(?=\s|$)(?:\s+(?P<rest>\S.*?))?\s*$")
        cands = []
        for i, l in enumerate(self.lines):
            if self.hf[i] or self.toc[i]:
                continue
            m = pat.match(l)
            if m and is_heading_form(m):
                st, cont = self.standalone(i)
                cands.append((i, m, st, cont))
        tiers = [
            [c for c in cands if c[2] and c[0] > self.toc_end and len(c[1].group("ind")) <= self.head_ind + 1],
            [c for c in cands if c[2] and c[0] > self.toc_end],
            [c for c in cands if c[2]],
            [c for c in cands if self.blank(self.prev_line(c[0]))],
        ]
        for tier, cs in enumerate(tiers, 1):
            if not cs:
                continue
            low = min(len(c[1].group("ind")) for c in cs)
            i, m, st, cont = next(c for c in cs if len(c[1].group("ind")) == low)  # least indented, then first
            word = (m.group("word") or "").strip()
            rest = clean_title(m.group("rest")).strip()
            if not rest:  # number alone on its line: the title is the next non-empty line
                nx = self.next_line(i)
                while nx < len(self.lines) and not self.lines[nx].strip():
                    nx = self.next_line(nx)
                rest = self.lines[nx].strip() if nx < len(self.lines) else ""
            elif cont:
                rest = rest + " " + self.lines[self.next_line(i)].strip()
            pn = (word.capitalize() + " " if word.lower() in ("appendix", "annex") else "") + m.group("num")
            return {"line": i, "tier": tier, "multihead": len(cs) > 1, "indent": len(m.group("ind")),
                    "head_indent": self.head_ind, "printed_number": pn, "printed_title": " ".join(rest.split()),
                    "n_candidates": len(cands)}
        return None

    def span_end(self, t, start, t_ind):
        tk = tkey(t)
        for i in range(start + 1, len(self.lines)):
            if self.hf[i] or self.toc[i]:
                continue
            l = self.lines[i]
            if not l.strip():
                continue
            if not l.startswith(" ") and BACK.match(l.strip()) and self.standalone(i)[0]:
                return i
            m = GEN.match(l)
            if not m or not m.group("rest") or not is_heading_form(m):
                continue
            num = m.group("num")
            if num == t or num.startswith(t + "."):
                continue
            nk = tkey(num)
            if nk <= tk:
                continue
            a, b = tk[0], nk[0]
            if a[0] == b[0] and ((b[1] - a[1]) if a[0] == 0 else (ord(b[2]) - ord(a[2]))) > 3:
                continue
            ind = len(m.group("ind"))
            centred_top = ind > 10 and "." not in num and not re.search(r"[a-z]", m.group("rest"))
            if not (ind <= t_ind or centred_top):
                continue
            if not self.standalone(i)[0]:
                continue
            return i
        return len(self.lines)

    def locate(self, probe):
        out = []
        for mm in re.finditer(re.escape(probe), self.full):
            k = bisect.bisect_right(self.starts, mm.start()) - 1
            out.append(self.cline[k])
        return out


def probes(orig):
    ls = [" ".join(x.split()) for x in (orig or "").split("\n")]
    ls = [x for x in ls if len(x) >= 25]
    ls.sort(key=len, reverse=True)
    return [x[:80] for x in ls]


def main():
    rows = [json.loads(l) for l in open(sys.argv[1])]
    err = {int(d["errata_id"]): d for d in json.load(gzip.open(sys.argv[2], "rt", encoding="utf-8"))}
    txt_dir, out = sys.argv[3], sys.argv[4]
    docs = {}
    with open(out, "w") as fh:
        for r in rows:
            base = {"row": r["row"], "family": r["family"], "rfc": r["rfc"], "target": r["target"]}
            try:
                if r["rfc"] not in docs:
                    docs = {r["rfc"]: Doc(f"{txt_dir}/rfc{r['rfc']}.txt")}  # rows come grouped by RFC
                d = docs[r["rfc"]]
            except FileNotFoundError:
                fh.write(json.dumps({**base, "label_pre": "nobase"}) + "\n")
                continue
            h = d.heading(r["target"])
            rec = {**base, "heading": h}
            if h is None:
                rec["label_pre"] = "noheading"
                fh.write(json.dumps(rec) + "\n")
                continue
            s0, s1 = h["line"], d.span_end(r["target"], h["line"], h["indent"])
            rec["span"] = [s0, s1]
            ers = []
            for eid in r["all_errata"]:
                ps = probes(err[eid].get("orig_text"))
                st, at = ("noquote" if not ps else "notfound"), None
                for p in ps:
                    loc = d.locate(p)
                    if len(loc) == 1:
                        at = loc[0]
                        st = "inside" if s0 <= at < s1 else "outside"
                        break
                    if len(loc) > 1:
                        st = "multi"
                ers.append({"id": eid, "status": st, "line": at})
            sts = [e["status"] for e in ers]
            rec["errata_check"] = ers
            rec["check"] = "verified" if "inside" in sts else ("failed" if "outside" in sts else "unverifiable")
            rec["label_pre"] = rec["check"]
            fh.write(json.dumps(rec) + "\n")


if __name__ == "__main__":
    main()
