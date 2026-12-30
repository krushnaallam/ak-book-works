"""Adds the app's AI connection to Claude on this Mac, or takes it out again. Nothing else in Claude's settings changes.

    claude.py add | remove | status

Claude's settings are backed up first and replaced in one step, so they are never half-written. The backups stay on this
Mac, readable only by this person; they can hold private keys, so never share them."""
import json
import os
import shlex
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAME = "ak-book-works"
CONFIG = Path(os.environ.get("AK_TOOLS_CLAUDE_CONFIG",
                             Path.home() / "Library/Application Support/Claude/claude_desktop_config.json"))
OURS = {"books.py", "markdown_reader.py"}   # (markdown_reader.py: the separate connector some people already have)


class Problem(Exception):
    pass


def entry():
    """How any AI app starts the connection."""
    python = HERE.parent.parent / "env/bin/python"
    if not python.is_file():   # running from the project folder
        import vs_pdfpages
        python = Path(vs_pdfpages._python())
    return dict(command=str(python), args=["-I", "-B", str(HERE / "books.py")])


def other_ai():
    """(settings most AI apps understand, one line for Claude Code)"""
    e = entry()
    return (json.dumps({"mcpServers": {NAME: e}}, indent=2, ensure_ascii=False),
            f"claude mcp add {NAME} --scope user -- " + " ".join(map(shlex.quote, [e["command"], *e["args"]])))


def _read():
    try:
        raw = CONFIG.read_bytes()
    except FileNotFoundError:
        return b"", {}
    try:
        data = json.loads(raw.decode("utf-8")) if raw.strip() else {}
    except ValueError:
        raise Problem("Claude's settings file can't be understood, so nothing was changed.") from None
    if not isinstance(data, dict) or not isinstance(data.get("mcpServers", {}), dict):
        raise Problem("Claude's settings file looks different from what was expected, so nothing was changed.")
    return raw, data


def _mine(e):
    args = e.get("args") if isinstance(e, dict) else None
    last = Path(str(args[-1])) if isinstance(args, list) and args else Path("-")
    return last.name in OURS and last.is_file()


def status():
    """"connected", "off" or "no-claude"."""
    if not CONFIG.parent.is_dir():
        return "no-claude"
    try:
        return "connected" if any(_mine(e) for e in _read()[1].get("mcpServers", {}).values()) else "off"
    except (Problem, OSError):
        return "off"


def _private(path, data, mode=0o600):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(path, mode)


def _change(edit):
    for _ in range(5):
        raw, data = _read()
        servers = data.get("mcpServers", {})
        before = json.dumps(servers)
        edit(servers)
        if json.dumps(servers) == before:
            return False
        data["mcpServers"] = servers
        real = CONFIG.resolve()
        mode = real.stat().st_mode & 0o777 if real.exists() else 0o600
        stamp = f"{time.strftime('%Y-%m-%d %H.%M.%S')}-{time.monotonic_ns() % 1000000}"
        if raw:
            folder = HERE.parent.parent / "data/connect/claude-backups"
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            _private(folder / f"claude_desktop_config {stamp}.json", raw)
        part = real.with_name(f".{real.name}.{stamp}")
        try:
            _private(part, json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8"), mode)
            if _read()[0] != raw:   # Claude saved something in the meantime: start again from the new file
                continue
            os.replace(part, real)
        finally:
            part.unlink(missing_ok=True)
        return True
    raise Problem("Claude kept saving its settings at the same time. Please try again in a moment.")


def add():
    """True when something was added, False when it was already there."""
    if status() == "no-claude":
        raise Problem("Claude's desktop app isn't on this Mac. Install and open it once, then try again.")
    if status() == "connected":
        return False

    def edit(servers):
        if NAME in servers and not _mine(servers[NAME]) and Path(str((servers[NAME].get("args") or ["-"])[-1])).name not in OURS:
            raise Problem(f"Claude already has another connection called {NAME}, so nothing was changed.")
        servers[NAME] = entry()
    changed = _change(edit)
    time.sleep(1.5)   # Claude rewrites this file while it is open: make sure the line is still there
    if status() != "connected":
        raise Problem("Claude's settings didn't keep the connection. Quit Claude, press the button again, then open Claude.")
    return changed


def remove():
    """Takes out only the app's own entry (never the separate connector)."""
    def edit(servers):
        if NAME in servers and Path(str((servers[NAME].get("args") or ["-"])[-1])).name == "books.py":
            del servers[NAME]
    return _change(edit)


if __name__ == "__main__":
    sys.path.insert(0, str(HERE.parent))
    if sys.argv[1:] not in (["add"], ["remove"], ["status"]):
        sys.exit(__doc__)
    try:
        print(dict(add=add, remove=remove, status=status)[sys.argv[1]]())
    except Problem as e:
        sys.exit(str(e))
