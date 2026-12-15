"""Downloads the voices and the Telugu scanner – once, straight from their makers, checked and at fixed versions.

Run by install.sh:  python vs_models.py voices
The app also calls it if a file is missing, so a half-finished install repairs itself."""
import hashlib
import http.client
import os
import shutil
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODELS = ROOT / "models"

os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"  # no usage statistics to Hugging Face …
os.environ["ORT_DISABLE_TELEMETRY"] = "1"     # … or to Microsoft (ONNX Runtime, which runs the voices)
HF_FOLDER = MODELS / "huggingface"  # made by install.sh: voices and sign-in stay inside the app's own folder
if HF_FOLDER.is_dir():              # (copies from before 1.5.1 keep using the Mac's shared Hugging Face folder)
    os.environ["HF_HOME"] = str(HF_FOLDER)
    for _k in ("HF_HUB_CACHE", "HUGGINGFACE_HUB_CACHE", "HF_TOKEN_PATH"):
        os.environ.pop(_k, None)

# English voices: Kokoro-82M (Apache-2.0), as ONNX files from the kokoro-onnx project
_KOKORO = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
ENGLISH = {
    "kokoro-v1.0.onnx": (325532387, "7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5"),
    "voices-v1.0.bin": (28214398, "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d"),
}
# Telugu voices: indic-tiny-tts-telugu (weights CC-BY-4.0, code MIT). Its code runs in the app, so the version is fixed.
TELUGU_REPO = "sulabhkatiyar/indic-tiny-tts-telugu"
TELUGU_REVISION = "135ea08dcf0ecae4c6df164598e9cc1d3091fbc4"
# Telugu scanner: IndicOCR (Indic Open Model License) – each person accepts its terms on Hugging Face first
SCANNER_REPO = "bodhan-ai/indic-ocr"
SCANNER_REVISION = "cd50d301d0e17e8ecb32fc49c8ccbd7914dcfc25"
SCANNER_DIR = MODELS / "indic-ocr"
SCANNER_UNFINISHED = SCANNER_DIR / ".downloading"  # there until every file of the scanner has arrived
SCANNER_BIG = {  # fetched by _download, which carries on after a break (Hugging Face's own tool starts again)
    "weights/layout/model.safetensors":
        (133301428, "051fa9741b713f164eef74ef25b88defa87670ab64995cfe431d413685bf0a3f"),
    "weights/ocr/model-00001-of-00001.safetensors":
        (1734372747, "40f6a5ce321d65ce18db429c9e8c8b2d2d22d4ec7d71737d150cc0a6edf9ae5f"),
}
SCAN = dict(busy=False, percent=0, error="")  # how the scanner download is going, for the Settings tab
_scan_lock = threading.Lock()


class VoiceMissing(RuntimeError):
    """A voice isn't on this Mac and couldn't be downloaded. The text can be shown as it is."""


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _download(url, path, size, sha, progress, token=None):
    """Download to a .part file (carrying on from an earlier try), check it, then put it in place."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    have = part.stat().st_size if part.exists() else 0
    if shutil.disk_usage(path.parent).free < size - have + 300_000_000:
        raise RuntimeError(f"There isn't enough free disk space: {path.name} needs {size // 1_000_000:,} MB.")
    fails = 0
    while fails < 5:
        have = part.stat().st_size if part.exists() else 0
        if have < size:
            req = urllib.request.Request(url, headers={"Range": f"bytes={have}-"} if have else {})
            if token:  # only for the first address, not for the file server it sends us on to
                req.add_unredirected_header("Authorization", f"Bearer {token}")
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    resumed = r.status == 206
                    got = have if resumed else 0
                    with open(part, "ab" if resumed else "wb") as f:
                        for block in iter(lambda: r.read(1 << 20), b""):
                            f.write(block)
                            got += len(block)
                            progress(got, size)
            except urllib.error.HTTPError as e:
                if e.code in (401, 403, 404):
                    raise
                print(f"{path.name}: the server answered {e.code}")
            except (OSError, http.client.HTTPException) as e:
                print(f"{path.name}: connection problem ({e})")
        now = part.stat().st_size if part.exists() else 0
        if now == size and _sha256(part) == sha:
            part.replace(path)
            return
        if now >= size:
            part.unlink()  # complete but wrong: start again
        elif now > have:
            fails = 0      # it moved on, so keep going
        fails += 1
        time.sleep(min(3 * fails, 10))
    raise RuntimeError(f"{path.name} could not be downloaded. Check the internet connection and try again.")


def _printer(name):
    last = [-1]

    def show(got, size):
        step = got * 4 // size * 25
        if step != last[0]:
            last[0] = step
            print(f"   {name}: {step}%", flush=True)
    return show


def english():
    """The folder with the English voice files (downloaded the first time, about 350 MB)."""
    for name, (size, sha) in ENGLISH.items():
        path = MODELS / name
        if not path.exists() or path.stat().st_size != size:
            print(f"→ Downloading the English voices: {name} ({size // 1_000_000} MB)", flush=True)
            try:
                _download(_KOKORO + name, path, size, sha, _printer(name))
            except Exception as e:
                print(f"English voices: {type(e).__name__}: {e}")
                raise VoiceMissing(str(e) if "disk space" in str(e) else "The English voices could not be downloaded. "
                                   "Check the internet connection and try again.") from e
    return MODELS


def telugu():
    """The folder with the Telugu voices (downloaded the first time, about 100 MB)."""
    from huggingface_hub import snapshot_download
    want = dict(revision=TELUGU_REVISION, ignore_patterns=["*.safetensors"])
    try:
        return snapshot_download(TELUGU_REPO, local_files_only=True, **want)
    except Exception:
        pass
    try:
        return snapshot_download(TELUGU_REPO, **want)
    except Exception as e:
        print(f"Telugu voices: {type(e).__name__}: {e}")
        raise VoiceMissing("The Telugu voices could not be downloaded. Check the internet connection and try again.") from e


def scanner():
    """Download the Telugu scanner (about 1.8 GB). Needs a Hugging Face sign-in and its terms accepted."""
    from huggingface_hub import get_token, hf_hub_url, snapshot_download
    SCANNER_DIR.mkdir(parents=True, exist_ok=True)
    SCANNER_UNFINISHED.touch()
    for old in (SCANNER_DIR / ".cache").rglob("*.incomplete"):  # left by a download that was cut off
        old.unlink(missing_ok=True)
    # the small files first: this also finds out at once whether the terms were accepted
    snapshot_download(SCANNER_REPO, revision=SCANNER_REVISION, local_dir=str(SCANNER_DIR),
                      ignore_patterns=[*SCANNER_BIG, "assets/*"])
    if not (SCANNER_DIR / "indic_ocr.py").exists():  # the list of files didn't come through
        raise RuntimeError("the scanner's small files could not be downloaded")
    total, before = sum(size for size, _ in SCANNER_BIG.values()), 0
    for name, (size, sha) in SCANNER_BIG.items():
        path = SCANNER_DIR / name
        if not (path.exists() and path.stat().st_size == size):
            _download(hf_hub_url(SCANNER_REPO, name, revision=SCANNER_REVISION), path, size, sha,
                      lambda got, _size, base=before: SCAN.update(percent=(base + got) * 100 // total), get_token())
        before += size
    SCANNER_UNFINISHED.unlink(missing_ok=True)


def scanner_start():
    """Download the scanner in the background (does nothing if that is already going on). SCAN says how it's going."""
    with _scan_lock:
        if SCAN["busy"]:
            return
        SCAN.update(busy=True, percent=0, error="")

    def go():
        try:
            scanner()
        except Exception as e:
            print(f"scanner download failed: {type(e).__name__}: {e}")
            if "Gated" in type(e).__name__ or "401" in str(e) or "403" in str(e) or "Token" in type(e).__name__:
                SCAN["error"] = "Please do steps 1–3 first: accept the scanner's terms, then sign in."
            elif "disk space" in str(e) or getattr(e, "errno", None) == 28:
                SCAN["error"] = "There isn't enough free disk space. About 2.5 GB is needed."
            else:
                SCAN["error"] = ("Please check the internet connection, then press the button again – it carries on "
                                 "where it stopped.")
        finally:
            SCAN["busy"] = False
    threading.Thread(target=go, daemon=True).start()


if __name__ == "__main__":
    if sys.argv[1:] != ["voices"]:
        sys.exit(__doc__)
    os.environ["HF_HUB_DISABLE_PROGRESS_BARS"] = "1"
    os.environ["HF_HUB_VERBOSITY"] = "error"
    try:
        english()
        print("→ Getting the Telugu voices (about 100 MB the first time)", flush=True)
        telugu()
    except Exception as e:
        sys.exit(f"   {str(e).strip().splitlines()[0][:200] if str(e).strip() else type(e).__name__}")
