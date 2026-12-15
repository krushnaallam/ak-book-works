"""Telugu (and other Indian-language) scanning with IndicOCR by Bodhan AI & AI4Bharat.

Runs on the Mac's graphics chip (MPS) when it can, otherwise the CPU. Loaded only when needed,
because the reading model is about 1.7 GB.
"""
import os
import re
import tempfile
import threading
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODEL_DIR = ROOT / "models" / "indic-ocr"
_lock = threading.Lock()
_ocr = None
_device = None


def available():
    if (MODEL_DIR / ".downloading").exists():  # vs_models.scanner() hasn't finished yet
        return False
    return (MODEL_DIR / "indic_ocr.py").exists() and \
        (MODEL_DIR / "weights" / "ocr" / "model-00001-of-00001.safetensors").exists() and \
        (MODEL_DIR / "weights" / "layout" / "model.safetensors").exists()


def device():
    return _device or "not loaded"


def _load():
    global _ocr, _device
    if _ocr is None:
        os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")  # any op MPS lacks runs on the CPU
        import sys
        import torch
        if str(MODEL_DIR) not in sys.path:
            sys.path.insert(0, str(MODEL_DIR))
        from indic_ocr import IndicOCR
        _device = "mps" if torch.backends.mps.is_available() else "cpu"
        _ocr = IndicOCR.from_pretrained(str(MODEL_DIR), device=_device, table_format="markdown")
    return _ocr


def ocr_image(img):
    """A PIL image of one page -> Markdown text."""
    if not available():
        raise RuntimeError("the Telugu scanner isn't installed")
    with _lock:  # one page at a time – the model is big
        ocr = _load()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "page.png"
            img.convert("RGB").save(path)
            page = ocr.parse(str(path))
    md = _from_blocks(page.get("blocks") or [])
    if md is None:  # no layout came back – use the model's own Markdown
        md = page.get("markdown") or ""
    md = md.replace("▁", " ")  # the model writes spaces as ▁
    md = re.sub(r"[ \t]{2,}", " ", md)
    md = re.sub(r"\n{3,}", "\n\n", md)
    return md.strip()  # (the old-print ్ర fix runs later on the whole book: fix_brackets)


# The scanner labels every part of the page. Running heads, page numbers and folios (the book's title
# printed at the top of each page) are clutter in an audiobook, so they are left out here – exactly,
# by what the scanner saw on the page, not by guessing from the text.
_SKIP_TYPES = {"PageHeader", "PageFooter", "PageNumber"}
_SKIP_LABELS = {"header", "footer", "page-number", "folio", "advertisement", "website-link"}


def _scanner_helpers():
    """IndicOCR's own clean-up steps (rejoin hyphenated line breaks, tidy maths) and its list of picture-only
    block types, from the scanner's folder."""
    import sys
    if str(MODEL_DIR) not in sys.path:
        sys.path.insert(0, str(MODEL_DIR))
    try:
        from idp_reconstruct import dehyphenate, repair_math
        from idp_contract import DROP_TYPES
        return dehyphenate, repair_math, set(DROP_TYPES)
    except Exception:
        return (lambda t: t), (lambda t: t), set()


def _same_line(a, b):
    """How much two boxes [x0, y0, x1, y1] share the same line (0..1)."""
    top, bottom = max(a[1], b[1]), min(a[3], b[3])
    return max(0.0, bottom - top) / max(1.0, min(a[3] - a[1], b[3] - b[1]))


def _from_blocks(blocks):
    """Scanner blocks (in reading order) -> Markdown, or None if there are none.

    A short block printed on the same line as the page number is the running title even when the scanner
    labelled it a heading (it does that on some pages) – it is left out too."""
    if not blocks:
        return None
    dehyphenate, repair_math, drop_types = _scanner_helpers()
    numbers = [b.get("bbox_xyxy") for b in blocks if b.get("type") == "PageNumber" and b.get("bbox_xyxy")]
    out = []
    for b in sorted(blocks, key=lambda b: b.get("order", 0)):
        text = (b.get("text") or "").strip()
        kind = b.get("type")
        if not text or kind in drop_types:
            continue
        if kind in _SKIP_TYPES or str(b.get("label", "")).lower() in _SKIP_LABELS:
            continue
        box = b.get("bbox_xyxy")
        if box and numbers and "\n" not in text and len(text.replace("▁", " ").split()) <= 6 and \
                any(_same_line(box, n) >= 0.5 for n in numbers):
            continue  # running title on the page-number line
        if kind == "Equation" and "$" not in text and not text.startswith(("$", "\\[", "\\(")):
            text = f"$${text}$$"
        if kind == "Title":
            text = "# " + re.sub(r"\s*\n\s*", " ", text)
        elif kind == "SectionHeader":
            text = "## " + re.sub(r"\s*\n\s*", " ", text)
        out.append(text)
    return repair_math(dehyphenate("\n\n".join(out)))


# --------------------------------------------------- Telugu text fixes for the voice
_CONS = "క-హ"  # Telugu consonants
_VATTU_BRACKET = re.compile(rf"(?m)^([(\[])((?:[{_CONS}]్)*[{_CONS}])")
_SPEAKER = re.compile(r"^[^\s:()\[\]]{1,12}\s?:")  # a play's speaker tag, e.g. "బ్రా :"


def _closes(text):
    """Does a bracket opened just before `text` close in it? Inner pairs – '(1922)' – are skipped."""
    depth = 1
    for m in re.finditer(r"[()\[\]]", text):
        depth += 1 if m.group(0) in "([" else -1
        if depth == 0:
            return True
    return False


def speaker_tags(md):
    """Speaker names a play-style book writes WITHOUT a bracket at the start of a line ('బ్రా : …')."""
    return {m.group(1) for m in re.finditer(r"(?m)^([ఀ-౿]{1,12})\s?:", md)}


def fix_page(md, more="", speakers=frozenset()):
    """Fixes for one scanned Telugu page (more = the next page's text, speakers = speaker_tags of the book).

    Old typefaces print the 'ra' sign (్ర) to the LEFT of its letter; at the start of a line the scanner
    sometimes reads it as a bracket: '(బాన్ సన్' is really 'బ్రాన్ సన్', '(స్తీ' is 'స్త్రీ'. A bracket at the
    start of a line, glued to a letter, is put back as ్ర unless it is a real one:
    - a speaker tag ('[బా : …') is a misread when the book uses that speaker without a bracket ('బ్రా : …');
      otherwise it is real when it is closed – '(గమనిక: …)', '[ప్రవేశం: రాముడు]' (inner pairs skipped);
    - any other bracket is real when it closes further down the page or on the next page (a stage
      direction running over the page break)."""
    out = []
    paras = md.split("\n\n")
    for k, p in enumerate(paras):
        if "(" not in p and "[" not in p:
            out.append(p)
            continue

        def repl(m, p=p, k=k):
            opener, cluster = m.group(1), m.group(2)
            rest = p[m.end():] + "\n\n" + "\n\n".join(paras[k + 1:])
            tag = _SPEAKER.match(p[m.start(2):])
            if tag:
                name = tag.group(0).rstrip(" :")
                fixed_name = name if cluster.endswith("్ర") else cluster + "్ర" + name[len(cluster):]
                real = fixed_name not in speakers and _closes(rest + "\n\n" + more)
            else:  # closed later on this page – or on the next one
                real = _closes(rest + "\n\n" + more)
            if real:
                return m.group(0)
            if cluster.endswith("్ర"):
                return cluster  # the scanner already read the ్ర – just drop the bracket
            return cluster + "్ర"

        fixed = _VATTU_BRACKET.sub(repl, p)
        # '[బ్రా : …]' – the scanner sometimes adds a closing bracket at the end of the speaker's line too
        if fixed != p and _SPEAKER.match(fixed) and fixed.rstrip()[-1:] in ")]" and \
                fixed.count("(") + fixed.count("[") < fixed.count(")") + fixed.count("]"):
            fixed = fixed.rstrip()[:-1]
        out.append(fixed)
    return "\n\n".join(out)


_PAGE_MARK = re.compile(r"(<!-- page (\d+) -->)")


def fix_brackets(md, pages=None, more="", speakers=None):
    """The old-print ్ర fix (fix_page) for a whole book, each page seeing the next one.
    pages = the page numbers read by the Telugu scanner (None: all); more = text that follows this part."""
    if "(" not in md and "[" not in md:
        return md
    if speakers is None:
        speakers = speaker_tags(md + "\n" + more)
    bits = _PAGE_MARK.split(md)  # text, marker, number, text, marker, number, text …
    for i in range(0, len(bits), 3):
        if "(" not in bits[i] and "[" not in bits[i]:
            continue
        if pages is not None and (i == 0 or int(bits[i - 1]) not in pages):
            continue
        nxt = bits[i + 3] if i + 3 < len(bits) else more
        bits[i] = fix_page(bits[i], more=nxt, speakers=speakers)
    return "".join(b for j, b in enumerate(bits) if j % 3 != 2)  # (the page number is inside the marker)


_TE_WORD = re.compile(r"[ఀ-౿]")
_SIGN_START = re.compile(r"^[ఁ-ఃా-్ౕౖ]")  # a vowel sign / virama can't begin a word
_PUNCT = "\"'“”‘’.,!?;:-–—()[]।|"
_VOWEL_START = re.compile(r"^[\"“‘']?[అ-ఔౠౡ]")  # a full vowel letter only ever begins a word
_GEMINATE_START = re.compile(r"^([క-హ])్\1")  # a doubled letter (య్య, క్క…) never begins a word
_CLUSTER_START = re.compile(r"^([క-హ])్([క-హ])")
# Two-letter clusters that CAN begin a Telugu word (incl. common English loans). Fixed by hand, not learned:
# the scanner's own splits would teach wrong ones. Any letter + ్ర / ్య / ్వ can also begin a word.
_INITIAL_PAIRS = {("క", "ష"), ("జ", "ఞ"), ("స", "త"), ("స", "థ"), ("స", "ప"), ("స", "ఫ"), ("స", "న"), ("స", "మ"),
                  ("స", "ట"), ("స", "క"), ("స", "ల"), ("క", "ల"), ("గ", "ల"), ("ప", "ల"), ("బ", "ల"), ("ఫ", "ల"),
                  ("శ", "ల"), ("శ", "మ"), ("మ", "ల")}  # … మ్లేచ్ఛ, మ్లానము
# one written syllable (akshara): consonant cluster + vowel sign / final virama + ం ః ఁ, or a full vowel
_AKSHARA = re.compile(r"[క-హ](?:్[క-హ])*(?:[ా-ౌౕౖ]|్(?![క-హ]))?[ఁంః]?|[అ-ఔౠౡ][ఁంః]?")
# How unlikely 'a word ends here' × 'a word starts here' must be before two pieces are joined by statistics.
# Tuned by hand on 45 pages of a Telugu novel printed in 1922 and checked page-by-page against the pictures.
_SPLIT_SCORE, _SPLIT_SCORE_KNOWN, _COMMON, _TWO_SYLLABLE_VETO = 0.03, 0.02, 3, 0.7


def _core(w):
    return w.strip(_PUNCT)


def _letters(akshara):
    """The bare consonant(s) of a written syllable: 'టం' -> 'ట', 'స్త్రీ' -> 'స్త్ర'; a full vowel stays as it is."""
    m = re.match(r"[క-హ](?:్[క-హ])*", akshara)
    return m.group(0) if m else akshara


def _cannot_start(b, trusted=None, prev="", vocab=None):
    """True when a piece starts in a way no Telugu word can: a vowel sign, a doubled letter, or a letter
    cluster that never opens a word (త్క, ద్ధ, డ్ల…). A cluster piece the book itself uses as a word of its own
    (trusted, see _trusted_starts) is believed – unless, glued to the word before, it makes a word of the book."""
    if _SIGN_START.match(b) or _GEMINATE_START.match(b):
        return True
    m = _CLUSTER_START.match(b)
    if not m or m.group(2) in "రయవ" or (m.group(1), m.group(2)) in _INITIAL_PAIRS:
        return False
    return not (trusted and _core(b) in trusted and not (vocab and vocab.get(_core(prev + b), 0)))


def _trusted_starts(md):
    """Pieces starting with an unusual letter cluster that the book uses as words of their own: seen 3+ times in
    the middle of lines, after 2+ different syllables. (A word the scanner keeps splitting the same way –
    'వాం డ్లు' – always follows the same syllable, so it is not trusted.)"""
    count, after = Counter(), {}
    for line in md.split("\n"):
        ws = line.split()
        for x, y in zip(ws, ws[1:]):
            c = _core(y)
            if _CLUSTER_START.match(c):
                count[c] += 1
                ak = _AKSHARA.findall(_core(x))
                after.setdefault(c, set()).add(ak[-1] if ak else x[-1:])
    return {c for c, n in count.items() if n >= _COMMON and len(after[c]) >= 2}


def _repair_inline_splits(md):
    """The scanner sometimes puts a space inside a word ('ద త్తయినా'): a piece that cannot start a word is
    glued back onto the word before it, on the same line."""
    count = 0
    known = Counter(_core(w) for line in md.split("\n") for w in line.split())
    trusted = _trusted_starts(md)

    def fix_line(line):
        nonlocal count
        if line.lstrip().startswith(("#", "|", "<!--")):
            return line
        words = line.split(" ")
        out = []
        for w in words:
            if out and out[-1] and w and _TE_WORD.search(out[-1][-1:]) and _cannot_start(w, trusted, out[-1], known):
                out[-1] += w
                count += 1
            else:
                out.append(w)
        return " ".join(out)

    return "\n".join(fix_line(l) for l in md.split("\n")), count


class _Stats:
    """What the book's own text says about where Telugu words start and end (from whole words in the
    middle of lines – a word at the edge of a line may be half a word)."""

    def __init__(self, md, candidates):
        self.trusted = _trusted_starts(md)
        self.vocab = Counter()
        self.starts, self.ends, self.seen = Counter(), Counter(), Counter()
        self.starts2, self.ends2, self.seen2 = Counter(), Counter(), Counter()
        self.starts_c, self.seen_c = Counter(), Counter()  # by bare letter(s): ట in టం, టా, టి …
        for p in re.split(r"\n\s*\n", md):
            lines = [l.split() for l in p.split("\n") if l.strip() and not l.lstrip().startswith(("#", "|", "<!--"))]
            for i, ws in enumerate(lines):
                for j, w in enumerate(ws):
                    if (j == len(ws) - 1 and i < len(lines) - 1) or (j == 0 and i > 0):
                        continue
                    w = _core(w)
                    self.vocab[w] += 1
        for w, n in self.vocab.items():
            ak = _AKSHARA.findall(w)
            if not ak or not _TE_WORD.match(w):
                continue
            self.starts[ak[0]] += n
            self.ends[ak[-1]] += n
            self.starts_c[_letters(ak[0])] += n
            for a in ak:
                self.seen[a] += n
                self.seen_c[_letters(a)] += n
            if len(ak) >= 2:
                self.starts2[ak[0] + ak[1]] += n
                self.ends2[ak[-2] + ak[-1]] += n
                for x, y in zip(ak, ak[1:]):
                    self.seen2[x + y] += n
        # 'ending' rule: how many different words END with a candidate piece, and how many START with it
        self.suffix_of, self.prefix_of = Counter(), Counter()
        cands = {c for c in candidates if c}
        if cands:
            longest = max(len(c) for c in cands)
            for w in self.vocab:  # cut only between written syllables
                cuts = [m.start() for m in _AKSHARA.finditer(w)][1:] + [len(w)]
                for i in cuts[:-1]:
                    if len(w) - i <= longest and w[i:] in cands:
                        self.suffix_of[w[i:]] += 1
                for i in cuts:
                    if i <= longest and w[:i] in cands:
                        self.prefix_of[w[:i]] += 1

    @staticmethod
    def _rate(hit, all_):
        return (hit + 1) / (all_ + 2)

    def decide(self, a, b):
        """-> the reason to join line-end piece a with next-line piece b, or '' to keep them apart."""
        bc = _core(b)
        if not a or not bc or a[-1] in _PUNCT or not _TE_WORD.search(a[-1:]) or not _TE_WORD.search(b[:1]):
            return ""
        if _VOWEL_START.match(b):
            return ""
        if _cannot_start(bc, self.trusted, a, self.vocab):
            return "cannot-start"
        b_ak, a_ak = _AKSHARA.findall(bc), _AKSHARA.findall(a)
        if not a_ak or not b_ak:
            return ""
        first = b_ak[0]
        letters = _letters(first)
        if self.seen_c[letters] >= 30 and self.starts_c[letters] <= 0.01 * self.seen_c[letters] and \
                self.vocab[bc] == 0:  # e.g. ట: almost never starts a word in this book (3 of 342)
            return "never-starts"
        if self.vocab[a + bc] > 0 and self.vocab[bc] < _COMMON:
            return "seen"
        if self.suffix_of[bc] >= 2 and self.prefix_of[bc] == 0 and self.vocab[bc] == 0:
            return "ending"
        if len(a_ak) < 2 or self.vocab[a] >= _COMMON or self.vocab[bc] >= _COMMON:
            return ""
        last = a_ak[-1]
        score = self._rate(self.ends[last], self.seen[last]) * self._rate(self.starts[first], self.seen[first])
        if score > (_SPLIT_SCORE_KNOWN if self.vocab[bc] else _SPLIT_SCORE):
            return ""
        two_end = a_ak[-2] + a_ak[-1]
        if self._rate(self.ends2[two_end], self.seen2[two_end]) >= _TWO_SYLLABLE_VETO:
            return ""  # e.g. -లకు: almost always the end of a word
        if len(b_ak) >= 2:
            two_start = b_ak[0] + b_ak[1]
            if self._rate(self.starts2[two_start], self.seen2[two_start]) >= _TWO_SYLLABLE_VETO:
                return ""  # e.g. మాట్లా-: almost always the start of a word
        return "syllables"


_PAGE_GAP = re.compile(r"(\S+)(\n\n<!-- page \d+ -->\n\n)(\S+)[ \t]*")


def join_split_words(md, decisions=None):
    """Join Telugu words the printer split at the end of a line (old books do this without a hyphen).

    'కరుణాస్వరూ' + 'పుడు' -> 'కరుణాస్వరూపుడు'. Learned from the book's OWN text. Never joined when the next
    piece starts with a full vowel (అ, ఆ, ఇ…). Joined when the next piece cannot start a word (vowel sign,
    doubled letter, impossible cluster), when the joined word appears elsewhere in the book, when the next
    piece is only ever an ending of other words, or when the syllables on both sides of the break are very
    unlikely at a word edge. When unsure the words stay apart: a missed join costs a tiny pause, a wrong one
    runs two words together. Words split across a page break are joined too (the piece moves to the
    earlier page)."""
    md, inline = _repair_inline_splits(md)
    paras = re.split(r"(\n\s*\n)", md)
    candidates = set()
    for p in paras[::2]:
        for nxt in p.split("\n")[1:]:
            if nxt.split():
                candidates.add(_core(nxt.split()[0]))
    for m in _PAGE_GAP.finditer(md):
        candidates.add(_core(m.group(3)))
    st = _Stats(md, candidates)
    joined = inline

    def note(a, b, why):
        if decisions is not None and _TE_WORD.search(a[-1:]) and _TE_WORD.search(b[:1]):
            decisions.append((a, b, why or "kept"))

    for k in range(0, len(paras), 2):
        lines = paras[k].split("\n")
        if len(lines) < 2:
            continue
        out = [lines[0]]
        for nxt in lines[1:]:
            prev = out[-1]
            if not prev.split() or not nxt.split() or prev.lstrip().startswith(("#", "|", "<!--")) or \
                    nxt.lstrip().startswith(("#", "|", "<!--")):
                out.append(nxt)
                continue
            a, b = prev.split()[-1], nxt.split()[0]
            why = st.decide(a, b)
            note(a, b, why)
            if why:
                out[-1] = prev.rstrip() + nxt.lstrip()
                joined += 1
            else:
                out.append(nxt)
        paras[k] = "\n".join(out)
    md = "".join(paras)

    def across(m):
        nonlocal joined
        a, gap, b = m.group(1), m.group(2), m.group(3)
        start = md.rfind("\n", 0, m.start(1)) + 1
        if md[start:m.start(1)].lstrip().startswith(("#", "|", "<!--")) or b.startswith(("#", "|", "<!--")):
            return m.group(0)
        why = st.decide(a, b)
        note(a, b, why and why + "/page")
        if not why:
            return m.group(0)
        joined += 1
        return a + b + gap

    md = _PAGE_GAP.sub(across, md)
    md = re.sub(r"\n{3,}", "\n\n", md)
    return md, joined


def finish_book(md, decisions=None):
    """Book-level tidy-up after Telugu pages were scanned: words split at line and page ends joined back."""
    return join_split_words(md, decisions)


# --------------------------------------------------- broken-font detection
_TE = re.compile(r"[ఀ-౿]")
_LATIN_EXT = re.compile(r"[À-ɏ\u0080-¿ -⁯-]")
_WORD = re.compile(r"[A-Za-z]{2,}")
_VOWEL_WORD = re.compile(r"\b[A-Za-z]*[aeiouyAEIOUY][A-Za-z]*\b")
_TE_BAD = re.compile(r"(^|[\s])[ా-్ౕౖంః]")  # a vowel sign with no letter before it


def looks_garbled(text):
    """True when a PDF's text layer is probably an old non-Unicode Telugu font (or mangled Unicode).

    Old Telugu fonts store each letter shape as a Latin code, so the 'text' comes out as runs of
    accented letters and symbols instead of Telugu. Mangled Unicode shows vowel signs floating on
    their own."""
    t = re.sub(r"\s+", " ", text or "").strip()
    if len(t) < 40:
        return False
    te = len(_TE.findall(t))
    if te > 30:
        floating = len(_TE_BAD.findall(t))
        return floating / max(te, 1) > 0.04
    odd = len(_LATIN_EXT.findall(t))
    letters = sum(c.isalpha() for c in t) or 1
    if odd / letters > 0.12:
        return True
    words = _WORD.findall(t)
    if len(words) >= 20:
        with_vowels = sum(1 for w in words if _VOWEL_WORD.fullmatch(w))
        if with_vowels / len(words) < 0.6:  # real English almost always has vowels
            return True
    return False
