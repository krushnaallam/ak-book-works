"""Ebooks and other book files -> Markdown that knows the book's own parts and chapters.

EPUB, Kindle (.mobi .azw .azw3 .prc), FictionBook (.fb2), saved web pages (.xhtml .mht .webarchive .htmlz), comics and
page pictures in one file (.cbz .cbr .cb7). Everything is read on this Mac with what the app already has.

The text is taken from the book's code piece by piece, so nothing is skipped. The book's own contents list becomes
hidden lines in the Markdown – "<!-- part: … -->" and "<!-- chapter: … -->" – that the study-section maker follows.
Books locked by a shop (DRM) are never unlocked: the app just says so."""
import html as _html
import io
import posixpath
import re
import struct
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from urllib.parse import unquote

KINDLE_TYPES = {".mobi", ".azw", ".azw3", ".prc"}
FB2_TYPES = {".fb2", ".fbz"}
WEB_TYPES = {".xhtml", ".mht", ".mhtml", ".webarchive", ".htmlz"}
COMIC_TYPES = {".cbz", ".cbr", ".cb7"}
EBOOK_TYPES = {".epub"} | KINDLE_TYPES | FB2_TYPES | WEB_TYPES
PICTURES = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff", ".heic")
EBOOK_MARK = "<!-- ebook -->"
CHAPTER_SIGN = "\u2060"   # an invisible sign after "# " on the One book screen: this line is one of the book's own chapters

_B, _b, _I, _i, _C, _c, _BR, _M, _m, _P, _p = (chr(0xF0000 + n) for n in range(11))   # private signs used while reading
_SIGNS = re.compile("[\U000F0000-\U000F000A]")
_SPACE = re.compile(r"[ \t\r\n\f\v\xa0\u2000-\u200a\u202f\u205f\u3000]+")
_LETTER = re.compile(r"[^\W\d_]")

_SKIP = {"script", "style", "head", "template", "svg", "object", "audio", "video", "iframe", "rp", "binary"}
_BLOCK = {"p", "div", "section", "article", "main", "header", "footer", "aside", "figure", "figcaption", "address", "center",
          "details", "summary", "body", "html", "form", "fieldset", "legend", "dl", "dt", "dd", "nav", "hgroup", "pagebreak",
          "caption", "hr", "tbody", "thead", "tfoot", "tr", "td", "th", "menu", "guide"}
_NOTE_LABEL = re.compile(r"^[\[(]?\s*(\d{1,4}|[a-z]|[*†‡§¶]{1,3})\s*[\])]?\.?$")
_NOTE_TYPE = re.compile(r"footnote|endnote|rearnote|doc-footnote|doc-endnote")
_ORDINAL = re.compile(r"(?i)^(st|nd|rd|th)$")

_WORDNUM = (r"(?:\d{1,3}|[IVXLC]{1,7}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|[a-z]+teen|twenty\S*|"
            r"thirty\S*|first|second|third|fourth|fifth|sixth)")
_PARTISH = re.compile(rf"(?i)^(?:part|book|volume|vol\.?|division|unit)\s+(?:the\s+)?(?:{_WORDNUM}|[A-Z])\b|"
                      rf"^(?:the\s+)?(?:first|second|third|fourth|fifth)\s+(?:part|book)\b|భాగ(?:ము|ం)")
_CHAPISH = re.compile(rf"(?i)^(?:chapter|ch\.)\s*{_WORDNUM}\b|^(?:\d{{1,3}}|[IVXLC]{{1,7}})\s*[.:)–—-]?\s+\S|^\d{{1,3}}$|అధ్యాయ")
_BACK = re.compile(r"(?i)^(appendi|index|notes?$|endnotes|bibliograph|glossary|acknowledg|about the|references|further reading|"
                   r"credits|copyright|also by|colophon|afterword|epilogue)")

UNSUPPORTED = {   # what to do instead
    ".kfx": "Kindle's newest format (KFX) can't be read. Use an EPUB, PDF or AZW3 copy of the book",
    ".kpf": "This is a Kindle Create project. Export the book as EPUB or PDF first",
    ".azw8": "Kindle's newest format can't be read. Use an EPUB, PDF or AZW3 copy of the book",
    ".djvu": "DjVu isn't read yet. Save it as a PDF first, then add the PDF",
    ".djv": "DjVu isn't read yet. Save it as a PDF first, then add the PDF",
    ".pages": "Open it in Pages, choose File › Export To › Word (or EPUB), then add that copy",
    ".key": "Open it in Keynote, choose File › Export To › PDF (or PowerPoint), then add that copy",
    ".numbers": "Open it in Numbers, choose File › Export To › Excel, then add that copy",
    ".ppt": "This is an old PowerPoint file. Save it as .pptx or PDF, then add that copy",
    ".chm": "Windows help files aren't read. Save it as a PDF first",
    ".lit": "Microsoft Reader books aren't read. Use an EPUB or PDF copy",
    ".zip": "Open the .zip first (double-click it), then add the files that come out",
    ".rar": "Unpack it first, then add the files that come out",
}


class Locked(ValueError):
    """The book is protected by the shop it came from."""


def _locked(path, kind):
    return Locked(f"“{Path(path).name}” is locked by the shop it came from (DRM), so its text can't be read. "
                  f"The app doesn't unlock {kind} books – please use a copy without a lock.")


def _tag(el):
    t = el.tag
    return t.rsplit("}", 1)[-1].rsplit(":", 1)[-1].lower() if isinstance(t, str) else ""


def _attr(el, name):
    """An attribute by its plain name, whatever its prefix (epub:type, xlink:href, …)."""
    v = el.get(name)
    if v is None:
        for k, x in el.attrib.items():
            if k.rsplit("}", 1)[-1].rsplit(":", 1)[-1] == name:
                return x
    return v


def _kind(el):
    return " ".join(x for x in (_attr(el, "type") if _tag(el) not in ("ol", "ul", "li", "a") or el.get("type") is None
                                else next((v for k, v in el.attrib.items() if k.endswith(("}type", ":type"))), ""),
                                el.get("role")) if x).lower()


def _letters(s):
    return len(_LETTER.findall(s or ""))


# ------------------------------------------------------------------ reading HTML safely
def _decode(data):
    if isinstance(data, str):
        return data
    for bom, enc in ((b"\xef\xbb\xbf", "utf-8-sig"), (b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16")):
        if data.startswith(bom):
            return data.decode(enc, "replace")
    m = re.search(rb"""(?:encoding|charset)\s*=\s*["']?([\w.:-]+)""", data[:2000])
    for enc in ([m.group(1).decode("ascii", "ignore")] if m else []) + ["utf-8", "cp1252"]:
        try:
            return data.decode(enc)
        except (UnicodeDecodeError, LookupError):
            pass
    return data.decode("utf-8", "replace")


def parse_html(data):
    """The page as a tree. Strict first (ebooks are XHTML), then the forgiving reader for untidy pages."""
    from lxml import etree, html as LH
    s = _SIGNS.sub("", _decode(data)).replace("\x00", "")
    s = re.sub(r"^\s*<\?xml.*?\?>", "", s, count=1, flags=re.S)
    s = re.sub(r"<!DOCTYPE[^>\[]*(?:\[.*?\]\s*)?>", "", s, count=1, flags=re.S | re.I)
    if re.search(r"xmlns\s*=|/>", s[:4000]):
        x = re.sub(r"&([A-Za-z][A-Za-z0-9]*);", lambda m: m.group(0) if m.group(1) in ("amp", "lt", "gt", "quot", "apos")
                   else _html.unescape(m.group(0)) if _html.unescape(m.group(0)) != m.group(0) else f"&amp;{m.group(1)};", s)
        try:
            return etree.fromstring(x.strip().encode("utf-8"), etree.XMLParser(resolve_entities=False, no_network=True,
                                                                              huge_tree=True, encoding="utf-8"))
        except etree.XMLSyntaxError:
            pass
    # an empty <title/> or <a/> would swallow the text after it in the forgiving reader
    s = re.sub(r"<(title|script|style|a|span|div|p|b|i|em|strong|sup|sub|td|th|li|iframe|textarea|font)(\s[^<>]*?)?\s*/>",
               r"<\1\2></\1>", s, flags=re.I)
    s = re.sub(r"[\x01-\x08\x0b\x0c\x0e-\x1f]", "", s)
    if not s.strip():
        return LH.document_fromstring("<html><body></body></html>")
    return LH.document_fromstring(s.encode("utf-8"), parser=LH.HTMLParser(encoding="utf-8", huge_tree=True))


# ------------------------------------------------------------------ the page's tree -> blocks of Markdown
class _Page:
    """Walks one page of the book. blocks = [(kind, text, extra)]; kind: p, h, li, code, table, mark, page, note."""

    def __init__(self, targets=None, pages=None, notes=None, moved=None):
        self.targets, self.pages = targets or {}, pages or {}   # id -> [contents entries]; id -> printed page number
        self.notes, self.moved = notes or {}, moved or set()    # link element -> (label, note text); notes put elsewhere
        self.blocks, self.buf, self.after = [], [], []

    def sub(self, el, children=True):
        w = _Page(self.targets, self.pages, self.notes, self.moved)
        w.children(el) if children else w.node(el)
        w.flush()
        return w.blocks

    # ---- a finished paragraph
    def flush(self, kind="p", extra=None):
        s, self.buf = "".join(self.buf), []
        after, self.after = self.after, []
        for m in re.findall(f"{_M}(\\d+){_m}", s):
            self.blocks.append(("mark", "", int(m)))
        s = re.sub(f"{_M}\\d+{_m}", "", s)
        lead = re.match(f"\\s*((?:{_P}\\d+{_p}\\s*)+)", s)
        if lead:
            self.blocks.append(("page", "", int(re.findall(r"\d+", lead.group(1))[-1])))
            s = s[lead.end():]
        inside = re.findall(f"{_P}(\\d+){_p}", s)
        s = re.sub(f"{_P}\\d+{_p}", "", s)
        s = _inline(s, one_line=kind == "h")
        if s:
            for k, para in enumerate(re.split(r"\n{2,}", s)):
                if para.strip():
                    self.blocks.append((kind, para.strip(), extra))
        if inside:
            self.blocks.append(("page", "", int(inside[-1])))
        self.blocks += after

    def text(self, t):
        if t:
            self.buf.append(t)

    def children(self, el):
        self.text(el.text)
        for c in el:
            self.node(c)
            self.text(c.tail)

    def anchors(self, el, tag):
        for name in dict.fromkeys((el.get("id"), el.get("name") if tag == "a" else None,
                                   el.get("{http://www.w3.org/XML/1998/namespace}id"))):
            if name:
                self.buf += [f"{_M}{n}{_m}" for n in self.targets.get(name, ())]
                if name in self.pages:
                    self.buf.append(f"{_P}{self.pages[name]}{_p}")

    def node(self, el):
        tag = _tag(el)
        if not tag or tag in _SKIP or el in self.moved:
            return
        heading = re.fullmatch(r"h([1-6])", tag)
        block = tag in _BLOCK or heading or tag in ("ul", "ol", "li", "blockquote", "pre", "table")
        if block:
            self.flush()
        self.anchors(el, tag)
        kind = _kind(el)
        if tag == "nav" and re.search(r"page-list|landmarks", kind):
            return
        if "pagebreak" in kind and tag != "pagebreak":   # the printed page number itself isn't part of the text
            return
        if heading:
            self.children(el)
            self.flush("h", int(heading.group(1)))
        elif tag in ("ul", "ol", "menu"):
            self.list(el, tag == "ol")
        elif tag == "li":   # a stray list item
            self.item(el, "- ")
        elif tag == "blockquote":
            for k, t, x in self.sub(el):
                self.blocks.append((k, t, x) if k in ("mark", "page", "note", "h") else
                                   ("p", "\n".join("> " + ln for ln in t.split("\n")), None))
        elif tag == "pre":
            self.code(el)
        elif tag == "table":
            self.table(el)
        elif tag == "br":
            self.buf.append(_BR)
        elif tag in ("b", "strong"):
            self.wrap(el, _B, _b)
        elif tag in ("i", "em", "cite", "dfn"):
            self.wrap(el, _I, _i)
        elif tag in ("code", "tt", "kbd", "samp"):
            self.wrap(el, _C, _c)
        elif tag == "sup" or tag == "sub":
            self.small(el, tag)
        elif tag == "a":
            self.link(el)
        elif tag in ("img", "image"):
            self.picture(el)
        elif tag == "math":
            self.math(el)
        elif tag == "rt":
            self.buf.append(" (")
            self.children(el)
            self.buf.append(") ")
        elif tag == "q":
            self.buf.append("“")
            self.children(el)
            self.buf.append("”")
        else:
            self.children(el)
            if block:
                self.flush()

    def wrap(self, el, a, b):
        self.buf.append(a)
        self.children(el)
        self.buf.append(b)

    def link(self, el):
        note = self.notes.get(el)
        if note:
            key, text = note
            self.buf.append(f"[^{key}]")
            if text:
                self.after.append(("note", f"[^{key}]: {text}", None))
                self.notes[el] = (key, "")
            return
        self.children(el)

    def small(self, el, tag):
        inner = [x for x in el.iter() if _tag(x) == "a" and x in self.notes]
        if inner:
            return self.children(el)
        plain = _SPACE.sub(" ", "".join(el.itertext())).strip()
        if not plain:
            return self.children(el)
        if _ORDINAL.match(plain) or len(plain) > 24 or tag == "sub" and plain.isalpha() and len(plain) > 3:
            return self.children(el)
        for x in el.iter():
            if x is not el and _tag(x):
                self.anchors(x, _tag(x))
        self.buf.append(f"<{tag}>{plain}</{tag}>")

    def picture(self, el):
        alt = _SPACE.sub(" ", _attr(el, "alt") or "").strip()
        fig = next((a for a in el.iterancestors() if _tag(a) == "figure"), None)
        if fig is not None and any(_tag(c) == "figcaption" and len("".join(c.itertext()).split()) >= 3 for c in fig.iter()):
            return   # its caption already says it
        if len(alt.split()) < 2 or re.search(r"\.(jpe?g|png|gif|svg|webp)$|^(image|cover|picture|illustration|logo)\b.{0,12}$",
                                             alt, re.I):
            return
        self.buf.append(f" *[Picture: {alt[:600].replace('[', '(').replace(']', ')')}]* ")

    def math(self, el):
        tex = _attr(el, "alttext") or next(("".join(a.itertext()) for a in el.iter()
                                            if _tag(a) == "annotation" and "tex" in (a.get("encoding") or "").lower()), "")
        if tex.strip():
            self.buf.append(f" ${_SPACE.sub(' ', tex).strip().strip('$')}$ ")
        else:
            self.buf.append(" " + " ".join("".join(el.itertext()).split()) + " ")

    def code(self, el):
        out = []

        def walk(e):
            if e is not el:
                self.anchors(e, _tag(e))
            out.append(e.text or "")
            for c in e:
                t = _tag(c)
                if t == "br":
                    out.append("\n")
                elif t and t not in _SKIP:
                    if t in ("div", "p", "li") and out and not "".join(out[-1:]).endswith("\n"):
                        out.append("\n")
                    walk(c)
                out.append(c.tail or "")
        walk(el)
        self.flush()   # (only the anchors found inside)
        text = "".join(out).replace("\xa0", " ").replace("\t", "    ").strip("\n").rstrip()
        if not text.strip():
            return
        cls = " ".join(filter(None, (e.get(k) for e in el.iter() if isinstance(e.tag, str)
                                     for k in ("class", "data-code-language", "data-type"))))
        lang = re.search(r"(?:language|lang|brush)[-:_ ]+(\w+)", cls)
        lang = lang.group(1) if lang else el.get("data-code-language") or ""
        fence = "~~~~" if "```" in text else "```"
        self.blocks.append(("code", f"{fence}{lang}\n{text}\n{fence}", None))

    def list(self, el, numbered):
        try:
            n = int(el.get("start") or 1)
        except ValueError:
            n = 1
        style = el.get("type") or ""
        for c in el:
            if _tag(c) == "li":
                if numbered:
                    try:
                        n = int(c.get("value") or n)
                    except ValueError:
                        pass
                    sign = f"{n}. " if style not in ("a", "A", "i", "I") else f"- ({_letter_number(n, style)}) "
                    n += 1
                else:
                    sign = "- "
                self.item(c, sign)
            else:
                self.node(c)
            if (c.tail or "").strip():
                self.text(c.tail)
                self.flush()

    def item(self, el, sign):
        self.flush()
        self.anchors(el, "li")
        w = _Page(self.targets, self.pages, self.notes, self.moved)
        w.buf, self.buf = self.buf, []
        w.children(el)
        w.flush()
        first, pad = True, " " * (2 if sign.startswith("-") else 3)
        for k, t, x in w.blocks:
            if k in ("mark", "page", "note"):
                self.blocks.append((k, t, x))
                continue
            if k == "h":
                t = f"**{t}**"
            if first:
                if re.match(r"(?:[•·▪●◦*-]|\(?(?:\d{1,3}|[a-z]{1,4})[.)])\s", t) and k != "li":   # it brings its own sign
                    t = re.sub(r"^[•·▪●◦]\s*", "", t)
                    sign = "- "
                t = sign + t
            t = t.replace("\n", "\n" + pad) if first else "\n".join(pad + ln if ln else ln for ln in t.split("\n"))
            self.blocks.append(("li", t, k))
            first = False

    def table(self, el):
        rows = []
        for r in el.iter():
            if _tag(r) == "tr" and next(a for a in r.iterancestors() if _tag(a) == "table") is el:
                rows.append([c for c in r if _tag(c) in ("td", "th")])
        rows = [r for r in rows if r]
        cells = [c for r in rows for c in r]
        wide = max((len(r) for r in rows), default=0)
        if wide < 2 or any(_tag(x) in ("table", "pre", "h1", "h2", "h3", "h4") for c in cells for x in c.iter() if x is not c) \
                or any(len("".join(c.itertext()).split()) > 120 for c in cells):
            return self.children(el) or self.flush()   # a table used only to place text on the page
        for c in el:
            if _tag(c) == "caption":
                self.node(c)
        grid = []
        for r in rows:
            line = []
            for c in r:
                bits = []
                self.anchors(c, "td")
                for k, t, x in self.sub(c):
                    if k in ("mark", "page", "note"):
                        self.blocks.append((k, t, x)) if k != "note" else self.after.append((k, t, x))
                    else:
                        bits.append(re.sub(r"^(?:- |\d+\. )", "", t) if k == "li" else t)
                line.append("<br>".join(bits).replace("\n", "<br>").replace("|", "\\|"))
                try:
                    line += [""] * (min(int(c.get("colspan") or 1), 20) - 1)
                except ValueError:
                    pass
            grid.append(line)
        wide = max(len(r) for r in grid)
        grid = [r + [""] * (wide - len(r)) for r in grid if any(x.strip() for x in r)]
        marks = "".join(self.buf)
        after, self.after = self.after, []
        self.buf = [marks] if marks.strip() else []
        self.flush()
        if grid:
            md = ["| " + " | ".join(r) + " |" for r in grid]
            md.insert(1, "|" + "---|" * wide)
            self.blocks.append(("table", "\n".join(md), None))
        self.blocks += after


def _letter_number(n, style):
    if style in "aA":
        s = ""
        while n > 0:
            n, r = divmod(n - 1, 26)
            s = chr(97 + r) + s
    else:
        s = ""
        for v, r in ((100, "c"), (90, "xc"), (50, "l"), (40, "xl"), (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i")):
            while n >= v:
                s, n = s + r, n - v
    return s.upper() if style in "AI" else s


def _inline(s, one_line=False):
    """Spaces, line breaks and bold/italic signs -> tidy Markdown. Signs that would cut a word in two are left out."""
    s = _SPACE.sub(" ", s)
    s = re.sub(f" *{_BR} *", " " if one_line else "\n", s)
    for a, b, sign in ((_C, _c, "`"), (_B, _b, "**"), (_I, _i, "*")):
        if a not in s and b not in s:   # nothing in this style here: a third of the time saved on plain books
            continue
        s = re.sub(f"{b}(\\s*){a}", r"\1", s)            # <b>two</b> <b>words</b> -> one bold run
        for _ in range(4):                                # spaces go outside the signs
            s = re.sub(f"{a}(\\s+)", rf"\1{a}", s)
            s = re.sub(f"(\\s+){b}", rf"{b}\1", s)
        s = re.sub(f"{a}(\\s*){b}", r"\1", s)
        out, opened = [], None
        for ch in s:
            if ch == a:
                if opened is None:
                    opened = len(out)
                    out.append(a)
            elif ch == b:
                if opened is not None:
                    out.append(b)
                    opened = None
            else:
                out.append(ch)
        s = "".join(out)

        def put(m, a=a, sign=sign):
            text = m.group(1)
            before = _SIGNS.sub("", s[:m.start()])[-1:]
            follow = _SIGNS.sub("", s[m.end():m.end() + 8])[:1]
            if one_line and sign != "`" or not text.strip() or "\n\n" in text or \
                    (sign != "`" and (before.isalnum() or follow.isalnum())):
                return text
            if sign == "`":
                return f"`{_SIGNS.sub('', text)}`" if "`" not in text and "\n" not in text else text
            return "\n".join(f"{sign}{ln}{sign}" if ln.strip() else ln for ln in text.split("\n"))
        s = re.sub(f"{a}([^{a}{b}]*){b}", put, s)
    s = _SIGNS.sub("", s)
    s = re.sub(r"[ ]{2,}", " ", s)
    return re.sub(r" *\n *", "\n", s).strip()


# ------------------------------------------------------------------ footnotes: next to the sentence that needs them
def _find_notes(docs):
    """docs: [(name, tree)]. -> ({link element: (key, note text)}, {note elements that move})."""
    ids = {}
    for name, root in docs:
        for el in root.iter():
            if isinstance(el.tag, str):
                for n in (el.get("id"), el.get("name") if _tag(el) == "a" else None):
                    if n:
                        ids.setdefault((name, n), el)
    refs, moved, used, by_note = {}, set(), set(), {}
    for d, (name, root) in enumerate(docs, 1):
        for a in root.iter():
            if _tag(a) != "a" or "#" not in (_attr(a, "href") or ""):
                continue
            label = _NOTE_LABEL.match(_SPACE.sub(" ", "".join(a.itertext())).strip())
            if not label:
                continue
            file, frag = _attr(a, "href").split("#", 1)
            target = ids.get((_resolve(name, file) if file else name, unquote(frag)))
            if target is None:
                continue
            while _tag(target) == "a" and not "".join(target.itertext()).strip() and not (target.tail or "").strip() \
                    and target.getnext() is not None:   # an empty marker just before the note (usual in Kindle books)
                target = target.getnext()
            holder = next((x for x in a.iterancestors() if _tag(x) in _BLOCK | {"li", "blockquote"} or _tag(x)[:1] == "h"
                           and len(_tag(x)) == 2), None)
            sure = "noteref" in _kind(a)
            if not sure:   # a number in the middle of a sentence – not one that starts its own line (that's a link back)
                before = ""
                if holder is not None:
                    for x in holder.iter():
                        if x is a:
                            break
                        before += x.text or ""
                    before += "".join(x.tail or "" for x in a.itersiblings(preceding=True))
                if not before.strip():
                    continue
            note = target
            while note is not None and _tag(note) not in ("p", "li", "aside", "div", "dd", "section", "tr", "footer"):
                note = note.getparent()
            if note is None or note is holder or holder is not None and note in holder.iterancestors():
                continue
            text = _SPACE.sub(" ", "".join(note.itertext())).strip()
            lab = label.group(1)
            starts = re.match(rf"[\[(]?\s*{re.escape(lab)}\s*[\])]?[.:)]?(?!\w)\s*", text)
            typed = any(_NOTE_TYPE.search(_kind(x)) for x in [note, target])
            if not (starts or typed) or not 0 < len(text.split()) <= 300 or any(_tag(x) in ("table", "pre", "h1", "h2")
                                                                                 for x in note.iter()):
                continue
            if note in by_note:
                refs[a] = (by_note[note], "")
                continue
            key = f"{d}-{lab}" if lab.isalnum() else f"{d}-n{len(refs) + 1}"
            base, again = key, 1
            while key in used:   # every chapter may start again from note 1
                again += 1
                key = f"{base}x{again}"
            used.add(key)
            by_note[note] = key
            refs[a] = (key, note)
            moved.add(note)
    return refs, moved, ids


def _note_text(note, label):
    w = _Page()
    w.children(note)
    w.flush()
    text = " ".join(t.replace("\n", " ") for k, t, _ in w.blocks if t)
    text = re.sub(rf"^(?:<sup>)?[\[(]?\s*{re.escape(label)}\s*[\])]?[.:)]?(?:</sup>)?[.:]?(?!\w)\s*", "", text)
    return re.sub(r"\s*(?:[↩⏎↑^]\ufe0e?|\[back\])\s*$", "", text).strip()


def _resolve(base, href):
    return posixpath.normpath(posixpath.join(posixpath.dirname(base), unquote(href))) if href else base


# ------------------------------------------------------------------ the contents list -> parts, chapters, sections
def _plan(toc):
    """toc: [(level, title)] in reading order. -> {index: "part" | "chapter" | depth number for a smaller section}."""
    nodes, stack, roots = [], [], []
    for n, (level, title) in enumerate(toc):
        node = dict(n=n, title=title, kids=[], level=level)
        while stack and stack[-1]["level"] >= level:
            stack.pop()
        (stack[-1]["kids"] if stack else roots).append(node)
        stack.append(node)
        nodes.append(node)
    role = {}
    while len(roots) == 1 and roots[0]["kids"]:   # the book's name with everything under it
        role[roots[0]["n"]] = None
        roots = roots[0]["kids"]
    if not any(r["kids"] for r in roots):
        heads = [r for r in roots if _PARTISH.match(r["title"])]
        chaps = [r for r in roots if re.match(rf"(?i)chapter\s+{_WORDNUM}\b", r["title"])]
        lone = [r for r in roots if r not in heads and r not in chaps]
        if len(chaps) >= 3 and len(lone) > 3 * len(chaps):   # an Act: CHAPTER I, 1. …, 2. …, CHAPTER II, …
            roots, cur = [], None
            for r in nodes:
                if r in lone and cur is not None and not _BACK.match(r["title"]):
                    cur["kids"].append(r)
                else:
                    roots.append(r)
                    cur = r if r in chaps else None
            heads = []
        if len(heads) >= 2:   # PART I, Chapter 1, Chapter 2, PART II, … all on one level
            new, cur = [], None
            for r in roots:
                if r in heads:
                    new.append(r)
                    cur = r
                elif cur is not None and not _BACK.match(r["title"]):
                    cur["kids"].append(r)
                else:
                    new.append(r)
                    cur = None
            roots = new

    def is_part(node):
        kids = node["kids"]
        if not kids:
            return False
        if _PARTISH.match(node["title"]):
            return True
        return not _CHAPISH.match(node["title"]) and len(kids) >= 2 and \
            sum(bool(re.match(rf"(?i)chapter\s+{_WORDNUM}\b|.*అధ్యాయ", k["title"])) for k in kids) >= 0.5 * len(kids)

    parts = [r for r in roots if is_part(r)]
    if len(parts) == 1 and not _PARTISH.match(parts[0]["title"]):   # only the book's own name: not a real part
        k = roots.index(parts[0])
        role[parts[0]["n"]] = None
        roots = roots[:k] + parts[0]["kids"] + roots[k + 1:]
        parts = [r for r in roots if is_part(r)]

    def small(node, depth):
        for k in node["kids"]:
            role[k["n"]] = min(depth, 5)
            small(k, depth + 1)

    def place(node):
        if is_part(node):
            role[node["n"]] = "part"
            for k in node["kids"]:
                place(k)
        else:
            role[node["n"]] = "chapter"
            small(node, 2)
    for r in roots:
        place(r)
    return role


def _norm(t):
    return re.findall(r"[^\W_]+", re.sub(r"<[^>]+>|[*`]", "", t or "").lower())


def _safe(t):
    return re.sub(r"\s+", " ", re.sub(r"-{2,}|[<>]", " ", _SIGNS.sub("", t or ""))).strip()[:160]


def _assemble(blocks, toc):
    """Blocks + the contents list -> Markdown with hidden part / chapter lines and a heading at every contents entry."""
    role = _plan([(lv, t) for lv, t in toc]) if toc else {}
    present = {x for k, _, x in blocks if k == "mark"}
    structured = sum(role.get(n) == "chapter" for n in present) >= 2
    if not structured:
        role = {}
    out, top = [], set()   # top: heading blocks that are chapter names
    blocks = list(blocks)
    for i, (kind, text, x) in enumerate(blocks):
        if kind != "mark":
            if text or kind == "page":
                out.append([kind, text, x, i in top])
            continue
        r = role.get(x)
        if not r:
            continue
        title = _safe(toc[x][1])
        want = _norm(title)
        if r in ("part", "chapter"):
            out.append(["struct", f"<!-- {r}: {title} -->", None, False])
        # is the name already printed here? (as a heading, or as an ordinary line that should be one)
        found, seen = False, 0
        for j in range(i + 1, min(len(blocks), i + 12)):
            k2, t2, x2 = blocks[j]
            if k2 == "mark":
                if role.get(x2) in ("part", "chapter") or seen:
                    break
                continue
            if k2 not in ("p", "h"):
                if k2 != "page":
                    break
                continue
            seen += 1
            have = _norm(t2)
            if seen > 4 or len(have) > max(24, 2 * len(want) + 6):
                break
            both = len(set(have) & set(want))
            if have and want and (both >= 0.7 * len(set(want)) and len(have) <= 2 * len(want) + 4
                                  or both >= 0.8 * len(set(have)) and (k2 == "h" or len(have) >= 2 or have == want)):
                level = 1 if r in ("part", "chapter") else r
                blocks[j] = ("h", _inline(re.sub(r"(?<!\\)\*+|`", "", t2.replace("\n", " "))), level)
                if level == 1:
                    top.add(j)
                found = True
                break
        if not found and want:
            level = 1 if r in ("part", "chapter") else r
            out.append(["h", title, level, level == 1])
    lines, last = [], None
    for kind, text, x, is_top in out:
        if kind == "h":
            level = min(6, x or 2)
            if structured:
                level = 1 if is_top else max(2, level)
            else:
                level = {1: 1, 2: 1, 3: 2, 4: 2}.get(level, 3)   # as the app has always read web and ebook headings
            text = "#" * level + " " + text
        elif kind == "page":
            if last == "page":
                lines.pop()
            text = f"<!-- page {x} -->"
        elif kind == "struct" and last == "page":   # the page starts with the chapter, so it belongs after its name
            lines.insert(-1, text)
            continue
        lines.append(("\n" if kind == "li" and last == "li" else "\n\n") + text)
        last = kind
    lines = [ln if ln.startswith("\n") else "\n\n" + ln for ln in lines]
    return "".join(lines).strip(), structured


def _build(docs, toc, page_ids=None):
    """docs: [(name, tree)], toc: [(level, title, name, id or "")], page_ids: {(name, id): number} -> (markdown, info)."""
    sys.setrecursionlimit(max(sys.getrecursionlimit(), 12000))
    refs, moved, ids = _find_notes(docs)
    notes = {}
    for a, (key, note) in refs.items():
        notes[a] = (key, _note_text(note, key.split("-", 1)[1].split("x")[0]) if note != "" else "")
    names = [n for n, _ in docs]
    top, inside = {}, {}
    for n, (_lv, _t, name, frag) in enumerate(toc):
        if name not in names:
            continue
        (inside.setdefault(name, {}).setdefault(frag, []) if frag and (name, frag) in ids else top.setdefault(name, [])).append(n)
    pages = {}
    for (name, i), num in (page_ids or {}).items():
        pages.setdefault(name, {})[i] = num
    blocks, given = [], 0
    for name, root in docs:
        body = next((x for x in root.iter() if _tag(x) == "body"), root)
        w = _Page(inside.get(name), pages.get(name), notes, moved)
        w.blocks += [("mark", "", n) for n in top.get(name, ())]
        if "" in pages.get(name, {}):
            w.blocks.append(("page", "", pages[name][""]))
        w.node(body)
        w.flush()
        blocks += w.blocks
        given += sum(_letters(t) for t in _all_text(body))
    # printed page numbers must run upwards, or they'd be misleading
    nums, high, tidy = [x for k, _, x in blocks if k == "page"], 0, []
    for b in blocks:
        if b[0] == "page":
            if len(nums) < 8 or b[2] <= high or b[2] > high + 400:
                continue
            high = b[2]
        tidy.append(b)
    md, structured = _assemble(tidy, [(lv, t) for lv, t, _, _ in toc])
    got = _letters(re.sub(r"<!--.*?-->", "", md))
    info = dict(ebook=True, structured=structured, letters=given, missed=max(0, 1 - got / given) if given else 0)
    return md, info


def _all_text(el):
    """Every piece of text a reader would see (for the "nothing missed" check)."""
    if not _tag(el) or _tag(el) in _SKIP or _tag(el) in ("math", "rp") or \
            _tag(el) == "nav" and re.search(r"page-list|landmarks", _kind(el)) or "pagebreak" in _kind(el):
        return
    yield el.text or ""
    for c in el:
        yield from _all_text(c)
        yield c.tail or ""


# ------------------------------------------------------------------ EPUB
class Epub:
    def __init__(self, path):
        from lxml import etree
        self.path, self.etree = path, etree
        try:
            self.zip = zipfile.ZipFile(path)
        except zipfile.BadZipFile:
            raise ValueError("badzipfile") from None
        self.names = {n.lower(): n for n in self.zip.namelist()}
        enc = self.read("META-INF/encryption.xml")
        if enc and [a for a in re.findall(rb'EncryptionMethod[^>]*Algorithm="([^"]+)"', enc)
                    if a not in (b"http://www.idpf.org/2008/embedding", b"http://ns.adobe.com/pdf/enc#RC")
                    and (b"rights" in b" ".join(x.encode() for x in self.zip.namelist()).lower() or b"xmlenc#aes" in a)]:
            raise _locked(path, "ebook-shop")
        box = self.xml("META-INF/container.xml")
        opf = next((e.get("full-path") for e in box.iter() if _tag(e) == "rootfile"), None) if box is not None else None
        opf = opf or next((n for n in self.zip.namelist() if n.lower().endswith(".opf")), None)
        self.opf_name = opf
        self.opf = self.xml(opf) if opf else None
        if self.opf is None:
            raise ValueError("corrupt: this EPUB has no book list")
        self.items = {}
        for e in self.opf.iter():
            if _tag(e) == "item" and e.get("href"):
                self.items[e.get("id")] = dict(name=_resolve(opf, e.get("href")), type=(e.get("media-type") or "").lower(),
                                               props=(e.get("properties") or "").split())
        self.spine = [self.items[e.get("idref")]["name"] for e in self.opf.iter()
                      if _tag(e) == "itemref" and e.get("idref") in self.items]

    def read(self, name):
        real = self.names.get((name or "").lower())
        if not real:
            return None
        if self.zip.getinfo(real).file_size > 300_000_000:
            raise ValueError("a page inside this book is far too big")
        return self.zip.read(real)

    def xml(self, name):
        data = self.read(name)
        if not data:
            return None
        try:
            return self.etree.fromstring(data, self.etree.XMLParser(resolve_entities=False, no_network=True, recover=True,
                                                                    huge_tree=True))
        except self.etree.XMLSyntaxError:
            return None

    def meta(self, name):
        return next((" ".join("".join(e.itertext()).split()) for e in self.opf.iter()
                     if _tag(e) == name and "dc" in str(e.tag).lower() and "".join(e.itertext()).strip()), "")

    def authors(self):
        names = [" ".join("".join(e.itertext()).split()) for e in self.opf.iter() if _tag(e) == "creator"]
        return ", ".join(dict.fromkeys(n for n in names if n))

    def cover(self):
        cid = next((e.get("content") for e in self.opf.iter() if _tag(e) == "meta" and e.get("name") == "cover"), None)
        pick = [i for i in self.items.values() if "cover-image" in i["props"]] + ([self.items[cid]] if cid in self.items else []) + \
               [i for i in self.items.values() if i["type"].startswith("image") and "cover" in i["name"].lower()]
        return next((d for i in pick if i["type"].startswith("image") and "svg" not in i["type"] and (d := self.read(i["name"]))), None)

    def contents(self):
        """-> ([(level, title, file, id)], {(file, id): printed page number})"""
        lists, pages = [], {}
        nav = next((i["name"] for i in self.items.values() if "nav" in i["props"]), None)
        root = parse_html(self.read(nav)) if nav and self.read(nav) else None
        if root is not None:
            toc = []

            def walk(ol, level):
                for li in ol:
                    if _tag(li) != "li":
                        continue
                    head = next((c for c in li if _tag(c) in ("a", "span")), None)
                    if head is None:
                        head = next((c for c in li.iter() if _tag(c) == "a"), None)
                    if head is not None:
                        href = head.get("href") or next((a.get("href") for a in li.iter() if _tag(a) == "a" and a.get("href")), "")
                        self._entry(toc, level, "".join(head.itertext()), nav, href)
                    for c in li:
                        if _tag(c) == "ol":
                            walk(c, level + 1)
            for el in root.iter():
                if _tag(el) == "nav":
                    ol = next((x for x in el.iter() if _tag(x) == "ol"), None)
                    if ol is None:
                        continue
                    if "page-list" in _kind(el):
                        for a in ol.iter():
                            if _tag(a) == "a":
                                self._page(pages, nav, a.get("href"), "".join(a.itertext()))
                    elif "toc" in _kind(el) or not _kind(el):
                        walk(ol, 1)
            lists.append(toc)
        ncx = next((i["name"] for i in self.items.values() if "ncx" in i["type"] or i["name"].lower().endswith(".ncx")), None)
        root = self.xml(ncx) if ncx else None
        if root is not None:
            toc = []

            def point(el, level):
                label = next((c for c in el if _tag(c) == "navlabel"), None)
                src = next((c.get("src") for c in el if _tag(c) == "content"), "")
                self._entry(toc, level, "".join(label.itertext()) if label is not None else "", ncx, src)
                for c in el:
                    if _tag(c) == "navpoint":
                        point(c, level + 1)
            for el in root.iter():
                if _tag(el) == "navmap":
                    for c in el:
                        if _tag(c) == "navpoint":
                            point(c, 1)
                elif _tag(el) == "pagetarget" and not pages:
                    pass
            if not pages:
                for el in root.iter():
                    if _tag(el) == "pagetarget":
                        self._page(pages, ncx, next((c.get("src") for c in el if _tag(c) == "content"), ""),
                                   el.get("value") or "".join(el.itertext()))
            lists.append(toc)
        return max(lists, key=len, default=[]), pages

    def _entry(self, toc, level, title, base, href):
        title = " ".join(title.split())
        file, _, frag = (href or "").partition("#")
        if title and href:
            toc.append((level, title, _resolve(base, file), unquote(frag)))

    def _page(self, pages, base, href, label):
        m = re.fullmatch(r"\s*(?:page\s*)?(\d{1,5})\s*", label or "", re.I)
        if m and href:
            file, _, frag = href.partition("#")
            pages[(_resolve(base, file), unquote(frag))] = int(m.group(1))


def read_epub(path):
    book = Epub(path)
    toc, pages = book.contents()
    docs = []
    for name in dict.fromkeys(book.spine):
        data = book.read(name)
        if data and data.strip():
            docs.append((name, parse_html(data)))
    if not docs:
        raise ValueError("corrupt: this EPUB has no pages")
    if not pages:   # no list of printed pages: the page signs inside the text, if there are any
        for name, root in docs:
            for el in root.iter():
                if isinstance(el.tag, str) and "pagebreak" in _kind(el) and el.get("id"):
                    m = re.fullmatch(r"\D{0,12}?0*(\d{1,5})", (el.get("title") or el.get("aria-label") or el.get("id")).strip())
                    if m:
                        pages[(name, el.get("id"))] = int(m.group(1))
    return _build(docs, toc, pages)


# ------------------------------------------------------------------ Kindle: MOBI, AZW, AZW3 (KF8), PRC
# Written from the public description of the format (MobileRead wiki) and the notes of the KindleUnpack project.
def _u16(b, o):
    return struct.unpack_from(">H", b, o)[0]


def _u32(b, o):
    return struct.unpack_from(">L", b, o)[0]


NONE = 0xFFFFFFFF


def _varint(b, o):
    """A number stored 7 bits at a time; the last byte has its top bit set. -> (value, bytes used)"""
    v = n = 0
    while o + n < len(b):
        c = b[o + n]
        n += 1
        v = v << 7 | c & 0x7F
        if c & 0x80:
            break
    return v, n


def _palmdoc(b):
    out, i, n = bytearray(), 0, len(b)
    while i < n:
        c = b[i]
        i += 1
        if c == 0 or 9 <= c <= 0x7F:
            out.append(c)
        elif c <= 8:
            out += b[i:i + c]
            i += c
        elif c >= 0xC0:
            out += bytes((32, c ^ 0x80))
        elif i < n:
            pair = c << 8 | b[i]
            i += 1
            back, count = pair >> 3 & 0x7FF, (pair & 7) + 3
            if not back or back > len(out):
                continue
            for _ in range(count):
                out.append(out[-back])
    return bytes(out)


class _Huff:
    """The stronger packing some Kindle books use: a table of codes (HUFF) and lists of phrases (CDIC)."""

    def __init__(self, records):
        huff = records[0]
        if huff[:4] != b"HUFF":
            raise ValueError("corrupt: Kindle packing table")
        a, b = _u32(huff, 8), _u32(huff, 12)
        self.short = [(v & 0x1F, bool(v & 0x80), ((v >> 8) + 1 << 32 - (v & 0x1F)) - 1 if v & 0x1F else 0)
                      for v in struct.unpack_from(">256L", huff, a)]
        limits = struct.unpack_from(">64L", huff, b)
        self.low = [0] + [limits[2 * k] << 31 - k for k in range(32)]
        self.high = [0] + [(limits[2 * k + 1] + 1 << 31 - k) - 1 for k in range(32)]
        self.phrases = []
        for rec in records[1:]:
            if rec[:4] != b"CDIC":
                raise ValueError("corrupt: Kindle phrase list")
            total, bits = _u32(rec, 8), _u32(rec, 12)
            for k in range(min(1 << bits, total - len(self.phrases))):
                at = 16 + _u16(rec, 16 + 2 * k)
                size = _u16(rec, at)
                self.phrases.append((rec[at + 2:at + 2 + (size & 0x7FFF)], bool(size & 0x8000)))

    def unpack(self, data, depth=0):
        if depth > 30:
            raise ValueError("corrupt: Kindle phrases")
        left, bits, out = len(data) * 8, int.from_bytes(data + b"\0" * 8, "big"), []
        total = left + 64
        at = 0
        while left > 0:
            code = bits >> total - at - 32 & 0xFFFFFFFF
            size, done, high = self.short[code >> 24]
            if not done:
                size = max(size, 1)
                while size < 32 and code < self.low[size]:
                    size += 1
                high = self.high[size]
            if not size:
                raise ValueError("corrupt: Kindle codes")
            at += size
            left -= size
            if left < 0:
                break
            n = high - code >> 32 - size
            text, plain = self.phrases[n]
            if not plain:
                text = self.unpack(text, depth + 1)
                self.phrases[n] = (text, True)
            out.append(text)
        return b"".join(out)


class Kindle:
    def __init__(self, path):
        self.path = path
        b = Path(path).read_bytes()
        if b[:4] == b"CONT" or b[:4] == b"\xeaDRM" or b[:8] == b"\xeaDRMION\xee":
            if b[:4] != b"CONT":
                raise _locked(path, "Kindle")
            raise ValueError(f"“{Path(path).name}”: " + UNSUPPORTED[".kfx"] + ".")
        if b[:3] == b"TPZ" or b[60:68] == b"TOPAZTPZ":
            raise ValueError(f"“{Path(path).name}” is a very old kind of Kindle book (Topaz) that can't be read. "
                             "Use an EPUB, PDF or AZW3 copy.")
        if len(b) < 80 or b[60:68] not in (b"BOOKMOBI", b"TEXtREAd"):
            raise ValueError("corrupt: not a Kindle book")
        n = _u16(b, 76)
        starts = [_u32(b, 78 + 8 * k) for k in range(n)] + [len(b)]
        self.recs = [b[starts[k]:starts[k + 1]] for k in range(n)]
        self.old_palm = b[60:68] == b"TEXtREAd"
        self.head(0)
        self.first = self.start, self.image0, dict(self.exth)
        edge = self.exth.get(121)
        if self.version != 8 and edge and len(edge[0]) == 4:   # old and new versions of the book in one file: take the new
            k = _u32(edge[0], 0)
            if k != NONE and 0 < k < n and self.recs[k][16:20] == b"MOBI":
                self.head(k)
        if self.crypt:
            raise _locked(path, "Kindle")

    def head(self, start):
        h = self.recs[start]
        self.start, self.h = start, h
        self.packing, self.count, self.crypt = _u16(h, 0), _u16(h, 8), _u16(h, 12) if len(h) >= 14 else 0
        self.version, self.exth, self.enc, self.title, self.trail, self.image0 = 0, {}, "cp1252", "", 0, NONE
        if self.old_palm or h[16:20] != b"MOBI":
            return
        size = _u32(h, 20)
        self.enc = "utf-8" if _u32(h, 28) == 65001 else "cp1252"
        self.version = _u32(h, 36)
        self.title = h[_u32(h, 84):][:_u32(h, 88)].decode(self.enc, "replace")
        self.image0 = _u32(h, 108)
        self.trail = _u16(h, 242) if size >= 0xE4 and len(h) >= 244 else 0
        if _u32(h, 128) & 0x40:
            o = 16 + size
            if h[o:o + 4] == b"EXTH":
                at = o + 12
                for _ in range(_u32(h, o + 8)):
                    kind, n = _u32(h, at), _u32(h, at + 4)
                    if n < 8:
                        break
                    self.exth.setdefault(kind, []).append(h[at + 8:at + n])
                    at += n

    def num(self, o):
        """A record number from the header, counted from the start of this version of the book."""
        if len(self.h) < o + 4 or 16 + _u32(self.h, 20) < o + 4:
            return None
        v = _u32(self.h, o)
        return None if v == NONE or self.start + v >= len(self.recs) else self.start + v

    def text(self):
        if self.packing == 17480:
            at, n = _u32(self.h, 112), _u32(self.h, 116)
            unpack = _Huff(self.recs[self.start + at:self.start + at + n]).unpack
        elif self.packing == 2:
            unpack = _palmdoc
        elif self.packing == 1:
            unpack = bytes
        else:
            raise ValueError("corrupt: unknown Kindle packing")
        out = []
        for r in self.recs[self.start + 1:self.start + 1 + self.count]:
            flags = self.trail >> 1
            while flags:
                if flags & 1:
                    size = 0
                    for c in r[-4:]:
                        if c & 0x80:
                            size = 0
                        size = size << 7 | c & 0x7F
                    r = r[:-size] if size else r
                flags >>= 1
            if self.trail & 1 and r:
                r = r[:-((r[-1] & 3) + 1)]
            out.append(unpack(r))
        return b"".join(out)

    def index(self, at):
        """One of the book's lists (contents, page pieces …) -> [(name, {tag: [numbers]})], {offset: words}."""
        if at is None or self.recs[at][:4] != b"INDX":
            return [], {}
        head = self.recs[at]
        size, count, nwords = _u32(head, 4), _u32(head, 24), _u32(head, 52)
        words = {}
        for k in range(nwords):
            rec, o = self.recs[at + count + 1 + k], 0
            while o < len(rec) and rec[o]:
                n, used = _varint(rec, o)
                words[o + k * 0x10000] = rec[o + used:o + used + n]
                o += used + n
        tags, controls = [], 0
        if head[size:size + 4] == b"TAGX":
            end, controls = _u32(head, size + 4), _u32(head, size + 8)
            tags = [tuple(head[size + k:size + k + 4]) for k in range(12, end, 4)]
        out = []
        for k in range(count):
            rec = self.recs[at + 1 + k]
            idxt, n = _u32(rec, 20), _u32(rec, 24)
            spots = [_u16(rec, idxt + 4 + 2 * j) for j in range(n)] + [idxt]
            for a, b in zip(spots, spots[1:]):
                name = rec[a + 1:a + 1 + rec[a]]
                out.append((name, self._tags(rec, a + 1 + rec[a], tags, controls)))
        return out, words

    @staticmethod
    def _tags(rec, at, tags, controls):
        data, k, todo, got = at + controls, 0, [], {}
        for tag, each, mask, end in tags:
            if end == 1:
                k += 1
                continue
            v = rec[at + k] & mask
            if not v:
                continue
            if v == mask and bin(mask).count("1") > 1:
                size, used = _varint(rec, data)
                data += used
                todo.append((tag, each, None, size))
            else:
                todo.append((tag, each, 1 if v == mask else v >> (mask & -mask).bit_length() - 1, None))
        for tag, each, n, size in todo:
            vals = []
            if n is not None:
                for _ in range(n * each):
                    v, used = _varint(rec, data)
                    data += used
                    vals.append(v)
            else:
                stop = data + size
                while data < stop:
                    v, used = _varint(rec, data)
                    data += used
                    vals.append(v)
            got[tag] = vals
        return got

    def contents(self):
        """The Kindle's own contents list: [(level, title, place)] – place is a byte (old books) or (piece, offset)."""
        rows, words = self.index(self.num(244))
        out = []
        for _name, t in rows:
            title = words.get((t.get(3) or [None])[0], b"").decode(self.enc, "replace")
            place = tuple(t[6][:2]) if len(t.get(6, ())) >= 2 else (t.get(1) or [None])[0]
            if title.strip() and place is not None:
                out.append((title, place, (t.get(4) or [0])[0], (t.get(21) or [None])[0], (t.get(22) or [None])[0],
                            (t.get(23) or [None])[0]))
        # stored level by level: put children under their parent again
        if len(out) != len(rows):
            return [(lv + 1, " ".join(t.split()), p) for t, p, lv, *_ in out]
        res = []

        def add(k, seen):
            t, p, lv, _up, a, b = out[k]
            res.append((lv + 1, " ".join(t.split()), p))
            if a is not None and b is not None:
                for c in range(a, min(b + 1, len(out))):
                    if c not in seen and out[c][2] > lv:
                        add(c, seen | {k})
        for k, row in enumerate(out):
            if row[2] == 0:
                add(k, {k})
        return res if len(res) == len(out) else [(lv + 1, " ".join(t.split()), p) for t, p, lv, *_ in out]

    def details(self):
        get = lambda k: [v.decode(self.enc, "replace").strip() for v in self.exth.get(k, [])]  # noqa: E731
        title = (get(503) or [self.title.strip()])[0]
        start, image0, exth = self.start, self.image0, self.exth
        cover = None
        for k in (201, 202):
            v = exth.get(k)
            if v and len(v[0]) == 4 and image0 != NONE:
                for base in (start + image0, self.first[1]):
                    n = base + _u32(v[0], 0) if base != NONE else -1
                    if 0 <= n < len(self.recs) and self.recs[n][:3] in (b"\xff\xd8\xff", b"\x89PN", b"GIF"):
                        cover = self.recs[n]
                        break
            if cover:
                break
        return title, ", ".join(dict.fromkeys(a for a in get(100) if a)), cover

    # ---- the text as pages, with marks where the contents list and the footnote links point
    def docs(self):
        raw = self.text()
        toc = self.contents()
        return self._new(raw, toc) if self.version == 8 else self._old(raw, toc)

    def _old(self, raw, toc):
        low = raw.lower()
        if not toc:   # no list in the file: the book's printed contents page, if the book says where it is
            m = re.search(rb'<reference[^>]*type="?toc"?[^>]*>', low)
            m = m and re.search(rb'filepos="?0*(\d+)', m.group(0))
            if m:
                a = int(m.group(1))
                b = low.find(b"<mbp:pagebreak", a + 20)
                page = raw[a:b if b > 0 else a + 200000]
                for x in re.finditer(rb'<a\b[^>]*filepos="?0*(\d+)"?[^>]*>(.*?)</a>', page, re.S | re.I):
                    t = " ".join(_html.unescape(re.sub(r"<[^>]+>", " ", x.group(2).decode(self.enc, "replace"))).split())
                    if t:
                        toc.append((1, t, int(x.group(1))))
        spots = {int(x) for x in re.findall(rb'filepos="?0*(\d+)', low)} | {p for _, _, p in toc if isinstance(p, int)}
        raw = _insert(raw, {p: f'<a id="fp{p}"></a>' for p in spots if 0 <= p <= len(raw)})
        s = raw.decode(self.enc, "replace")
        s = re.sub(r'filepos\s*=\s*"?0*(\d+)"?', r'href="#fp\1"', s, flags=re.I)
        s = re.sub(r"<(/?)mbp:pagebreak\b[^>]*>", "<hr/>", s, flags=re.I)
        s = re.sub(r"<guide\b.*?</guide>", "", s, flags=re.S | re.I)
        return [("book", parse_html(f"<html><body>{re.sub(r'(?is)</?(?:html|body)[^>]*>', '', s)}</body></html>"))], \
            [(lv, t, "book", f"fp{p}") for lv, t, p in toc if isinstance(p, int)]

    def _new(self, raw, toc):
        fdst = self.num(192)
        if fdst is not None and self.recs[fdst][:4] == b"FDST" and _u32(self.recs[fdst], 8) > 1:
            raw = raw[:_u32(self.recs[fdst], 16)]   # the first stream is the text; the rest is styles and drawings
        frags, _ = self.index(self.num(248))
        skels, _ = self.index(self.num(252))
        frags = [(int(re.sub(rb"\D", b"", n) or 0), t[6][1]) for n, t in frags if len(t.get(6, ())) >= 2]
        parts, f = [], 0
        for _n, t in skels:
            pos, size = t[6][0], t[6][1]
            body, at = raw[pos:pos + size], pos + size
            for ins, length in frags[f:f + t[1][0]]:
                k = max(0, min(ins - pos, len(body)))
                body = body[:k] + raw[at:at + length] + body[k:]
                at += length
            f += t[1][0]
            parts.append((pos, body))
        if not parts:
            parts = [(0, raw)]

        def place(piece, off):
            if piece >= len(frags):
                return None
            p = frags[piece][0] + off
            k = max((i for i, (a, _b) in enumerate(parts) if a <= p), default=0)
            return k, min(p - parts[k][0], len(parts[k][1]))

        want = {i: {} for i in range(len(parts))}

        def spot(piece, off):
            w = place(piece, off)
            if w is None:
                return None
            want[w[0]][w[1]] = f'<a id="k{w[1]}"></a>'
            return f"part{w[0]}", f"k{w[1]}"

        b32 = lambda x: int(x, 32)  # noqa: E731
        link = re.compile(rb"kindle:pos:fid:([0-9A-Va-v]+):off:([0-9A-Va-v]+)")
        where = {m: spot(b32(m[0]), b32(m[1])) for _p, body in parts for m in link.findall(body)}
        entries = [(lv, t, *(spot(*p) or ("", ""))) for lv, t, p in toc if isinstance(p, tuple)]
        docs = []
        for i, (_p, body) in enumerate(parts):
            body = _insert(body, want[i])
            body = link.sub(lambda m: "#".join(where[m.groups()]).encode() if where.get(m.groups()) else b"", body)
            docs.append((f"part{i}", parse_html(body.decode(self.enc, "replace"))))
        return docs, entries


def _insert(raw, marks):
    """Put small marks into the text at the given bytes – never inside a <tag …>."""
    out, last = [], 0
    for p in sorted(marks):
        a = raw.rfind(b"<", 0, p + 1 if raw[p:p + 1] == b"<" else p)
        if a >= 0 and raw.find(b">", a) >= p:
            p2 = a
        else:
            p2 = p
            while p2 < len(raw) and raw[p2] & 0xC0 == 0x80:   # not inside a letter made of several bytes
                p2 += 1
        p2 = max(p2, last)
        head = raw[p2:p2 + 12].lower()
        if head.startswith((b"<html", b"<body", b"<head", b"<?xml", b"<!doc")):   # the page's start: go inside its body
            b = re.compile(rb"<body[^>]*>", re.I).search(raw, p2)
            p2 = b.end() if b else p2
        out += [raw[last:p2], marks[p].encode()]
        last = p2
    return b"".join(out) + raw[last:]


def read_kindle(path):
    book = Kindle(path)
    docs, toc = book.docs()
    return _build(docs, toc)


# ------------------------------------------------------------------ FictionBook
def _fb2_root(path):
    from lxml import etree
    data = Path(path).read_bytes()
    if data[:2] == b"PK":
        with zipfile.ZipFile(path) as z:
            data = z.read(next(n for n in z.namelist() if n.lower().endswith(".fb2")))
    return etree.fromstring(data, etree.XMLParser(resolve_entities=False, no_network=True, recover=True, huge_tree=True))


def read_fb2(path):
    root = _fb2_root(path)
    toc = []
    names = {"emphasis": "em", "v": "p", "subtitle": "h5", "text-author": "p", "cite": "blockquote", "epigraph": "blockquote",
             "stanza": "div", "poem": "div", "strikethrough": "span", "empty-line": "hr", "annotation": "div", "style": "span"}
    notes = [b for b in root if _tag(b) == "body" and (b.get("name") or "").lower() in ("notes", "comments", "footnotes")]

    def walk(el, level, body):
        for c in list(el):
            t = _tag(c)
            if not t:
                continue
            if t == "section":
                head = next((x for x in c if _tag(x) == "title"), None)
                if body in notes and c.get("id"):
                    c.set("role", "doc-footnote")
                if head is not None and body not in notes:
                    c.set("id", c.get("id") or f"akb{len(toc)}")
                    toc.append((level, " ".join(" ".join(head.itertext()).split()), "book", c.get("id")))
                walk(c, level + (head is not None), body)
            elif t == "title" and body in notes and _tag(el) == "section":
                c.tag = "span"   # a note's number
                walk(c, level, body)
            elif t == "title":
                ps = [" ".join("".join(x.itertext()).split()) for x in c if _tag(x) in ("p", "empty-line")]
                for x in list(c):
                    c.remove(x)
                c.tag, c.text = f"h{min(level, 5) if _tag(el) == 'body' else min(max(level - 1, 1), 5)}", " – ".join(p for p in ps if p)
            else:
                c.tag = names.get(t, t)
                walk(c, level, body)
    bodies = [b for b in root if _tag(b) == "body"]
    for b in bodies:
        walk(b, 1, b)
    for b in bodies:
        for x in b.iter():
            if isinstance(x.tag, str) and "}" in x.tag:
                x.tag = x.tag.rsplit("}", 1)[1]
    from lxml import etree
    page = etree.Element("body")
    for b in bodies:
        b.tag = "div"
        page.append(b)
    return _build([("book", page)], toc)


# ------------------------------------------------------------------ saved web pages
def _web_pages(path):
    """[(name, the page's code)]"""
    p, ext = Path(path), Path(path).suffix.lower()
    if ext == ".htmlz":
        with zipfile.ZipFile(p) as z:
            names = sorted((n for n in z.namelist() if n.lower().endswith((".html", ".htm", ".xhtml"))), key=_natural)
            pages = [(n, z.read(n)) for n in names]
    elif ext == ".webarchive":
        import plistlib
        main = plistlib.loads(p.read_bytes())["WebMainResource"]
        data = main["WebResourceData"]
        pages = [("page", data.decode(main.get("WebResourceTextEncodingName") or "utf-8", "replace"))]
    elif ext in (".mht", ".mhtml"):
        import email
        import email.policy
        msg = email.message_from_bytes(p.read_bytes(), policy=email.policy.default)
        part = next((x for x in msg.walk() if x.get_content_type() in ("text/html", "application/xhtml+xml")), None)
        if part is None:
            raise ValueError("corrupt: no page inside")
        pages = [("page", part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "replace"))]
    else:
        pages = [("page", p.read_bytes())]
    return pages


def read_web(path):
    return _build([(n, parse_html(d)) for n, d in _web_pages(path)], [])


# ------------------------------------------------------------------ comics and page pictures in one file
def _natural(name):
    return [int(x) if x.isdigit() else x.lower() for x in re.split(r"(\d+)", name)]


def pictures_to_pdf(path, folder):
    """The pictures inside a .cbz / .cbr / .cb7, in order, as a PDF for the app's own scanner."""
    import pymupdf
    from PIL import Image
    pics = []
    if zipfile.is_zipfile(path):
        z = zipfile.ZipFile(path)
        if any(i.flag_bits & 1 for i in z.infolist()):
            raise ValueError("password")
        pics = [(n, lambda n=n: z.read(n)) for n in z.namelist()]
    else:   # RAR and 7-Zip, with the unpacker that comes with macOS
        box = Path(folder) / "pages"
        box.mkdir()
        r = subprocess.run(["/usr/bin/bsdtar", "-xf", str(path), "-C", str(box)], capture_output=True, text=True)
        pics = [(str(f.relative_to(box)), f.read_bytes) for f in box.rglob("*") if f.is_file() and not f.is_symlink()]
        if r.returncode and not pics:
            raise ValueError("password" if "encrypt" in r.stderr.lower() or "passphrase" in r.stderr.lower() else "corrupt")
    pics = sorted(((n, get) for n, get in pics if n.lower().endswith(PICTURES) and "__MACOSX" not in n
                   and not n.rsplit("/", 1)[-1].startswith(".")), key=lambda x: _natural(x[0]))
    if not pics:
        raise ValueError(f"“{Path(path).name}” has no page pictures inside, so there's nothing to read. "
                         "If it holds a book file, unzip it first and add that file.")
    try:
        import pillow_heif
        pillow_heif.register_heif_opener()
    except Exception:
        pass
    doc = pymupdf.open()
    for _n, get in pics:
        try:
            im = Image.open(io.BytesIO(get()))
            im = im.convert("RGB")
        except Exception:
            continue
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=92)
        w, h = im.width * 72 / 200, im.height * 72 / 200   # the scanner looks at 200 dots per inch: full sharpness
        doc.new_page(width=max(w, 10), height=max(h, 10)).insert_image(pymupdf.Rect(0, 0, max(w, 10), max(h, 10)),
                                                                       stream=buf.getvalue())
    if not doc.page_count:
        raise ValueError("corrupt: the pictures can't be opened")
    out = Path(folder) / "pages.pdf"
    doc.save(str(out))
    return out


# ------------------------------------------------------------------ what the rest of the app calls
def read(path, progress=None, scan_mode="auto", lang="auto", finish=True):
    """-> (markdown, info) for every type in EBOOK_TYPES and COMIC_TYPES."""
    p = Path(path)
    ext = p.suffix.lower()
    say = progress or (lambda *a: None)
    try:
        if ext in COMIC_TYPES:
            from vs_readers import read_pdf
            say(0.02, "Opening the pages…")
            with tempfile.TemporaryDirectory() as tmp:
                pdf = pictures_to_pdf(p, tmp)
                if scan_mode == "never":
                    raise ValueError(f"“{p.name}” holds pictures of pages, so it needs scanning. Set Scanning to Auto.")
                return read_pdf(pdf, progress or (lambda *a: None), scan_mode, lang, finish)
        say(0.1, "Opening the book…")
        md, info = {**dict.fromkeys(KINDLE_TYPES, read_kindle), **dict.fromkeys(FB2_TYPES, read_fb2),
                    **dict.fromkeys(WEB_TYPES, read_web), ".epub": read_epub}[ext](p)
    except (Locked, KeyboardInterrupt):
        raise
    except Exception as e:
        if isinstance(e, ValueError) and "“" in str(e):   # already in plain words
            raise
        md, info = _other_way(p, ext), dict(ebook=True, structured=False, missed=0, simple=True)
        if not md.strip():
            from vs_convert import nice_error
            raise ValueError(nice_error(p, e)) from None
    info.update(pages=1, scanned=0, unreadable=0)
    return (f"{EBOOK_MARK}\n\n{md}" if md.strip() else ""), info


def _other_way(path, ext):
    """A damaged or unusual book: the plain text from another reader, so the book isn't refused outright."""
    try:
        if ext in {".epub", ".mobi", ".prc", ".fb2", ".azw"}:
            import pymupdf
            kind = {".epub": "epub", ".fb2": "fb2"}.get(ext, "mobi")
            doc = pymupdf.open(stream=Path(path).read_bytes(), filetype=kind)
            return "\n\n".join(re.sub(r"(?<!\n)\n(?!\n)", " ", p.get_text("text")) for p in doc)
    except Exception:
        pass
    return ""


def details(path):
    """(title, author, cover bytes or None)"""
    ext = Path(path).suffix.lower()
    if ext == ".epub":
        b = Epub(path)
        return b.meta("title"), b.authors(), b.cover()
    if ext in KINDLE_TYPES:
        return Kindle(path).details()
    if ext in FB2_TYPES:
        root = _fb2_root(path)
        info = next((x for x in root.iter() if _tag(x) == "title-info"), root)
        title = next((" ".join("".join(x.itertext()).split()) for x in info if _tag(x) == "book-title"), "")
        names = [" ".join(" ".join("".join(y.itertext()).split()) for k in ("first-name", "middle-name", "last-name")
                          for y in x if _tag(y) == k).strip() for x in info if _tag(x) == "author"]
        cover = None
        ref = next((_attr(i, "href") for c in info if _tag(c) == "coverpage" for i in c if _tag(i) == "image"), None)
        if ref:
            import base64
            cover = next((base64.b64decode("".join(b.itertext())) for b in root if _tag(b) == "binary"
                          and b.get("id") == ref.lstrip("#")), None)
        return title, ", ".join(n for n in names if n), cover
    if ext in COMIC_TYPES and zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            pics = sorted((n for n in z.namelist() if n.lower().endswith(PICTURES) and "__MACOSX" not in n), key=_natural)
            return "", "", z.read(pics[0]) if pics else None
    if ext in WEB_TYPES:
        root = parse_html(_web_pages(path)[0][1])
        return next((" ".join("".join(x.itertext()).split()) for x in root.iter() if _tag(x) == "title"), ""), "", None
    return "", "", None
