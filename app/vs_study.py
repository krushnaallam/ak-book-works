"""Study Markdown packs: one tidy file per chapter + a contents file, ready for AI study tools and Obsidian."""
import re
import time
from pathlib import Path
from urllib.parse import quote

from vs_convert import show_pages, tokens_note
from vs_readers import marked_chapters, split_by_outline, split_chapters

PAGE = re.compile(r"<!-- page (\d+) -->")


def _words(s):
    return len(re.findall(r"\S+", re.sub(r"<!--.*?-->", "", s)))


def _fname(s, fallback):
    import unicodedata
    keep = "".join(c for c in (s or "") if unicodedata.category(c)[0] in "LMN" or c in " -_(),")
    name = re.sub(r"\s+", " ", keep).strip()
    if len(name) > 70:   # stop at a whole word
        name = name[:70].rsplit(" ", 1)[0] if " " in name[40:70] else name[:70]
    return name.strip(" -,(") or fallback


def _yaml(v):
    v = str(v).replace('"', "'")
    return f'"{v}"'


def _page_range(body, before_page):
    nums = [int(n) for n in PAGE.findall(body)]
    first = before_page if before_page and (not nums or not body.lstrip().startswith("<!--")) else (nums[0] if nums else None)
    last = nums[-1] if nums else first
    if first is None:
        return "", last
    return (str(first) if first == last or last is None else f"{first}–{last}"), last


def _split_long(body, max_words):
    """Cut a long chapter into parts, at a sub-heading when one is near, otherwise at a paragraph break."""
    if not max_words or _words(body) <= max_words:
        return [body]
    paras = re.split(r"\n\s*\n", body)
    parts, cur, n = [], [], 0
    for para in paras:
        w = _words(para)
        heading = bool(re.match(r"(#{1,4}|•)\s", para.strip()))
        if cur and (n + w > max_words or (heading and n > max_words * 0.6)):
            parts.append("\n\n".join(cur))
            cur, n = [], 0
        cur.append(para)
        n += w
    if cur:
        if parts and n < max_words * 0.15:   # don't leave a tiny last part
            parts[-1] += "\n\n" + "\n\n".join(cur)
        else:
            parts.append("\n\n".join(cur))
    return parts


def _preview(body, words=18):
    """The first sentence or so of a chapter, for the contents table."""
    for para in re.split(r"\n\s*\n", PAGE.sub("", body)):
        t = para.strip()
        if not t or t.startswith(("#", "|", "!", "<", "```", "- ", "* ", ">")) or len(t.split()) < 6:
            continue
        t = re.sub(r"\s+", " ", re.sub(r"[*_`\[\]]", "", t))
        ws = t.split()
        return " ".join(ws[:words]) + ("…" if len(ws) > words else "")
    return ""


CLAUDE_TIPS = """## Studying this book with Claude

Give Claude **this file first** – it's small, so Claude sees the whole book's shape for very few tokens.
Then add **one chapter file at a time** and ask, for example:

- *Explain this chapter in simple words, with an everyday example.*
- *Give me the 5 key ideas from this chapter.*
- *Quiz me on this chapter – ask one question at a time.*
- *Which chapter should I read for …?* (ask with just this contents file)

Each chapter file starts with a small header saying the book, chapter and pages, so Claude always knows where it is.
"""


def make_pack(md, title, author, out_dir, source="", by_chapter=True, max_words=0, lang="en", outline=None,
              layout="chapters", parts=None, section_words=0, pdf=None, raw=None, tidy=False, left=None, topics=None):
    """Write the pack. Returns (folder, [files], summary_text). layout "sections": parts › chapters › small sections."""
    if layout == "sections":
        import vs_sections
        return vs_sections.make(md, title, author, out_dir, source, lang, outline, parts, section_words, pdf, raw, tidy, left,
                                topics)
    from vs_engine import unique
    out_dir = Path(out_dir)
    title = (title or "Untitled").strip()
    stamp = time.strftime("%Y-%m-%d")
    common = [f"book: {_yaml(title)}"] + ([f"author: {_yaml(author)}"] if author else []) + \
             [f"language: {'Telugu' if lang == 'te' else 'English'}"] + \
             ([f"source: {_yaml(source)}"] if source else []) + [f"made: {stamp}", "made_with: AK Book Works"]

    if by_chapter and _words(md) <= min(max_words or 6000, 1500):
        one = split_chapters(md, min_words=60)
        if len(one) == 1:   # a short document: one tidy file is better than a folder
            by_chapter = False
    if not by_chapter:
        path = unique(out_dir / f"{_fname(title, 'Book')}.md")
        out_dir.mkdir(parents=True, exist_ok=True)
        head = "---\n" + "\n".join(common + [f"words: {_words(md)}"]) + "\n---\n\n"
        full = head + f"# {title}\n\n" + show_pages(md.strip()) + "\n"
        path.write_text(full, encoding="utf-8")
        return path.parent, [path], f"📝 Saved **{path.name}** ({_words(md):,} words, {tokens_note(full)})."

    folder = unique(out_dir / _fname(title, "Book"))
    folder.mkdir(parents=True)
    own = marked_chapters(md)   # an ebook's own parts and chapters
    chapters, used_outline = own or None, bool(own)
    if not own and outline and PAGE.search(md):
        chapters = split_by_outline(md, outline, min_words=60)   # the book's own chapter list (PDF bookmarks)
        used_outline = len(chapters) >= 2
        chapters = chapters if used_outline else None
    chapters = chapters or split_chapters(md, min_words=60)
    left = list(left or [])
    if tidy:
        from vs_sections import _apart
        chapters, apart = _apart(chapters)
        left += [("pages that aren't the book itself", f"## {t}\n\n{b.strip()}") for t, b in apart]
    part_of = {i: c[2] for i, c in enumerate(chapters, 1) if len(c) > 2 and c[2]}
    chapters = [c[:2] for c in chapters]
    files, rows, last_page, texts = [], [], None, []
    biggest = all_chars = 0
    front = re.compile(r"(?i)^(front cover|cover|title page|half title|copyright|contents|brief contents|table of contents|"
                       r"about the authors?|acknowledg|dedication|also by|praise|epigraph|opening pages|abbreviations)")
    lead = 0
    while lead < len(chapters) - 1 and chapters[lead][0] and front.match(chapters[lead][0]):
        lead += 1
    if lead >= 2:  # cover, copyright, contents … -> one "Opening pages" file
        part_of = {i - lead + 1: p for i, p in part_of.items() if i > lead}
        chapters = [("Opening pages", "\n\n".join(b for _, b in chapters[:lead]))] + list(chapters[lead:])
    whole = len(chapters) == 1 and not chapters[0][0]   # no chapters found: cut by size, name parts by their first section
    if whole:
        chapters = [(None, b) for b in _split_long(chapters[0][1], max_words or 6000)]
    for i, (ch_title, body) in enumerate(chapters, 1):
        last_page_before = last_page
        pages, last_page_new = _page_range(body, last_page)
        last_page = last_page_new or last_page
        if ch_title is None:
            first = next((m.group(1) for m in re.finditer(r"^(?:•\s*|#{1,3}\s+)([A-Z][^\n]{2,69})$", body, flags=re.M)
                          if not re.search(r"[=(){}\[\]:\"<>;]|\b(import|def|return|print)\b", m.group(1))), "")
            first = re.sub(r"(\s+[•·*■]|\s+[a-z])+\s*$", "", first.strip())   # scanning leftovers at the end
            if i == 1 and (not first or first.isupper()):
                first = "Opening pages"
            ch_title = f"Part {i}" + (f" – {first}" if first else "")
        parts = [body] if whole else _split_long(body, max_words)
        part_last = None
        for k, part in enumerate(parts, 1):
            suffix = f" (part {k} of {len(parts)})" if len(parts) > 1 else ""
            if len(parts) > 1:  # each part gets its own pages
                pages, part_last = _page_range(part, part_last if k > 1 else last_page_before)
            letter = chr(96 + k) if len(parts) > 1 else ""
            name = f"{i:02d}{letter} - {_fname(ch_title, f'Part {i}')}.md"
            meta = common + ([f"part: {_yaml(part_of[i])}"] if part_of.get(i) else []) + [f"chapter: {i}", f"chapter_title: {_yaml(ch_title + suffix)}"] + \
                ([f"pages: {_yaml(pages)}"] if pages else []) + [f"words: {_words(part)}"]
            text = re.sub(r"</?mark>", "", part.strip())
            text = re.sub(r"^#.*$", lambda h: re.sub(r"\b((?:[A-Z] ){3,}[A-Z])\b",       # "C H A P T E R" in headings
                                                     lambda m: m.group(1).replace(" ", ""), h.group(0)), text, flags=re.M)
            lines_ = text.split("\n")
            first = next((n for n, l in enumerate(lines_) if l.strip() and not PAGE.fullmatch(l.strip())), None)
            if first is not None and lines_[first].strip() == ch_title.strip() and k == 1:
                lines_[first] = f"# {ch_title}"   # a plain "Chapter 3" line becomes a real heading
                text = "\n".join(lines_)
            if not re.search(r"^#{1,2}\s", text, flags=re.M):
                text = f"# {ch_title}{suffix}\n\n" + text
            elif suffix:
                text = re.sub(r"^(#{1,2}\s.+)$", lambda m: m.group(1) + suffix, text, count=1, flags=re.M)
            body_out = "---\n" + "\n".join(meta) + "\n---\n\n" + show_pages(text) + "\n"
            (folder / name).write_text(body_out, encoding="utf-8")
            biggest = max(biggest, len(body_out))
            all_chars += len(body_out)
            files.append(folder / name)
            rows.append((name, ch_title + suffix, pages, _words(part), _preview(part)))
            texts.append((i, part_of.get(i, ""), ch_title + suffix, name, text))

    total = sum(r[3] for r in rows)
    lines = ["---"] + common + [f"chapters: {len(chapters)}", f"words: {total}", "---", "", f"# {title}", ""]
    if author:
        lines += [f"*by {author}*", ""]
    lines += [f"🧭 **Looking for something?** [Where is what]({quote('00 - Where is what.md')}) lists the topics inside each file.", ""]
    lines += ["| # | Chapter | Pages | Words | Starts with |", "|---|---|---|---|---|"]
    for name, t, pages, w, pv in rows:
        lines.append(f"| {name[:3].strip(' -')} | [{t.replace('|', '/')}]({quote(name)}) | {pages} | {w:,} | {pv.replace('|', '/')} |")
    if left:
        from vs_sections import LEFT_OUT, _write_left_out
        apart_words = _write_left_out(folder / LEFT_OUT, left, title, common)
        lines += ["", f"🧹 {apart_words:,} words that aren't the book itself (copyright, contents page, index …) are kept apart in "
                      f"[Left out]({quote(LEFT_OUT)})."]
    lines += ["", f"**Total:** {total:,} words in {len(rows)} file(s)" + (f", none longer than about {max_words:,} words." if max_words else "."),
              "", CLAUDE_TIPS]
    from vs_index import INDEX
    (folder / INDEX).write_text(_chapter_index(title, author, texts), encoding="utf-8")
    files.insert(0, folder / INDEX)
    (folder / "00 - Contents.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    files.insert(0, folder / "00 - Contents.md")
    msg = (f"📚 Saved a study pack **{folder.name}**: {len(rows)} chapter file(s) + a contents file ({total:,} words)"
           + (" – chapters taken from the book's own chapter list." if used_outline else ".")
           + f" Whole book {tokens_note(all_chars)}; the biggest file {tokens_note(biggest)}.")
    return folder, files, msg


def _chapter_index(title, author, texts):
    """"Where is what" for a pack of chapter files. texts: [(chapter, part, name, file, text)]"""
    from vs_index import index_text, keywords, norm
    out = []
    for (i, part, name, file, text), words in zip(texts, keywords([t[4] for t in texts])):
        inside = list(dict.fromkeys(re.sub(r"[*_`#]", "", h).strip() for h in re.findall(r"^#{1,4}\s+(\S.*)$", text, flags=re.M)))
        inside = [h for h in inside if 3 < len(h) < 120 and norm(h) not in norm(name)]
        number = re.match(r"\d+[a-z]*", file).group(0)
        out.append((i, name, part, file, [(number, name, inside if len(inside) > 1 else inside + words)]))
    return index_text(title, author, out, "file")


def save_book(path, md, title, author, out_dir, source, lang, settings, layout=None):
    """The whole last step, the same for every way of converting (screen, list, auto folder, AI connection): clean-up,
    the book's own chapter list, and the files. -> (folder, [files], message, cleaned text, clean-up report or None)."""
    from vs_index import chapter_pages, mark_topics, printed_contents, quiet_page_tops
    from vs_readers import _bookmarks, marked_chapters
    layout = layout or settings.get("md_layout") or "sections"
    tidy, rep, left, raw, found = bool(settings.get("md_clean", True)), None, [], md, None
    chapters, parts, topics = _bookmarks(path)
    if layout != "single" and len(chapters) < 2 and lang != "te" and PAGE.search(md) and not marked_chapters(md):
        # no bookmarks: the book's own contents page – or the "CHAPTER IV" lines on its pages, when they tell more (a poor scan)
        listed, printed = printed_contents(md) or ([], [], topics), chapter_pages(md)
        if len(printed) > 1.5 * len(listed[0]):
            chapters, parts, topics, md = printed, [], listed[2], quiet_page_tops(md)
        else:
            chapters, parts, topics = listed
    if topics and layout != "single":
        md, names, lost = mark_topics(md, topics, chapters)
        found = (names, lost)
    if tidy:
        import vs_clean
        chosen = settings.get("clean_study")
        md, rep, _ = vs_clean.clean(md, "study", chosen, left=left)
        tidy = chosen is None or bool({"front", "back"} & set(chosen))
    folder, files, msg = make_pack(md, title, author, out_dir, source, by_chapter=layout != "single",
                                   max_words=int(settings.get("md_max_words") or 0), lang=lang, outline=chapters,
                                   layout=layout, parts=parts if layout == "sections" else None,
                                   section_words=0 if settings.get("md_section_auto", True) else int(settings.get("md_section_words") or 1500),
                                   pdf=path if str(path).lower().endswith(".pdf") else None, raw=raw, tidy=tidy, left=left, topics=found)
    return folder, files, msg, md, rep
