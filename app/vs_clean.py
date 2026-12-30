"""Book clean-up: strip the clutter that makes audiobooks and study notes tiresome.

Two styles:
  audiobook – remove everything that shouldn't be read aloud.
  study     – tidy, but keep what's useful for studying: footnotes become proper Markdown notes,
              figure captions stay as one short line, links stay, page numbers stay as hidden markers.

Works on the Markdown the readers produce, in English and Telugu. Rules are cautious and every
removal is recorded so the screen can preview it and the user can undo it.
"""
import re
import unicodedata
from collections import Counter, defaultdict

from vs_ebooks import EBOOK_MARK
from vs_readers import book_pieces, for_screen

OPTIONS = {
    "headers": "Page numbers, running headers & footers",
    "front": "Contents page & copyright / publisher page",
    "back": "Index and adverts at the end",
    "notes": "Footnotes",
    "links": "Web links & email addresses",
    "figures": "Pictures & figure captions",
    "junk": "Scanning junk (stray symbols)",
    "fixes": "Fix broken lines, split words & hidden characters",
}
STYLE_LABELS = {
    "audiobook": {"notes": "Footnotes (removed)", "figures": "Pictures & captions (removed)"},
    "study": {"notes": "Footnotes → proper notes at the end", "figures": "Pictures → one short caption line"},
}
DEFAULTS = {"audiobook": list(OPTIONS), "study": [k for k in OPTIONS if k != "links"]}


# Whole chapters that aren't what the book teaches. Each has a size limit, so a real chapter that happens to be called
# "Copyright" (in a law book) or "Index numbers" is never taken for one of these.
_FRONT_NAMES = [(r"(front |inside )?cover( page| image)?|half[- ]title( page)?|title page|frontispiece|landmarks", 150),
                (r"copyright( page| notice| information)?|legal notice|imprint|publisher.?s? (note|page|information)|disclaimer", 1200),
                (r"dedication|dedicated to.*|epigraph", 250),
                (r"(brief |detailed |full |short |summary |general )?(table of |summary of )?contents.*|toc|contents at a glance|విషయ ?సూచిక", 0),
                (r"(list|table) of (figures|tables|illustrations|maps|plates|photographs|boxes|cases|statutes|legislation)", 0),
                (r"(advance |early )?praise( for.*)?|(also|books|other books|other titles|more) (by|from) .*|what readers are saying.*", 3000)]
# prefaces are kept, but the book itself hasn't started yet: a contents page or a table of cases may still follow
_BEFORE = [(r"(preface|foreword|introduction to the .* edition|about the .*|publisher|publisher.?s? note|note (to|on) .*|acknowledge?ments?|"
            r"how to use .*|list of .*|abbreviations)\b.*", 1)]
_BACK_NAMES = [(r"(general |subject |name |author |case )?index( of (names|subjects|cases))?|పదసూచిక|అనుక్రమణిక", 0),
               (r"about the (authors?|editors?|publisher|translators?|type|cover|book.?s? design).*|author bio.*|colophon", 2000),
               (r"(also|books|other books|other titles|more) (by|from) .*|newsletter.*|back cover|ad(vertisement)?s?|coming soon.*|(the )?(full )?project gutenberg.*licen[sc]e.*|licen[sc]e", 4000),
               (r"acknowledge?ments?|credits|permissions|(photo|picture|image|illustration) credits", 2500),
               (r"(select(ed)? )?bibliography|references|works cited|further reading", 0)]


def _named(title, names):
    t = re.sub(r"[*_#`]", "", title or "").strip(" .:–—-").lower()
    return next((limit for rx, limit in names if re.fullmatch(rx, t)), None)


def _is_list(text):
    """Mostly short lines: a contents page, an index, a list of books – not sentences to study."""
    lines = [ln for ln in re.sub(r"<!--.*?-->|<[^>]+>", "", text).split("\n") if ln.strip()]
    prose = sum(len(ln.split()) > 25 and not re.search(r"\d{4}|\d+\s*[-–,]\s*\d+", ln) for ln in lines)
    return bool(lines) and prose <= 0.1 * len(lines)


def set_aside(chapters):
    """Which of [(title, text)] are only cover, copyright, contents, adverts, index …: a set of positions.
    Careful: names must match, sizes must fit, front pages must come first – and something must be left."""
    out, n = set(), [_words(b) for _, b in chapters]
    total, started = sum(n), False
    for i, (title, body) in enumerate(chapters):
        front, back = _named(title, _FRONT_NAMES), _named(title, _BACK_NAMES)
        limit = front if front is not None and not started else back
        ok = limit is not None and (n[i] <= limit if limit else _is_list(body) or n[i] < 40)
        if ok and back is not None and limit == back and front is None:
            ok = n[i] < 0.35 * total
        if ok:
            out.add(i)
        elif not _named(title, _BEFORE) and n[i] > 300 or _named(title, [(r"(chapter|part|section|unit|lesson)\b.*|\d+\b.*", 1)]):
            started = True
    kept = sum(n) - sum(n[i] for i in out)
    return out if kept > 0.4 * total and len(out) < len(chapters) else set()


def option_choices(style):
    labels = {**OPTIONS, **STYLE_LABELS.get(style, {})}
    return [(labels[k], k) for k in OPTIONS]


TE_DIGITS = "౦౧౨౩౪౫౬౭౮౯"
_NUM = rf"[\d{TE_DIGITS}]"
_ROMAN = r"(?=[ivxlcdm]+$)m{0,3}(cm|cd|d?c{0,3})(xc|xl|l?x{0,3})(ix|iv|v?i{0,3})"
PAGE_MARK = re.compile(r"^<!-- page (\d+) -->$")
PAGE_NUMBER = re.compile(
    rf"^\s*(?:[-–—|•·\[(]\s*)?(?:page|pg\.?|p\.|పుట|పేజీ)?\s*(?:{_NUM}{{1,4}}|{_ROMAN})"
    rf"(?:\s*(?:/|of|-)\s*{_NUM}{{1,4}})?\s*(?:[-–—|•·\])]\s*)?$", re.I)
TOC_LINE = re.compile(rf"^(?:[-*|]\s*)?.{{2,90}}?(?:\.{{2,}}|…|\s{{2,}}|\|)\s*(?:{_NUM}{{1,4}}|[ivxlc]{{1,6}})\s*\|?\s*$", re.I)
TOC_HEAD = re.compile(r"^#*\s*\**\s*((table of )?contents|విషయ\s*సూచిక|విషయసూచిక)\b", re.I)
INDEX_HEAD = re.compile(r"^#*\s*\**\s*(index|general index|subject index|పదసూచిక|అనుక్రమణిక)\s*\**\s*$", re.I)
INDEX_LINE = re.compile(rf"^.{{1,80}}?,\s*(?:{_NUM}{{1,4}}(?:\s*[-–]\s*{_NUM}{{1,4}})?\s*,?\s*)+$")
COPYRIGHT = re.compile(
    r"©|\(c\)\s*\d{4}|copyright|isbn|all rights reserved|printed (in|by|at)|published by|first (published|edition)|"
    r"reprinted|cover design|typeset|library of congress|catalogu?ing.in.publication|no part of this (book|publication)|"
    r"ప్రచురణ|ముద్రణ|ముద్రించిన|ప్రతులు|వెల\s*[:：]|మూల్యం|సర్వ\s*హక్కులు|రూ\.\s*\d|₹\s*\d|Rs\.?\s*\d",
    re.I)
ADS = re.compile(r"^#*\s*\**\s*(also by|other books by|more from|coming soon|about the publisher|"
                 r"ఇతర\s*పుస్తకాలు|ఇదే\s*రచయిత)", re.I)
URL = re.compile(r"(https?://\S+|www\.\S+|\b[\w.+-]+@[\w-]+\.[\w.]+\b)")
PICTURE_NOTE = re.compile(r"\*\[Picture: [^\]\n]*\]\*")   # a picture's description, or the words inside a drawing
MD_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)|\*\*==>.*?<==\*\*|<img[^>]*>", re.I)
CAPTION = re.compile(r"^\**\s*(fig\.?|figure|image|illustration|photo|plate|chart|map|చిత్రం|పటం)\s*[\d.:-]+\s*(.{0,160})$", re.I)
SUPS = "¹²³⁴⁵⁶⁷⁸⁹⁰"
NOTE_MARK = re.compile(rf"(?<=[A-Za-zఀ-౿.,;:!?\"'”’)])(\d{{1,3}}|[{SUPS}]+|\[\d{{1,3}}\]|\^\d{{1,3}}\^?|<sup>\d{{1,3}}</sup>)(?=[\s.,;:!?)\"'”’]|$)")
NOTE_BODY = re.compile(rf"^(?:[-*•]\s+)?(\d{{1,3}}|[{SUPS}]+)[.)]?\s+(\S.{{3,600}})$", re.S)
TOC_GLUED = re.compile(rf"(?:\.{{2,}}|…)\s*(?:{_NUM}{{1,4}}|[ivxlc]{{1,6}})\b", re.I)
INDEX_GLUED = re.compile(rf",\s*{_NUM}{{1,4}}(?:\s*[-–]\s*{_NUM}{{1,4}})?")
HEADING_WORDS = re.compile(r"^(chapter|part|book|section|prologue|epilogue|అధ్యాయం|భాగం)\b", re.I)
SENT_END = re.compile(r"[.!?:;\"'”’)।]$")
LIGATURES = {"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st", " ": " ",
             " ": " ", " ": " "}
INVISIBLE = re.compile("[­​⁠﻿‎‏]")  # (keeps ZWJ/ZWNJ – Telugu needs them)


def _num(s):
    s = s.strip("[]^<>/sup")
    if s and s[0] in SUPS:
        s = s.translate(str.maketrans(SUPS, "1234567890"))
    return s


def _norm(line):
    t = re.sub(rf"{_NUM}+", "#", line.lower())
    t = re.sub(r"<[^>]+>", "", t)
    t = re.sub(r"[#*_`>|\-–—•·.■□▪●◆\s]+", " ", t)
    return t.strip()


def _words(s):
    return len(re.findall(r"\S+", re.sub(r"<!--.*?-->", "", s)))


def _split_pages(md):
    """-> list of (page_number or None, [paragraphs])."""
    pages, cur, num = [], [], None
    for p in (x.strip() for x in re.split(r"\n\s*\n", md.replace("\r", ""))):
        if not p:
            continue
        m = PAGE_MARK.match(p)
        if m:
            if cur or num is not None:
                pages.append((num, cur))
            num, cur = int(m.group(1)), []
        else:
            cur.append(p)
    if cur or num is not None:
        pages.append((num, cur))
    return pages


KEPT_APART = {"contents page", "copyright / publisher lines", "index / adverts at the end", "scanning junk",
              "pages that aren't the book itself"}   # what goes into a study book's "Left out" file
_SITE_LINE = re.compile(r"(?i)\b[\w-]{2,}\.(com|org|net|sk|io|li|rs|is|to|info|me|in)\b|telegram|\be-?books? (from|at)\b")


def clean(md, style="audiobook", options=None, pages=None, left=None):
    """-> (clean_markdown, report, removed). report = {what: count} + words_before/words_after;
    removed = {what: [examples]} for the preview. left: a list that gets the full text of everything taken out of
    the book itself (contents page, index …), as (what, text), so a study book can keep it apart instead of losing it."""
    opts = set(DEFAULTS[style] if options is None else options)
    report, removed = Counter(), defaultdict(list)

    def drop(what, text, n=1):
        report[what] += n
        if len(removed[what]) < 6:
            removed[what].append(text[:160])
        if left is not None and what in KEPT_APART:
            left.append((what, text))

    before = _words(md)
    ebook = md.lstrip().startswith(EBOOK_MARK)
    if ebook:   # an ebook has no page headers, page numbers or scanning mistakes, and its own chapter list says what is what
        md = md.replace(EBOOK_MARK, "", 1).lstrip()
        pieces = book_pieces(md)
        if pieces:
            if opts & {"front", "back"}:
                first = pieces[0]
                small = _words(first[2]) < min(1500, 0.05 * before)
                away = {i + 1 for i in set_aside([(t, b) for _, t, b in pieces[1:]])}
                if small and _words(first[2]) and COPYRIGHT.search(first[2]):
                    away.add(0)
                for i in sorted(away):
                    drop("pages that aren't the book itself", f"## {pieces[i][1] or 'Before the first chapter'}\n\n{pieces[i][2].strip()}")
                keep, part = [], ""
                for i, (p, t, b) in enumerate(pieces):
                    if i in away:
                        continue
                    mark = "" if i == 0 else f"<!-- part: {t} -->" if p == t and p != part else f"<!-- chapter: {t} -->"
                    if p == t:
                        part = p
                    keep.append(f"{mark}\n\n{b.strip()}".strip())
                md = "\n\n".join(k for k in keep if k)
            opts -= {"front", "back"}
        opts -= {"headers", "junk"}
        lines = Counter(ln.strip() for ln in md.split("\n") if 0 < len(ln.split()) <= 9)   # "Downloaded from site.com" …
        spam = {ln for ln, c in lines.items() if c >= 3 and _SITE_LINE.search(ln) and not ln.startswith(("#", "|", "`", "<!--"))}
        if spam:
            for ln in spam:
                drop("website lines", ln, lines[ln])
            md = "\n".join(ln for ln in md.split("\n") if ln.strip() not in spam)
        if style == "audiobook":
            if "notes" in opts:
                md, a = re.subn(r"^\[\^[^\]]+\]:.*$", "", md, flags=re.M)
                md, b = re.subn(r"\[\^[^\]]+\]", "", md)
                if a + b:
                    report["footnotes"] += max(a, b)
            md = for_screen(md)
    if "fixes" in opts:
        md2 = unicodedata.normalize("NFC", md)
        for a, b in LIGATURES.items():
            md2 = md2.replace(a, b)
        md2, k = INVISIBLE.subn("", md2)
        if k:
            report["hidden characters removed"] += k
        md = md2

    book = _split_pages(md)
    have_marks = any(n is not None for n, _ in book)
    npages = len(book) if have_marks else (pages or max(1, before // 300))

    # ---- running headers / footers / page numbers
    if "headers" in opts:
        if have_marks:  # look only at the top two and bottom two blocks of each page
            cand = Counter()
            for _, ps in book:
                for p in {*ps[:2], *ps[-2:]}:
                    if len(p) <= 100 and "\n" not in p and not SENT_END.search(p.rstrip("*_ ")):
                        cand[_norm(p)] += 1
            limit = max(3, int(npages * 0.25))
        else:
            # no pages (Word, text …): only a plain line that comes back about every other page can be a page header –
            # never a heading, a table row, a list item or code, which are part of the book
            cand, code = Counter(), False
            for p in (p for _, ps in book for p in ps):
                fences = len(re.findall(r"^\s*(?:```|~~~)", p, flags=re.M))
                if not code and not fences and len(p) <= 90 and "\n" not in p and not SENT_END.search(p.rstrip("*_ ")) \
                        and not re.match(r"\s*(?:#|\||[-*+>]\s|\d+[.)]\s|\[\^)", p):
                    cand[_norm(p)] += 1
                code ^= fences % 2 == 1
            limit = max(8, int(npages * 0.4))
        repeated = {k for k, c in cand.items() if c >= limit and len(k) >= 3}
        if have_marks:  # "62 Chapter 3 ■ The Agent Loop" – a chapter's own running header, with the page number
            for p_ in {p for _, ps in book for p in {*ps[:2], *ps[-2:]}}:
                k = _norm(p_)
                raw = re.sub(r"[*_\s]+", " ", p_).strip()
                if cand.get(k, 0) >= 4 and len(k) >= 8 and len(raw.split()) <= 14 and \
                        re.search(rf"(^\(?{_NUM}{{1,4}}\b|\b{_NUM}{{1,4}}\)?$)", raw):
                    repeated.add(k)
        # headers glued onto the first block of a page (and footers onto the last one)
        glued_pre, glued_suf = Counter(), Counter()
        def upto_heading(words):  # never let a header swallow "Chapter 3 …"
            for i, w in enumerate(words):
                if HEADING_WORDS.match(w.strip("#*_`[(")) or w.startswith("#"):
                    return words[:i]
            return words[:8]
        if have_marks:
            for _, ps in book:
                if ps:
                    w = upto_heading(ps[0].split())
                    for n in range(2, len(w) + 1):
                        glued_pre[" ".join(w[:n]).lower()] += 1
                    w = ps[-1].split()[-8:]
                    for n in range(2, len(w)):
                        glued_suf[" ".join(w[-n:]).lower()] += 1
        def best(counter):
            ok = [k for k, c in counter.items() if c >= limit and not HEADING_WORDS.match(k)
                  and not re.fullmatch(r"[\W\d]+", k)]
            return max(ok, key=len) if ok else None
        pre, suf = best(glued_pre), best(glued_suf)
        if pre or suf:
            for i, (num, ps) in enumerate(book):
                if ps and pre and ps[0].lower().startswith(pre) and len(ps[0]) > len(pre) + 1 \
                        and not ps[0].lstrip().startswith("#"):   # never cut into a real heading
                    drop("repeated headers / footers", ps[0][:len(pre)])
                    ps[0] = ps[0][len(pre):].strip()
                if ps and suf and ps[-1].lower().endswith(suf) and len(ps[-1]) > len(suf) + 1:
                    drop("repeated headers / footers", ps[-1][-len(suf):])
                    ps[-1] = ps[-1][:-len(suf)].strip()
        seen = set()
        for i, (num, ps) in enumerate(book):
            if have_marks and num == 1:  # the title page: keep the book's name
                continue
            keep = []
            for j, p in enumerate(ps):
                one = "\n" not in p
                edge = j < 2 or j >= len(ps) - 2
                if one and PAGE_NUMBER.match(p.strip("*_# ")) and (edge if have_marks else not p.startswith("#")):
                    drop("page numbers", p)
                    continue
                k = _norm(p)
                if one and k in repeated and (edge if have_marks else not re.match(r"\s*(?:#|\||[-*+>]\s)", p)):
                    exact = re.sub(r"[#*_`\s]+", " ", p).strip().lower()  # numbers kept: "Chapter 1" ≠ "Chapter 2"
                    if p.lstrip().startswith("#") and exact not in seen:  # keep each chapter heading once
                        seen.add(exact)
                    else:
                        drop("repeated headers / footers", p)
                        continue
                keep.append(p)
            book[i] = (num, keep)

    # flatten (keeping page markers as separate items)
    items = []
    for num, ps in book:
        if num is not None:
            items.append(f"<!-- page {num} -->")
        items += ps
    paras_idx = [i for i, p in enumerate(items) if not PAGE_MARK.match(p)]

    # ---- front matter: contents + copyright (first part of the book only)
    if "front" in opts and paras_idx:
        front_end = paras_idx[min(len(paras_idx) - 1, max(8, int(len(paras_idx) * 0.15)))]
        dead = set()
        i = 0
        while i < len(items) and i <= front_end:
            p = items[i]
            if PAGE_MARK.match(p):
                i += 1
                continue
            lines = p.splitlines()
            if TOC_HEAD.match(lines[0].strip()):
                dead.add(i)
                drop("contents page", p)
                j = i + 1
                new_page = False
                while j < len(items) and j <= front_end + 60:
                    q = items[j]
                    if PAGE_MARK.match(q):
                        new_page = True
                        j += 1
                        continue
                    ql = q.splitlines()
                    toc = sum(bool(TOC_LINE.match(l.strip())) or bool(PAGE_NUMBER.match(l.strip())) for l in ql)
                    short_line = (not new_page and len(q) < 80 and _words(q) <= 10 and not SENT_END.search(q))
                    if toc / max(len(ql), 1) >= 0.5 or len(TOC_GLUED.findall(q)) >= 3 or short_line:
                        dead.add(j)
                        drop("contents page", q)
                        j += 1
                    else:
                        break
                i = j
                continue
            if (len(lines) >= 3 and sum(bool(TOC_LINE.match(l.strip())) for l in lines) / len(lines) >= 0.6) \
                    or len(TOC_GLUED.findall(p)) >= 3:
                dead.add(i)
                drop("contents page", p)
            elif COPYRIGHT.search(p) and _words(p) < 120:
                dead.add(i)
                drop("copyright / publisher lines", p)
            i += 1
        items = [p for k, p in enumerate(items) if k not in dead]

    # ---- back matter: index + adverts (last part only)
    if "back" in opts:
        real = [i for i, p in enumerate(items) if not PAGE_MARK.match(p)]
        if real:
            start = real[int(len(real) * 0.7)]
            cut = next((i for i in range(start, len(items)) if not PAGE_MARK.match(items[i]) and
                        (INDEX_HEAD.match(items[i].splitlines()[0].strip()) or ADS.match(items[i].splitlines()[0].strip()))),
                       None)
            if cut is None:  # an index without a heading: a long tail of "word, 12, 45" lines
                k = len(items)
                tail = 0
                while k > start:
                    p = items[k - 1]
                    if PAGE_MARK.match(p):
                        k -= 1
                        continue
                    ls = p.splitlines()
                    if sum(bool(INDEX_LINE.match(l.strip())) for l in ls) / len(ls) >= 0.6 or \
                            len(INDEX_GLUED.findall(p)) >= max(4, _words(p) // 4):
                        k -= 1
                        tail += 1
                    else:
                        break
                if tail >= 3 or (tail >= 1 and sum(len(INDEX_GLUED.findall(x)) for x in items[k:]) >= 8):
                    cut = k
            if cut is not None:
                gone = [p for p in items[cut:] if not PAGE_MARK.match(p)]
                for p in gone:
                    drop("index / adverts at the end", p)
                items = items[:cut]

    # ---- footnotes (matched per page: a mark in the text + a numbered note lower on the same page)
    if "notes" in opts:
        out, page_items, cur = [], [], []
        for p in items + ["<!-- page 0 -->"]:
            if PAGE_MARK.match(p):
                page_items.append(cur)
                cur = [p]
            else:
                cur.append(p)
        page_items = [g for g in page_items if g]
        for g in page_items:
            if not PAGE_MARK.match(g[0]):  # no page marks (e.g. a .txt book): can't tell footnotes from lists
                out.extend(g)
                continue
            body = [p for p in g if not PAGE_MARK.match(p)]
            start = int(len(body) * 0.5)
            defs = []
            for k in range(len(g)):
                p = g[k]
                if PAGE_MARK.match(p):
                    continue
                m = NOTE_BODY.match(p)
                if m and body.index(p) >= start and len(p) < 600:
                    n = _num(m.group(1))
                    before_text = "\n".join(x for x in g[:k] if x is not None and not PAGE_MARK.match(x))
                    if re.search(rf"(?<=[A-Za-zఀ-౿.,;:!?\"'”’)])(?:{re.escape(m.group(1))}|\[{n}\]|\^{n}\^?|<sup>{n}</sup>)(?=[\s.,;:!?)\"'”’]|$)",
                                 before_text):
                        pg = re.search(r"\d+", g[0]).group() if PAGE_MARK.match(g[0]) else "x"
                        defs.append((n, m.group(2).strip(), pg))
                        g[k] = None
            g = [p for p in g if p is not None]
            for n, text, pg in defs:
                fid = f"{pg}-{n}"
                pat = re.compile(rf"(?<=[A-Za-zఀ-౿.,;:!?\"'”’)])(?:{re.escape(n)}|[{SUPS}]+|\[{n}\]|\^{n}\^?|<sup>{n}</sup>)(?=[\s.,;:!?)\"'”’]|$)")
                for idx, p in enumerate(g):
                    if not PAGE_MARK.match(p) and pat.search(p):
                        g[idx] = pat.sub(f"[^{fid}]" if style == "study" else "", p, count=1)
                        break
                if style == "study":
                    g.append(f"[^{fid}]: {text}")
                    report["footnotes turned into notes"] += 1
                else:
                    drop("footnotes", f"{n}. {text}")
            out += g
        items = out
        if style == "audiobook":  # any leftover note numbers in sentences
            for i, p in enumerate(items):
                if not PAGE_MARK.match(p):
                    new, k = NOTE_MARK.subn("", p)
                    if k:
                        report["footnote numbers"] += k
                        items[i] = new

    # ---- pictures, captions, links
    if "figures" in opts:
        for i, p in enumerate(items):
            if PAGE_MARK.match(p):
                continue
            new, k = MD_IMAGE.subn("", p)
            if style == "audiobook":
                new, k2 = PICTURE_NOTE.subn("", new)
                k += k2
            if k:
                report["picture notes"] += k
                items[i] = p = new.strip()
            m = CAPTION.match(p.strip())
            if m and "\n" not in p.strip():
                if style == "study":
                    items[i] = f"*[Figure: {m.group(2).strip(' .:-') or p.strip()}]*"
                    report["captions shortened"] += 1
                else:
                    drop("figure captions", p)
                    items[i] = ""
        items = [p for p in items if p.strip()]

    if "links" in opts:
        for i, p in enumerate(items):
            if not PAGE_MARK.match(p):
                new, k = URL.subn("", p)
                if k:
                    for u in URL.findall(p)[:2]:
                        drop("web links / emails", u, 0)
                    report["web links / emails"] += k
                    items[i] = new

    if "junk" in opts:
        in_code = False   # code examples (``` blocks) are never touched
        for i, p in enumerate(items):
            if PAGE_MARK.match(p) or p.startswith("[^"):
                continue
            keep = []
            for line in p.split("\n"):
                s = line.strip()
                if re.fullmatch(r"-{3} (Page|Slide) \d+ -{3}", s):   # page / slide markers stay
                    keep.append(line)
                    continue
                if s.startswith(("```", "~~~")):
                    in_code = not in_code
                    keep.append(line)
                    continue
                letters = sum(ch.isalpha() for ch in s)
                if style == "study" and re.search(r"\d.*[=+×÷<>%°/^]|[=+×÷<>^].*\d|=", s):   # a formula or a figure
                    keep.append(line)
                    continue
                if not in_code and s and not s.startswith("|") and len(s) < 60 and letters / len(s) < 0.4 \
                        and not re.fullmatch(r"[-*_=#\s]+", s) and not re.fullmatch(r"\*\[Figure.*", s):
                    drop("scanning junk", s)
                    continue
                keep.append(line)
            items[i] = "\n".join(keep)
        items = [p for p in items if p.strip()]

    if style == "audiobook":
        items = [p for p in items if not PAGE_MARK.match(p)]
    else:  # drop page markers for pages that ended up empty
        items = [p for k, p in enumerate(items)
                 if not (PAGE_MARK.match(p) and (k + 1 == len(items) or PAGE_MARK.match(items[k + 1])))]

    text = "\n\n".join(items)
    codes = []
    if "fixes" in opts:
        def put_by(m):   # code examples keep their spaces and line breaks
            codes.append(m.group(0))
            return f"\ue000{len(codes) - 1}\ue001"
        text = re.sub(r"^(```|~~~~?)[^\n]*\n.*?^\1[ \t]*$", put_by, text, flags=re.M | re.S)
        text, k1 = re.subn(r"(\w)-\n(\w)", r"\1\2", text)
        text, k2 = re.subn(r"(?<![.!?:;\"”’।)\]|>\-\n])\n(?![\n#>|*\-+\d\[<])(?=[a-zఀ-౿(\"“‘])", " ", text)
        text = re.sub(r"[ \t]{2,}", " ", text)
        text = re.sub(r" +([.,;:!?])", r"\1", text)
        if k1 + k2:
            report["broken lines joined"] += k1 + k2

    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if codes:
        text = re.sub("\ue000(\\d+)\ue001", lambda m: codes[int(m.group(1))], text)
    rep = {k: v for k, v in report.items() if v}
    rep["words_before"], rep["words_after"] = before, _words(text)
    return text, rep, dict(removed)


def summary(rep, lang="en", listening=True):
    """A friendly one-paragraph report."""
    if not rep:
        return ""
    items = ["**1** page that isn't the book itself" if v == 1 and k == "pages that aren't the book itself" else f"**{v:,}** {k}"
             for k, v in rep.items() if k not in ("words_before", "words_after")]
    if not items:
        return "✨ **Clean-up:** nothing to remove – this book was already tidy."
    saved = rep.get("words_before", 0) - rep.get("words_after", 0)
    if saved <= 0:
        return "✨ **Tidied:** " + ", ".join(items) + ". No clutter needed removing."
    mins = saved / (110 if lang == "te" else 155)
    t = f"about **{mins:.0f} min** less listening" if mins >= 1 else "a little less listening"
    return "✨ **Cleaned up:** " + ", ".join(items) + f". **{max(saved, 0):,} fewer words**" + (f" – {t}." if listening else ".")


def preview_html(removed):
    """What would be removed, grouped, with a few examples each (for the preview panel)."""
    import html as H
    if not removed:
        return "<p><i>Nothing would be removed.</i></p>"
    parts = []
    for what, ex in removed.items():
        rows = "".join(f"<li><del>{H.escape(e)}</del></li>" for e in ex if e)
        parts.append(f"<details><summary><b>{H.escape(what)}</b> – examples</summary><ul>{rows}</ul></details>")
    return "<div class='preview'>" + "".join(parts) + "</div>"
