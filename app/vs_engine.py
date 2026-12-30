"""Voices, settings, the job queue and the auto-folder watcher."""
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import numpy as np

from vs_readers import ALL_TYPES, BOOK_TYPES, UNSUPPORTED, detect_lang, md_to_speech, read_any, split_chapters

ROOT = Path(__file__).resolve().parent.parent
MODELS = ROOT / "models"
DATA = ROOT / "data"
DATA.mkdir(exist_ok=True)
SR = 24000
DOCS = Path.home() / "Documents" / "AK Book Works"

# ============================================================== settings
DEFAULTS = dict(
    audio_dir=str(Path.home() / "Music" / "AK Book Works"),
    md_dir=str(DOCS / "Markdown"),
    pdf_engine="standard",       # PDFs: "standard" (fast, pymupdf4llm) or "docling" (best layout, slower)
    watch_in=str(DOCS / "Inbox"),
    watch_out=str(DOCS / "Converted"),
    watch_on=False,
    watch_make=["Markdown"],
    watch_lang="auto",
    en_voice="George – British man, classic narrator",
    te_voice="Female",
    speed=1.0,
    bitrate=64,
    pause=0.6,
    chapters=True,
    scan_mode="auto",
    keep_awake=True,
    audio_format="mp3",          # mp3 (one file per chapter) | m4b (one file with chapters) | both
    auto_clean=True,             # clean books automatically before recording / converting
    clean_audio=None,            # which clean-up items for audiobooks (None = all)
    clean_study=None,            # which clean-up items for study Markdown (None = defaults)
    md_by_chapter=True,          # study Markdown: one file per chapter + contents
    md_max_words=6000,           # split long chapters into parts of this many words (0 = off)
    md_clean=True,               # study-style clean-up for Markdown
    md_layout="sections",        # study Markdown: "sections" (parts › chapters › small files) | "chapters" | "single"
    md_section_auto=True,        # "sections": the app picks the size of the small files (one topic each)
    md_section_words=1500,       # … or about this many words in each, when Auto is off
    vault_dir=str(DOCS / "Study Books"),  # where "sections" books go (a folder you can open as an Obsidian vault)
    bg_watch=False,              # keep the auto folder working while the app is closed (a small helper, see autosync.py)
    look="auto",                 # the window's colours: "auto" = each big update brings its own (see look.py)
    mode="dark",                 # the window: "dark", "light" or "system" (the same as the Mac)
    notify=True,                 # a Mac notification when an auto-folder book is ready
)
SETTINGS_FILE = DATA / "settings.json"
S = dict(DEFAULTS)
try:
    _saved = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    if "audio_format" not in _saved:  # coming from version 1.1 or older: chapter-wise audiobooks are now the default
        _saved["chapters"] = True
    if not _saved.get("md_parts_v13"):  # 1.3: study chapters are kept Claude-sized (about 6,000 words) by default
        if not _saved.get("md_max_words"):
            _saved["md_max_words"] = 6000
        _saved["md_parts_v13"] = True
    if "md_layout" not in _saved:  # coming from 1.5 or older: keep making what you made before
        _saved["md_layout"] = "chapters" if _saved.get("md_by_chapter", True) else "single"
    if "md_section_auto" not in _saved:  # coming from 1.8 or older: Auto, unless you had chosen a size yourself
        _saved["md_section_auto"] = _saved.get("md_section_words", 1500) == 1500
    S.update(_saved)
except Exception:
    pass
for _k, _v in list(S.items()):  # move old "Voice Studio" folders to the new name
    if isinstance(_v, str) and "/Voice Studio" in _v:
        S[_k] = _v.replace("/Voice Studio", "/AK Book Works")


def folder_ok(path):
    """Make the folder if needed. False if macOS (or anything else) doesn't let the app use it."""
    try:
        Path(path).mkdir(parents=True, exist_ok=True)
        with os.scandir(path) as it:
            next(it, None)
        return True
    except OSError as e:
        print(f"can't use the folder {path}: {e}")
        return False


FOLDER_KEYS = ("audio_dir", "md_dir", "watch_in", "watch_out", "vault_dir")


def save_settings(**changes):
    for key in FOLDER_KEYS:  # a typed folder: "~" is the home folder; anything that isn't a full path is not used
        if key in changes:
            typed = str(changes[key] or "").strip()
            full = Path(typed).expanduser() if typed else None
            if full is not None and full.is_absolute():
                changes[key] = str(full)
            else:
                del changes[key]
    S.update(changes)
    S["md_by_chapter"] = S.get("md_layout") != "single"   # older parts of the app still read this one
    import vs_readers
    vs_readers.PDF_ENGINE["name"] = S.get("pdf_engine", "standard")
    SETTINGS_FILE.write_text(json.dumps(S, indent=1, ensure_ascii=False), encoding="utf-8")
    for key in ("audio_dir", "md_dir"):
        folder_ok(S[key])  # (a problem is shown in the window, see app.folder_warning)


save_settings()


def nice_duration(minutes):
    minutes = max(1, round(minutes))
    h, m = divmod(minutes, 60)
    return (f"{h} hr {m} min" if m else f"{h} hr") if h else f"{m} min"


def unique(path):
    path = Path(path)
    out, n = path, 2
    while out.exists():
        out = path.with_name(f"{path.stem} ({n}){path.suffix}")
        n += 1
    return out


def safe_name(name, fallback="My audiobook"):
    """Keep letters (incl. Telugu vowel signs), numbers, spaces, - _ ( ); drop anything a file name can't have."""
    import unicodedata
    keep = "".join(c for c in (name or "") if unicodedata.category(c)[0] in "LMN" or c in " -_()")
    return re.sub(r"\s+", " ", keep).strip()[:80] or fallback


# ================================================================ voices
EN_VOICES = {
    "Heart – American woman, warm": "af_heart",
    "Bella – American woman, bright": "af_bella",
    "Nicole – American woman, soft": "af_nicole",
    "Sarah – American woman, calm": "af_sarah",
    "Michael – American man, friendly": "am_michael",
    "Adam – American man, deep": "am_adam",
    "Eric – American man, clear": "am_eric",
    "Emma – British woman, gentle": "bf_emma",
    "Isabella – British woman, lively": "bf_isabella",
    "George – British man, classic narrator": "bm_george",
    "Lewis – British man, rich": "bm_lewis",
    "Daniel – British man, steady": "bm_daniel",
}
TE_VOICES = ["Female", "Male"]
_kokoro = _telugu = None
_load_lock = threading.Lock()


def kokoro():
    global _kokoro
    with _load_lock:
        if _kokoro is None:
            import vs_models
            folder = vs_models.english()  # already there after install.sh; downloads anything missing
            from kokoro_onnx import Kokoro
            _kokoro = Kokoro(str(folder / "kokoro-v1.0.onnx"), str(folder / "voices-v1.0.bin"))
    return _kokoro


def telugu():
    global _telugu
    with _load_lock:
        if _telugu is None:
            import vs_models
            folder = vs_models.telugu()
            sys.path.insert(0, folder)
            from indic_tiny_tts import TinyTTSOnnx
            _telugu = TinyTTSOnnx.from_pretrained(folder)
    return _telugu


def synth(text, lang, voice, speed):
    """One short piece of text -> float32 samples at 24 kHz."""
    if lang == "te":
        return np.asarray(telugu().synthesize(text, voice="male" if voice.startswith("Male") else "female",
                                              speed=float(speed)), dtype=np.float32)
    v = EN_VOICES.get(voice, "bm_george")
    samples, _ = kokoro().create(text, voice=v, speed=float(speed), lang="en-gb" if v.startswith("b") else "en-us")
    return samples


def preview(lang, voice, speed):
    if lang == "te":
        text = "నమస్కారం! నేను మీ పుస్తకాన్ని ఇలా చదువుతాను. ఒకప్పుడు ఒక చిన్న గ్రామంలో ఒక కథ మొదలైంది."
    else:
        text = (f"Hello, I'm {voice.split(' –')[0]}. This is how I will sound reading your book. "
                "Once upon a time, in a quiet little town, a story began.")
    return SR, synth(text, lang, voice, speed)


def pieces(text, lang, limit=None):
    limit = limit or (220 if lang == "te" else 350)
    for para in re.split(r"\n\s*\n", text):
        para = re.sub(r"\s*\n\s*", " ", para).strip()
        if not para:
            continue
        buf = ""
        for s in re.split(r"(?<=[.!?;:।|])\s+", para):
            while len(s) > limit:
                cut = max(s.rfind(",", 0, limit), s.rfind(" ", 0, limit))
                cut = cut if cut > 0 else limit
                if buf:
                    yield buf, False
                    buf = ""
                yield s[: cut + 1].strip(), False
                s = s[cut + 1:].strip()
            if buf and len(buf) + len(s) + 1 > limit:
                yield buf, False
                buf = s
            else:
                buf = f"{buf} {s}".strip()
        if buf:
            yield buf, True


def chapter_samples(md, lang, voice, speed, how_many=4, seconds=20):
    """Short samples from chapters spread through the book: [(label, (rate, samples)), …]."""
    chs = [(t, md_to_speech(b)) for t, b in split_chapters(md)]
    chs = [(t, b) for t, b in chs if len(b.split()) > 15] or [("Sample", md_to_speech(md))]
    if len(chs) > how_many:
        idx = sorted({round(i * (len(chs) - 1) / (how_many - 1)) for i in range(how_many)})
    else:
        idx = range(len(chs))
    want = int(seconds * (14 if lang == "te" else 16))  # about this many characters
    out = []
    for i in idx:
        title, body = chs[i]
        lines = [l for l in body.split("\n") if l.strip()]
        if len(lines) > 1 and len(lines[0]) < 80:
            lines = lines[1:]  # skip the chapter title itself
        text = " ".join(lines)
        cut = text[:want]
        end = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "), cut.rfind("। "))
        cut = cut[: end + 1] if end > want * 0.4 else cut
        audio = np.concatenate([synth(p, lang, voice, speed) for p, _ in pieces(cut, lang)] or [np.zeros(1)])
        out.append((f"Chapter {i + 1} of {len(chs)}: {title}", (SR, audio)))
    return out


def narrator_name(lang, voice):
    if lang == "te":
        return f"Telugu {'male' if voice.startswith('Male') else 'female'} voice (AI)"
    return f"{voice.split(' –')[0]} (AI voice)"


BUSY_FOLDERS = set()  # book folders being recorded right now (My files won't delete these)


def record(*args, **kwargs):
    """See _record. Also remembers the book folder while it is being written, so it can't be deleted then."""
    mine = []
    try:
        yield from _record(*args, _mine=mine, **kwargs)
    finally:
        for f in mine:
            BUSY_FOLDERS.discard(f)


def _record(md, name, lang, voice, speed, out_dir, should_stop=lambda: False, outputs=None, author="", cover=None,
            _mine=None):
    """Record a book into a player-ready folder: <out_dir>/<Book>/cover.jpg + 01 - Chapter.mp3 …
    (and/or one .m4b with chapters). Yields (fraction, status); the last status starts with 'DONE'.
    The files made are appended to `outputs` (first item = something playable)."""
    import lameenc
    import vs_audio as A
    out_dir = Path(out_dir)
    name = (name or "My audiobook").strip()
    parts = split_chapters(md) if S["chapters"] else [(name, md)]
    parts = [(t, md_to_speech(b)) for t, b in parts]
    parts = [(t, b) for t, b in parts if b.strip()]
    if not parts:
        raise ValueError("there is no readable text in this book")
    # a short spoken introduction: "Title. By Author."
    intro = name + "." + ((" రచన: " if lang == "te" else " By ") + author + "." if author else "")
    if not parts[0][1].lstrip().lower().startswith(name.lower()[:20]):
        parts[0] = (parts[0][0], intro + "\n\n" + parts[0][1])
    yield 0.0, "Getting the voice ready…"
    telugu() if lang == "te" else kokoro()  # a missing voice stops here with a clear message, not a silent book
    folder = unique(out_dir / safe_name(name))
    folder.mkdir(parents=True)
    BUSY_FOLDERS.add(str(folder))
    if _mine is not None:
        _mine.append(str(folder))
    cover_jpg = A.make_cover(name, author, cover)
    (folder / "cover.jpg").write_bytes(cover_jpg)
    if len(parts) > 1:
        files = [folder / f"{i + 1:02d} - {safe_name(t, 'Part')}.mp3" for i, (t, _) in enumerate(parts)]
    else:
        files = [folder / f"{safe_name(name)}.mp3"]
    narrator = narrator_name(lang, voice)
    fmt = S.get("audio_format", "mp3")
    total = sum(len(b) for _, b in parts) or 1
    done_chars, start = 0, time.time()
    gap = np.zeros(int(SR * float(S["pause"])), dtype=np.int16)
    outputs = [] if outputs is None else outputs
    spoken, problem, missed = 0, None, []
    for n, ((title, body), path) in enumerate(zip(parts, files), 1):
        enc = lameenc.Encoder()
        enc.set_bit_rate(int(S["bitrate"]))
        enc.set_in_sample_rate(SR)
        enc.set_channels(1)
        enc.set_quality(2)
        outputs.append(str(path))
        stopped = False
        with open(path, "wb") as f:
            for piece, para_end in pieces(body, lang):
                if should_stop():
                    stopped = True
                    break
                frac = done_chars / total
                where = f" · chapter {n} of {len(files)}" if len(files) > 1 else ""
                if frac > 0.01 and time.time() - start > 5:
                    left = (time.time() - start) / frac * (1 - frac) / 60
                    yield frac * 0.97, f"Recording… {int(frac * 100)}%{where} · about {nice_duration(left)} left"
                else:
                    yield frac * 0.97, f"Recording…{where} working out how long this will take"
                for again in (True, False):
                    try:
                        samples = synth(piece, lang, voice, speed)
                        f.write(enc.encode((np.clip(samples, -1, 1) * 32767).astype(np.int16).tobytes()))
                        spoken += 1
                        break
                    except Exception as e:   # try once more, then leave this bit out, remember it and keep going
                        problem = e
                        if not again and re.search(r"[^\W_]", piece):
                            missed.append((n, title, piece.strip()))
                if para_end and len(gap):
                    f.write(enc.encode(gap.tobytes()))
                done_chars += len(piece)
            try:
                f.write(enc.flush())
            except RuntimeError:  # nothing was encoded yet (e.g. stopped before the first sentence)
                pass
        if stopped:
            if path.stat().st_size == 0:  # don't leave an empty chapter file behind
                path.unlink(missing_ok=True)
                outputs.remove(str(path))
            if not any(Path(o).parent == folder for o in outputs):  # nothing recorded: no empty book folder either
                (folder / "cover.jpg").unlink(missing_ok=True)
                try:
                    folder.rmdir()
                except OSError:
                    pass
            return
        try:
            A.tag_mp3(path, title if len(files) > 1 else name, name, author, n, len(files), narrator, cover_jpg, lang)
        except Exception as e:
            print("tagging failed:", e)
    if not spoken:  # never hand over a silent audiobook
        import shutil
        shutil.rmtree(folder, ignore_errors=True)  # (made by this recording, see above)
        outputs.clear()
        raise RuntimeError(f"the voice could not read this text ({problem})")
    if fmt in ("m4b", "both"):
        yield 0.98, "Making the single M4B file with chapters…"
        m4b = folder / f"{safe_name(name)}.m4b"
        A.make_m4b(files, [t for t, _ in parts] if len(files) > 1 else [name], name, author, narrator, cover_jpg, m4b,
                   int(S["bitrate"]))
        if fmt == "m4b":
            for p in files:
                Path(p).unlink(missing_ok=True)
            outputs.clear()
        outputs.insert(0, str(m4b))
    if missed:   # never skip something silently
        note = folder / "Not read aloud.txt"
        note.write_text("The voice couldn't say these parts, so they are not in the recording:\n\n" +
                        "\n\n".join(f"Chapter {n} – {t}\n{x}" for n, t, x in missed) + "\n", encoding="utf-8")
    yield 1.0, f"DONE in {nice_duration((time.time() - start) / 60)}" + (
        f" · ⚠️ {len(missed)} sentence{'s' * (len(missed) != 1)} couldn't be read aloud (listed in “Not read aloud.txt”)" if missed else "")


# ============================================================ keep awake
class keep_awake:
    _count, _proc, _lock = 0, None, threading.Lock()

    def __enter__(self):
        with keep_awake._lock:
            keep_awake._count += 1
            if keep_awake._proc is None and S["keep_awake"]:
                keep_awake._proc = subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])

    def __exit__(self, *exc):
        with keep_awake._lock:
            keep_awake._count -= 1
            if keep_awake._count <= 0 and keep_awake._proc is not None:
                keep_awake._proc.terminate()
                keep_awake._proc, keep_awake._count = None, 0


# ================================================================= queue
QUEUE_DIR = DATA / "queue"
QUEUE_DIR.mkdir(exist_ok=True)
QUEUE_FILE = QUEUE_DIR / "queue.json"
qlock = threading.RLock()
jobs = []
paused = {"audio": False, "markdown": False}
_wake = threading.Event()
LANG_NAMES = {"en": "English", "te": "Telugu", "auto": "Auto"}


def save_queue():
    with qlock:
        QUEUE_FILE.write_text(json.dumps(jobs, indent=1, ensure_ascii=False), encoding="utf-8")


def _load_queue():
    try:
        jobs.extend(json.loads(QUEUE_FILE.read_text(encoding="utf-8")))
    except Exception:
        pass
    for j in jobs:
        if j["state"] == "working":
            for o in j.get("outputs", []):
                Path(o).unlink(missing_ok=True)
            for folder in {Path(o).parent for o in j.get("outputs", [])}:  # the half-made book's own folder:
                try:                                                     # remove it if only its cover is left
                    if folder.is_dir() and {f.name for f in folder.iterdir()} <= {"cover.jpg"}:
                        (folder / "cover.jpg").unlink(missing_ok=True)
                        folder.rmdir()
                except OSError:
                    pass
            j.update(state="waiting", status="Waiting (will start again from the beginning)", pct=0, outputs=[])


def add_job(file, kind, lang="auto", voice_en=None, voice_te=None, speed=None, out_dir=None, source="manual",
            name=None, copy=True, **extra):
    src = Path(file)
    jid = uuid.uuid4().hex[:8]
    keep = QUEUE_DIR / f"{jid}{src.suffix.lower()}"
    shutil.copy(src, keep) if copy else shutil.move(str(src), keep)
    job = dict(id=jid, file=str(keep), name=name or re.sub(r"[_]+", " ", src.stem).strip(), kind=kind, lang=lang,
               voice_en=voice_en or S["en_voice"], voice_te=voice_te or S["te_voice"],
               speed=float(speed or S["speed"]), source=source,
               out_dir=out_dir or (S["audio_dir"] if kind == "audio" else S["md_dir"]),
               state="waiting", status="Waiting", pct=0, outputs=[], added=time.time())
    job.update(extra)  # e.g. from One book: title, author, cover_file, no_clean (record the text exactly as checked)
    with qlock:
        jobs.append(job)
        save_queue()
    _wake.set()
    return job


def _run_job(job):
    stop = lambda: job["state"] == "cancelled"
    progress = lambda frac, desc="": job.update(status=desc or "Reading…", pct=int(frac * 100))
    job.update(state="working", status="Opening…", pct=0)
    save_queue()  # so a book cut off by quitting is cleaned up and started again next time (see _load_queue)
    md, info = read_any(job["file"], progress, S["scan_mode"], job["lang"] if job["lang"] != "auto" else "auto")
    if not md.strip():
        raise ValueError("no words were found – if it's a scan, make sure the pages are clear and the right way up")
    lang = job["lang"] if job["lang"] != "auto" else detect_lang(md)
    job["detected"] = lang
    note = ""
    from vs_readers import scan_note
    if scan_note(info, short=True):
        note += " · " + scan_note(info, short=True)
    if stop():
        raise InterruptedError
    from vs_readers import book_details
    import vs_clean as C
    details = book_details(job["file"])
    title = details["title"]
    if not title or title == Path(job["file"]).stem:  # the queue keeps files under a code name – use the real one
        title = job["name"]
    from vs_readers import clean_title
    title = clean_title(title)
    author = details["author"]
    cover = details["cover"]
    if job.get("title"):  # sent from One book: use the name, author and cover chosen there
        title = job["title"]
        author = job.get("author") or ""
    if job.get("cover_file") and Path(job["cover_file"]).exists():
        try:
            from PIL import Image
            cover = Image.open(job["cover_file"]).convert("RGB")
        except Exception:
            pass
    if job["kind"] == "markdown":
        layout = job.get("layout") or S.get("md_layout", "sections")
        import vs_study as ST
        from vs_convert import tokens_note
        job.update(status="Tidying up and saving the files…")
        folder, files, _msg, md, rep = ST.save_book(job["file"], md, title, author, job["out_dir"],
                                                    job.get("source_name") or job["name"], lang, S, layout)
        removed = rep["words_before"] - rep["words_after"] if rep else 0
        if removed > 0:
            note += f" · ✨ {removed:,} words of clutter removed"
        note += " · " + tokens_note(md)
        if layout == "sections":
            what = f"study sections “{folder.name}” ({sum(not f.name.startswith('00 - ') for f in files)} small files)"
        elif len(files) > 1:
            n = sum(not f.name.startswith("00 - ") for f in files)
            what = f"study pack “{folder.name}” ({n} chapter{'s' if n != 1 else ''})"
        else:
            what = files[0].name
        job.update(outputs=[str(f) for f in files], state="done", pct=100, status=f"✅ Saved {what}{note}")
        return
    if S.get("auto_clean", True) and not job.get("no_clean"):
        job.update(status="Cleaning up…")
        md, rep, _ = C.clean(md, "audiobook", S.get("clean_audio"))
        mins = (rep["words_before"] - rep["words_after"]) / (110 if lang == "te" else 155)
        if mins >= 1:
            note += f" · ✨ clutter removed ({nice_duration(mins)} less listening)"
    voice = job["voice_te"] if lang == "te" else job["voice_en"]
    job["voice_used"] = voice
    status, outputs, saved = "", [], 0
    job["outputs"] = outputs
    for frac, status in record(md, title, lang, voice, job["speed"], job["out_dir"], stop, outputs,
                               author=author, cover=cover):
        job.update(pct=int(frac * 100), status=status)
        if len(outputs) != saved:  # another file was started
            saved = len(outputs)
            save_queue()
    if stop():
        raise InterruptedError
    took = status.replace("DONE in ", "")
    n_mp3 = sum(o.endswith(".mp3") for o in outputs)
    parts = f" · {n_mp3} chapter files" if n_mp3 > 1 else ""
    parts += " + M4B" if any(o.endswith(".m4b") for o in outputs) else ""
    job.update(state="done", pct=100, status=f"✅ Done in {took}{parts}{note}")


def _file_away(origin):
    """A book from the auto folder: once everything asked for is finished, its file goes to Done – or to Not converted."""
    with qlock:   # (all of it: the list and the folder watcher may both notice that a book is finished)
        mine = [j for j in jobs if j.get("origin") == origin]
        if not mine or any(j["state"] in ("waiting", "working") for j in mine):
            return
        ok = all(j["state"] == "done" for j in mine)
        src = Path(origin)
        inbox = src.parent.parent if src.parent.name in ("Done", NOT_DONE) else src.parent
        to = inbox / ("Done" if ok else NOT_DONE)
        if not src.exists() or src.parent == to:
            return
        try:
            to.mkdir(exist_ok=True)
            new = unique(to / src.name)
            shutil.move(str(src), new)
        except OSError as e:
            log(f"⚠️ Couldn't move **{src.name}**: {e}")
            return
        for j in mine:
            j["origin"] = str(new)
        save_queue()
        log(f"✅ **{src.name}** is ready – the file is in *Done* now." if ok else
            f"⚠️ **{src.name}** wasn't finished – the file is in *{NOT_DONE}* now. Open the list to see why, or to try again.")


NOT_DONE = "Not converted"


def _worker(kind):
    while True:
        with qlock:
            job = None if paused[kind] else next(
                (j for j in jobs if j["state"] == "waiting" and (j["kind"] == "markdown") == (kind == "markdown")
                 and (j["source"] == "watch" or not HELPER)), None)
        if job is None:
            _wake.wait(3)
            _wake.clear()
            continue
        try:
            with keep_awake():
                _run_job(job)
            if job["source"] == "watch" and job["state"] == "done":
                notify("📚 Ready: " + job["name"], "Markdown saved" if job["kind"] == "markdown" else "Audiobook saved")
        except InterruptedError:
            job.update(state="cancelled", status="⏹ Stopped – anything recorded so far was kept")
        except Exception as e:
            msg = getattr(e, "message", None) or str(e) or e.__class__.__name__
            msg = msg.replace(Path(job["file"]).name, job["name"] + Path(job["file"]).suffix)   # not the queue's code name
            job.update(state="failed", status=f"⚠️ Couldn't do this one: {msg[:260]}")
        save_queue()
        if job.get("origin"):
            _file_away(job["origin"])


def find(jid):
    return next((j for j in jobs if j["id"] == jid), None)


def cancel(jid=None, kind=None):
    with qlock:
        for j in jobs:
            if (jid and j["id"] == jid) or (jid is None and (kind is None or j["kind"] == kind)):
                if j["state"] in ("waiting", "working"):
                    j.update(state="cancelled", status="⏹ Stopped")
        save_queue()


def retry(jid):
    with qlock:
        j = find(jid)
        if j and j["state"] in ("failed", "cancelled", "done"):
            j.update(state="waiting", status="Waiting (trying again)", pct=0, outputs=[])
        save_queue()
    _wake.set()


def remove(jid):
    with qlock:
        j = find(jid)
        if j and j["state"] != "working":
            if j.get("origin"):
                _settle(j)
            jobs.remove(j)
            _forget_files(j)
        save_queue()


def _settle(j):
    """A finished auto-folder job leaves the list: put its file away first, or it would be found and made again."""
    if not any(k is not j and k.get("origin") == j["origin"] and k["state"] in ("waiting", "working") for k in jobs):
        _file_away(j["origin"])


def _forget_files(j):
    Path(j["file"]).unlink(missing_ok=True)
    if j.get("cover_file"):
        Path(j["cover_file"]).unlink(missing_ok=True)


def move_up(jid):
    with qlock:
        j = find(jid)
        if j and j["state"] == "waiting":
            waiting = [k for k in jobs if k["state"] == "waiting" and k["kind"] == j["kind"]]
            i = waiting.index(j)
            if i > 0:
                a, b = jobs.index(waiting[i - 1]), jobs.index(j)
                jobs[a], jobs[b] = jobs[b], jobs[a]
        save_queue()


def clear_finished(kind=None, source=None):
    with qlock:
        for j in list(jobs):
            if j["state"] in ("done", "failed", "cancelled") and (kind is None or j["kind"] == kind) \
                    and (source is None or j["source"] == source):
                if j.get("origin"):
                    _settle(j)
                jobs.remove(j)
                _forget_files(j)
        save_queue()


ICONS = {"waiting": "🕒", "working": "⏳", "done": "✅", "failed": "⚠️", "cancelled": "⏹"}


def table(kind=None, source=None):
    rows = []
    for j in jobs:
        if (kind and j["kind"] != kind) or (source and j["source"] != source):
            continue
        lang = LANG_NAMES.get(j.get("detected") or j["lang"], "")
        what = "📝 Markdown" if j["kind"] == "markdown" else f"🎧 {lang}"
        if j["kind"] == "audio" and j["state"] in ("done", "working"):
            what += f" · {(j.get('voice_used') or '').split(' –')[0]}"
        pct = 100 if j["state"] == "done" else int(j["pct"] or 0)
        bar = "▰" * round(pct / 20) + "▱" * (5 - round(pct / 20))
        rows.append([j["id"], f"{ICONS.get(j['state'], '')} {j['name']}", what, f"{bar} {pct}%", j["status"]])
    return rows


def summary(kind):
    mine = [j for j in jobs if (j["kind"] == "markdown") == (kind == "markdown")]
    waiting = sum(j["state"] == "waiting" for j in mine)
    done = sum(j["state"] == "done" for j in mine)
    busy = next((j for j in mine if j["state"] == "working"), None)
    if paused[kind]:
        head = "⏸ **Paused.** Press *Resume* to carry on."
    elif busy:
        head = f"⏳ **Working on:** {busy['name']}"
    elif waiting:
        head = "⏳ Starting the next one…"
    else:
        head = "💤 **Nothing running right now.**"
    return f"{head}  \n{waiting} waiting · {done} finished"


# =========================================================== auto folder
activity = []
_sizes = {}


def log(msg):
    activity.insert(0, f"{time.strftime('%H:%M')}  {msg}")
    del activity[60:]


_told = set()


def _watcher():
    while True:
        time.sleep(8)
        if not S["watch_on"]:
            continue
        inbox, outbox = Path(S["watch_in"]), Path(S["watch_out"])
        try:
            inbox.mkdir(parents=True, exist_ok=True)
            outbox.mkdir(parents=True, exist_ok=True)
            for p in inbox.iterdir():   # say once why a file is left where it is
                if p.is_file() and p.suffix.lower() in UNSUPPORTED and str(p) not in _told:
                    _told.add(str(p))
                    log(f"⚠️ **{p.name}** was left in the folder: {UNSUPPORTED[p.suffix.lower()]}.")
            for origin in {j["origin"] for j in list(jobs) if j.get("origin")}:   # (also after a stop, or a restart)
                if Path(origin).parent == inbox:
                    _file_away(origin)
            busy = {j.get("origin") for j in list(jobs)}
            files = [p for p in inbox.iterdir()
                     if p.is_file() and str(p) not in busy and not p.name.startswith((".", "~$")) and p.suffix.lower() in ALL_TYPES]
        except Exception as e:
            log(f"⚠️ Can't open the folder: {e}")
            continue
        for p in files:
            size = p.stat().st_size
            if _sizes.get(str(p)) != size:  # still being copied in – check again next time
                _sizes[str(p)] = size
                continue
            _sizes.pop(str(p), None)
            made = []
            for what in S["watch_make"]:
                kind = "markdown" if what.startswith("Markdown") else "audio"
                if kind == "audio" and p.suffix.lower() not in BOOK_TYPES:
                    continue
                sections = kind == "markdown" and S.get("md_layout") == "sections"
                add_job(p, kind, lang=S["watch_lang"], out_dir=S["vault_dir"] if sections else str(outbox),
                        source="watch", layout=S.get("md_layout") if kind == "markdown" else None, origin=str(p))
                made.append("Markdown" if kind == "markdown" else "audiobook")
            if not made:   # a photo, when only audiobooks are asked for: nothing to wait for
                (inbox / "Done").mkdir(exist_ok=True)
                shutil.move(str(p), unique(inbox / "Done" / p.name))
            log(f"📥 Found **{p.name}** → making {' + '.join(made) or 'nothing (photo files only make Markdown)'}")


def notify(title, text=""):
    """A Mac notification (no sound), e.g. when a book from the auto folder is ready."""
    if not S.get("notify", True) or os.environ.get("AKB_NO_NOTIFY"):
        return
    q = lambda t: str(t).replace("\\", "").replace('"', "'")[:180]  # noqa: E731
    try:
        subprocess.Popen(["osascript", "-e", f'display notification "{q(text)}" with title "AK Book Works" subtitle "{q(title)}"'],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


# Only one copy of the engine works at a time: the app, or the helper that keeps the auto folder going while the app is
# closed (autosync.py). When the app opens, it asks the helper to step aside; a book it was making starts again here.
HELPER = bool(os.environ.get("AKB_HELPER"))   # running as autosync.py: only auto-folder books are made
ENGINE_LOCK = DATA / "engine.lock"
WANTS_ENGINE = DATA / "app-wants-engine"
_engine_lock = open(ENGINE_LOCK, "a+")


def _take_engine():
    import fcntl
    if os.environ.get("AKB_HELPER"):  # autosync.py already holds the lock
        return
    for n in range(120):
        try:
            fcntl.flock(_engine_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            _engine_lock.truncate(0)
            _engine_lock.write(f"app {os.getpid()}\n")
            _engine_lock.flush()
            break
        except OSError:
            if n == 0:
                _engine_lock.seek(0)
                if not _engine_lock.read().startswith("helper"):
                    break   # another copy of the app has it (as before 1.6, both carry on)
                WANTS_ENGINE.touch()
                print("the auto-folder helper is working – asking it to stop")
            time.sleep(0.25)
    WANTS_ENGINE.unlink(missing_ok=True)


_take_engine()
_load_queue()
threading.Thread(target=_worker, args=("audio",), daemon=True).start()
threading.Thread(target=_worker, args=("markdown",), daemon=True).start()
threading.Thread(target=_watcher, daemon=True).start()
