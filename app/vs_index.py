"""Finds a book's chapters and topics, and writes "00 - Where is what.md": one small file that says what is where.

Topics come from the book itself: its PDF bookmarks or, without those, its printed contents page. Each one is looked up on
its page and made a real heading, so the book can be cut exactly there. Sections without any heading get a few words that
stand out in them. Nothing is guessed by an AI, and the book's own words are never changed."""
import bisect
import difflib
import math
import re
from collections import Counter

PAGE = re.compile(r"<!-- page (\d+) -->")
INDEX = "00 - Where is what.md"
BUDGET = 22000   # characters, about 5,500 tokens: the index must stay small, however big the book is


def norm(t):
    """Only letters and numbers, small, without spaces: scans and bookmarks space words differently."""
    t = re.sub(r"\[(?:sub|sup)\((.*?)\)\]", r"\1", t or "")
    return re.sub(r"[\W_]+", "", re.sub(r"<!--.*?-->|</?\w[^<>\n]*>", "", t).replace("&amp;", "").lower())


# ======================================================================= the printed contents page
_ENTRY = re.compile(r"^(.*?[^\W\d_].*?)[\s.…·•_|,–—-]*[\s.…·|](\d{1,4}|[ivxl]{1,7})[\s|]*$")
_RUN = re.compile(r"(\S.*?)[\s.…]+(\d{1,4}|[ivxl]{1,7})(?=\s+[^\W\d_a-z]|\s+[\"'“‘(]|\s+\d{1,2}[.)]?\s+[^\W\d_a-z]|\s*$)")
_NUMBER = r"([\divxlc]+|one|two|three|four|five|six|seven|eight|nine|ten)"
_CHAP = re.compile(rf"(?i)^chapter\s+{_NUMBER}\b")
_PART = re.compile(rf"(?i)^(part|book|unit)\s+{_NUMBER}\b")
_DECI = re.compile(r"^(\d{1,3}(?:\.\d{1,3})+)\.?\s*(?=[^\W\d_“\"'])")
_COUNTED = re.compile(r"^(?:\d{1,2}[.):]?|[IVXLC]{1,7}[.):])\s+[\"'“]?[^\W_]")
_BESIDE = re.compile(r"(?i)^(appendix|appendices|(subject |general )?index|glossary|bibliography|references|conclusion|epilogue|afterword|"
                     r"introduction|prologue|preface|foreword|notes|acknowledge?ments?)$|^appendix\s+[\w]{1,4}\b")
_INNER = re.compile(r"^(.*?[^\W\d_]{2}.*?)\s((?:\d{1,3}(?:\.\d{1,3})+|§+)\s*\S.*)$")


PART_HERE = -1


def _entries(text):
    """Lines like "Burden of proof ..... 112" on one page -> [(title, printed page or None for i, ii, iii)], and the
    share of lines that are."""
    out, lines, held = [], 0, ""
    number = lambda n: int(n) if n.isdigit() else None  # noqa: E731
    for raw in text.split("\n"):
        s = re.sub(r"<br>\s*[^|<]{0,2}(?=\s*(?:\||$))", "", raw)
        s = re.sub(r"[*_`#]|</?\w+[^>]*>", " ", re.sub(r"[\ufffd]+|(?:\s*[.…·]){4,}", " … ", s))
        s = re.sub(r"\s*\|\s*(?=[a-z])", "", s)            # a word cut by a table line: "Anti-De|fection"
        s = re.sub(r"\s+", " ", re.sub(r"\s*\|\s*", " ", s)).strip()
        s = re.sub(r"^(?:CHAPTER )?PAGE(?= [^\W_])|(?<=…) \w(?= …| \d)", "", s).strip()
        if _PART.match(s) and not re.search(r"\d$", s) and len(s) < 90:   # "PART III STATES …" on a line of its own
            out.append((s.strip(" .·-–—"), PART_HERE))
            held = ""
            continue
        s = re.sub(r"\s\w(?= …? ?\d{1,4}$)", "", s) if "…" in s else s
        if not s or re.fullmatch(r"[|\s:-]+|[\divxlc]+", s, re.I):
            continue
        run = [(m.group(1), m.group(2)) for m in _RUN.finditer(s)] if len(s.split()) > 14 else []
        nums = [int(n) for _, n in run if n.isdigit()]
        if len(nums) >= 4 and sum(x <= y for x, y in zip(nums, nums[1:])) >= 0.85 * (len(nums) - 1):   # a whole page in one line
            out += [(t.strip(" .…·-–—"), number(n)) for t, n in run]
            lines += len(run)
            held = ""
            continue
        lines += 1
        m = _ENTRY.match(s)
        if m and len(m.group(1)) <= 250:
            whole = re.split(r"\s[ivxl]{2,7}\s+(?=[A-Z\d])", held + " " + m.group(1))[-1]   # "Preface xvii" printed beside it
            whole = re.split(r"\s(?=Chapter\s+\d+\s*[:.])", whole)[-1]
            if "…" in s:   # a letter left over from the dots
                whole = re.sub(r"(?:\s*…)*\s(?:[b-z]|f[il])(?:\s*…)*$", "", whole)
            two = _INNER.match(whole.strip())
            if two and (_CHAP.match(two.group(1)) or two.group(1).isupper()):   # "CHAPTER 5 INTRODUCTION 5.1 Territory of India"
                if _CHAP.match(two.group(1)):
                    out.append((two.group(1).strip(" .·-–—"), number(m.group(2))))
                whole = two.group(2)
            out.append((re.sub(r"\s+", " ", whole).replace("…", " ").strip(" .·-–—"), number(m.group(2))))
            out[-1] = (re.sub(r"\s+", " ", out[-1][0]), out[-1][1])
            held = ""
        elif out and out[-1][1] == PART_HERE and s.isupper() and len(s) < 80:   # the part's name goes on
            out[-1] = (out[-1][0] + " " + s, PART_HERE)
        else:   # "CHAPTER 3" or the first half of a long title: it goes on in the next line
            held = s if len(s) < 90 and (not held or _CHAP.match(held)) and not re.search(r"(?i)^(general |detailed |brief )?contents$|\bpage$", s) else ""
    return out, len(out) / max(1, lines)


def _own_lines(text):
    """Every line of a page, and every two lines together, as bare letters: a chapter's title stands on its own."""
    k = [x for x in (norm(_bare(line)) for line in text.split("\n")) if x][:40]
    return set(k) | {a + b for a, b in zip(k, k[1:])}


def _roman(t):
    v = [dict(I=1, V=5, X=10, L=50, C=100)[c] for c in t]
    return sum(-a if b > a else a for a, b in zip(v, v[1:] + [0]))


def _in_order(entries):
    """Without the entries whose number can't be a page (years, case numbers): page numbers only go up inside one list.
    A short contents list followed by a detailed one gives two lists."""
    lists, top = [[]], 0
    ahead = [n for _, n in entries]
    for i, (t, n) in enumerate(entries):
        if n is None or re.search(r"\bv\.? |\s\d{2,4}\s+[A-Z]", t):
            continue
        if n != PART_HERE and top > 60 and n < 0.2 * top and all(m is None or m == PART_HERE or m < 0.4 * top for m in ahead[i:i + 5]):
            lists.append([])
            top = 0
        lists[-1].append((t, n))
        top = max(top, n) if n < 3000 and n <= top * 3 + 300 else top
    out = []
    for one in lists:
        idx = [i for i, (_, n) in enumerate(one) if n != PART_HERE]
        tails, at, prev = [], [], {}   # the longest run that never goes down
        for i in idx:
            k = bisect.bisect_right(tails, one[i][1])
            tails[k:k + 1], at[k:k + 1] = [one[i][1]], [i]
            prev[i] = at[k - 1] if k else None
        keep, i = set(), at[-1] if at else None
        while i is not None:
            keep.add(i)
            i = prev[i]
        out += [e for i, e in enumerate(one) if e[1] == PART_HERE or i in keep]
    return out


def printed_contents(md):
    """The book's own contents page -> (chapters, parts, topics) with the pages they are really on, or None."""
    bits = re.split(r"<!-- page (\d+) -->", md)
    pages = {int(bits[i]): bits[i + 1] for i in range(1, len(bits) - 1, 2)}
    if len(pages) < 20:
        return None
    order, runs, last = sorted(pages), [], None
    for p in order[:max(14, min(90, len(order) // 6))]:
        if runs and re.search(r"(?i)\btable of (cases|statutes)|list of (figures|tables|cases)", pages[p][:200]):
            break
        got, share = _entries(pages[p])
        if len(got) >= 4 and share >= 0.4:
            if last is None or p - last > 3:
                runs.append([])
            runs[-1] += got
            last = p
            ends = {len(runs) - 1: p} if len(runs) == 1 else {**ends, len(runs) - 1: p}
    if not runs:
        return None
    best = max(range(len(runs)), key=lambda i: len(runs[i]))
    found, last = _in_order(runs[best]), ends[best]
    if len(found) < 5:
        return None
    # printed page -> page in the file: the shift that most titles agree on
    flat, own = {p: norm(pages[p]) for p in order}, {}
    votes = Counter()
    real_ones = [(t, n) for t, n in found if n != PART_HERE]
    for t, n in real_ones[:: max(1, len(real_ones) // 120)]:
        k = norm(re.sub(r"^[\d.]+\s*", "", t))
        if len(k) >= 7:
            for p in order:
                if p > last and k in flat[p][:4000]:
                    votes[p - n] += 1
    if not votes:
        return None
    shift, n_votes = votes.most_common(1)[0]
    near = sum(votes[shift + d] for d in (-1, 0, 1))
    if near < 4 or near < 0.35 * min(len(real_ones), 120):
        return None
    chapters, parts, topics, seen, waiting, beside = [], [], [], {}, None, []
    names = [t for t, _ in real_ones]
    has_ch = sum(bool(_CHAP.match(t)) for t in names) >= 3
    numbered = sum(bool(_COUNTED.match(t)) for t in names) >= 3 and not has_ch
    romans, row = set(), []   # "I. …", "II. …", up to VIII or more: chapters, not the points inside one
    for t, _ in real_ones:
        m = re.match(r"^([IVXLC]{1,7})[.)]\s", t)
        if m:
            v = _roman(m.group(1))
            row = [*row, t] if row and v == _roman(re.match(r"[IVXLC]+", row[-1]).group(0)) + 1 else [t]
            if len(row) >= 8:
                romans |= set(row)
    for t, n in found:
        if n == PART_HERE:
            waiting = t
            continue
        p, key = n + shift, norm(t)
        if any(abs(p - q) <= 3 for q in seen.get(key, ())) or p not in flat or p <= last:
            continue   # a second, longer contents list repeats the chapters; numbers going back are not page numbers
        k = norm(re.sub(r"^(chapter\s+\w+|[\d.]+)[\s.:–—-]*", "", t, flags=re.I)) or key
        real = next((q for q in (p - 2, p - 1, p, p + 1, p + 2) if q > last and len(k) > 3 and
                     any(k in (x, re.sub(r"^\d+", "", x)) for x in own.setdefault(q, _own_lines(pages.get(q, ""))))), None) or \
            next((q for q in (p, p + 1, p - 1, p + 2) if k[:40] and k[:40] in flat.get(q, "")), None)
        if waiting and (_CHAP.match(t) or _COUNTED.match(t)) and norm(waiting) not in {norm(x[0]) for x in parts}:
            parts.append((waiting[:90], real or p))
            waiting = None
        if _PART.match(t):
            parts.append((t[:90], real or p))
        elif _CHAP.match(t) or t in romans or (numbered and _COUNTED.match(t)) or not (has_ch or numbered):
            if real is None and not _CHAP.match(t) and t not in romans:
                continue
            chapters.append((t[:90], real or p))
        elif _BESIDE.match(t):
            beside.append((t[:90], real or p))
        else:
            m = _DECI.match(t)
            topics.append((t[:160], real or p, min(5, 1 + m.group(1).count(".")) if m else 2))
        seen.setdefault(key, []).append(p)
    if len(chapters) < 3 or len(chapters) > 150:
        return None
    first, last = min(p for _, p in chapters), max(p for _, p in chapters)
    for t, p in beside:   # an introduction or an index beside the chapters is one itself; inside a chapter it's a topic
        (chapters.append((t, p)) if p < first or p > last else topics.append((t, p, 2)))
    chapters, parts, topics = (sorted(x, key=lambda e: e[1]) for x in (chapters, parts, topics))
    first = chapters[0][1]
    start = [] if first <= order[0] else [("Opening pages", order[0])]
    return start + chapters, parts if len(parts) >= 2 else [], topics


# ------------------------------------------- no bookmarks and no readable contents page: "CHAPTER IV" printed on the pages
_CHAP_LINE = re.compile(r"^([\W_]{0,4})(chapter)[\s.:]*((?:[ivxlc1|'’]+\s)*[ivxlc1|'’]+|\d{1,3})(?![^\W_])[\s.:–—\]-]*(.*)$", re.I)
_ROMAN = re.compile(r"^(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3})$")


def _chapter_no(t):
    """"XX Vil" -> 27: a scanned roman (or plain) number."""
    if t.isdigit() and t != "1" * len(t):
        return int(t)
    best = ""
    for bit in re.sub(r"['’]", "", t).split():
        bit = re.sub(r"[l1|i]", "I", bit).upper()
        if not _ROMAN.match(best + bit) or (best and best[-1] in "IV"):
            break
        best += bit
    return _roman(best) if best else 0


def _title_of(lines):
    """The chapter's name under its "CHAPTER IV" line: one or two short lines, up to the text or a synopsis."""
    out = []
    for x in lines:
        if re.match(r"(?i)\W*(synopsis|contents|page)\b", x) or not re.search(r"[^\W\d_]{3}", x) or len(x) > 90 or "|" in x or \
                re.search(r"\.{3}|[.;,:]$|\d{3}", x):
            break
        if out and not (x.isupper() and out[-1].isupper()):
            break
        out.append(x)
        if len(out) == 2:
            break
    t = re.sub(r"\b(\w{3,}) \1\b", r"\1", " ".join(out))
    words = re.findall(r"[^\W\d_]{3,}", t)
    if not words or t[0].islower() or re.search(r"\s\.|\.\w", t) or sum(w[0].isupper() for w in words) < .5 * len(words):
        return ""   # a badly read line is no name
    if t.isupper():
        t = re.sub(r"[^\W\d_]+(?:['’][^\W\d_]+)?", lambda m: m.group(0) if _ROMAN.match(m.group(0)) or len(m.group(0)) == 1 else m.group(0).capitalize(), t)
        t = re.sub(r"(?<=\w )(And|Of|The|In|To|For|On|A|An|Or|By|With|At)\b", lambda m: m.group(0).lower(), t)
    return t.strip(" .:–—-")


def chapter_pages(md):
    """The chapters of a book whose pages say "CHAPTER IV" (or show it at the top of each page) -> [(title, page)] or []."""
    bits = re.split(r"<!-- page (\d+) -->", md)
    pages = [(int(bits[i]), bits[i + 1]) for i in range(1, len(bits) - 1, 2)]
    if len(pages) < 20:
        return []
    hits, tops = [], {}
    for p, body in pages:
        top = [b for b in (_bare(x) for x in body.strip()[:3000].split("\n") if x.strip()) if b][:12]
        tops[p], mine = top, []
        for i, x in enumerate(top):
            m = _CHAP_LINE.match(x)
            n = _chapter_no(m.group(3)) if m and len(x) < 100 else 0
            if not n:
                continue
            rest = m.group(4).strip()
            if re.match(r"(?i)[,;&]|(and|section|above|below|supra|infra|of|to|for|in|we|is|was|deals|has)\b", rest):
                continue   # the words "chapter IV" in a sentence or a footnote
            opens = not re.search(r"[\[({|]", m.group(1)) and m.group(2)[0] == "C" and (m.group(2).isupper() or not rest or rest[0].isupper())
            if opens or i <= 2:
                mine.append((p, n, opens, _title_of(([rest] if rest else []) + top[i + 1:i + 4]), m.group(3).strip() if opens else ""))
        if len({h[1] for h in mine}) < 3:   # (a page with many of them is a contents page)
            hits += mine[:1]
    if len(hits) < 5 or len(hits) > 6000:
        return []
    # the longest run in which the numbers only go up: misread numbers and an appendix with chapters of its own fall out
    best, back, top_of = [0] * len(hits), [-1] * len(hits), {}
    for i, h in enumerate(hits):
        won, at = max(((v, j) for n, (v, j) in top_of.items() if n <= h[1]), default=(0, -1))
        best[i], back[i] = won + (10 if h[2] and h[3] else 4 if h[2] else 1), at
        if best[i] > top_of.get(h[1], (0,))[0]:
            top_of[h[1]] = (best[i], i)
    i, run = max(range(len(hits)), key=best.__getitem__), []
    while i >= 0:
        run.append(hits[i])
        i = back[i]
    run.reverse()
    out, last = {}, 0
    for k, (p, n, opens, title, _) in enumerate(run):
        if opens and n in out and out[n]["opens"] and p - out[n]["page"] > 5 and not any(h[1] == n + 1 for h in run):
            n += 1   # "XXXII" printed twice: the second is a misread XXXIII
        if n not in out:
            out[n] = dict(page=p, opens=opens, title=title if opens else "", names=Counter(), after=last)
        elif opens and (not out[n]["opens"] and p - out[n]["page"] <= 3 or n == run[0][1] and p - last > 20):   # (the first one was in a contents page)
            out[n].update(page=p, opens=True, title=title)
        if not opens and title:
            out[n]["names"][title] += 1
        last = p
    numbers = sorted(out)
    if len(numbers) < 5 or numbers[0] > 3 or len(numbers) < .5 * numbers[-1] or len(numbers) > 150 or \
            out[numbers[-1]]["page"] - out[numbers[0]]["page"] < .4 * (pages[-1][0] - pages[0][0]):
        return []
    found = []
    for n in numbers:
        c = out[n]
        name = c["title"] or next((t for t, k in c["names"].most_common(1) if k >= 2 or len(c["names"]) == 1), "")
        if not c["opens"] and name:   # its first page was read badly: the page before with the chapter's name on its own line
            c["page"] = next((q for q in range(max(c["after"] + 1, c["page"] - 6), c["page"])
                              if norm(name) in {norm(x) for x in tops.get(q, [])}), c["page"])
        found.append((f"Chapter {n}" + (f": {name}" if name else ""), c["page"]))
    found.sort(key=lambda c: c[1])
    return ([] if found[0][1] <= pages[0][0] else [("Opening pages", pages[0][0])]) + found


def quiet_page_tops(md):
    """A scan often takes the line on top of every page ("Chapter XI", "Financial Relations") for a heading: make it plain."""
    bits, seen = re.split(r"(<!-- page \d+ -->)", md), Counter()
    key = lambda x: re.sub(r"\d+", "", norm(_bare(x)))
    tops = [[x for x in body.split("\n") if x.strip()][:4] for body in bits]
    for top in tops:
        seen.update({key(x) for x in top if len(x) < 120})
    for i, top in enumerate(tops):
        for x in top:
            b = _bare(x)
            if x.lstrip().startswith("#") and (seen[key(x)] >= 3 or len(b) < 60 and _CHAP_LINE.match(b) or
                                               re.match(r"(?i)\W*syn\W+\w\b", b)):
                bits[i] = bits[i].replace(x, re.sub(r"^\s*#+\s*", "", x), 1)
    return "".join(bits)


# ======================================================================= topics -> real headings
def _bare(line):
    line = re.sub(r"^\s*(?:[-•]\s+)?#{1,6}\s*|\*\*|__|</?(?:b|u|i|mark)>", "", line)
    return re.sub(r"\s+", " ", re.sub(r"(?<![^\W_])_|_(?![^\W_])", "", line)).strip()


def mark_topics(md, topics, chapters=()):
    """Make every topic a heading where it stands on its page. -> (md, {norm: title} of those found, [(title, page)] not found)"""
    bits = re.split(r"(<!-- page \d+ -->)", md)
    pages, where = {}, {}
    for i in range(1, len(bits) - 1, 2):
        p = int(PAGE.match(bits[i]).group(1))
        pages[p], where[p] = bits[i + 1].split("\n"), i + 1
    keys = {p: [norm(_bare(x)) for x in lines] for p, lines in pages.items()}
    done, lost, taken, levels = {}, [], set(), {}

    def look(p, want, near):
        lines, k, best = pages.get(p), keys.get(p), None
        if not lines:
            return None
        full = [i for i, x in enumerate(k) if x]
        for a, i in enumerate(full):
            if (p, i) in taken:
                continue
            joined, stop = "", i
            for j in full[a:a + 4]:   # a long title may run over several lines
                joined += k[j]
                stop = j
                if len(joined) >= len(want):
                    while len(want) >= 60 and joined.startswith(want) and stop + 1 < len(k) and lines[stop].lstrip()[:1] in "#*" \
                            and stop + 2 < len(k) and not k[stop + 1] and lines[stop + 2].startswith("**") and len(joined) < 150:
                        stop += 2
                        joined += k[stop]
                    break
            score, rest = 0, ""
            if len(want) >= 60 and joined.startswith(want):   # the bookmark's title was cut off
                score = 6
            elif joined == want or re.sub(r"^\d+", "", joined) == want or joined == re.sub(r"^\d+", "", want) != "":
                score = 6
            elif len(want) >= 12 and abs(len(joined) - len(want)) <= 0.15 * len(want) and \
                    difflib.SequenceMatcher(None, joined, want, autojunk=False).ratio() > 0.92:
                score = 4
            elif (m := re.match(r"\s*(?:#{1,6}\s*)?\*\*(.+?)\*\*\s*(.*)$", lines[i])) and norm(m.group(1)) == want:
                score, stop, rest = 5, i, m.group(2).strip(" .:—–-")   # "**Nature.** The court …"
            if not score:
                continue
            s = lines[i].lstrip()
            score += 2 * s.startswith("#") + s.startswith("**") - (a == 0 and len(full) > 1 and not s.startswith("#"))
            if best is None or score > best[0]:
                best = (score, i, stop, rest)
        return best
    for title, page, depth in topics:
        want = norm(title)
        if len(want) < 2:
            continue
        hit = next(((p, h) for p in (page, page + 1, page - 1) if (h := look(p, want, depth))), None)
        if hit is None:
            lost.append((title, page))
            continue
        p, (_, i, stop, rest) = hit
        lines, level = pages[p], min(6, depth + 1)
        if rest:
            text = re.match(r"\s*(?:#{1,6}\s*)?\*\*(.+?)\*\*", lines[i]).group(1).strip()
            lines[i] = f"{'#' * level} {text}\n\n{rest}"
        else:
            text = " ".join(_bare(x) for x in lines[i:stop + 1] if x.strip())
            lines[i] = f"{'#' * level} {text}"
            for j in range(i + 1, stop + 1):
                lines[j], keys[p][j] = "", ""
        for j in range(i, stop + 1):
            taken.add((p, j))
        done[norm(text)] = title
        levels[(p, i)] = level
    if topics and len(done) >= 0.6 * len(topics):   # other bold lines that look like headings sit below the book's own topics
        heads, now = {norm(t) for t, *_ in chapters}, 1
        for p in sorted(pages):
            for i, line in enumerate(pages[p]):
                if (p, i) in levels:
                    now = levels[(p, i)]
                elif m := re.match(r"(#{1,6})\s+(\S.*)", line):
                    k = norm(m.group(2))
                    if len(m.group(1)) == 1 or any(k and (k in h or h in k) for h in heads if len(h) > 3):
                        now = 1
                    elif len(m.group(1)) <= now:
                        pages[p][i] = "#" * min(6, now + 1) + " " + m.group(2)
    for p, i in where.items():
        bits[i] = "\n".join(pages[p])
    return "".join(bits), done, lost


# ======================================================================= words that stand out
_STOP = set("""a an the and or but if then than that this these those there here it its is are was were be been being am do does did done
have has had having will would shall should can could may might must not no nor so as at by for from in into of off on onto out over under up
down to with without within upon about above below after before again against between both each every all any some such own same other another
which who whom whose what when where why how while because until unless though although however therefore thus hence also only just very more most
much many few less least one two three four five six seven eight nine ten first second third he she they we you i me him her them us my your his
their our said says say see make makes made take taken took given give gives get got go goes went come came use used using case cases court
page pages chapter section sections figure table example examples e.g i.e etc vs v per via even still yet well like know new way ways time times
thing things part parts would d s t ll re ve don didn isn doesn wasn aren couldn shouldn hereby thereof therein herein whether where under
observed mentioned referred stated follows following provided provides subject relating respect regard held view
air scc sc ibid supra infra id op cit para ltd state act note notes question answer may""".split())
_WORD = re.compile(r"[^\W\d_](?:[^\W_]|[\u0C00-\u0C7F]|['’-](?=[^\W_]))*")


def _plain(text):
    text = re.sub(r"<!--.*?-->|</?\w[^<>\n]*>|```.*?```|https?://\S+", " ", text, flags=re.S)
    return re.sub(r"\[\^?[^\]\n]{0,60}\](?:\([^)\n]*\))?|[*_`#|>]", " ", text)


def keywords(texts, most=6):
    """For each text a few words or short phrases that stand out in it, compared with the other texts."""
    counted, spread = [], Counter()
    for text in texts:
        c, shown = Counter(), {}
        for line in re.split(r"[\n.;:!?()“”\"]", _plain(text)):
            ws = _WORD.findall(line)
            low = [w.lower().replace("’", "'") for w in ws]
            for n in (1, 2, 3):
                for i in range(len(ws) - n + 1):
                    g = low[i:i + n]
                    if g[0] in _STOP or g[-1] in _STOP or min(len(g[0]), len(g[-1])) < 3 or "v" in g or "vs" in g \
                            or any("'" in w and not w.endswith("'s") for w in g):
                        continue
                    k = " ".join(g)
                    c[k] += 1
                    shown.setdefault(k, Counter())[" ".join(ws[i:i + n])] += 1
        c = {k: n for k, n in c.items() if n >= 2}
        counted.append((c, {k: shown[k] for k in c}))
        spread.update(c.keys())
    total, out = len(texts), []
    for c, shown in counted:
        best = []
        for k, n in c.items():
            if total > 3 and spread[k] > 0.4 * total:
                continue
            words = k.count(" ") + 1
            best.append((n ** 0.7 * math.log((total + 1) / spread[k] + 0.3) * (1, 1.9, 2.2)[words - 1] * (words > 1 or len(k) > 4), k))
        picked = []
        for _, k in sorted(best, reverse=True)[:60]:
            ks = {w.rstrip("s") for w in k.split()}
            if all(not ks & {w.rstrip("s") for w in q.split()} for q in picked):
                picked.append(k)
            if len(picked) == most:
                break
        out.append([shown[k].most_common(1)[0][0] for k in picked])
    return out


# ======================================================================= the file itself
def _clip(t, most=90):
    t = re.sub(r"\s+", " ", re.sub(r"[*_`#\[\]|]", "", t)).strip(" .;:")
    return t if len(t) <= most else (t[:most - 1].rsplit(" ", 1)[0] or t[:most - 1]).rstrip(" ,;:–-") + "…"


def _short(names, room):
    """As many names as fit in `room` letters."""
    out, n, seen = [], 0, set()
    for t in names:
        t, k = _clip(t), norm(t)
        if not k or k in seen:
            continue
        seen.add(k)
        if n + len(t) > room:
            break
        out.append(t)
        n += len(t) + 2
    return "; ".join(out)


def _merge(rows):
    """Files that are parts of the same section share one line: "08.05–08.07"."""
    out = []
    for num, name, topics in rows:
        base = re.sub(r" \(part \d+ of \d+\)$| \(continued\)$", "", name)
        if out and norm(out[-1][2]) == norm(base):
            out[-1][1] = num
            out[-1][3].extend(topics)
        else:
            out.append([num, num, base, list(topics)])
    return [(a if a == b else f"{a}–{b}", name, topics) for a, b, name, topics in out]


def _unreadable(t):
    """A row of page numbers, or letters a scan got wrong: no use in an index."""
    words = re.findall(r"[^\W\d_]{3,}", t)
    return sum(c.isdigit() for c in t) > .25 * len(t) or not words or bool(re.search(r"\.{4}|\b(\w{2,3})( \1){2}", t)) or \
        sum(map(len, words)) < .4 * len(t.replace(" ", ""))


def _readable(chapter, rows):
    fine = [(f, next((x for x in (t, *tops) if not _unreadable(x)), t if len(t) < 40 else "Tables and lists"),
             [x for x in tops if not _unreadable(x)]) for f, t, tops in rows]
    if chapter == "Opening pages" and len(fine) > 8:   # prefaces, contents, a table of cases: one line will do
        names = list({norm(t): t for _, t, _ in fine if not _unreadable(t)}.values())
        return [(f"{fine[0][0]}–{fine[-1][0]}", "; ".join(_clip(t, 50) for t in names[:6]) or "Opening pages", [])]
    return fine


def index_text(title, author, chapters, files_word="section", budget=None):
    """chapters: [(number, name, part, chapter note or file, [(file number, name, [topics])])] -> the Markdown, kept small.
    A smaller book gets every section with its topics; a very big one the section names only – the chapter notes have the rest."""
    n = sum(len(c[4]) for c in chapters)
    chapters = [(*c[:4], _readable(c[1], c[4])) for c in chapters]
    budget = budget or max(BUDGET, min(40000, 75 * n))   # a 2,000-page law book: at most about 10,000 tokens
    parts = any(c[2] for c in chapters)
    if files_word == "section":
        sample = next((r[0] for c in chapters for r in c[4]), "01.01")
        how = f"The number is the start of a file's name: `{sample}` is the file “{sample} - ….md” in the folder of its chapter."
    else:
        how = "The number is the start of a file's name."
    head = ["---", f'book: "{_q(title)}"'] + ([f'author: "{_q(author)}"'] if author else []) + \
        [f"chapters: {len({re.sub(r'[a-z]+$', '', str(c[4][0][0])) if files_word == 'file' and c[4] else c[0] for c in chapters})}", f"files: {n}", "tags: [study-index]", "---", "", f"# Where is what – {title}", "",
         f"**For an AI agent:** find the topic here, then open only the file you need and answer from it. {how} "
         "Not listed? Search this folder for the word: every file starts with its book, chapter, pages and the headings inside.", ""]

    def write(room, inline, clip):
        lines, part = list(head), None
        for num, name, prt, link, rows in chapters:
            folder = link.rsplit("/", 1)[0] if "/" in link else ""
            if parts and prt != part:
                part = prt
                lines += [f"## {folder.split('/')[0] if prt and '/' in folder else prt or 'Before the first part'}", ""]
            own, rows = folder.rsplit("/", 1)[-1], _merge(rows)
            label = f"[{_t(name)}](<{link}>)" if link and room >= 50 else _t(name)
            if len(rows) == 1 and (norm(rows[0][1]) in norm(name) or norm(name) in norm(rows[0][1])):
                tops = _short(rows[0][2], max(room, 60))
                lines += [f"**{rows[0][0]}** {label}" + (f" – {tops}" if tops else ""), ""]
            elif inline:   # one paragraph a chapter, headed by the name of its folder
                lines += [f"**{own or name}:** " + "; ".join(f"{f} {_clip(re.sub(r' and [0-9]+ more$', '', t), clip)}" for f, t, _ in rows), ""]
            else:
                lines += [f"**{num}. {label}**", ""]
                for f, t, tops in rows:
                    t = re.sub(r" and \d+ more$", "", t)
                    tops = _short([x for x in tops if norm(x) != norm(t)], room)
                    lines.append(f"- {f} {_clip(t)}" + (f" – {tops}" if tops else ""))
                lines.append("")
        return "\n".join(lines).rstrip() + "\n"
    for room, inline, clip in ((220, 0, 90), (140, 0, 90), (90, 0, 90), (50, 0, 90), (0, 1, 90), (0, 1, 60), (0, 1, 45), (0, 1, 32), (0, 1, 22)):
        text = write(room, inline, clip)
        if len(text) <= budget:
            break
    return text


def _q(t):
    return re.sub(r"\s+", " ", str(t)).replace("\\", "").replace('"', "'")


def _t(t):
    return re.sub(r"\s+", " ", re.sub(r"[\[\]|*`]", "", t)).strip()
