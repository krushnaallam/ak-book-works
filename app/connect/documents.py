"""Finds documents on this Mac, opens them and picks out one part, chapter or section. Reading never changes a file.

Used by the app's own AI connection (books.py) and by the voice connectors. The app doesn't have to be open."""
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import unicodedata
from pathlib import Path
from urllib.parse import unquote

from mcp_stdio import Problem
from vs_readers import ALL_TYPES, TEXT_TYPES, UNSUPPORTED, read_txt, split_chapters

HOME = Path.home()
APP = Path(os.environ.get("AK_BOOK_WORKS", HOME / "Library/Application Support/AK Book Works"))
WORK = Path(os.environ.get("AK_TOOLS_WORK", APP / "data/connect"))
LIBRARY = WORK / "library"
_DOCS = HOME / "Documents" / "AK Book Works"
_DEFAULTS = dict(audio_dir=str(HOME / "Music" / "AK Book Works"), md_dir=str(_DOCS / "Markdown"),
                 watch_out=str(_DOCS / "Converted"), en_voice="George", te_voice="Female", speed=1.0, bitrate=64, pause=0.6,
                 vault_dir=str(_DOCS / "Study Books"), md_layout="sections", md_section_auto=True, md_section_words=1500,
                 keep_awake=True, scan_mode="auto", pdf_engine="standard", md_clean=True, clean_study=None,
                 md_max_words=6000, auto_clean=True, clean_audio=None)


def settings():
    """The folders and voices chosen in AK Book Works (only read, never written)."""
    s = dict(_DEFAULTS)
    try:
        s.update(json.loads((APP / "data/settings.json").read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    for key, env in (("audio_dir", "AK_TOOLS_AUDIO"), ("md_dir", "AK_TOOLS_MARKDOWN"), ("vault_dir", "AK_TOOLS_VAULT")):
        s[key] = os.environ.get(env) or s[key]
    return s


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f".{path.name}.{os.getpid()}-{time.monotonic_ns()}")
    part.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    part.replace(path)


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


# ==================================================================== which files may be read
def true_path(path):
    """The real place of a file: links followed, and the spelling the disk uses (a Mac ignores capitals)."""
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    try:
        return Path(os.fsdecode(fcntl.fcntl(fd, 50, bytes(1024)).split(b"\0")[0]))  # 50 = F_GETPATH
    finally:
        os.close(fd)


def _patiently(fn, path, wait=15):
    """Open something, but don't hang while macOS asks the person whether these tools may open that folder."""
    out = []

    def go():
        try:
            out.append((fn(path), None))
        except BaseException as e:
            out.append((None, e))
    t = threading.Thread(target=go, daemon=True)
    t.start()
    t.join(wait)
    if not out:
        raise Problem("The Mac hasn't opened that file yet. A pop-up on the Mac may be asking whether “python3.12” (the program "
                      "that runs these tools) may open the folder. The user can decide there, then try again.")
    if out[0][1] is not None:
        raise out[0][1]
    return out[0][0]


def _home():
    try:
        return true_path(HOME)
    except OSError:
        return HOME


def may_read(real):
    """Only the person's own documents: no hidden folders, and nothing in Library except cloud drives."""
    home = _home()
    if real.is_relative_to(home):
        parts = real.relative_to(home).parts
        if parts[:1] == ("Library",):
            if parts[1:2] == ("CloudStorage",):
                parts = parts[2:]
            elif parts[1:3] == ("Mobile Documents", "com~apple~CloudDocs"):
                parts = parts[3:]
            elif real.is_relative_to(true_path(LIBRARY) if LIBRARY.exists() else LIBRARY):
                return True  # books converted by the Markdown connector
            else:
                return False
    elif real.is_relative_to("/Volumes") or real.is_relative_to("/Users/Shared"):
        parts = real.parts[2:]
    else:
        return False
    return not any(p.startswith(".") for p in parts)


def _check(path):
    """A typed path -> the real file, or a Problem in plain words."""
    try:
        real = _patiently(true_path, path)
    except (FileNotFoundError, NotADirectoryError, ValueError):
        raise Problem(f"There is no file at {path}.") from None
    if not may_read(real):
        raise Problem("That place isn't open to these tools. They only read the user's own documents.")
    if real.is_dir():
        if not (real / CONTENTS).exists():
            raise Problem("That is a folder, not a document. Give one file, or a book folder made by AK Book Works.")
    elif real.name == CONTENTS:
        real = real.parent
    elif real.suffix.lower() in UNSUPPORTED:
        raise Problem(f"{real.name}: {UNSUPPORTED[real.suffix.lower()]}.")
    elif real.suffix.lower() not in ALL_TYPES:
        raise Problem(f"{real.suffix or 'This kind of'} files can't be read. These can: {', '.join(ALL_TYPES)}")
    return real


# ======================================================================= finding
CONTENTS = "00 - Contents.md"
# "03 - Title.md", or "03a - Title.md" for a part of a long chapter (AK Book Works 1.5 named parts after the 26th with
# odd signs: "16¨ - Title.md")
CHAPTER_FILE = re.compile(r"(\d+)(\D?|[a-z]{2,3}) - (.+)\.md$")
SECTION_FILE = re.compile(r"(\d+)\.(\d+) - .+\.md$")   # a study book's small file: "03.02 - Burden of proof.md"
OLDER = "Older versions"


def book_of(path):
    """The book folder a chapter or section file belongs to, or None."""
    if path.suffix.lower() == ".md" and re.match(r"\d", path.name):
        for folder in list(path.parents)[:3]:
            if (folder / CONTENTS).exists():
                return folder
    return None


def library():
    """Every converted book in the app's folders, newest first: [(folder, words or "")]."""
    s, found = settings(), {}
    for place in dict.fromkeys((s["vault_dir"], s["md_dir"], s["watch_out"], str(LIBRARY))):
        try:
            for c in _patiently(lambda f: list(Path(f).glob(f"*/{CONTENTS}")), place):
                if not c.parent.name.startswith("."):
                    found[c.parent] = c.stat().st_mtime
        except OSError:
            continue
    return sorted(found, key=found.get, reverse=True)


def _plain(text):
    """Lower case, letters and numbers only (all scripts), one space between words."""
    t = unicodedata.normalize("NFC", text or "").casefold()
    return " ".join("".join(c if unicodedata.category(c)[0] in "LMN" else " " for c in t).split())


def _spotlight(words, joiner):
    safe = [re.sub(r'[\\"*]', "", w) for w in words]
    ask = f" {joiner} ".join(f'(kMDItemFSName == "*{w}*"cd || kMDItemTitle == "*{w}*"cd)' for w in safe if w)
    if not ask:
        return []
    try:
        r = subprocess.run(["/usr/bin/mdfind", ask], capture_output=True, timeout=12)
    except subprocess.TimeoutExpired:
        return []
    return [Path(p) for p in r.stdout.decode("utf-8", "replace").splitlines()[:4000]]


def find(name, most=10):
    """Documents whose name (or PDF title) has these words, best first: [(path, kind), ...]."""
    words = _plain(name).split()
    if not words:
        raise Problem("Please give a word or two from the name.")
    s, home, asked = settings(), _home(), " ".join(words)
    hits = _spotlight(words, "&&")
    for folder in {s["vault_dir"], s["md_dir"], s["watch_out"]}:  # converted books, also when the Mac hasn't indexed them yet
        try:
            hits += [p for p in _patiently(lambda f: list(Path(f).iterdir()), folder) if all(w in _plain(p.name) for w in words)]
        except OSError:
            pass
    if not hits and len(words) > 1:
        hits = _spotlight([w for w in words if len(w) > 2], "||")
    best = {}
    for p in hits:
        if p.suffix.lower() in ALL_TYPES:
            kind = "document"
            if p.name == CONTENTS:
                p, kind = p.parent, "Markdown book"
            elif book := book_of(p):
                p, kind = book, "Markdown book"  # one chapter or section of a converted book: show the book once
        elif (p / CONTENTS).exists():
            kind = "Markdown book"
        else:
            continue
        if p in best or OLDER in p.parts or not (p.is_relative_to(home) or p.is_relative_to("/Volumes")) or not may_read(p):
            continue
        try:
            when = p.stat().st_mtime
        except OSError:
            continue
        plain = _plain(p.stem if kind == "document" else p.name)
        score = (4 * (plain == asked) + 2 * (asked in plain) + sum(w in plain.split() for w in words) / len(words)
                 + sum(w in plain for w in words) / len(words) + 0.5 * (kind != "document")
                 + 0.3 * (p.suffix.lower() in TEXT_TYPES) - 0.5 * ("trash" in str(p.parent).lower()))
        best[p] = (score, when, kind)
        if len(best) > 400:
            break
    order = sorted(best, key=lambda p: best[p][:2], reverse=True)[:most]
    return [(p, best[p][2], best[p][0]) for p in order]


def locate(file):
    """A path, or words from a document's name -> the real path. Asks back when several fit."""
    file = str(file).strip().strip('"')
    if file.startswith(("/", "~")):
        return _check(os.path.expanduser(file))
    if not _plain(file):
        raise Problem("Please give a file path, or words from the document's name.")
    stem = re.sub(r"\.\w{2,8}$", "", file)
    found = find(stem, 6)
    if not found:
        raise Problem(f"No document called “{file}” was found on this Mac. Ask the user for another word from its name.")
    words = _plain(stem).split()
    full = [f for f in found if all(w in _plain(str(f[0].name)) for w in words)]
    if len(full) == 1 or (len(full) > 1 and full[0][2] - full[1][2] >= 0.9):
        return _check(full[0][0])
    raise Problem("Several documents could be meant. Pick one and give its path:\n" +
                  "\n".join(f"- {p}" for p, _, _ in found))


# ======================================================================= opening
class Doc:
    """A document as chapters: [number, title, words, text or files]. A study book also has sections:
    {chapter number: [("3.2", title, words, file)]}, parts: {chapter number: part name} and topics: {"3.2": "what is inside"}."""

    def __init__(self, path, title, chapters, sections=None, parts=None, topics=None):
        self.path, self.title, self.chapters = path, title, chapters
        self.sections, self.parts, self.topics = sections or {}, parts or {}, topics or {}

    def text(self, chapter):
        body = chapter[3]
        if isinstance(body, str):
            return body
        return "\n\n".join(section_text(f) for f in body)

    @property
    def words(self):
        return sum(c[2] for c in self.chapters)


def without_details(md):
    return re.sub(r"\A﻿?---\n.*?\n---[ \t]*\n+", "", md.replace("\r\n", "\n"), count=1, flags=re.S)


def section_text(file):
    """A saved file's own words: without its details and its "📚 Book › Chapter" line."""
    return re.sub(r"\A\s*> 📚 [^\n]*\n+", "", without_details(read_txt(file)))


def _detail(text, key):
    m = re.search(rf'^{key}: "?(.*?)"?$', text[:4000], re.M)
    return m.group(1) if m else ""


def headings(md):
    """[(level, title, first line, line after its text)] for every # heading outside code blocks."""
    lines, out, fence = md.split("\n"), [], False
    for n, line in enumerate(lines):
        if line.lstrip().startswith(("```", "~~~")):
            fence = not fence
        m = None if fence else re.match(r"(#{1,6})\s+(\S.*)", line)
        if m:
            out.append([len(m.group(1)), re.sub(r"[*_`]|\s#+\s*$", "", m.group(2)).strip(), n, len(lines)])
    for i, h in enumerate(out):
        h[3] = next((later[2] for later in out[i + 1:] if later[0] <= h[0]), len(lines))
    return out


def _count(text):
    return len(re.sub(r"<!--.*?-->", "", text).split())


def _text_doc(path):
    md = without_details(read_txt(path))
    if not md.strip():
        raise Problem("That file has no text in it.")
    lines, heads, chapters = md.split("\n"), headings(md), []
    level = next((n for n in range(1, 7) if sum(h[0] == n for h in heads) >= 2), None)
    title = next((h[1] for h in heads if h[0] == 1), "") if level != 1 else ""
    if level:
        tops = [h for h in heads if h[0] <= level and (h[0] == level or h[0] > 1 or level == 1)]
        start = "\n".join(lines[:tops[0][2]])
        if _count(start) > 30:
            chapters.append(["Opening", start])
        for i, h in enumerate(tops):
            chapters.append([h[1], "\n".join(lines[h[2]:tops[i + 1][2] if i + 1 < len(tops) else len(lines)])])
    elif not heads:
        chapters = [[t, b] for t, b in split_chapters(md)]
    if not chapters:
        chapters = [[title or path.stem, md]]
    return Doc(path, path.stem, [[i, t or path.stem, _count(b), b] for i, (t, b) in enumerate(chapters, 1)])


_ROW = re.compile(r"^\| (\d+(?:\.\d+)?) \| \[(.*?)\]\((\S*)\) \| ([^|\n]*) \|(?: ([^|\n]*) \|)?(?: ([\d,]+) \|)?", re.M)
_TOPICS = re.compile(r"^\| (\d+\.\d+) \| \[.*?\]\(\S*\) \| [^|\n]* \| [\d,]+ \| ([^|\n]+) \|$", re.M)


def _study_book(folder, inside):
    """A book saved as parts › chapters › small sections, from its own contents notes (so nothing big is opened)."""
    top = read_txt(folder / CONTENTS)
    chapters, sections, parts, topics = [], {}, {}, {}
    for m in _ROW.finditer(top):
        index = folder / unquote(m.group(3))
        if not index.is_file() or not true_path(index).is_relative_to(true_path(folder)):
            continue
        n, text, rows = int(m.group(1)), read_txt(index), []
        for r in _ROW.finditer(text):
            f = index.parent / unquote(r.group(3))
            if f.is_file() and true_path(f).parent == true_path(index.parent):
                words = re.sub(r"\D", "", r.group(0).rstrip("| ").rsplit("|", 1)[-1])
                rows.append((r.group(1), r.group(2), int(words or 0), f))
        if rows:
            chapters.append([n, m.group(2), sum(r[2] for r in rows), [r[3] for r in rows]])
            sections[n] = rows
            topics.update((t.group(1), t.group(2)) for t in _TOPICS.finditer(text))
            if _detail(text, "part"):
                parts[n] = _detail(text, "part")
    return Doc(folder, _detail(top, "book") or folder.name, chapters, sections, parts, topics) if chapters else None


def _book_doc(folder):
    """A folder of chapter files made by AK Book Works or by the Markdown connector."""
    real = true_path(folder)
    inside = lambda f: true_path(f).parent == real  # noqa: E731 – a link to somewhere else is not a chapter
    if not inside(folder / CONTENTS):
        raise Problem("That isn't a book folder made by AK Book Works.")
    words = {}
    for m in re.finditer(r"^\| [^|]* \| \[.*?\]\(([^)\n]*)\) \| [^|\n]* \| ([\d,]+) \|", read_txt(folder / CONTENTS), re.M):
        words[unquote(m.group(1))] = int(m.group(2).replace(",", ""))
    found = {}
    for f in sorted(folder.glob("*.md")):
        m = CHAPTER_FILE.match(f.name)
        if m and int(m.group(1)) > 0 and f.is_file() and inside(f):
            found.setdefault(int(m.group(1)), []).append((len(m.group(2)), m.group(2), m.group(3), f))
    if not found:
        doc = _study_book(folder, inside)
        if doc:
            return doc
        raise Problem("That book folder has no chapter files in it.")
    chapters = []
    for n in sorted(found):
        files = [x[3] for x in sorted(found[n], key=lambda x: x[:2])]
        chapters.append([n, sorted(found[n], key=lambda x: x[:2])[0][2], sum(words.get(f.name, 0) for f in files), files])
    return Doc(folder, folder.name, chapters)


def open_doc(path):
    """-> Doc, or None if the file still has to be converted."""
    if path.is_dir():
        return _book_doc(path)
    if path.suffix.lower() in TEXT_TYPES:
        return _text_doc(path)
    made = converted(path)
    return open_doc(made) if made else None


# ================================================================ one chapter or section
_SAME = [(re.compile(r"\b(?:sections?|secs?|ss)\b"), "s"), (re.compile(r"\b(?:rules?|rr)\b"), "r"),
         (re.compile(r"\borders?\b"), "o"), (re.compile(r"\b(?:articles?|arts)\b"), "art"),
         (re.compile(r"\bch\b"), "chapter")]


def _key(text):
    t = _plain(text)
    for rx, short in _SAME:
        t = rx.sub(short, t)
    return t.split()


def _match(asked, title):
    """0 = the same words, 1 = starts with them, 2 = has them in a row, 3 = has them all, None = no."""
    if title[:len(asked)] == asked:
        return 0 if len(title) == len(asked) else 1
    if any(title[i:i + len(asked)] == asked for i in range(1, len(title) - len(asked) + 1)):
        return 2
    return 3 if set(asked) <= set(title) else None


def _by_search_word(doc, asked):
    """"s.302" or "Article 21": the search words saved with each small section -> that part of its text."""
    if len(asked) != 2 or not re.match(r"\d", asked[1]):
        return None
    for rows in doc.sections.values():
        for _, title, _, file in rows:
            text = read_txt(file)
            words = re.search(r"^aliases: \[(.*)\]$", text[:20000], re.M)
            if words and any(_key(a) == asked for a in re.findall(r'"([^"]*)"', words.group(1))):
                body = section_text(file)
                lines = body.split("\n")
                for h in headings(body):   # only the section asked for, when the file holds several
                    key = _key(h[1])
                    if key and (key[0] == asked[1] or key[:2] == asked):
                        return h[1], "\n".join(lines[h[2]:h[3]])
                return title, body
    return None


def _name_of(doc, sid):
    return next((r[1] for r in doc.sections.get(int(sid.split(".")[0]), ()) if r[0] == sid), "")


def about(doc, words, most=6):
    """The small sections whose name or topics have these words, best first: [(number, name, topics)]"""
    asked, out = _key(words), []
    for rows in doc.sections.values() if asked else ():
        for sid, title, _, _ in rows:
            tops = doc.topics.get(sid, "")
            fits = [r for t in [title, *tops.split(";")] if (r := _match(asked, _key(t))) is not None]
            if fits:
                out.append((min(fits), len(_key(title)), sid, title, tops))
    return [x[2:] for x in sorted(out, key=lambda x: x[:2])[:most]]


def pick(doc, section):
    """A chapter number ("3"), a section number ("3.2"), or words of any heading ("s.11", "res judicata") -> (title, text)."""
    section = str(section).strip()
    if m := re.fullmatch(r"(\d{1,4})\.(\d{1,3})", section):
        for sid, title, _, file in doc.sections.get(int(m.group(1)), ()):
            if sid.split(".")[1] == str(int(m.group(2))):
                own = next((o for o in doc.topics if o != sid and any(
                    re.match(rf"{re.escape(section)}(?![\d.])", t.strip()) for t in (_name_of(doc, o), *doc.topics[o].split(";")))), None)
                return title, (f"(In case the book's own number {section} was meant: that is in {own}.)\n\n" if own and not re.match(
                    rf"{re.escape(section)}(?![\d.])", title) else "") + section_text(file)
        if int(m.group(1)) in doc.sections:
            raise Problem(f"Chapter {m.group(1)} has the sections {doc.sections[int(m.group(1))][0][0]} to {doc.sections[int(m.group(1))][-1][0]}.")
    number = int(section) if re.fullmatch(r"\d{1,4}", section) else None
    if number is not None:
        for c in doc.chapters:
            if c[0] == number:
                return c[1], doc.text(c)
        raise Problem(f"There is no chapter {number}: “{doc.title}” has {doc.chapters[0][0]} to {doc.chapters[-1][0]}.")
    asked = _key(section)
    if not asked:
        raise Problem("Please give a chapter number, or words from a heading.")
    if doc.sections and (hit := _by_search_word(doc, asked)):
        return hit
    best = None  # ((how well it fits, how long the heading is), chapter, section inside it)

    def better(title):
        key = _key(title)
        rank = _match(asked, key)
        return None if rank is None or (best and (rank, len(key)) >= best[0]) else (rank, len(key))
    for c in doc.chapters:
        if fit := better(c[1]):
            best = (fit, c, None)
    if best is None or best[0][0] > 1:  # look at the headings inside the chapters too
        for c in doc.chapters:
            body = doc.text(c)
            for h in headings(body):
                if fit := better(h[1]):
                    best = (fit, c, (h[1], "\n".join(body.split("\n")[h[2]:h[3]])))
            if best and best[0][0] <= 1:
                break
    if best is None:
        m = re.fullmatch(r"chapter (\d{1,4})", " ".join(asked))
        if m:
            return pick(doc, m.group(1))
        raise Problem(f"No heading in “{doc.title}” has the words “{section}”. Its chapters:\n{chapter_list(doc, 40)}")
    return best[2] or (best[1][1], doc.text(best[1]))


def chapter_list(doc, most=150, start=0):
    rows, part = [], None
    for c in doc.chapters[start:start + most]:
        if doc.parts and doc.parts.get(c[0], "") != part:
            part = doc.parts.get(c[0], "")
            rows += [f"[{part}]"] * bool(part)
        small = len(doc.sections.get(c[0], ()))
        rows.append(f"{c[0]}. {c[1]}" + (f" ({c[2]:,} words" + (f", {small} sections" if small > 1 else "") + ")" if c[2] else ""))
    rest = len(doc.chapters) - start - most
    return "\n".join(rows) + (f"\n… and {rest} more" if rest > 0 else "")


# ==================================================================== converted books
def key_of(path):
    st = path.stat()
    return hashlib.sha256(f"{path}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()[:16]


def converted(path):
    """The Markdown already made from this file (by the Markdown connector, or by AK Book Works), or None."""
    note = read_json(LIBRARY / f"{key_of(path)}.json") or {}
    if note.get("made") and Path(note["made"]).exists():
        return Path(note["made"])
    name, size = re.sub(r"[_]+", " ", path.stem).strip(), path.stat().st_size
    for job in reversed(read_json(APP / "data/queue/queue.json", []) or []):
        try:
            if (job["kind"], job["state"], job["name"]) == ("markdown", "done", name) and \
                    Path(job["file"]).stat().st_size == size and Path(job["outputs"][0]).exists():
                first = Path(job["outputs"][0])
                return first.parent if first.name == CONTENTS else first
        except (KeyError, IndexError, OSError, TypeError):
            continue
    return None


def prepare():
    """Before voices or models are loaded: use AK Book Works' downloads, and send nothing to anyone."""
    os.environ.update(HF_HUB_DISABLE_TELEMETRY="1", ORT_DISABLE_TELEMETRY="1", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
                      HF_HUB_DISABLE_PROGRESS_BARS="1")
    own = APP / "models/huggingface"
    if own.is_dir():
        os.environ["HF_HOME"] = str(own)
        for k in ("HF_HUB_CACHE", "HUGGINGFACE_HUB_CACHE", "HF_TOKEN_PATH"):
            os.environ.pop(k, None)


def owner():
    """The app these tools were started from (Claude, Terminal, ...): the oldest parent that isn't the system."""
    pid, top = os.getppid(), None
    table = dict(line.split() for line in subprocess.run(["/bin/ps", "-axo", "pid=,ppid="], capture_output=True,
                                                         text=True).stdout.splitlines())
    while pid > 1:
        top, pid = pid, int(table.get(str(pid), 0))
    return top


def alive(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except PermissionError:
        return True
    except (OSError, TypeError, ValueError):
        return False


def take(lock, wait=0.5):
    """Hold a lock file. Tries for a moment, because somebody may just be looking whether it is held."""
    end = time.monotonic() + wait
    while True:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            if time.monotonic() > end:
                return False
            time.sleep(0.02)


def background(script, *args):
    """Run one of the tools' own scripts on its own, so it goes on when a conversation is closed."""
    WORK.mkdir(parents=True, exist_ok=True)
    log = WORK / "log.txt"
    if log.exists() and log.stat().st_size > 1_000_000:
        log.unlink()
    with open(log, "ab") as out:
        return subprocess.Popen([sys.executable, "-I", "-B", str(script), *map(str, args)], stdin=subprocess.DEVNULL,
                                stdout=out, stderr=out, start_new_session=True)
