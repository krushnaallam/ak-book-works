"""Study Markdown packs: one tidy file per chapter + a contents file, ready for AI study tools and Obsidian."""
import re
import time
from pathlib import Path
from urllib.parse import quote

from vs_convert import show_pages, tokens_note
from vs_readers import split_by_outline, split_chapters

PAGE = re.compile(r"<!-- page (\d+) -->")


def _words(s):
    return len(re.findall(r"\S+", PAGE.sub("", s)))


def _fname(s, fallback):
    import unicodedata
    keep = "".join(c for c in (s or "") if unicodedata.category(c)[0] in "LMN" or c in " -_(),")
    return re.sub(r"\s+", " ", keep).strip()[:70] or fallback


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
              layout="chapters", parts=None, section_words=1500, pdf=None, raw=None):
    """Write the pack. Returns (folder, [files], summary_text). layout "sections": parts › chapters › small sections."""
    if layout == "sections":
        import vs_sections
        return vs_sections.make(md, title, author, out_dir, source, lang, outline, parts, section_words, pdf, raw)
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
    chapters, used_outline = None, False
    if outline and PAGE.search(md):
        chapters = split_by_outline(md, outline, min_words=60)   # the book's own chapter list (PDF bookmarks)
        used_outline = len(chapters) >= 2
        chapters = chapters if used_outline else None
    chapters = chapters or split_chapters(md, min_words=60)
    files, rows, last_page = [], [], None
    biggest = all_chars = 0
    front = re.compile(r"(?i)^(front cover|cover|title page|half title|copyright|contents|brief contents|table of contents|"
                       r"about the authors?|acknowledg|dedication|also by|praise|epigraph|opening pages|abbreviations)")
    lead = 0
    while lead < len(chapters) - 1 and chapters[lead][0] and front.match(chapters[lead][0]):
        lead += 1
    if lead >= 2:  # cover, copyright, contents … -> one "Opening pages" file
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
            meta = common + [f"chapter: {i}", f"chapter_title: {_yaml(ch_title + suffix)}"] + \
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

    total = sum(r[3] for r in rows)
    lines = ["---"] + common + [f"chapters: {len(chapters)}", f"words: {total}", "---", "", f"# {title}", ""]
    if author:
        lines += [f"*by {author}*", ""]
    lines += ["| # | Chapter | Pages | Words | Starts with |", "|---|---|---|---|---|"]
    for name, t, pages, w, pv in rows:
        lines.append(f"| {name[:3].strip(' -')} | [{t.replace('|', '/')}]({quote(name)}) | {pages} | {w:,} | {pv.replace('|', '/')} |")
    lines += ["", f"**Total:** {total:,} words in {len(rows)} file(s)" + (f", none longer than about {max_words:,} words." if max_words else "."),
              "", CLAUDE_TIPS]
    (folder / "00 - Contents.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    files.insert(0, folder / "00 - Contents.md")
    msg = (f"📚 Saved a study pack **{folder.name}**: {len(rows)} chapter file(s) + a contents file ({total:,} words)"
           + (" – chapters taken from the book's own chapter list." if used_outline else ".")
           + f" Whole book {tokens_note(all_chars)}; the biggest file {tokens_note(biggest)}.")
    return folder, files, msg
