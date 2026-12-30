"""Reads the text pages of a PDF several at a time, in small helper programs, so big books take a fraction of the time.

The text is exactly what reading page by page gives. If anything goes wrong, the caller reads the pages the usual way."""
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

BLOCK = 8          # pages given to a helper in one go
WORTH_IT = 24      # shorter documents are quicker without helpers


def _options():
    return dict(page_chunks=True, show_progress=False, use_ocr=False, ignore_images=True, ignore_graphics=True)


def _python():
    """The app's own Python (inside the app bundle sys.executable is something else)."""
    import pymupdf
    py = Path(pymupdf.__file__).resolve().parents[4] / "bin/python"
    return str(py) if py.exists() else sys.executable


def helpers():
    """How many at once: the fast cores, but never more than the memory allows (about 0.6 GB each)."""
    try:
        fast = int(subprocess.run(["/usr/sbin/sysctl", "-n", "hw.perflevel0.physicalcpu"], capture_output=True, text=True).stdout)
        gb = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2 ** 30
    except (ValueError, OSError):
        return 2
    return max(1, min(4, fast, int(gb // 4)))


def read(path, pages, tell=lambda done, total: None):
    """{page index: markdown} for the pages asked for, or None when the caller should do it itself."""
    n = min(helpers(), -(-len(pages) // BLOCK))
    if len(pages) < WORTH_IT or n < 2:
        return None
    todo = [pages[i:i + BLOCK] for i in range(0, len(pages), BLOCK)][::-1]
    out, failed, lock, procs = {}, [], threading.Lock(), []

    def feed(p):
        try:
            while not failed:
                with lock:
                    if not todo:
                        break
                    block = todo.pop()
                p.stdin.write(json.dumps(block) + "\n")
                p.stdin.flush()
                got = json.loads(p.stdout.readline())
                if len(got) != len(block):
                    raise ValueError("pages missing")
                with lock:
                    out.update({int(k): v for k, v in got.items()})
                    done = len(out)
                tell(done, len(pages))
            p.stdin.close()
        except Exception as e:
            failed.append(e)
    try:
        for _ in range(n):
            procs.append(subprocess.Popen([_python(), "-I", "-B", str(Path(__file__).resolve()), str(path)], text=True,
                                          encoding="utf-8", stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                          stderr=subprocess.DEVNULL))
        threads = [threading.Thread(target=feed, args=(p,), daemon=True) for p in procs]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    except OSError:
        return None
    finally:
        for p in procs:   # (also when the person presses Stop: tell() raises in that case)
            p.kill()
            p.wait()
    return out if not failed and len(out) == len(pages) else None


def main(path):
    answers = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)   # whatever the reading tools print must not get between the answers
    import pymupdf
    import pymupdf4llm
    doc = pymupdf.open(path)
    for line in sys.stdin:
        chunks = pymupdf4llm.to_markdown(doc, pages=json.loads(line), **_options())
        answers.write(json.dumps({c["metadata"]["page_number"] - 1: c["text"] for c in chunks}) + "\n")
        answers.flush()


if __name__ == "__main__":
    main(sys.argv[1])
