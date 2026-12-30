"""Study sections: a big book as small Markdown files – parts › chapters › sections – for AI study tools and Obsidian.

Every file is small (one topic each, or about as many words as you choose), says where it belongs in the book on its first line, and has search
words such as "s.302" or "Article 21" in its details block, so a person or an AI can open exactly the part they need.
Nothing is rewritten: the book's text is only cut into pieces (bold Act section lines become real headings), and the
contents file checks that no words went missing."""
import re
import shutil
import time
from pathlib import Path
from urllib.parse import quote

from vs_convert import show_pages, tokens_note
from vs_index import INDEX, index_text, keywords, norm
from vs_readers import ALL_TYPES, marked_chapters, split_by_outline, split_chapters
from vs_study import PAGE, _fname, _page_range, _split_long, _words, _yaml

CONTENTS = "00 - Contents.md"
HOME_NOTE = "00 - My books.md"
LEFT_OUT = "00 - Left out.md"
OLDER = "Older versions"
_HEAD = re.compile(r"^(#{1,6})\s+(\S.*?)\s*#*\s*$")
# a bold "302. Punishment for murder." line (bare Acts) – the text after it stays as the section's first paragraph
_LAW_BOLD = re.compile(r"^\*\*\s*(\d{1,4}[A-Z]{0,3})\.\s+([^*\n]{3,140}?)\s*\*\*")
# a short line of its own: "Section 12. Power to …", "Article 21", "Rule 4 – Definitions"
_LAW_WORD = re.compile(r"^\**\s*((?:Section|Article|Rule|Order|Regulation|Schedule)\s+\d{1,4}[A-Z]{0,3}\b[^\n]{0,110}?)\**$")
_NUM = re.compile(r"^(?:§+\s*)?(\d{1,4}[A-Z]{0,3})\.\s+\S")
_FRONT = re.compile(r"(?i)^(front cover|cover|title page|half title|copyright|contents|brief contents|table of contents|"
                    r"about the authors?|acknowledg|dedication|also by|praise|epigraph|opening pages|abbreviations)")
UNITS = {"Section": "s.{n}", "Article": "Art. {n}", "Rule": "r. {n}", "Order": "O. {n}", "Regulation": "Reg. {n}",
         "Paragraph": "para {n}", "Clause": "cl. {n}"}
TIPS = """## Studying this book with Claude

Each file is one small section, so Claude reads only what you ask about – far fewer tokens than the whole book.

- Ask for a section by name: *Explain section 302 in simple words, with an example.*
- Or by topic: *Find where this book talks about consideration, then explain that section.* (*Where is what* tells it)
- *Quiz me on this chapter – one question at a time.* (give Claude the chapter's own contents file)

Every file starts with a line saying the book, part and chapter it belongs to, and its pages.
"""


def _count(s):
    """Words for the completeness check: letters-and-digits runs, so headings and bold marks don't count."""
    return len(re.findall(r"[^\W_]+", re.sub(r"<!--.*?-->|</?[A-Za-z][^<>\n]{0,200}>", " ", s or "")))


def _tidy(t):
    t = re.sub(r"<[^>]+>|[*_`#]|\[(?:sub|sup)\((.*?)\)\]", lambda m: m.group(1) or "", t or "")
    return re.sub(r"\s+", " ", t).strip(" .:—–-")[:110]


def _fn(s, fallback):
    """A file name that keeps "Sections 3 - 6" readable (_fname drops dashes like – and —)."""
    return _fname(re.sub(r"\s*[–—]\s*", " - ", s or ""), fallback)


def _unique(path):
    out, n = Path(path), 2
    while out.exists():
        out = Path(path).with_name(f"{Path(path).name} ({n})")
        n += 1
    return out


def _link(text, target):
    return f"[{text.replace('[', '(').replace(']', ')').replace('|', '/')}]({quote(target)})"


def _cell(topics, room=260):
    """The topics inside a file for one cell of a table."""
    out, n = [], 0
    for t in dict.fromkeys(_tidy(t).replace("|", "/") for t in topics):
        if t and n + len(t) <= room:
            out.append(t)
            n += len(t) + 2
    return "; ".join(out)


def book_unit(md):
    """What a bare "302. …" heading is in this book: "Section", "Order", "Article" … or None.

    Picked from how the book refers to itself ("section 300", "s. 300", "Order 390"); None when numbered headings
    restart often (1, 2, 3 … 1, 2 – notes inside a commentary, not sections of an Act)."""
    outside = re.compile(r"\s*(?:of\b|,?\s*\(?(?:IPC|I\.\s?P\.\s?C|Cr|Code|Act|Constitution|Evidence))", re.I)
    counts = {u: sum(not outside.match(m) for m in re.findall(rf"\b{u}s?\s+\d+[A-Z]?(.{{0,18}})", md, re.I))
              for u in UNITS}  # "section 302 IPC" refers to another book, so it doesn't count
    counts["Section"] += sum(not outside.match(m) for m in re.findall(r"\bss?\.\s?\d+[A-Z]?(.{0,18})", md))
    (unit, n), (_, second) = sorted(counts.items(), key=lambda kv: -kv[1])[:2]
    nums = []
    for line in md.split("\n"):
        s = line.strip()
        m = _LAW_BOLD.match(s) or ((h := _HEAD.match(s)) and _NUM.match(_tidy(h.group(2))))
        if m:
            nums.append(int(re.match(r"\d+", m.group(1)).group(0)))
    resets = sum(b < a - 1 for a, b in zip(nums, nums[1:]))
    if len(nums) >= 8 and resets > 0.15 * len(nums):
        return None
    return unit if n >= 15 and n >= 3 * second else None   # only when the book clearly uses one word


def aliases(title, unit=None):
    """Search words for a heading: "302. Punishment for murder" -> Section 302, s.302; "Article 21" -> Art. 21 …"""
    t, out = title or "", []
    m = re.match(r"(?i)(section|article|rule|order|regulation|schedule|sec\.?|s\.)\s*(\d{1,4}[A-Z]{0,3})\b", t)
    word = None
    if m:
        word = {"sec": "Section", "sec.": "Section", "s.": "Section"}.get(m.group(1).lower(), m.group(1).title())
        n = m.group(2)
    elif (unit or t.startswith("§")) and (m := _NUM.match(t)):
        word, n = "Section" if t.startswith("§") else unit, m.group(1)
    if word:
        out.append(f"{word} {n}")
        if word in UNITS:
            out.append(UNITS[word].format(n=n))
    m = re.match(r"(\d{1,3}(?:\.\d{1,3})+)\s+\S", t)  # "2.3 Kinematics"
    if m:
        out.append(m.group(1))
    return out


def _pieces(body, chapter_title, only=None):
    """A chapter -> [(heading or None, text)], cut before every heading. Bold Act sections become ### headings.
    only: the names of the book's own topics – then other lines that merely look like headings don't cut."""
    lines, cuts, fence, seen = body.split("\n"), [], False, 0
    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith(("```", "~~~")):
            fence = not fence
        if fence or not s or PAGE.fullmatch(s):
            continue
        seen += 1
        title, m = None, _HEAD.match(s)
        if m:
            title = _tidy(m.group(2)) if not only or norm(m.group(2)) in only else None
        elif only:
            continue
        elif m := _LAW_BOLD.match(s):
            title = f"{m.group(1)}. {_tidy(m.group(2))}"
            rest = s[m.end():].lstrip(" .:;—–-")
            lines[i] = f"### {m.group(1)}. {m.group(2).strip()}" + (f"\n\n{rest}" if rest else "")
        elif (m := _LAW_WORD.match(s)) and len(s.split()) <= 16 and not s.rstrip("*").endswith((",", ";", ":")):
            title = _tidy(m.group(1))
            lines[i] = f"### {m.group(1).strip()}"
        if title and norm(title) == norm(chapter_title):
            continue   # the chapter's own name again (often printed on top of every page)
        if title and not (seen <= 3 and len(title) >= 4 and title.lower() in (chapter_title or "").lower()):
            cuts.append((i, title))
    if not cuts:
        return [(None, "\n".join(lines))]
    out = [(None, "\n".join(lines[:cuts[0][0]]))] if _words("\n".join(lines[:cuts[0][0]])) else []
    for k, (i, title) in enumerate(cuts):
        out.append((title, "\n".join(lines[i:cuts[k + 1][0] if k + 1 < len(cuts) else len(lines)])))
    if len(out) > 1 and out[0][0] is None and _words(out[0][1]) < 40:
        out[1] = (out[1][0], out[0][1] + "\n" + out[1][1])  # a line or two before the first heading
        out = out[1:]
    return out


def _size(text):
    """How big a piece is: words, or characters / 7 when a scan ran the words together."""
    return max(_words(text), len(PAGE.sub("", text)) // 7)


def _hard_split(text, target):
    """Cut a long piece into parts of about `target`: at paragraphs (a heading when one is near), then lines, sentences."""
    toks = [text]
    for pat in (r"(\n\s*\n)", r"(\n+)", r"((?<=[.!?;:])\s+)", r"(\s+)"):
        toks = [x for t in toks for x in (re.split(pat, t) if _size(t) > target else [t])]
    out, cur, n = [], "", 0
    for t in toks:
        w = _size(t) if t.strip() else 0
        heading = bool(re.match(r"#{1,4}\s", t.lstrip()))
        if n and w and (n + w > target or (heading and n > target * 0.6)):
            out.append(cur.strip())
            cur, n = "", 0
        cur += t
        n += w
    if cur.strip():
        out.append(cur.strip())
    merged = []   # no tiny parts: a heading alone, or a few last words
    for part in out:
        if merged and (_size(merged[-1]) < target * 0.15 or _size(part) < target * 0.15):
            merged[-1] += "\n\n" + part
        else:
            merged.append(part)
    return merged


def _by_topic(pieces, k=1.0):
    """Auto size: one topic per file. A topic long enough to stand alone gets its own file, with the smaller headings
    under it; short neighbours share one. k: smaller files for a language that costs an AI more per word."""
    groups, cur, n, top = [], [], 0, 9
    for title, text in pieces:
        w = _size(text)
        level = next((len(m.group(1)) for ln in text.split("\n") if title and (m := _HEAD.match(ln.strip()))
                      and _tidy(m.group(2)) == title), 7)   # its own heading, not the chapter's name printed above it
        new_topic = level <= top   # not a smaller heading inside the topic this file started with
        if cur and n >= 250 * k and (n + w > (1200 if new_topic else 2000) * k or (new_topic and n >= 600 * k)):
            groups.append(cur)
            cur, n = [], 0
        top = min(top, level) if cur else level
        cur.append((title, text))
        n += w
    if cur:
        if groups and n < 200 * k and n + sum(_size(t) for _, t in groups[-1]) <= 2000 * k:
            groups[-1] += cur
        else:
            groups.append(cur)
    return groups


def _group(pieces, target, unit, lang="en"):
    """Join small neighbouring sections into files of about `target` words; cut very long ones. target 0: Auto."""
    groups, cur, n = [], [], 0
    if target:
        longest = target * 1.6
        for title, text in pieces:
            w = _size(text)
            if cur and n + w > target and n >= target * 0.35:
                groups.append(cur)
                cur, n = [], 0
            cur.append((title, text))
            n += w
        if cur:
            if groups and n < target * 0.15:
                groups[-1] += cur
            else:
                groups.append(cur)
    else:
        k = 0.5 if lang == "te" else 1.0   # Telugu takes an AI several times more tokens for each word
        groups, longest, target = _by_topic(pieces, k), 2400 * k, int(1500 * k)
    out = []
    for g in groups:
        titles = [t for t, _ in g if t]
        text = "\n".join(t for _, t in g)
        if len(titles) <= 1:
            name = titles[0] if titles else None
        else:
            first, last = _NUM.match(titles[0]), _NUM.match(titles[-1])
            if first and last and all(t.startswith("§") for t in (titles[0], titles[-1])):
                name = f"§§ {first.group(1)}–{last.group(1)} {re.sub(r'^§+ *[0-9A-Z]+[.] *', '', titles[0])}"
            elif unit and first and last:
                name = f"{unit}s {first.group(1)}–{last.group(1)}"
            else:
                main = next((t for t in titles if not _FRONT.match(t)), titles[0])
                name = f"{main} and {len(titles) - 1} more"
        found = [a for t in titles for a in aliases(t, unit)]
        parts = _hard_split(text, target) if _size(text) > longest else [text]
        for k, part in enumerate(parts, 1):
            out.append((name, part, found if k == 1 else [], titles if k == 1 else [],
                        f" (part {k} of {len(parts)})" if len(parts) > 1 else ""))
    return out


def _apart(chapters):
    """Cover, copyright, contents, index … as chapters of their own -> (the book's chapters, [(title, text)] set apart).
    Pages are cut whole, so one that starts with the end of the chapter before it stays in the book."""
    from vs_clean import set_aside
    away = set()
    for i in set_aside([(c[0], c[1]) for c in chapters]):
        start = " ".join(re.findall(r"[^\W_]+", PAGE.sub("", chapters[i][1])[:400].lower()))
        name = " ".join(re.findall(r"[^\W_]+", chapters[i][0].lower()))
        if not i or not PAGE.search(chapters[i][1]) or start.startswith(name) or i - 1 in away or i < 3:
            away.add(i)
    return [c for i, c in enumerate(chapters) if i not in away], [(c[0], c[1]) for i, c in enumerate(chapters) if i in away]


def _chapters(md, outline, tidy=False):
    """-> ([(title, text, part name)], from the book's own list?, [(title, text)] set apart)"""
    chapters = marked_chapters(md) or None   # an ebook's own parts and chapters
    if chapters is None and outline and PAGE.search(md):
        chapters = split_by_outline(md, outline, min_words=60)  # the book's own chapter list (PDF bookmarks)
        chapters = chapters if len(chapters) >= 2 else None
    used = chapters is not None
    chapters = chapters or split_chapters(md, min_words=60)
    chapters = [(*c, "")[:3] for c in chapters]
    apart = []
    if tidy:
        chapters, apart = _apart(chapters)
    named = []
    for t, body, part in chapters:   # "CHAPTER 7" + a heading under it -> "Chapter 7 – Leave"
        if t and re.fullmatch(r"(?i)chapter\s+[\w.-]+", t.strip()):
            heads = [_tidy(m.group(2)) for ln in body.split("\n")[:40] if (m := _HEAD.match(ln.strip()))]
            heads = [h for h in heads if h and h.lower() != t.strip().lower()]
            if heads and len(heads[0]) < 90:
                t = f"Chapter {t.split(None, 1)[1].strip()} – {heads[0]}"
        named.append((t, body, part))
    chapters = named
    lead = 0
    while lead < len(chapters) - 1 and chapters[lead][0] and _FRONT.match(chapters[lead][0]):
        lead += 1
    if lead >= 2:  # cover, copyright, contents … -> one "Opening pages" chapter
        chapters = [("Opening pages", "\n\n".join(c[1] for c in chapters[:lead]), "")] + list(chapters[lead:])
    return chapters, used, apart


def _first_page(body):
    m = PAGE.search(body)
    return int(m.group(1)) if m else None


def _by_page(md):
    bits = re.split(r"<!-- page (\d+) -->", md)
    return {int(bits[i]): bits[i + 1] for i in range(1, len(bits) - 1, 2)}


def _empty_pages(md, pdf=None):
    """Pages that gave (almost) no text -> (pages worth a look, blank pages). Every page of the PDF counts, also the ones
    that aren't in the text at all."""
    got = _by_page(md)
    empty = {p for p, t in got.items() if _words(t) < 3}
    if not pdf:
        return sorted(empty), []
    try:
        import pymupdf
        doc = pymupdf.open(str(pdf))
    except Exception:
        return sorted(empty), []
    empty |= {p for p in range(1, doc.page_count + 1) if p not in got}
    blank = []
    for p in sorted(empty)[:400]:
        try:   # nothing but one colour (and perhaps a page number): an empty page, not a missed one
            pix = doc[p - 1].get_pixmap(dpi=24, colorspace=pymupdf.csGRAY)
            tones = sorted(pix.samples)
            if tones and tones[len(tones) // 250] >= tones[len(tones) // 2] - 24:
                blank.append(p)
        except Exception:
            continue
    return sorted(empty - set(blank)), blank


def _thin_pages(pdf, md):
    """Pages where the PDF has plenty of text but the Markdown has much less – something may have been missed."""
    try:
        import pymupdf
        doc = pymupdf.open(str(pdf))
    except Exception:
        return []
    got, thin = _by_page(md), []
    for p, text in got.items():
        if 1 <= p <= doc.page_count:
            letters = lambda t: len(re.findall(r"[^\W_]", re.sub(r"<!--.*?-->|</?[A-Za-z][^<>\n]{0,200}>", "", t)))  # noqa
            raw = letters(doc[p - 1].get_text())   # letters, not words: a scan may run words together
            if raw >= 300 and letters(text) < raw * 0.5:
                thin.append(p)
    return thin


def _same_source(folder, source):
    """The book in `folder` was made from a file of the same name (with or without .pdf): a new edition of it."""
    try:
        head = (folder / CONTENTS).read_text(encoding="utf-8")[:3000]
    except OSError:
        return False
    m = re.search(r'^source: "(.*)"$', head, re.M)
    stem = lambda t: re.sub(r"\.(\w{2,10})$", lambda m: "" if "." + m.group(1).lower() in ALL_TYPES else m.group(0),  # noqa: E731
                            t.strip()).lower()
    return bool(source and m) and stem(m.group(1)) == stem(_yaml(source)[1:-1])


def _pages_text(pages):
    if not pages:
        return ""
    runs, start = [], pages[0]
    for a, b in zip(pages, pages[1:] + [None]):
        if b != a + 1:
            runs.append(f"{start}" if start == a else f"{start}–{a}")
            start = b
    return ", ".join(runs[:12]) + (f" and {len(runs) - 12} more" if len(runs) > 12 else "")


def _write_left_out(path, left, title, common):
    """Everything taken out of the book itself, in one file – so nothing is ever silently lost."""
    blocks, last = [], None
    for what, text in left:
        if what != last:
            blocks.append(f"# {what[:1].upper() + what[1:]}")
            last = what
        blocks.append(show_pages(text.strip()))
    body = "\n\n".join(blocks)
    path.write_text("---\n" + "\n".join(common) + f"\nwords: {_count(body)}\ntags: [study-left-out]\n---\n\n"
                    f"> Not part of **{title}** itself: cover, copyright, contents page, index and the like. AI tools can "
                    "skip this file; it's kept so you can check that nothing important was taken out.\n\n" + body + "\n", encoding="utf-8")
    return sum(_count(t) for _, t in left)


def make(md, title, author, out_dir, source="", lang="en", outline=None, parts=None, target=0, pdf=None, raw=None,
         tidy=False, left=None, topics=None):
    """Write the book as parts › chapters › sections. Returns (folder, [files], summary).
    target: about this many words in each small file; 0 = Auto (one topic per file).
    raw: the text as read, before clean-up – used to spot PDF pages whose text wasn't read.
    topics: (names of the book's own topics that are headings in md now, [(topic, page)] that weren't found in the text).
    tidy: keep cover, copyright, index … chapters apart; left: [(what, text)] that the clean-up already took out."""
    out_dir, title = Path(out_dir), (title or "Untitled").strip()
    target = max(300, int(target)) if target else 0
    stamp = time.strftime("%Y-%m-%d")
    common = [f"book: {_yaml(title)}"] + ([f"author: {_yaml(author)}"] if author else []) + \
             [f"language: {'Telugu' if lang == 'te' else 'English'}"] + \
             ([f"source: {_yaml(source)}"] if source else []) + [f"made: {stamp}", "made_with: AK Book Works"]
    out_dir.mkdir(parents=True, exist_ok=True)
    name = _fn(title, "Book")
    making = out_dir / f".{name}.making"  # the book appears only when every file is written
    shutil.rmtree(making, ignore_errors=True)
    making.mkdir()

    unit = book_unit(md) if lang != "te" else None
    chapters, used_outline, apart = _chapters(md, outline, tidy)
    own_parts = list(dict.fromkeys(c[2] for c in chapters if c[2]))   # an ebook's parts, by name
    parts = [(p, n) for n, p in enumerate(own_parts)] if own_parts else sorted(parts or [], key=lambda p: p[1])
    width = max(2, len(str(len(chapters))))
    files, rows, words_out, biggest, last_page = [], [], 0, 0, None
    older = None
    names, lost_topics = (set(topics[0]), list(topics[1])) if topics else (set(), [])
    try:
        plan = []   # first decide every cut, so that each small file can say what stands out in it
        for ci, (ch_title, body, own_part) in enumerate(chapters, 1):
            ch_title = ch_title or ("Opening pages" if ci == 1 else f"Part {ci}")
            page, end = _first_page(body), max(map(int, PAGE.findall(body)), default=None)
            page = dict(outline or []).get(ch_title) or page   # where the chapter itself starts (not its cover page)
            part = next((p for p in parts if p[0] == own_part), None) if own_part else None
            if parts and page and not own_parts:
                part = next((p for p in reversed(parts) if p[1] <= page), None)
                if part is None and end and end >= parts[0][1]:
                    part = parts[0]   # front pages joined to the first chapter: it still belongs to the first part
            mine = sum(norm(m.group(2)) in names for ln in body.split("\n") if (m := _HEAD.match(ln.strip()))) if names else 0
            plan.append((ci, ch_title, body, part, _group(_pieces(body, f"{part[0]} {ch_title}" if part else ch_title,
                                                                 names if mine >= 3 else None), target, unit, lang)))
        about = iter(keywords([g[1] for c in plan for g in c[4]]))
        map_rows = []
        for ci, ch_title, body, part, groups in plan:
            pi = parts.index(part) + 1 if part else 0
            base = making / f"{pi:02d} - {_fn(part[0], f'Part {pi}')}" if part else making
            ch_dir = base / f"{ci:0{width}d} - {_fn(ch_title, f'Chapter {ci}')}"
            ch_dir.mkdir(parents=True, exist_ok=True)
            up = "../../" if part else "../"
            crumbs = f"📚 {_link(title, up + CONTENTS)}" + (f" › {part[0]}" if part else "")
            index_name = f"00 - {_fn(ch_title, 'Chapter')}.md"
            sw = max(2, len(str(len(groups))))
            ch_rows, ch_before = [], last_page
            for si, (sec, text, found, inside, suffix) in enumerate(groups, 1):
                sec = sec or (ch_title if si == 1 or suffix else f"{ch_title} (continued)")
                pages, last_page = _page_range(text, last_page)
                number = f"{ci:0{width}d}.{si:0{sw}d}"
                fname = f"{number} - {_fn(sec, f'Section {si}')}" + \
                    (f" - part {suffix.split()[1]}" if suffix else "") + ".md"
                body_text = re.sub(r"</?mark>", "", text.strip())
                w = _count(body_text)
                words_out += w
                topic_list, stands_out = [t for t in inside if norm(t) != norm(sec)], next(about)
                span = [int(x) for x in re.findall(r"\d+", pages)]
                topic_list += [t for t, p in lost_topics if span and span[0] <= p <= span[-1] and norm(t) != norm(sec)]
                if len(topic_list) < 2:
                    topic_list += stands_out
                meta = common + ([f"part: {_yaml(part[0])}"] if part else []) + \
                    [f"chapter: {ci}", f"chapter_title: {_yaml(ch_title)}", f"section: \"{ci}.{si}\"",
                     f"title: {_yaml(sec + suffix)}"] + ([f"pages: {_yaml(pages)}"] if pages else []) + [f"words: {w}"] + \
                    ([f"aliases: [{', '.join(_yaml(a) for a in dict.fromkeys(found))}]"] if found else []) + \
                    ([f"contains: [{', '.join(_yaml(t) for t in inside[:40])}]"] if len(inside) > 1 else []) + \
                    ([f"about: [{', '.join(_yaml(t) for t in stands_out)}]"] if stands_out else []) + \
                    ["tags: [study-section]"]
                first = next((ln.strip() for ln in body_text.split("\n") if ln.strip() and not PAGE.fullmatch(ln.strip())), "")
                if not _HEAD.match(first):
                    body_text = f"## {sec}{suffix}\n\n" + body_text
                out = ("---\n" + "\n".join(meta) + "\n---\n\n" +
                       f"> {crumbs} › {_link(ch_title, index_name)}" + (f" · pages {pages}" if pages else "") +
                       "\n\n" + show_pages(body_text) + "\n")
                (ch_dir / fname).write_text(out, encoding="utf-8")
                biggest = max(biggest, len(out))
                files.append(ch_dir / fname)
                ch_rows.append((fname, sec + suffix, pages, w, number, topic_list))
            ch_pages, _ = _page_range(body, ch_before)
            ch_words = sum(r[3] for r in ch_rows)
            index = ["---"] + common + ([f"part: {_yaml(part[0])}"] if part else []) + \
                [f"chapter: {ci}", f"chapter_title: {_yaml(ch_title)}", f"sections: {len(ch_rows)}", f"words: {ch_words}",
                 "tags: [study-chapter]", "---", "", f"> {crumbs}", "", f"# {ch_title}", "",
                 "| # | Section | Pages | Words | Topics inside |", "|---|---|---|---|---|"]
            index += [f"| {ci}.{k} | {_link(t, f)} | {p} | {w:,} | {_cell(tops)} |"
                      for k, (f, t, p, w, _, tops) in enumerate(ch_rows, 1)]
            (ch_dir / index_name).write_text("\n".join(index) + "\n", encoding="utf-8")
            files.append(ch_dir / index_name)
            rel = str((ch_dir / index_name).relative_to(making))
            rows.append((part[0] if part else "", ci, ch_title, rel, len(ch_rows), ch_pages, ch_words))
            map_rows.append((ci, ch_title, part[0] if part else "", rel, [(r[4], r[1], r[5]) for r in ch_rows]))
        (making / INDEX).write_text(index_text(title, author, map_rows), encoding="utf-8")

        words_in = _count(md)
        lost = words_in - words_out - sum(_count(b) for _, b in apart)
        left = list(left or []) + [("pages that aren't the book itself", f"## {t}\n\n{b.strip()}") for t, b in apart]
        left_words = _write_left_out(making / LEFT_OUT, left, title, common) if left else 0
        check = (f"✅ **Nothing missed:** every word the app read from the book's chapters ({words_out:,}) is in these files."
                 if abs(lost) <= max(3, words_in // 1000)
                 else f"⚠️ **Check:** the book gave {words_in:,} words but the files have {words_in - lost:,}.")
        if left_words:
            check += (f"  \n🧹 {left_words:,} words that aren't the book itself (copyright, contents page, index …) are kept "
                      f"apart in {_link('Left out', LEFT_OUT)}.")
        empty, blank = _empty_pages(raw or md, pdf)
        thin = _thin_pages(pdf, raw or md) if pdf and lang != "te" else []
        if empty:
            check += (f"  \n📷 **{len(empty)} page{'s' * (len(empty) != 1)} without text** (pictures, or pages that couldn't be read) – "
                      f"worth a look: {_pages_text(empty)}.")
        if blank:
            check += f"  \n📄 Blank pages in the book (nothing is missing there): page {_pages_text(blank)}."
        if thin:
            check += f"  \n🔎 Pages where the PDF has more text than was read – worth a look: {_pages_text(thin)}."
        n_sec = sum(r[4] for r in rows)
        big = max((r[6] for r in rows), default=0)
        lines = ["---"] + common + [f"chapters: {len(rows)}", f"sections: {n_sec}", f"words: {sum(r[6] for r in rows)}",
                                    "tags: [study-book]", "---", "", f"# {title}", ""]
        if author:
            lines += [f"*by {author}*", ""]
        lines += [f"**{len(rows)} chapter{'s' * (len(rows) != 1)} · {n_sec} small file{'s' * (n_sec != 1)} · {sum(r[6] for r in rows):,} words** – the biggest "
                  f"file {tokens_note(biggest)}." + (f" Numbered headings are treated as {unit.lower()}s, so you can "
                                                     f"search for “{UNITS[unit].format(n='12')}”." if unit else ""),
                  "", f"🧭 **Looking for something?** {_link('Where is what', INDEX)} lists every topic and the file it is in "
                  f"({tokens_note(len((making / INDEX).read_text(encoding='utf-8')))}) – give this one to an AI first.",
                  "", check, ""]
        last_part, header = object(), ["| # | Chapter | Files | Pages | Words | |", "|---|---|---|---|---|---|"]
        for p, ci, t, rel, n, pages, w in rows:
            if p != last_part:
                lines += ([f"## {p or 'Before the first part'}", ""] if parts else []) + header
                last_part = p
            bar = "▰" * max(1, round(8 * w / big)) if big else ""
            lines.append(f"| {ci} | {_link(t, rel)} | {n} | {pages} | {w:,} | {bar} |")
            if parts and (len(rows) == ci or rows[ci][0] != p):
                lines.append("")
        lines += ["", TIPS]
        (making / CONTENTS).write_text("\n".join(lines) + "\n", encoding="utf-8")
        folder = out_dir / name
        if folder.exists() and _same_source(folder, source):  # a new edition: keep the old one aside, never delete it
            older = _unique(out_dir / OLDER / f"{name} – {time.strftime('%Y-%m-%d %H.%M')}")
            older.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(folder), str(older))
        folder = _unique(folder)
        making.rename(folder)
    except BaseException:
        shutil.rmtree(making, ignore_errors=True)
        raise
    files = [folder / CONTENTS, folder / INDEX] + [folder / f.relative_to(making) for f in files]
    update_home(out_dir)
    msg = (f"📑 Saved **{folder.name}** as study sections: {len(rows)} chapter{'s' * (len(rows) != 1)} in {n_sec} small file{'s' * (n_sec != 1)} "
           f"({words_out:,} words){' – chapters from the book’s own contents' if used_outline else ''}. "
           + ("" if target else "Auto size: one topic in each file. ") +
           f"The biggest file {tokens_note(biggest)}. *Where is what* lists every topic for your AI." +
           (f" ⚠️ {len(empty)} page{'s' * (len(empty) != 1)} without text – see the contents file." if empty else "") + (" The older copy was moved to *Older versions*." if older else ""))
    return folder, files, msg


def update_home(vault):
    """A home note listing every book in the folder, newest first (for Obsidian)."""
    vault, rows = Path(vault), []
    try:
        books = [p for p in vault.iterdir() if p.is_dir() and not p.name.startswith(".") and (p / CONTENTS).exists()]
    except OSError:
        return
    for b in sorted(books, key=lambda p: (p / CONTENTS).stat().st_mtime, reverse=True):
        head = (b / CONTENTS).read_text(encoding="utf-8", errors="replace")[:1500]
        get = lambda k: (re.search(rf"^{k}: \"?(.*?)\"?$", head, re.M) or [None, ""])[1]  # noqa: E731
        words = get("words")
        rows.append(f"| {_link(get('book') or b.name, f'{b.name}/{CONTENTS}')} | {get('author')} | {get('chapters')} | "
                    f"{get('sections') or '–'} | {int(words):,} | {get('made')} |" if words.isdigit() else
                    f"| {_link(get('book') or b.name, f'{b.name}/{CONTENTS}')} | {get('author')} | {get('chapters')} | – | – | {get('made')} |")
    text = ["---", "tags: [study-home]", "---", "", "# 📚 My books", "",
            f"{len(rows)} book{'s' if len(rows) != 1 else ''}, newest first – open a book's contents to find a chapter or "
            "section. Made by AK Book Works.", "",
            "| Book | Author | Chapters | Files | Words | Made |", "|---|---|---|---|---|---|"] + rows
    try:
        (vault / HOME_NOTE).write_text("\n".join(text) + "\n", encoding="utf-8")
    except OSError:
        pass
