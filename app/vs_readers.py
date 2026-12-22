"""Turn any supported file into Markdown text (with # chapter headings where we can find them)."""
import re
import unicodedata
import subprocess
from pathlib import Path

TEXT_TYPES = {".txt", ".md", ".markdown"}
DOC_TYPES = {".docx", ".doc", ".rtf", ".odt", ".html", ".htm"}
IMAGE_TYPES = {".png", ".jpg", ".jpeg", ".heic", ".tif", ".tiff"}
DATA_TYPES = {".pptx", ".xlsx", ".xls", ".csv", ".json", ".xml"}   # read with MarkItDown (new in 1.3)
BOOK_TYPES = sorted(TEXT_TYPES | DOC_TYPES | DATA_TYPES | {".epub", ".pdf"})
PDF_ENGINE = {"name": "standard"}  # "standard" (fast) or "docling" (best layout) – set from Settings
SCAN_MSG = "Scanned PDF – needs OCR"
ALL_TYPES = sorted(set(BOOK_TYPES) | IMAGE_TYPES)

SCAN_MODES = {
    "Auto – scan picture pages, old-font Telugu pages and poorly scanned Telugu books": "auto",
    "Always scan every page (best for old or messy PDFs)": "always",
    "Never scan (text only, fastest)": "never",
}

_TE = re.compile(r"[ఀ-౿]")
_EN = re.compile(r"[A-Za-z]")


def detect_lang(text):
    sample = text[:30000]
    te, en = len(_TE.findall(sample)), len(_EN.findall(sample))
    return "te" if te > 20 and te >= en else "en"


def _noop(frac, desc=""):
    pass


# ------------------------------------------------------------------ OCR
def tidy(text):
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)
    text = re.sub(r"(?<!\n)\n(?!\n)", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return re.sub(r"[ \t]+", " ", text).strip()


def ocr_image(img):
    """Read English text from a picture with Apple's built-in scanner."""
    return _apple_ocr(img)[0]


def _apple_ocr(img):
    """-> (text, average confidence 0..1)."""
    from ocrmac import ocrmac
    lines = ocrmac.OCR(img, recognition_level="accurate", language_preference=["en-US"]).recognize()
    if not lines:
        return "", 0.0
    conf = sum(l[1] for l in lines) / len(lines)
    lines = sorted(lines, key=lambda l: (-round(l[2][1] + l[2][3], 2), l[2][0]))
    heights = sorted(l[2][3] for l in lines)
    line_h = heights[len(heights) // 2] or 0.01
    out, prev_bottom = [], None
    for text, _c, (x, y, w, h) in lines:
        text = text.strip()
        if not text or re.fullmatch(r"[\divxlcIVXLC\-–— ]{1,6}", text):
            continue
        if prev_bottom is not None and prev_bottom - (y + h) > 0.9 * line_h:
            out.append("")
        if h > 1.6 * line_h and len(text) < 80:  # much bigger letters = a heading
            out += ["", f"# {text}", ""]
        else:
            out.append(text)
        prev_bottom = y
    return tidy("\n".join(out)), conf


def smart_ocr(img, lang="auto", old_font=False):
    """Read a page picture with the right scanner.
    English -> Apple's scanner (fast). Telugu or old-font pages -> IndicOCR (slower, needs the model).
    Not sure -> try Apple first; if it isn't confident, try IndicOCR.
    Returns (markdown, which) where which is "en", "te" or None (couldn't read)."""
    import vs_ocr_te as TE
    if lang == "te" or old_font:
        return (TE.ocr_image(img), "te") if TE.available() else ("", None)
    text, conf = _apple_ocr(img)
    if lang == "en" or not TE.available():
        return text, "en"
    if conf >= 0.6 and len(text) >= 40 and detect_lang(text) == "en":
        return text, "en"
    te_text = TE.ocr_image(img)
    if len(_TE.findall(te_text)) > 20 or len(te_text) > len(text):
        return te_text, "te"
    return text, "en"


def open_image(path):
    from PIL import Image
    try:
        import pillow_heif
        pillow_heif.register_heif_opener()
    except Exception:
        pass
    return Image.open(path).convert("RGB")


# --------------------------------------------------------------- formats
def html_to_md(html):
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    for bad in soup(["script", "style", "head"]):
        bad.decompose()
    out = []
    for el in soup.find_all(["h1", "h2", "h3", "h4", "p", "li", "blockquote", "pre", "tr"]):
        if el.name in ("li", "blockquote") and el.find(["p", "li"]):
            continue
        if el.name == "p" and el.find_parent(["li", "blockquote", "tr"]):
            continue
        txt = el.get_text(" ", strip=True)
        if not txt:
            continue
        if el.name in ("h1", "h2"):
            out.append(f"# {txt}")
        elif el.name in ("h3", "h4"):
            out.append(f"## {txt}")
        elif el.name == "li":
            out.append(f"- {txt}")
        elif el.name == "blockquote":
            out.append(f"> {txt}")
        elif el.name == "tr":
            cells = [c.get_text(" ", strip=True) for c in el.find_all(["td", "th"])]
            out.append("| " + " | ".join(cells) + " |")
        else:
            out.append(txt)
    if not out:
        return soup.get_text("\n").strip()
    return "\n\n".join(out)


def read_txt(path):
    raw = Path(path).read_bytes()
    for enc in ("utf-8-sig", "utf-16", "latin-1"):
        try:
            text = raw.decode(enc)
            if Path(path).suffix.lower() in (".md", ".markdown"):
                from vs_convert import hide_pages
                text = hide_pages(text)
            return text
        except UnicodeDecodeError:
            pass
    return ""


def read_doc(path):
    """Word, RTF, OpenDocument and web pages – via macOS's built-in converter."""
    if Path(path).suffix.lower() in (".html", ".htm"):
        return html_to_md(read_txt(path))
    r = subprocess.run(["textutil", "-convert", "html", "-encoding", "UTF-8", "-stdout", str(path)], capture_output=True)
    if r.returncode != 0:
        raise ValueError("this document could not be opened")
    return html_to_md(r.stdout.decode("utf-8", "replace"))


def read_office(path):
    """Word -> Docling; PowerPoint, Excel, CSV, JSON, XML, web pages -> MarkItDown; older formats
    (.doc, .rtf, .odt) -> macOS's own converter. Falls back to the next reader if one fails."""
    import vs_convert as X
    ext = Path(path).suffix.lower()
    tries = []
    if ext in X.DOCLING_TYPES:
        tries += [X.docling_md, X.markitdown]
    elif ext in X.MID_TYPES:
        tries += [X.markitdown]
    if ext in DOC_TYPES:
        tries += [read_doc]
    last = None
    for fn in tries:
        try:
            md = fn(path)
            if md and md.strip():
                return md
        except Exception as e:
            last = e
    if last:
        raise ValueError(X.nice_error(path, last)) from None
    return ""


def read_epub(path):
    import ebooklib
    from ebooklib import epub
    book = epub.read_epub(str(path))
    parts = []
    for item_id, _ in book.spine:
        item = book.get_item_with_id(item_id)
        if item is not None and item.get_type() == ebooklib.ITEM_DOCUMENT:
            parts.append(html_to_md(item.get_content().decode("utf-8", "replace")))
    return "\n\n".join(p for p in parts if p.strip())


def read_pdf(path, progress=_noop, scan_mode="auto", lang="auto", _finish=True):
    import pymupdf
    import pymupdf4llm
    from PIL import Image
    import vs_ocr_te as TE
    try:
        doc = pymupdf.open(str(path))
        n = len(doc)
        if n == 0:
            raise ValueError("no pages")
        if doc.needs_pass:
            raise ValueError("password")
    except Exception as e:
        from vs_convert import nice_error
        raise ValueError(nice_error(path, e)) from None
    raw = [p.get_text() for p in doc]
    has_text = [len(t.strip()) >= 25 for t in raw]
    is_scan = sum(has_text) <= max(0, n * 0.1)   # (almost) no text on any page: a scanned book
    if is_scan and scan_mode == "never":
        from vs_convert import marker_available
        extra = (" Marker is installed on this Mac – you can also run it on this file." if marker_available() else "")
        raise ValueError(f"{SCAN_MSG}. Its pages are pictures with no text, so nothing was saved. "
                         f"Turn scanning back on (Scan mode: Auto) to read it with the built-in scanner.{extra}")
    garbled = [has_text[i] and TE.looks_garbled(raw[i]) for i in range(n)]
    if lang == "auto":
        good = "".join(raw[i] for i in range(min(n, 20)) if has_text[i] and not garbled[i])
        lang = detect_lang(good) if good.strip() else ("te" if any(garbled) else "auto")
    # Scanned books from archives often carry someone else's invisible scanner text under the page pictures.
    # For Telugu that text is usually poor (wrong letters, page clutter), so the pages are read again.
    redo = scan_mode != "never" and lang == "te" and TE.available() and hidden_ocr_layer(doc, has_text)
    if scan_mode == "never":
        scan = []
    elif scan_mode == "always" or redo:
        scan = list(range(n))
    else:  # pictures, and pages whose text is an old broken font
        scan = [i for i in range(n) if not has_text[i] or garbled[i]]
    if redo:
        progress(0.0, "This book's hidden text was made by another scanner and is poor – "
                      "reading every page again with the Telugu scanner…")
    text_pages = [i for i in range(n) if i not in scan and has_text[i]]
    pages = {}
    if text_pages and PDF_ENGINE.get("name") == "docling":
        progress(0.02, f"Reading {len(text_pages)} page(s) with Docling (best layout – takes a little longer)…")
        try:
            from vs_convert import docling_pdf_pages
            pages.update({i: t for i, t in docling_pdf_pages(path, text_pages).items() if t.strip()})
        except Exception:
            pages.clear()  # fall back to the standard reader below
    missing = [i for i in text_pages if i not in pages]
    if missing:
        text_pages = missing
        progress(0.02, f"Reading the text of {len(text_pages)} page(s)…")
        chunks = pymupdf4llm.to_markdown(doc, pages=text_pages, page_chunks=True, show_progress=False,
                                         use_ocr=False, ignore_images=True, ignore_graphics=True)
        for c in chunks:
            pages[c["metadata"]["page_number"] - 1] = c["text"]
        respaced = _respace(doc, pages, raw, text_pages)
    else:
        respaced = 0
    scanned, unreadable, te_scanned, old_font, te_pages = 0, 0, 0, sum(garbled), set()
    for k, i in enumerate(scan):
        slow = " – Telugu pages take a little longer" if (lang == "te" or garbled[i]) else ""
        progress(k / max(len(scan), 1), f"Scanning page {i + 1} of {n} ({k + 1} of {len(scan)} to scan){slow}")
        pix = doc[i].get_pixmap(dpi=200)
        img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        text, which = smart_ocr(img, lang, old_font=garbled[i])
        if which is None:
            unreadable += 1
            continue
        if not (text or "").strip():  # a blank page – nothing to read, not counted as scanned
            continue
        pages[i] = text
        scanned += 1
        te_scanned += which == "te"
        if which == "te":
            te_pages.add(i + 1)
    # hidden page markers: AI tools and voices ignore them; clean-up and study notes use them
    md = "\n\n".join(f"<!-- page {i + 1} -->\n\n{pages[i]}" for i in sorted(pages) if pages[i].strip())
    md = re.sub(r"\*\*==>.*?<==\*\*", "", md)  # "picture omitted" notes
    if te_pages:  # old-print 'ra' sign read as a bracket – fixed with the next page in view
        md = TE.fix_brackets(md, te_pages)
    joined = 0
    if te_scanned and _finish:  # (when several files make one book, read_many finishes them together)
        md, joined = TE.finish_book(md)
    md = clean_md(md)
    if not re.sub(r"<!--.*?-->", "", md).strip():
        raise ValueError(f"{SCAN_MSG}. No readable text was found on any page, so nothing was saved.{_scanner_hint()}")
    return md, dict(pages=n, scan_pdf=is_scan, scanned=scanned, unreadable=unreadable, te_scanned=te_scanned,
                    old_font=old_font, hidden_redone=bool(redo), joined=joined, respaced=respaced, lang=detect_lang(md) if md else (lang if lang != "auto" else "en"))


def _respace(doc, pages, raw, idx):
    """Read again the pages whose words came out run together ("StatecannotSeekReference") or with much less text
    than the PDF has – the layout reader does this to some scanned tables. The simpler reader keeps the spaces.
    A page is only replaced when the new text is clearly fuller. Returns how many pages were fixed."""
    words = lambda t: len(re.sub(r"<!--.*?-->|<br>|\|", " ", t or "").split())  # noqa: E731
    bad = [i for i in idx if i in pages and words(raw[i]) >= 30 and words(pages[i]) < 0.6 * words(raw[i])]
    if not bad:
        return 0
    try:
        from pymupdf4llm.helpers import pymupdf_rag
        chunks = pymupdf_rag.to_markdown(doc, pages=bad, page_chunks=True, show_progress=False, ignore_images=True,
                                         ignore_graphics=True, table_strategy=None)
    except Exception:
        return 0
    if len(chunks) != len(bad):
        return 0
    fixed = 0
    for i, c in zip(bad, chunks):   # one chunk per page, in the order asked for
        out, inside = [], False
        for line in (c.get("text") or "").split("\n"):  # it puts spaced-out pages in a code block: take them out
            if line.strip().startswith("```"):
                inside = not inside
                continue
            out.append(line.strip() if inside else line)
        text = re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()
        if words(text) > 1.2 * words(pages[i]):
            pages[i] = text
            fixed += 1
    return fixed


def hidden_ocr_layer(doc, has_text, sample=15):
    """True when the PDF's text is invisible scanner text laid under page pictures (not real typed text)."""
    idx = [i for i in range(len(doc)) if has_text[i]][:sample]
    inv = tot = 0
    for i in idx:
        try:
            for s in doc[i].get_texttrace():
                k = len(s.get("chars", ()))
                tot += k
                inv += k * (s.get("type") == 3 or s.get("opacity", 1) == 0)
        except Exception:
            return False
    return tot > 0 and inv / tot >= 0.8


def clean_md(md):
    md = re.sub(r"[ \t]+\n", "\n", md)
    md = re.sub(r"\n{3,}", "\n\n", md)
    return md.strip()


def read_any(path, progress=_noop, scan_mode="auto", lang="auto", _finish=True):
    """Returns (markdown_text, info). info has pages, scanned, unreadable, lang."""
    p = Path(path)
    ext = p.suffix.lower()
    info = dict(pages=1, scanned=0, unreadable=0)
    if ext == ".pdf":
        md, info = read_pdf(p, progress, scan_mode, lang, _finish)
    elif ext in IMAGE_TYPES:
        progress(0.1, "Scanning the photo…")
        md, which = smart_ocr(open_image(p), lang)
        if which == "te" and _finish:  # (photos of a whole book are finished together in read_many)
            import vs_ocr_te as TE
            md = TE.finish_book(TE.fix_brackets(md))[0]
        if which is None:
            info["unreadable"] = 1
        else:
            info["scanned"] = 1
            info["te_scanned"] = int(which == "te")
    elif ext == ".epub":
        progress(0.1, "Opening the book…")
        md = read_epub(p)
    elif ext in DOC_TYPES or ext in DATA_TYPES:
        progress(0.1, "Opening the document…")
        md = read_office(p)
    elif ext in TEXT_TYPES:
        md = read_txt(p)
    else:
        raise ValueError(f"AK Book Works can't open {ext or 'this kind of'} files (“{p.name}”). "
                         f"It reads: {', '.join(BOOK_TYPES + sorted(IMAGE_TYPES))}")
    if not md.strip():
        if not _finish and ext in IMAGE_TYPES:  # one page of a photo book: e.g. a picture with only a page number
            return "", info
        raise ValueError(f"No text was found in “{p.name}”, so nothing was saved."
                         + (_scanner_hint() if ext in IMAGE_TYPES else ""))
    md = clean_md(md)
    info.setdefault("lang", detect_lang(md))
    if info.get("lang") is None:
        info["lang"] = detect_lang(md)
    return md, info


def _scanner_hint():
    """For scans and photos that couldn't be read: say so if that may be because the Telugu scanner isn't there yet."""
    import vs_ocr_te as TE
    return "" if TE.available() else (" If these are Telugu pages, first download the free Telugu scanner: "
                                      "Settings → Hugging Face sign-in.")


def read_many(paths, progress=_noop, scan_mode="auto", lang="auto"):
    """Several files read as ONE book (e.g. photos of pages), in name order."""
    paths = sorted(paths, key=lambda f: Path(f).name.lower())
    parts, te_photo, total = [], [], dict(pages=0, scanned=0, unreadable=0, te_scanned=0, old_font=0)
    for k, f in enumerate(paths):
        sub = lambda frac, desc="", k=k: progress((k + frac) / len(paths), desc if len(paths) == 1 else f"File {k + 1} of {len(paths)} · {desc}")
        md, info = read_any(f, sub, scan_mode, lang, _finish=False)
        parts.append(md)
        te_photo.append(Path(f).suffix.lower() in IMAGE_TYPES and info.get("te_scanned"))
        for key in ("pages", "scanned", "unreadable", "te_scanned", "old_font"):
            total[key] += info.get(key, 0)
        total["hidden_redone"] = total.get("hidden_redone") or info.get("hidden_redone", False)
    if any(te_photo):  # photos of Telugu pages: the old-print 'ra' fix, each page seeing the next photo
        import vs_ocr_te as TE
        speakers = TE.speaker_tags("\n".join(parts))
        for k in range(len(parts)):
            if te_photo[k]:
                nxt = next((x for x in parts[k + 1:] if x.strip()), "")
                parts[k] = TE.fix_brackets(parts[k], more=nxt, speakers=speakers)
    md = "\n\n".join(p for p in parts if p.strip())
    if not md.strip():
        raise ValueError("No text was found in these files, so nothing was saved."
                         + (_scanner_hint() if any(Path(f).suffix.lower() in IMAGE_TYPES for f in paths) else ""))
    if total["te_scanned"]:  # a Telugu book in several files: split words joined, using the whole book
        import vs_ocr_te as TE
        md, total["joined"] = TE.finish_book(md)
    total["lang"] = detect_lang(md) if md else "en"
    return md, total


# ------------------------------------------------------- markdown helpers
def md_to_speech(md):
    """Strip Markdown symbols so the narrator doesn't read them."""
    t = re.sub(r"<!--.*?-->", "", md, flags=re.S)                 # hidden page markers
    t = re.sub(r"^-{3} (Page|Slide) \d+ -{3}$", "", t, flags=re.M)  # visible page / slide markers
    t = re.sub(r"^\[\^[^\]]+\]:.*$", "", t, flags=re.M)           # footnote texts (study style)
    t = re.sub(r"\[\^[^\]]+\]", "", t)                            # footnote marks
    t = re.sub(r"^---\n.*?\n---\n", "", t, flags=re.S)             # details block
    t = re.sub(r"```.*?```", "", t, flags=re.S)
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", t)
    t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)
    out = []
    for line in t.splitlines():
        s = line.strip()
        if re.fullmatch(r"[-=*_|: ]{3,}", s):
            continue
        heading = s.startswith("#")
        if s.startswith("|"):
            cells = [c.strip() for c in s.strip("|").split("|") if c.strip()]
            s = ", ".join(cells) + "." if cells else ""
        s = re.sub(r"^#{1,6}\s*", "", s)
        s = re.sub(r"^(?:[>*\-+•]\s+)", "", s)
        s = re.sub(r"(\*\*|__|\*|`|~~)", "", s)
        s = s.replace("<br>", " ")
        if heading and s and s[-1] not in ".!?:।":
            s += "."
        out.append(s)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


_CHAPTERISH = re.compile(r"^((chapter|part|book|appendix|prologue|epilogue|introduction|preface|conclusion)\b.{0,80}"
                         r"|.{0,30}అధ్యాయం.{0,20})$", re.I)
_NUMBERED = re.compile(r"^(chapter|part|book|appendix)\s+([0-9]{1,3}|[IVXLC]{1,6}|[A-Z]|one|two|three|four|five|six|seven|"
                       r"eight|nine|ten|eleven|twelve|[a-z]+teen|twenty\S*|thirty\S*)\b|^(prologue|epilogue|introduction|"
                       r"preface|conclusion)$|.{0,30}అధ్యాయం", re.I)
_BARE = re.compile(r"^(chapter|part|book|appendix)\s+[\w.]{1,8}$", re.I)
_NUM_TITLE_PREFIX = re.compile(r"^\d{1,3}\s*[.)]\s*")  # "13. " (Telugu digits too: "౧౩. ")
# names of Telugu verse metres, printed as a small heading above a poem inside a chapter ("మత్తకోకిల.—", "కం.—")
_VERSE_LABEL = re.compile(r"^(?:(?:కంద|సీస|ఉత్పలమాల|చంపకమాల|మత్తేభ|శార్దూల|తేటగీతి|ఆటవెలది|మత్తకోకిల|"
                          r"స్రగ్ధర|మహాస్రగ్ధర|ద్విపద|తరువోజ|శ్లోకము|పద్యము)\w*\W*"
                          r"|(?:కం|సీ|ఉ|చ|మ|శా|తే|ఆ|గీ|మత్త|ద్వి|శ్లో)\.\s*[—–-]*\s*)$")


def _roman(w):
    vals = dict(i=1, v=5, x=10, l=50, c=100)
    if not w or any(ch not in vals for ch in w):
        raise ValueError(w)
    total = 0
    for a, b in zip(w, w[1:] + " "):
        total += -vals[a] if b != " " and vals[b] > vals[a] else vals[a]
    return total


def _tidy_title(t):
    t = re.sub(r"<[^>]+>", "", t or "")
    t = re.sub(r"\[(?:sub|sup)\((.*?)\)\]", r"\1", t)        # [sub(a)] -> a
    t = re.sub(r"\b((?:[A-Za-z] ){3,}[A-Za-z])\b", lambda m: m.group(1).replace(" ", ""), t)  # C H A P T E R
    t = re.sub(r"[*_`#]", "", t).replace("\xa0", " ")
    return re.sub(r"\s+", " ", t).strip()[:90]


def _merge_small(parts, min_words, keep_first_title=True):
    merged = []
    for t, body in parts:
        if merged and len(re.sub(r"<!--.*?-->", "", merged[-1][1]).split()) < min_words:
            a, b = merged[-1][0], t
            is_part = lambda x: re.match(r"(?i)part\b", x) or re.search(r"భాగ(?:ము|ం)\W*$", x)  # "మూడవ భాగము"
            if a and b and is_part(a) and not is_part(b):
                both = f"{a} · {b}"
            else:
                both = (a or b) if keep_first_title else (b or a)
            merged[-1] = [both,
                          merged[-1][1] + "\n\n" + body]
        else:
            merged.append([t, body])
    if len(merged) > 1 and len(re.sub(r"<!--.*?-->", "", merged[-1][1]).split()) < min_words:
        last = merged.pop()
        merged[-1][1] += "\n\n" + last[1]
    return merged


def split_chapters(md, min_words=60):
    """Find the chapters in a Markdown book.

    Uses "Chapter 3" / "Part II" lines when the book has them (the most reliable sign), otherwise
    # headings, otherwise # and ## headings. Headings inside code blocks are ignored. Tiny bits
    (title pages etc.) are joined to the next part."""
    lines = md.splitlines()
    cands, fence = [], False
    for n, line in enumerate(lines):
        st = line.strip()
        if st.startswith(("```", "~~~")):
            fence = not fence
            continue
        if fence or not st:
            continue
        m = re.match(r"^(#{1,6})\s+(.+)", st)
        text = _tidy_title(m.group(2) if m else st)
        level = len(m.group(1)) if m else 0
        chapterish = bool(_CHAPTERISH.match(text)) and len(text) < 90 and not text.endswith((".", ",", ";"))
        if chapterish and (m or _NUMBERED.match(text)):
            cands.append((n, "ch", text))
        elif level in (1, 2):
            cands.append((n, f"h{level}", text))
    def words_between(i, lst):
        end = lst[i + 1][0] if i + 1 < len(lst) else len(lines)
        return len(re.sub(r"<!--.*?-->", "", "\n".join(lines[lst[i][0] + 1:end])).split())

    def key(t):
        k = re.sub(r"[^a-z0-9\u0C00-\u0C7F]+", " ", t.lower()).strip()
        return re.sub(r"(\s\d{1,4})+$", "", k)  # "Chapter 3 ■ The Agent Loop 63" = "chapter 3 the agent loop"

    def num_key(t):
        k = re.sub(r"[^a-z0-9\u0C00-\u0C7F]+", " ", t.lower()).strip()
        m = re.match(r"(chapter|part|book|appendix)\s+(\w+)", k)
        if m:
            return m.group(0)
        return k if len(k.split()) <= 3 else key(t)  # "అధ్యాయం 2" keeps its number

    def tidy(lst):  # page headers repeat the chapter name on every page: keep the first of each run
        out = []
        for c in lst:
            if out and num_key(c[2]) == num_key(out[-1][2]):
                continue
            out.append(c)
        return out

    def _n(t):
        m = re.match(r"(?i)chapter\s+(\w+)", t)
        if not m:
            return None
        w = m.group(1).lower()
        if w.isdigit():
            return int(w[:3])
        words = "one two three four five six seven eight nine ten eleven twelve".split()
        if w in words:
            return words.index(w) + 1
        try:
            return _roman(w)
        except Exception:
            return None

    def pick_run(lst):
        """A contents page (or a list at the back) also says "Chapter 1, Chapter 2 …". The numbers start
        again at 1 for the real chapters, so keep the run of chapters that covers the most text."""
        runs, cur, last = [], [], None
        for c in lst:
            n = _n(c[2])
            if n is None or n > 150:
                continue
            if cur and last is not None and n <= 2 and last >= 3:   # the numbering starts again
                runs.append(cur)
                cur = []
            cur.append(c)
            last = n
        if cur:
            runs.append(cur)
        if len(runs) < 2:
            return lst
        bounds = [r[0][0] for r in runs] + [len(lines)]
        span = lambda i: len(" ".join(lines[bounds[i]:bounds[i + 1]]).split())
        best = max(range(len(runs)), key=span)
        dropped = [(r[0][0], r[-1][0]) for i, r in enumerate(runs) if i != best]
        return [c for c in lst if c in runs[best] or
                (_n(c[2]) is None and not any(lo <= c[0] <= hi + 3 for lo, hi in dropped))]
    chs, seen = [], set()
    for c in pick_run(tidy([c for c in cands if c[1] == "ch"])):
        k = num_key(c[2])
        if k in seen and re.match(r"(chapter|part|book|appendix) ", k):  # a page header further on
            continue
        seen.add(k)
        chs.append(c)
    numbered = [c for c in chs if re.match(r"(?i)(chapter|part|book|appendix|.*అధ్యాయం)", c[2])]
    if len([c for c in numbered if not re.match(r"(?i)(part|appendix)", c[2])]) >= 3:
        first = numbered[0][0]
        cuts = [c for c in chs if c in numbered or c[0] < first or re.match(r"(?i)(epilogue|conclusion)$", c[2])]
    else:
        heads = [c for c in cands if c[1] == "h1"]
        cuts = tidy(heads if len(heads) >= 3 else cands)
        # letters incl. Indian-script vowel signs (ా ి ు …), which Python doesn't count as alphabetic
        def letters_ok(t):
            if _TE.search(t):  # "2. బడి": the chapter number is not counted against a short Telugu title
                t = _NUM_TITLE_PREFIX.sub("", t) or t
            return sum(ch.isalpha() or unicodedata.category(ch) in ("Mn", "Mc") for ch in t) >= 0.6 * len(t)
        good = sum(bool(re.match(r"^[A-Z0-9\u0C00-\u0C7F\u00C0-\u024F]", c[2])) and len(c[2]) <= 70
                   and not re.search(r"[,;(]$", c[2]) and letters_ok(c[2]) for c in cuts)
        if len(cuts) < 2 or good < 0.7 * len(cuts):  # no real headings (e.g. a scan): one piece, cut by size later
            return [("", md)]
        # A verse metre's name printed as a small heading above a poem ("మత్తకోకిల.—", "కందము", "సీ.—") is part of
        # its chapter, never a chapter of its own (Telugu books only – the names are Telugu).
        labels = [c for c in cuts[1:] if _VERSE_LABEL.match(c[2])]
        if labels and len(cuts) - len(labels) >= 2:
            cuts = [c for c in cuts if c not in labels]
    def at_page_top(n):  # a chapter that starts a page takes that page's marker with it
        k = n - 1
        while k > 0 and not lines[k].strip():
            k -= 1
        return k if k >= 0 and re.fullmatch(r"<!-- page \d+ -->", lines[k].strip()) else n

    cuts = [(at_page_top(n), kind, text) for n, kind, text in cuts]
    parts, prev, title = [], 0, ""
    for n, _kind, text in cuts:
        body = "\n".join(lines[prev:n])
        if body.strip():
            parts.append([title, body])
        prev, title = n, text
        if _BARE.match(text):  # "Chapter 3" on its own line: the real name is usually the next line
            nxt = next((l.strip() for l in lines[n + 1:n + 5] if l.strip() and not l.strip().startswith("<!--")), "")
            if nxt and len(nxt) < 90 and not _CHAPTERISH.match(_tidy_title(nxt)) and not nxt.endswith("."):
                title = f"{text} – {_tidy_title(nxt)}"
    body = "\n".join(lines[prev:])
    if body.strip():
        parts.append([title, body])
    merged = _merge_small(parts, min_words)
    return [(t or ("Opening pages" if i == 0 else f"Part {i + 1}"), b) for i, (t, b) in enumerate(merged)] or [("", md)]


def book_outline(path):
    """The book's own chapter list from its PDF bookmarks: [(title, first page)], or [] if it has none."""
    if Path(path).suffix.lower() != ".pdf":
        return []
    try:
        import pymupdf
        toc = pymupdf.open(path).get_toc(simple=True)
    except Exception:
        return []
    def level(n):
        return [(_tidy_title(t), p) for l, t, p in toc if l == n and p and p > 0 and _tidy_title(t)]
    one, two = level(1), level(2)
    parts = sum(bool(re.match(r"(?i)part\b", t)) for t, _ in one)
    if len(one) >= 4 and not (parts >= 0.3 * len(one) and len(two) > len(one)):
        return one
    if len(two) >= 4:
        return two
    return one if len(one) >= 2 else []


def book_parts(path):
    """When the book's chapters sit inside parts ("Part I …" bookmarks with chapters under them): [(part, first page)]."""
    if Path(path).suffix.lower() != ".pdf":
        return []
    try:
        import pymupdf
        toc = pymupdf.open(path).get_toc(simple=True)
    except Exception:
        return []
    one = [(_tidy_title(t), p) for l, t, p in toc if l == 1 and p and p > 0 and _tidy_title(t)]
    two = [1 for l, _, p in toc if l == 2 and p and p > 0]
    parts = sum(bool(re.match(r"(?i)part\b", t)) for t, _ in one)
    if parts >= 2 and parts >= 0.3 * len(one) and len(two) > len(one):
        return [(t, p) for t, p in one if re.match(r"(?i)(part|book|volume|division)\b", t)]
    return []


def split_by_outline(md, outline, min_words=60):
    """Cut a Markdown book (with hidden page markers) at the pages its bookmarks point to."""
    outline = sorted(outline, key=lambda e: e[1])
    bits = re.split(r"(?=<!-- page \d+ -->)", md)
    parts = [[outline[0][0], []]]
    k = 0
    for bit in bits:
        m = re.match(r"<!-- page (\d+) -->", bit)
        if m:
            page = int(m.group(1))
            while k + 1 < len(outline) and outline[k + 1][1] <= page:
                k += 1
                parts.append([outline[k][0], []])
        parts[-1][1].append(bit)
    parts = [[t, "".join(b)] for t, b in parts if "".join(b).strip()]
    merged = _merge_small(parts, min_words, keep_first_title=False)
    return [(t, b.strip()) for t, b in merged]


def scan_note(info, short=False, as_list=False):
    """Plain-language summary of what scanning happened (as_list: one Markdown bullet per note)."""
    parts = []
    if info.get("scan_pdf"):
        parts.append(f"📄 {SCAN_MSG} – read with the built-in scanner (Apple Vision" +
                     (", IndicOCR for Telugu)" if info.get("te_scanned") else ")"))
    if info.get("hidden_redone"):
        parts.append("🔁 This book's hidden text came from another scanner and was poor, so every page was read "
                     "again with the Telugu scanner (page numbers and running titles left out)")
    if info.get("old_font"):
        parts.append(f"🔤 {info['old_font']} page(s) used an old Telugu font, so they were re-read by scanning")
    if info.get("joined"):
        parts.append(f"🔗 {info['joined']} word(s) split at the end of a line were joined back")
    if info.get("respaced"):
        parts.append(f"🔧 {info['respaced']} page(s) whose words ran together were read again")
    te, sc = info.get("te_scanned", 0), info.get("scanned", 0)
    if te:
        parts.append(f"📷 {te} Telugu page(s) read with the Telugu scanner")
    if sc - te > 0:
        parts.append(f"📷 {sc - te} English page(s) scanned")
    if info.get("unreadable"):
        parts.append(f"⚠️ {info['unreadable']} page(s) couldn't be read (the Telugu scanner isn't installed)")
    if not parts:
        return ""
    if as_list:
        return "\n".join("- " + x for x in parts) + "\n\n_Please check the text for mistakes._"
    return " · ".join(parts) if short else " " + " · ".join(parts) + ". Please check the text for mistakes."


_SITE_TAG = re.compile(r"\s*[(\[][^()\[\]]*(?:\b\w-?lib(?:rary)?\b|\w['’]s archive\b|\b\w+\.(?:sk|org|com|net|io|li|rs|se|is|to|cc)\b)[^()\[\]]*[)\]]", re.I)


def clean_title(t):
    """Drop a website's name in brackets, like "(example.org)", from a book's name."""
    t = _SITE_TAG.sub("", t or "")
    t = re.sub(r"\s*\(\s*(etc\.?)?\s*\)", "", t)
    return re.sub(r"\s{2,}", " ", t).strip(" -_,") or (t or "").strip()


def book_details(path):
    """Best guess at title, author and a cover picture (PIL image or None) for a book file."""
    p = Path(path)
    ext = p.suffix.lower()
    title, author, cover = re.sub(r"[_]+", " ", p.stem).strip(), "", None
    try:
        if ext == ".epub":
            from ebooklib import epub
            import io
            from PIL import Image
            book = epub.read_epub(str(p))
            t = book.get_metadata("DC", "title")
            a = book.get_metadata("DC", "creator")
            title = (t[0][0] if t else title).strip() or title
            author = (a[0][0] if a else "").strip()
            meta_cover = book.get_metadata("OPF", "cover")
            cid = next((m[1].get("content") for m in meta_cover if m[1].get("content")), None) if meta_cover else None
            items = [book.get_item_with_id(cid)] if cid else []
            items += [i for i in book.get_items() if i.media_type and i.media_type.startswith("image")
                      and "cover" in (i.get_name() or "").lower()]
            for it in items:
                if it is not None:
                    cover = Image.open(io.BytesIO(it.get_content())).convert("RGB")
                    break
        elif ext == ".pdf":
            import pymupdf
            from PIL import Image
            doc = pymupdf.open(str(p))
            m = doc.metadata or {}
            if (m.get("title") or "").strip() and len(m["title"]) < 120 and not m["title"].lower().endswith((".pdf", ".doc", ".docx")):
                title = m["title"].strip()
            else:  # no title saved in the file: use the biggest words on the first page
                spans = [sp for b in doc[0].get_text("dict")["blocks"] for l in b.get("lines", []) for sp in l["spans"]
                         if sp["text"].strip()]
                if spans:
                    big = max(sp["size"] for sp in spans)
                    t = " ".join(sp["text"].strip() for sp in spans if sp["size"] >= big - 0.5)
                    t = re.split(r"\s+(?:an?\s+\w+\s+)?by\s+[A-Z]|\s+an?\s+(?:novel|story|memoir|play)\b|\s+రచన", t, maxsplit=1, flags=re.I)[0].strip()
                    if 2 <= len(t) <= 100:
                        title = t
            author = (m.get("author") or "").strip()
            if not author:
                for pg in range(min(3, len(doc))):
                    hit = re.search(r"^(?:a\s+\w+\s+)?by\s+([A-Z][\w.' -]{2,60})$|^రచన\s*[:：-]?\s*(.{2,60})$",
                                    doc[pg].get_text(), re.M | re.I)
                    if hit:
                        author = (hit.group(1) or hit.group(2)).strip()
                        break
            pix = doc[0].get_pixmap(dpi=110)
            cover = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        elif ext in IMAGE_TYPES:
            cover = open_image(p)
    except Exception:
        pass
    return dict(title=title, author=author, cover=cover)
