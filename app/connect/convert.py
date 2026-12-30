"""Turns a PDF, scan, ebook, Word file ... into a study book in Markdown, exactly as the app does it.

Runs as its own process (python convert.py <file>), so a long book never holds up a conversation, its memory is given
back at the end, and a damaged file can't harm anything else. A book appears only when all of it is ready."""
import fcntl
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [p for p in (str(HERE), str(HERE.parent)) if p not in sys.path]
import documents as D  # noqa: E402
from mcp_stdio import Problem  # noqa: E402

JOBS = D.WORK / "convert"


def unique(path):
    path, n = Path(path), 2
    out = path
    while out.exists():
        out = path.with_name(f"{path.stem} ({n}){path.suffix}" if path.suffix == ".md" else f"{path.name} ({n})")
        n += 1
    return out


def running(key):
    """Is this file being converted right now? (The converter holds a lock for as long as it lives.)"""
    try:
        with open(JOBS / f"{key}.lock", "a") as f:
            fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)  # (shared: two that look at once don't disturb each other)
        return False
    except FileNotFoundError:
        return False
    except OSError:
        return True


def ensure(path, wait, tell=lambda status: True):
    """-> the converted book's folder or file; None if it needs longer than `wait` seconds (it carries on by itself)."""
    made = D.converted(path)
    if made:
        return made
    key, end = D.key_of(path), time.monotonic() + wait
    state = JOBS / f"{key}.json"
    if not running(key):
        D.write_json(state, dict(state="starting", status="Opening…", file=str(path)))
        proc = D.background(__file__, path)
    else:
        proc = None
    while time.monotonic() < end:
        now = D.read_json(state) or {}
        if now.get("state") == "failed":
            raise Problem(now["status"])
        if now.get("state") == "done":
            return D.converted(path)
        if (proc is None or proc.poll() is not None) and not running(key) and \
                (D.read_json(state) or {}).get("state") not in ("done", "failed"):  # (two may have started at once: one goes on)
            if made := D.converted(path):
                return made
            raise Problem(f"“{path.name}” could not be converted: the converter stopped. The file may be damaged.")
        if tell(now.get("status", "")) is False:
            return None
        time.sleep(0.2)
    return None


def _sweep(key):
    """Remove this conversion's own half-made files."""
    for folder in (D.LIBRARY, Path(D.settings()["md_dir"])):
        shutil.rmtree(folder / f".{key}", ignore_errors=True)


def _deliver(made, folder, key):
    """Move the finished book into a folder: first under a hidden name, so it appears only when all of it is there."""
    folder.mkdir(parents=True, exist_ok=True)
    hidden = folder / f".{key}"
    if not made.is_relative_to(hidden):  # (in the tools' own folder it is already under a hidden name)
        shutil.rmtree(hidden, ignore_errors=True)
        hidden.mkdir()
        made = Path(shutil.move(str(made), str(hidden / made.name)))
    final = unique(folder / made.name)
    made.rename(final)
    return final


def cancel(path):
    """Stop converting this file. Nothing half-made is kept."""
    key = D.key_of(path)
    now = D.read_json(JOBS / f"{key}.json") or {}
    if not running(key) or not now.get("pid"):
        return False
    try:
        os.killpg(now["pid"], signal.SIGKILL)  # (the lock shows that this is the converter, and it leads its own group)
    except ProcessLookupError:
        return False
    _sweep(key)
    D.write_json(JOBS / f"{key}.json", dict(state="failed", status="Stopped, as asked.", file=str(path)))
    return True


def status():
    """One line for every conversion going on now."""
    out = []
    for f in JOBS.glob("*.json"):
        now = D.read_json(f) or {}
        if now.get("state") in ("starting", "working") and running(f.stem):
            out.append(f"Converting “{Path(now['file']).name}”: {now['status']}")
    return out


def _convert(path, tell):
    D.prepare()
    sys.modules["vs_engine"] = types.SimpleNamespace(unique=unique)  # (make_pack asks AK Book Works' engine for this)
    import vs_ocr_te
    import vs_readers as R
    import vs_study
    vs_ocr_te.MODEL_DIR = D.APP / "models" / "indic-ocr"
    s = D.settings()
    R.PDF_ENGINE["name"] = s["pdf_engine"]
    md, info = R.read_any(path, lambda frac, desc="": tell(f"{desc or 'Reading…'} ({int(frac * 100)}%)"), s["scan_mode"])
    if not md.strip():
        raise Problem("No words were found in it. If it is a scan, the pages must be clear and the right way up.")
    lang = R.detect_lang(md)
    tell("Tidying up…")
    details = R.book_details(path)
    key = D.key_of(path)
    tmp = D.LIBRARY / f".{key}"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    # a PDF's hidden title is often junk; the file's own name is what its owner will ask for
    title = details["title"] if path.suffix.lower() in R.EBOOK_TYPES else re.sub(r"_+", " ", path.stem).strip()
    note = R.scan_note(info, short=True)
    save = lambda where: vs_study.save_book(path, md, R.clean_title(title) or path.stem, details["author"], where,  # noqa: E731
                                            path.name, lang, s)[:2]
    small = s["md_layout"] == "sections"   # these go to the books vault, which keeps its own home note up to date
    try:
        if small:
            final = save(Path(s["vault_dir"]))[0]
        else:
            folder, files = save(tmp)
            final = _deliver(folder if len(files) > 1 else files[0], Path(s["md_dir"]), key)
    except OSError:  # macOS doesn't allow that folder: keep the book here, where it can still be read
        folder, files = save(tmp)
        final = _deliver(folder if len(files) > 1 else files[0], D.LIBRARY, key)
        note += " · Saved inside the app's own folder, because macOS doesn't allow the books folder yet."
    D.write_json(D.LIBRARY / f"{key}.json", dict(source=str(path), made=str(final), note=note.strip(" ·"), when=time.time()))


def main(path):
    path = Path(path)
    key = D.key_of(path)
    JOBS.mkdir(parents=True, exist_ok=True)
    lock = open(JOBS / f"{key}.lock", "a")
    if not D.take(lock):
        return  # another copy is already on it
    state, last = JOBS / f"{key}.json", [0.0]

    def tell(status, now="working", force=False):
        if force or time.monotonic() - last[0] > 0.5:
            last[0] = time.monotonic()
            D.write_json(state, dict(state=now, status=status, file=str(path), pid=os.getpid()))
    tell("Opening…", force=True)
    awake = subprocess.Popen(["/usr/bin/caffeinate", "-i", "-w", str(os.getpid())]) if D.settings()["keep_awake"] else None
    try:
        with open(JOBS / "one-at-a-time.lock", "a") as turn:  # big books one after another, not all at once
            try:
                fcntl.flock(turn, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                tell("Waiting for another book to finish", force=True)
                fcntl.flock(turn, fcntl.LOCK_EX)
            if not D.converted(path):  # (it may have been made a moment ago, when two asked at once)
                _convert(path, tell)
        tell("Ready", "done", True)
    except PermissionError:
        tell("macOS doesn't allow this folder yet. Press Allow if the Mac asks, then try again.", "failed", True)
    except Exception as e:
        if not isinstance(e, (Problem, ValueError)):
            import traceback
            traceback.print_exc()
        tell(re.sub(r"Settings → Hugging Face sign-in", "AK Book Works → Settings → Hugging Face sign-in", str(e))[:400]
             or type(e).__name__, "failed", True)
    finally:
        _sweep(key)
        if awake:
            awake.terminate()


if __name__ == "__main__":
    main(sys.argv[1])
    sys.stdout.flush()
    os._exit(0)  # (some of the reading tools leave helper threads behind)
