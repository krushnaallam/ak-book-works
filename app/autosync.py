"""Keeps the auto folder working while AK Book Works is closed.

macOS starts this every 2 minutes once you switch it on in the app (Auto folder → "Keep working when the app is
closed"). It does nothing and quits at once unless the auto folder is on, the app is closed and there is something to
do. Then it makes the books like the app would, shows a notification for each one, and quits when the folder is empty.
When you open the app it stops at once and the app carries on (a book it was in the middle of starts again there).

    autosync.py            run once (what macOS does)
    autosync.py --on/--off switch the helper on or off (the app does this for you)
"""
import json
import os
import sys
import time
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
ROOT = APP_DIR.parent
DATA = ROOT / "data"
LABEL = "com.akbookworks.autosync"
PLIST = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
EVERY = 120  # seconds


def _settings():
    try:
        return json.loads((DATA / "settings.json").read_text(encoding="utf-8"))
    except Exception:
        return {}


def _python():
    env = ROOT / "env" / "bin" / "python"
    return str(env if env.exists() else Path(sys.executable))


def _launchctl(*args):
    if os.environ.get("AKB_NO_LAUNCHD"):  # tests: write the file, don't tell macOS
        return True
    import subprocess
    return subprocess.run(["launchctl", *args], capture_output=True).returncode == 0


def switch(on):
    """Add or remove the helper. Only this one file in your LaunchAgents folder is touched."""
    import plistlib
    domain = f"gui/{os.getuid()}"
    _launchctl("bootout", f"{domain}/{LABEL}")
    if not on:
        PLIST.unlink(missing_ok=True)
        return True
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    tmp = PLIST.with_suffix(".tmp")
    tmp.write_bytes(plistlib.dumps({
        "Label": LABEL,
        "ProgramArguments": [_python(), str(APP_DIR / "autosync.py")],
        "StartInterval": EVERY,
        "RunAtLoad": True,
        "ProcessType": "Background",
        "LowPriorityIO": True,
        "Nice": 5,
        "EnvironmentVariables": {"PYTHONUTF8": "1", "LANG": "en_US.UTF-8", "LC_ALL": "en_US.UTF-8"},
        "StandardOutPath": str(DATA / "autosync-log.txt"),
        "StandardErrorPath": str(DATA / "autosync-log.txt"),
    }))
    os.replace(tmp, PLIST)
    return _launchctl("bootstrap", domain, str(PLIST))


def is_on():
    return PLIST.exists()


def _has_files(folder):
    """A book or document waiting in the folder (vs_readers loads nothing big when it's imported)."""
    sys.path.insert(0, str(APP_DIR))
    from vs_readers import ALL_TYPES
    try:
        return any(p.is_file() and not p.name.startswith((".", "~$")) and p.suffix.lower() in ALL_TYPES
                   for p in Path(folder).iterdir())
    except OSError:
        return False


def _queued():
    try:
        jobs = json.loads((DATA / "queue.json").read_text(encoding="utf-8"))
    except Exception:
        return False
    return any(j.get("source") == "watch" and j.get("state") in ("waiting", "working") for j in jobs)


def run_once():
    s = _settings()
    if not (s.get("watch_on") and s.get("bg_watch")):
        return
    if not (_has_files(s.get("watch_in", "")) or _queued()):
        return  # nothing to do: quit before loading anything big
    import fcntl
    DATA.mkdir(exist_ok=True)
    lock = open(DATA / "engine.lock", "a+")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return  # the app is open (or another helper is working) – it does the work
    lock.truncate(0)
    lock.write(f"helper {os.getpid()}\n")
    lock.flush()
    os.environ["AKB_HELPER"] = "1"
    sys.path.insert(0, str(APP_DIR))
    os.chdir(APP_DIR)
    print(f"--- {time.ctime()}: working on the auto folder while the app is closed", flush=True)
    import vs_engine as E
    idle = 0   # (the helper only works on auto-folder books: see HELPER in vs_engine._worker)
    while True:
        time.sleep(2)
        if E.WANTS_ENGINE.exists():  # the app was opened: stop now, it carries on from here
            print("the app was opened – handing over", flush=True)
            os._exit(0)
        busy = any(j["state"] in ("waiting", "working") and j.get("source") == "watch" for j in E.jobs)
        idle = 0 if busy or _has_files(E.S["watch_in"]) else idle + 1
        if idle >= 15:  # 30 seconds with nothing left to do
            print(f"--- {time.ctime()}: all done", flush=True)
            os._exit(0)


if __name__ == "__main__":
    if "--on" in sys.argv or "--off" in sys.argv:
        print("on" if switch("--on" in sys.argv) else "couldn't change it")
    else:
        run_once()
