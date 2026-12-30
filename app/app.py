"""AK Book Works – audiobooks (English & Telugu), PDF→Markdown and an auto-convert folder. All on this Mac."""
import html
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import parse_qs

# Nothing about you or your books leaves this Mac: switch off the usage statistics of the tools used here.
# (vs_models does the same for Hugging Face and for ONNX Runtime.)
os.environ["GRADIO_ANALYTICS_ENABLED"] = "False"
sys.path.insert(0, str(Path(__file__).resolve().parent))
import vs_models  # noqa: E402  (first: it decides where Hugging Face files are kept)
import autosync  # noqa: E402

import gradio as gr  # noqa: E402

import branding as B  # noqa: E402
import look  # noqa: E402
import vs_engine as E  # noqa: E402
from vs_readers import (ALL_TYPES, BOOK_TYPES, SCAN_MODES, book_details, detect_lang, for_screen,  # noqa: E402
                        read_any, read_many, scan_note)
import vs_clean as C  # noqa: E402
from vs_ebooks import EBOOK_MARK  # noqa: E402

S = E.S


SCAN_LABEL = {v: k for k, v in SCAN_MODES.items()}
LANG_CHOICES = [("English", "en"), ("తెలుగు  Telugu", "te")]
LANG_CHOICES_AUTO = [("Work it out for me", "auto"), ("English", "en"), ("తెలుగు  Telugu", "te")]
LAYOUTS = [("📑 Small sections – parts › chapters › sections (best for AI and Obsidian)", "sections"),
           ("📚 One file per chapter + a contents file", "chapters"),
           ("📄 One single file", "single")]


def gdrive_books():
    """My Drive › Obsidian Books, when Google Drive for desktop is on this Mac (nothing is made until it's used)."""
    for d in sorted((Path.home() / "Library" / "CloudStorage").glob("GoogleDrive-*")):
        if (d / "My Drive").is_dir():
            return str(d / "My Drive" / "Obsidian Books")
    return None


def layout_view(layout, auto=True):
    """Show the settings that belong to the chosen Markdown layout."""
    sec = layout == "sections"
    return (gr.update(visible=layout == "chapters"), gr.update(visible=sec), gr.update(visible=sec and not auto),
            gr.update(visible=not sec), gr.update(visible=sec))


QUALITY = [("Standard – small files (64 kbps)", 64), ("Good (96 kbps)", 96), ("Best – bigger files (128 kbps)", 128)]
HEADERS = ["", "Book", "Type", "Done", "Status"]
WIDTHS = ["6%", "27%", "15%", "13%", "39%"]
AUDIO_EXT = (".mp3", ".wav", ".m4b", ".m4a")
PICK_HINT = "👆 _Tap a row in the list to choose it._"


def save_settings(**changes):
    """Save settings, say so if a typed folder can't be used, and let the window show files from the new folders."""
    typed = {k: str(changes[k] or "").strip() for k in E.FOLDER_KEYS if k in changes}
    E.save_settings(**changes)
    if any(str(Path(v).expanduser()) != S[k] for k, v in typed.items()):
        gr.Warning("That isn't a full folder path (like /Users/you/Music/Books), so the folder wasn't changed.")
    for k in E.FOLDER_KEYS:
        may_show(S[k])


def may_show(folder):
    """The window may only play and show files from the app's own folders – and from a folder it is told about here."""
    if folder and str(folder) not in demo.allowed_paths:
        demo.allowed_paths.append(str(folder))


def md_escape(text):
    """Show text as it is inside Markdown (no accidental bold, lists or links)."""
    return re.sub(r"([\\`*_{}\[\]()#+\-.!|<>~])", r"\\\1", text or "")


def step_head(mark, title, sub=""):
    """A card heading: a round badge (step number or icon), a title and an optional line under it."""
    kind = "n" if str(mark).isdigit() else "n icon"
    sub = f"<small>{sub}</small>" if sub else ""
    return gr.HTML(f'<div class="sh"><span class="{kind}">{mark}</span><div><b>{title}</b>{sub}</div></div>',
                   elem_classes="shead", padding=False)


TYPE_CHIPS = "<div class='chips'>" + "".join(f"<span title='{t}'>{n}</span>" for n, t in (
    ("📕 Ebooks", "EPUB, Kindle (.mobi .azw .azw3 .prc), FB2"), ("📄 PDF", "with text, or scanned"),
    ("📝 Documents", "Word, RTF, OpenDocument, text, Markdown"), ("📊 Slides and sheets", "PowerPoint, Excel, CSV, OpenDocument, Jupyter"),
    ("🌐 Web pages", "HTML, saved Safari and Chrome pages"), ("🖼️ Photos and comics", "JPG, PNG, HEIC, WebP, TIFF, CBZ, CBR"),
    ("💬 Subtitles", "SRT, VTT"))) + "</div>"


def page_head(title, sub=""):
    return gr.HTML(f'<div class="ph"><h2>{title}</h2>' + (f"<p>{sub}</p>" if sub else "") + "</div>",
                   elem_classes="phead", padding=False)


def preview_md(text):
    """Markdown for showing on screen: the details block at the top of study files is left out."""
    return re.sub(r"\A---\n.*?\n---\n+", "", text or "", count=1, flags=re.S)


def words_info(text, lang="en", speed=1.0):
    n = len((text or "").split())
    if not n:
        return "_Nothing here yet. Add a file in step ①, or type / paste text into this box._"
    wpm = (110 if lang == "te" else 155) * float(speed or 1)
    return f"📝 **{n:,} words** · about **{E.nice_duration(n / wpm)}** of listening"


def choose_folder(current):
    r = subprocess.run(["osascript", "-e", "activate", "-e",
                        'POSIX path of (choose folder with prompt "Choose a folder for AK Book Works")'],
                       capture_output=True, text=True)
    return r.stdout.strip().rstrip("/") or current


def open_in_finder(path):
    Path(path).mkdir(parents=True, exist_ok=True)
    subprocess.run(["open", str(path)])


def open_existing(path, gone="That folder was deleted or moved."):
    """Open a folder that should already be there (without making it again)."""
    if path and Path(path).exists():
        subprocess.run(["open", str(path)])
    else:
        gr.Warning(gone if path else "There's no book folder to show yet.")


def reveal(path):
    """Show a file selected in Finder."""
    if path and Path(path).exists():
        subprocess.run(["open", "-R", str(path)])
    else:
        gr.Warning("Choose a file first.")


def open_file(path):
    """Open a file in the Mac's usual app for it (e.g. Markdown in Obsidian or TextEdit)."""
    if path and Path(path).exists():
        subprocess.run(["open", str(path)])
    else:
        gr.Warning("Choose a file first.")


def folder_row(label, value, visible=True, with_row=False):
    with gr.Row(equal_height=False, elem_classes="folderrow", visible=visible) as row:
        box = gr.Textbox(value=value, label=label, scale=5)
        pick = gr.Button("Choose…", scale=0, min_width=96)
        show = gr.Button("📂 Open", scale=0, min_width=96)
    pick.click(choose_folder, box, box)
    show.click(open_in_finder, box, None)
    return (box, row) if with_row else box


def voice_controls(lang_value, stacked=False):
    with (gr.Column() if stacked else gr.Row()):
        en = gr.Dropdown(list(E.EN_VOICES), value=S["en_voice"], label="English narrator", scale=3,
                         visible=lang_value != "te")
        te = gr.Radio(E.TE_VOICES, value=S["te_voice"], label="Telugu voice", scale=2, visible=lang_value != "en")
        speed = gr.Slider(0.7, 1.4, value=S["speed"], step=0.05, label="Reading speed (1 = normal)", scale=2)
    return en, te, speed


def show_voices(lang):
    return gr.update(visible=lang != "te"), gr.update(visible=lang != "en")


# ============================================================ status (top right)
_single = {"busy": False, "pct": 0}


def _active(state=("waiting", "working")):
    with E.qlock:
        return [j["kind"] for j in E.jobs if j["state"] in state]


def status_text():
    active, working = _active(), set(_active(("working",)))
    n_a, n_m = active.count("audio"), active.count("markdown")
    bits = []
    if _single["busy"]:
        bits.append(f"recording {_single['pct']}%")
    if n_a:
        bits.append(f"{n_a} audiobook{'s' if n_a > 1 else ''}")
    if n_m:
        bits.append(f"{n_m} Markdown")
    if not bits:
        text = "✅ Ready – nothing running"
    elif not _single["busy"] and not working and all(E.paused[k] for k, n in (("audio", n_a), ("markdown", n_m)) if n):
        text = "⏸ Paused: " + ", ".join(bits)
    else:
        text = "⏳ Working: " + ", ".join(bits)
        if any(E.paused[k] and k in active for k in ("audio", "markdown")):
            text += " (list paused)"
    if S.get("watch_on"):
        text += "  ·  👀 Auto folder on"
    return text


# ============================================================== queue lists
def queue_controls(kind, source=None):
    """A live list with buttons for the chosen row and for the whole list."""
    picked = gr.State(None)
    tkind = None if source else kind
    shown = {"ids": []}   # the jobs behind the numbered rows on screen

    def rows_now():
        rows = E.table(tkind, source)
        shown["ids"] = [r[0] for r in rows]
        return [[str(n), *r[1:]] for n, r in enumerate(rows, 1)] or [["", "Nothing in this list yet", "", "", ""]]
    summ = gr.Markdown(E.summary(kind), elem_classes="qsum") if source is None else None
    tbl = gr.Dataframe(value=rows_now(), headers=HEADERS, interactive=False, wrap=True,
                       column_widths=WIDTHS, max_height=420)
    play_label = "📝 Open" if kind == "markdown" and not source else ("▶ Play / open" if source else "▶ Play")
    with gr.Row(elem_classes="qbar", equal_height=True):
        sel = gr.Markdown(PICK_HINT, elem_classes="qsel")
        b_play = gr.Button(play_label, size="sm", visible=False, min_width=80)
        b_show = gr.Button("📂 Show file", size="sm", visible=False, min_width=80)
        b_up = gr.Button("⬆️ Do sooner", size="sm", visible=False, min_width=80)
        b_retry = gr.Button("🔁 Try again", size="sm", visible=False, min_width=80)
        b_cancel = gr.Button("⏹ Stop this one", size="sm", visible=False, min_width=80)
        b_remove = gr.Button("🗑 Remove", size="sm", visible=False, min_width=80)
    item_btns = [b_play, b_show, b_up, b_retry, b_cancel, b_remove]
    chosen = {"id": None}   # the row picked last, so its buttons can follow what happens to it

    def row_buttons():
        """Only the buttons that make sense for the chosen row: a finished book can be opened, a waiting one moved up …"""
        j = E.find(chosen["id"]) if chosen["id"] else None
        state = j["state"] if j else None
        made = bool(j and j.get("outputs")) and state != "working"
        return tuple(gr.update(visible=v) for v in (
            made, made, state == "waiting", state in ("failed", "cancelled", "done"), state in ("waiting", "working"),
            j is not None and state != "working"))

    def list_buttons():
        mine = [j["state"] for j in list(E.jobs) if (j["source"] == source if source else j["kind"] == kind)]
        busy = any(x in ("waiting", "working") for x in mine)
        return (gr.update(value="▶ Resume" if E.paused[kind] else "⏸ Pause", visible=busy or E.paused[kind]),
                gr.update(visible=busy), gr.update(visible=any(x in ("done", "failed", "cancelled") for x in mine)))
    player = gr.Audio(type="filepath", label="Listening", visible=False, autoplay=True)
    with gr.Row(elem_classes="qbar listbar"):
        b_pause = gr.Button("⏸ Pause", size="sm", visible=False)
        b_stopall = gr.Button("⏹ Stop all", size="sm", variant="stop", visible=False)
        b_clear = gr.Button("🧹 Clear finished", size="sm", visible=False)
        b_folder = gr.Button("📂 Open the folder", size="sm")

    def refresh():
        """The table (+ summary) and the buttons (the lists share one pause switch, so it's refreshed too)."""
        return (rows_now(),) + ((E.summary(kind),) if summ is not None else ()) + list_buttons() + row_buttons()

    outs = [tbl] + ([summ] if summ is not None else []) + [b_pause, b_stopall, b_clear] + item_btns

    def on_select(evt: gr.SelectData):
        number, name = [*(evt.row_value or []), "", ""][:2]
        jid = shown["ids"][int(number) - 1] if str(number).isdigit() and 0 < int(number) <= len(shown["ids"]) else None
        j = E.find(jid) if jid else None
        if j and not str(name).endswith(j["name"]):   # the list has just changed
            j = None
        chosen["id"] = jid if j else None
        return (j and jid, f"👉 **{md_escape(j['name'])}**" if j else PICK_HINT) + row_buttons()

    def act(fn):
        def run(jid):
            if not (jid and E.find(jid)):
                gr.Warning("Tap a row in the list first.")
            else:
                fn(jid)
            return refresh()
        return run

    def do_remove(jid):
        j = E.find(jid) if jid else None
        keep = (gr.update(), gr.update())
        if not j:
            gr.Warning("Tap a row in the list first.")
            return keep + refresh()
        if j["state"] == "working":
            gr.Warning("That one is being made right now – press “Stop this one” first.")
            return keep + refresh()
        E.remove(jid)
        chosen["id"] = None
        return (None, PICK_HINT) + refresh()

    def finished_files(jid):
        j = E.find(jid) if jid else None
        if not j:
            gr.Warning("Tap a row in the list first.")
            return j, []
        outs_ = [o for o in j.get("outputs") or [] if Path(o).exists()]
        if j["state"] != "working" and j.get("outputs") and not outs_:
            gr.Warning("Its files were deleted or moved.")
            return j, []
        if j["state"] == "working" or not outs_:
            gr.Warning("That one isn't finished yet.")
            return j, []
        return j, outs_

    def play(jid):
        j, files = finished_files(jid)
        if not files:
            return gr.update()
        if files[0].lower().endswith(AUDIO_EXT):
            may_show(Path(files[0]).parent)  # (made before the folder in Settings was changed, perhaps)
            return gr.update(value=files[0], visible=True, label=f"Listening: {j['name']}")
        subprocess.run(["open", files[0]])
        return gr.update()

    def show(jid):
        _, files = finished_files(jid)
        if files:
            subprocess.run(["open", "-R", files[0]])

    def pause(label):
        E.paused[kind] = not str(label).startswith("▶")  # do what the button says, even if another list changed it
        E._wake.set()
        return refresh()

    def stop_all():
        for j in list(E.jobs):
            if (source and j["source"] == source) or (not source and j["kind"] == kind):
                E.cancel(j["id"])
        return refresh()

    def clear():
        E.clear_finished(tkind, source)
        return refresh()

    folder_key = "watch_out" if source == "watch" else ("md_dir" if kind == "markdown" else "audio_dir")
    tbl.select(on_select, None, [picked, sel] + item_btns)
    b_play.click(play, picked, player)
    b_show.click(show, picked, None)
    b_up.click(act(E.move_up), picked, outs)
    b_retry.click(act(E.retry), picked, outs)
    b_cancel.click(act(lambda j: E.cancel(j)), picked, outs)
    b_remove.click(do_remove, picked, [picked, sel] + outs)
    b_pause.click(pause, b_pause, outs)
    b_stopall.click(stop_all, None, outs)
    b_clear.click(clear, None, outs)
    b_folder.click(lambda: open_in_finder(S[folder_key]))
    return refresh, outs


# ===================================================== single book (sync)
_stop_single = {"flag": False}
_last_folder = {"path": None}


def load_single(files, progress=gr.Progress()):
    """-> text, title, author, cover, note, lang, original, clean report, preview, tool note, text-before-replace."""
    if not files:
        return (gr.update(),) * 11
    try:
        md, info = read_many(files, lambda f, d="": progress(f, desc=d), S["scan_mode"])
    except Exception as e:
        raise gr.Error(f"Couldn't open that: {e}")
    if not md.strip():
        raise gr.Error("No words could be found. If it's a photo or scan, make sure it's clear and the right way up.")
    lang = info["lang"]
    first = sorted(files)[0]
    d = book_details(first)
    words = len(md.split())
    note = f"✅ **Loaded** – looks like **{'Telugu' if lang == 'te' else 'English'}** · about {words:,} words"
    if scan_note(info):
        note += "\n\n" + scan_note(info, as_list=True)
    text, report = md, ""
    if S.get("auto_clean", True):
        text, rep, _ = C.clean(md, "audiobook", S.get("clean_audio"))
        report = C.summary(rep, lang) + " _Press **Undo clean-up** to get everything back._"
    text = for_screen(text).replace(EBOOK_MARK, "").lstrip()
    return text, d["title"], d["author"], d["cover"], note, lang, md, report, "", "", None


def clean_preview(original, current, opts, lang):
    src = original or current
    if not (src or "").strip():
        raise gr.Error("Add a book first.")
    _, rep, removed = C.clean(src, "audiobook", opts)
    return "👀 **Preview** (nothing changed yet) – " + C.summary(rep, lang), C.preview_html(removed)


def clean_apply(original, current, opts, lang):
    src = original or current
    if not (src or "").strip():
        raise gr.Error("Add a book first.")
    text, rep, removed = C.clean(src, "audiobook", opts)
    return text, src, C.summary(rep, lang) + " _Press **Undo clean-up** to get everything back._", C.preview_html(removed)


def clean_undo(original, current):
    if not original:
        raise gr.Error("There's nothing to undo.")
    return for_screen(original).replace(EBOOK_MARK, "").lstrip(), "↩️ **Clean-up undone** – the full text is back.", ""


# ---- find and replace (for words a scan misread the same way all through a book)
def _snippets(text, find, n=3, width=32):
    out, start = [], 0
    for _ in range(n):
        i = text.find(find, start)
        if i < 0:
            break
        before = text[max(0, i - width):i].replace("\n", " ")
        after = text[i + len(find):i + len(find) + width].replace("\n", " ")
        if i > width and " " in before:  # start and end on a word boundary (no half Telugu letters)
            before = before.split(" ", 1)[1]
        if " " in after.strip():
            after = after[:after.rstrip().rfind(" ")]
        out.append(f"…{md_escape(before)}**{md_escape(find)}**{md_escape(after)}…")
        start = i + len(find)
    return out


def find_count(text, find):
    if not find:
        raise gr.Error("Type the word or letters to find.")
    n = (text or "").count(find)
    if not n:
        return f"🔎 “{md_escape(find)}” isn't in the text."
    lines = [f"🔎 Found **{n:,}** time{'s' if n != 1 else ''}:"] + [f"- {s}" for s in _snippets(text, find)]
    if n > 3:
        lines.append(f"- _…and {n - 3:,} more_")
    return "\n".join(lines)


def replace_all(text, find, repl, original):
    """Replace everywhere – in the text and in the kept full text, so a later clean-up keeps the fix."""
    if not find:
        raise gr.Error("Type the word or letters to find.")
    text, repl = text or "", repl or ""
    n = text.count(find)
    if not n:
        return (gr.update(),) * 3 + (f"🔎 “{md_escape(find)}” isn't in the text – nothing changed.",)
    new = text.replace(find, repl)
    undo = {"text": text, "original": original, "after": new}
    return (new, original.replace(find, repl) if original else original, undo,
            f"🔁 Replaced **{n:,}** × “{md_escape(find)}” with “{md_escape(repl)}”. "
            "Press **Undo replace** to put it back.")


def replace_undo(undo, text):
    if not undo:
        raise gr.Error("There's nothing to undo.")
    if (text or "") != undo["after"]:
        raise gr.Error("The text was changed after that replace (by typing, a clean-up or a new book), "
                       "so it can't be put back safely.")
    return undo["text"], undo["original"], None, "↩️ **Put back** – the text is as it was before the last replace."


# ---- handy buttons under the text
def show_chapters(text, title, chapters_on):
    """The same chapter split the audiobook will use, so it can be checked before recording."""
    if not (text or "").strip():
        raise gr.Error("Add a book first.")
    parts = E.split_chapters(text) if chapters_on else [(title or "Whole book", text)]
    parts = [(t, E.md_to_speech(b)) for t, b in parts]
    parts = [(t, b) for t, b in parts if b.strip()]
    if not parts:
        return "📑 There's no readable text yet."
    fmt = S.get("audio_format", "mp3")
    if len(parts) == 1:
        one = "one M4B file" if fmt == "m4b" else "one MP3" + (" (and one M4B)" if fmt == "both" else "")
        if not chapters_on:
            return f"📑 **One part** – *A separate MP3 for each chapter* is switched off (step ④), so this becomes {one}."
        if len(E.split_chapters(text, min_words=0)) > 1:
            return (f"📑 **One part** – the chapters here are very short (under about 60 words each), so they're "
                    f"kept together as {one}.")
        return (f"📑 **One part** – no usable chapter titles were found (it needs at least two), so this becomes "
                f"{one}. Lines starting with **#** become chapters.")
    what = {"mp3": "each becomes its own numbered MP3", "m4b": "they become chapter marks in one M4B file",
            "both": "each becomes its own MP3, plus one M4B with chapter marks"}.get(fmt, "each becomes its own MP3")
    rows = [f"{i}. {md_escape(t or 'Start')} · _{len(b.split()):,} words_" for i, (t, b) in enumerate(parts[:80], 1)]
    more = f"\n\n_…and {len(parts) - 80} more._" if len(parts) > 80 else ""
    return f"📑 **{len(parts)} chapters** – {what}:\n\n" + "\n".join(rows) + more


def save_text(text, title):
    if not (text or "").strip():
        raise gr.Error("There's no text to save yet.")
    folder = Path(S["md_dir"])
    folder.mkdir(parents=True, exist_ok=True)
    out = E.unique(folder / f"{E.safe_name(title, 'My book text')}.md")
    out.write_text(text, encoding="utf-8")
    gr.Info(f"Saved {out.name}")
    return f"💾 Saved **{md_escape(out.name)}** in your Markdown folder – find it in **🎧 My files**."


def start_over():
    if _single["busy"]:
        gr.Warning("A recording is still running – press ⏹ Stop first.")
        return (gr.update(),) * 23
    hide = gr.update(value=None, visible=False)
    return (None, "", "", "", None, "", "en", "", "", "", "", None, "", "", "", hide, "", gr.update(visible=False),
            hide, hide, hide, hide, hide)


def queue_single(text, title, author, cover, lang, en_voice, te_voice, speed):
    """Put this book on the background list (Many books) exactly as it is in the box."""
    if not (text or "").strip():
        raise gr.Error("There's no text yet. Add a file in step ①, or type in step ②.")
    name = (title or "").strip() or "My audiobook"
    tag = uuid.uuid4().hex[:8]
    src = E.QUEUE_DIR / f"onebook-{tag}.md"
    src.write_text(text, encoding="utf-8")
    cover_file = None
    if cover is not None:
        cover_file = E.QUEUE_DIR / f"cover-{tag}.jpg"
        try:
            cover.convert("RGB").save(cover_file, "JPEG", quality=92)
        except Exception:
            cover_file = None
    E.add_job(src, "audio", lang=lang, voice_en=en_voice, voice_te=te_voice, speed=speed, name=name, copy=False,
              title=name, author=(author or "").strip(), cover_file=str(cover_file) if cover_file else None,
              no_clean=True)
    gr.Info(f"“{name}” is on the list.")
    return (f"🕒 **“{md_escape(name)}” is on the list** – it's made in the background (see **📚 Many books**). "
            "You can start another book here now.")


def make_samples(text, lang, en_voice, te_voice, speed, progress=gr.Progress()):
    if not (text or "").strip():
        raise gr.Error("Add a book first.")
    progress(0.1, desc="Making short samples from different chapters…")
    got = E.chapter_samples(text, lang, te_voice if lang == "te" else en_voice, speed)
    ups = [gr.update(value=a, label=label, visible=True) for label, a in got]
    ups += [gr.update(value=None, visible=False)] * (4 - len(ups))
    return ups[:4]


def stop_single():
    if not _single["busy"]:
        return ("Nothing is being recorded on this screen. To stop a book on the list, choose it in "
                "**📚 Many books** and press **⏹ Stop this one**.")
    _stop_single["flag"] = True
    return "⏹ Stopping…"


def make_single(text, title, author, cover, lang, en_voice, te_voice, speed, progress=gr.Progress()):
    if not (text or "").strip():
        raise gr.Error("There's no text yet. Add a file in step ①, or type in step ②.")
    if _single["busy"]:
        raise gr.Error("A recording is already running – wait for it to finish, or press ⏹ Stop.")
    _stop_single["flag"] = False
    _single.update(busy=True, pct=0)
    voice = te_voice if lang == "te" else en_voice
    outputs, status = [], ""
    hidden = gr.update(value=None, visible=False)
    try:
        stop = gr.update(visible=True)
        yield hidden, "⏳ Getting started…", gr.update(visible=False), stop
        with E.keep_awake():
            try:
                for i, (frac, status) in enumerate(E.record(text, title or "My audiobook", lang, voice, speed,
                                                            S["audio_dir"], lambda: _stop_single["flag"], outputs,
                                                            author=(author or "").strip(), cover=cover)):
                    progress(frac, desc=status)
                    _single["pct"] = int(frac * 100)
                    if i % 15 == 0:
                        yield hidden, f"⏳ {status}", gr.update(visible=False), stop
            except ValueError as e:
                raise gr.Error(str(e))
        if _stop_single["flag"]:
            yield (gr.update(value=outputs[0], visible=True) if outputs else hidden,
                   "⏹ Stopped. The part recorded so far was kept." if outputs else "⏹ Stopped.",
                   gr.update(visible=bool(outputs)), gr.update(visible=False))
            return
        folder = Path(outputs[0]).parent
        n_mp3 = sum(o.endswith(".mp3") for o in outputs)
        what = (f"**{n_mp3} chapter files**" if n_mp3 > 1 else "**1 audio file**") + \
            (" + a single **M4B** with chapters" if any(o.endswith(".m4b") for o in outputs) else "")
        _last_folder["path"] = str(folder)
        yield (gr.update(value=outputs[0], visible=True),
               (f"🎉 **Finished {status.replace('DONE ', '').split(' · ')[0]}!** Saved {what} with a cover in the folder "
                f"**{folder.name}** (in your audiobook folder).\n\n📱 **For Smart AudioBook Player:** copy the whole "
                f"**{folder.name}** folder into the player's audiobook folder on your phone, then open the app's "
                "Library and press **Update**.") + (f"\n\n{status[status.index('⚠️'):]}" if "⚠️" in status else ""),
               gr.update(visible=True), gr.update(visible=False))
    finally:
        _single.update(busy=False, pct=0)


# =================================================== markdown (single)
def convert_md(files, scan_label, out_dir, vault_dir, do_clean, layout, max_words, sec_auto, sec_words, progress=gr.Progress()):
    if not files:
        raise gr.Error("Please add at least one file first.")
    scan = SCAN_MODES[scan_label]
    layout = layout or "chapters"
    save_settings(scan_mode=scan, md_dir=out_dir, vault_dir=vault_dir, md_clean=bool(do_clean), md_layout=layout,
                  md_max_words=int(max_words or 0), md_section_auto=bool(sec_auto), md_section_words=max(300, int(sec_words or 1500)))
    out_dir = S["vault_dir"] if layout == "sections" else S["md_dir"]
    if len(files) > 1:
        for f in files:
            E.add_job(f, "markdown", out_dir=out_dir, layout=layout)
        gr.Info(f"Added {len(files)} files to the Markdown list below.")
        return gr.update(), gr.update(), None, f"📚 **{len(files)} files** added to the list below. They're converted one by one."
    big = 0
    if Path(files[0]).suffix.lower() == ".pdf":
        try:
            import pymupdf
            big = pymupdf.open(files[0]).page_count
        except Exception:
            big = 0
    if big > 150:  # long books are converted in the background, so the window never freezes
        E.add_job(files[0], "markdown", out_dir=out_dir, layout=layout)
        gr.Info(f"{big} pages – added to the Markdown list below.")
        return (gr.update(), gr.update(), None, f"📚 This PDF has **{big} pages**, so it's being converted in the "
                f"background – watch the list below. You can keep using the app meanwhile.")
    try:
        md, info = read_any(files[0], lambda f, d="": progress(f, desc=d), scan)
    except Exception as e:
        raise gr.Error(str(e) if str(e) else "Couldn't convert that file.")
    import vs_study as ST
    lang = detect_lang(md)
    d = book_details(files[0])
    _last_folder["ebook"] = EBOOK_MARK in md
    from vs_readers import clean_title
    folder, out_files, msg, md, rep = ST.save_book(files[0], md, clean_title(d["title"]), d["author"], out_dir,
                                                   Path(files[0]).name, lang, S, layout)
    note = " · " + C.summary(rep, lang, listening=False) if rep else ""
    _last_folder["author"] = d["author"]
    _last_folder["md"] = str(folder)
    preview = preview_md(Path(out_files[0]).read_text(encoding="utf-8"))
    if scan_note(info, short=True):
        note += " · " + scan_note(info, short=True)
    keep = out_files[:1] if layout == "sections" else out_files  # hundreds of small files: offer the contents file
    return preview, md, [str(f) for f in keep], msg + note


def convert_md_ui(files, scan_label, out_dir, vault_dir, do_clean, layout, max_words, sec_auto, sec_words, progress=gr.Progress()):
    res = convert_md(files, scan_label, out_dir, vault_dir, do_clean, layout, max_words, sec_auto, sec_words, progress=progress)
    return (*res, gr.update(visible=True) if isinstance(res[0], str) else gr.update())


PDF_ENGINES = {"Standard – fast, works for almost every PDF": "standard",
               "Docling – best layout for tables and code (slower; downloads about 500 MB the first time)": "docling"}
PDF_ENGINE_LABEL = {v: k for k, v in PDF_ENGINES.items()}


# ============================================================ the AI connection
def _claude():
    if str(Path(__file__).parent / "connect") not in sys.path:
        sys.path.append(str(Path(__file__).parent / "connect"))
    import claude
    return claude


def connect_view():
    c = _claude()
    now = c.status()
    text = {"connected": "✅ **Claude is connected.** Try asking it: *“List my converted books”* or *“Explain chapter 3 of … in "
                         "simple words.”*",
            "off": "Claude isn't connected yet. Press the button, then quit Claude (⌘Q) and open it again.",
            "no-claude": "Claude's desktop app isn't on this Mac. You can still connect another AI app below."}[now]
    return (text, gr.update(visible=now == "off"), *c.other_ai())


def connect_claude():
    c = _claude()
    try:
        c.add()
    except (c.Problem, OSError) as e:
        raise gr.Error(str(e) or "Claude's settings couldn't be changed.")
    return ("✅ **Connected.** Now quit Claude completely (⌘Q) and open it again. Then ask it: *“List my converted books.”*",
            gr.update(visible=False))


# ================================================================ my files
def list_files():
    roots = {Path(S["audio_dir"]), Path(S["watch_out"]), Path(S["md_dir"])}
    audio, docs = [], []
    vault = Path(S.get("vault_dir") or "")
    if S.get("vault_dir") and vault.is_dir():  # study books: one entry per book (its contents), not every small file
        docs += [p for p in vault.glob("*/00 - Contents.md")] + [p for p in vault.glob("00 - My books.md")]
        roots.discard(vault)
    for r in roots:
        if r.exists():
            for p in r.rglob("*"):
                if p.suffix.lower() in AUDIO_EXT:
                    audio.append(p)
                elif p.suffix.lower() == ".md" and not (S.get("vault_dir") and vault in p.parents):
                    docs.append(p)
    key = lambda p: p.stat().st_mtime
    fmt = lambda p: (f"{p.parent.name} › {p.name}" if p.parent not in roots | {vault} else p.name, str(p))
    return [fmt(p) for p in sorted(audio, key=key, reverse=True)], [fmt(p) for p in sorted(docs, key=key, reverse=True)]


def files_summary(a, d):
    return (f"🎧 **{len(a):,}** audio file{'s' if len(a) != 1 else ''} · 📝 **{len(d):,}** Markdown "
            f"file{'s' if len(d) != 1 else ''} – newest first.")


def refresh_files():
    a, d = list_files()
    return (gr.update(choices=a, value=a[0][1] if a else None), gr.update(choices=d, value=d[0][1] if d else None),
            files_summary(a, d))


# ---------------------------------------------- free up space (delete books)
DEL_MODES = [("🗑️ Move to the Trash – you can still get them back", "trash"),
             ("🔥 Delete for good – frees the space now, can't be undone", "forever")]
_HOME_FOLDERS = ("Desktop", "Documents", "Downloads", "Library", "Movies", "Music", "Pictures", "Public")


def _human(n):
    """A size people can read: 812 KB, 26 MB, 1.4 GB."""
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f} {unit}" if unit == "GB" else f"{n:.0f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def _tree_size(p):
    """Size of a file, or of everything in a folder (links are not followed)."""
    p = Path(p)
    if p.is_symlink() or not p.is_dir():
        return p.lstat().st_size if (p.exists() or p.is_symlink()) else 0
    total = 0
    for root, _dirs, files in os.walk(p):
        for f in files:
            try:
                total += (Path(root) / f).lstat().st_size
            except OSError:
                pass
    return total


def _same(a, b):
    """The same file or folder on disk? (whatever the letter case, Unicode form or route to it)"""
    try:
        return os.path.samefile(a, b)
    except (OSError, ValueError):
        return False


def _contains(folder, inner):
    """Is `inner` the folder itself, or somewhere inside it?"""
    try:
        inner = Path(inner).expanduser().resolve()
    except (OSError, RuntimeError):
        return False
    return any(_same(a, folder) for a in (inner, *inner.parents))


def _audio_root():
    """The Audiobooks folder – or None when it is set to somewhere too big to delete from safely."""
    root = Path(S["audio_dir"]).expanduser()
    try:
        r = root.resolve()
    except (OSError, RuntimeError):
        return None
    home = Path.home()
    too_big = [home, *home.resolve().parents, *(home / n for n in _HOME_FOLDERS)]
    if (len(r.parts) < 3 or any(_same(r, x) for x in too_big) or _same(r.parent, "/Volumes")
            or r.parent == Path("/Volumes") or os.path.ismount(r)):
        return None
    return root


def _is_busy(p):
    """Is a book being recorded in this folder (or anywhere inside it) right now?"""
    return any(_contains(p, b) for b in list(E.BUSY_FOLDERS))


def _app_folder(p):
    """The Markdown or Auto-folder folders (or a folder holding one): never offered as a book."""
    return any(S.get(k) and _contains(p, S[k]) for k in ("md_dir", "watch_in", "watch_out"))


def _book_info(p):
    """(mark, what's in it, how many other things it holds) for a book folder or audio file – None if it isn't one.
    A book folder has its chapter files (and cover.jpg) straight inside it, the way the app makes them."""
    if p.is_dir():
        if _app_folder(p):
            return None
        kids = [k for k in p.iterdir() if not k.name.startswith(".")]
        audio = [k for k in kids if k.suffix.lower() in AUDIO_EXT and k.is_file()]
        if not audio and not (p / "cover.jpg").is_file():
            return None
        what = (f"{len(audio)} chapters" if len(audio) > 1 else "1 audio file") if audio else "empty – no audio"
        return "📚", what, len([k for k in kids if k not in audio and k.name != "cover.jpg"])
    if p.suffix.lower() in AUDIO_EXT and p.is_file():
        return "🎵", "single file", 0
    return None


def _others(n):
    return f" + {n} other item{'s' if n != 1 else ''}" if n else ""


def _deletable(p, allowed):
    """Only something the Free up space list shows right now, straight inside the Audiobooks folder."""
    raw, p, root = str(p), Path(p), _audio_root()
    if root is None or raw not in allowed or str(p) != raw or ".." in p.parts or p.name in ("", ".") or p.is_symlink():
        return False
    try:
        return p.parent == root and p.resolve().parent == root.resolve() and p.resolve() != root.resolve()
    except (OSError, RuntimeError):
        return False


def deletable_books():
    """Book folders and single audio files straight inside the Audiobooks folder, newest first: [(label, path)]."""
    root = _audio_root()
    try:
        entries = list(root.iterdir()) if root and root.is_dir() else []
    except OSError:
        entries = []
    items = []
    for p in entries:
        try:
            if p.name.startswith(".") or p.is_symlink():
                continue
            info = _book_info(p)
            if not info:
                continue
            when, size = p.stat().st_mtime, _tree_size(p)
        except OSError:
            continue  # can't read it – leave it alone
        mark, what, other = info
        label = (f"{mark} {p.name}   ·   {what}{_others(other)}   ·   {_human(size)}   ·   "
                 f"{time.strftime('%-d %b %Y', time.localtime(when))}" + ("   ·   ⏳ recording now" if _is_busy(p) else ""))
        items.append((when, label, str(p)))
    return [(label, path) for _, label, path in sorted(items, reverse=True)]


def del_list(note=None):
    """Fresh tick-list for the Free up space card (+ a note when the folder can't be used)."""
    if _audio_root() is None:
        msg = (f"⚠️ Your Audiobooks folder is set to **{md_escape(S['audio_dir'])}**, which holds more than "
               "audiobooks – so nothing can be deleted from here. Choose a folder just for audiobooks in **⚙️ Settings**.")
        return gr.update(choices=[], value=[]), msg if note is None else note
    items = deletable_books()
    if note is None:
        note = "" if items else "_No audiobooks in your Audiobooks folder yet._"
    return gr.update(choices=items, value=[]), note


def del_select_all():
    items = deletable_books()
    return gr.update(choices=items, value=[v for _, v in items])


def _to_trash(path):
    """Move a file or folder to the Mac's Trash."""
    try:
        from Foundation import NSURL, NSFileManager
    except ImportError:
        import shutil
        shutil.move(str(path), str(E.unique(Path.home() / ".Trash" / Path(path).name)))
        return
    ok, _url, err = NSFileManager.defaultManager().trashItemAtURL_resultingItemURL_error_(
        NSURL.fileURLWithPath_(str(path)), None, None)
    if not ok:
        raise OSError(err.localizedDescription() if err else "it couldn't be moved to the Trash")


def del_ask(selected, mode):
    """First press: show exactly what will go, and ask. Only what is shown here can be deleted by 'Yes'."""
    selected = list(selected or [])
    allowed = {v for _, v in deletable_books()}
    ok_ = [p for p in selected if _deletable(p, allowed)]
    busy = [p for p in ok_ if _is_busy(p)]
    sel = [p for p in ok_ if p not in busy]
    gone = len(selected) - len(ok_)
    if not sel:
        if busy:
            raise gr.Error("That book is being recorded right now – wait until it has finished." if len(busy) == 1
                           else "Those books are being recorded right now – wait until they have finished.")
        raise gr.Error("Tick at least one book first." if not gone else
                       "The ticked books aren't there any more – press 🔄 Refresh the lists.")
    n, size = len(sel), sum(_tree_size(p) for p in sel)
    what = f"{n} book{'s' if n != 1 else ''} ({_human(size)})"
    if mode == "forever":
        head = f"🔥 **Delete {what} for good?** This can't be undone – make sure they're on your phone first."
    else:
        head = (f"🗑️ **Move {what} to the Trash?** You can still get {'it' if n == 1 else 'them'} back from the "
                "Trash until you empty it.")
    lines = []
    for p in sel[:15]:
        try:
            other = (_book_info(Path(p)) or ("", "", 0))[2]
        except OSError:
            other = 0
        lines.append(f"- {md_escape(Path(p).name)}" + (f" _(also holds {other} other item{'s' if other != 1 else ''})_"
                                                         if other else ""))
    if n > 15:
        lines.append(f"- …and {n - 15} more")
    names = "\n".join(lines)
    if busy:
        names += "\n\n⏳ _Being recorded right now, so it stays: " + md_escape(", ".join(Path(p).name for p in busy)) + "_"
    if gone:
        names += f"\n\n_{gone} ticked item{'s are' if gone != 1 else ' is'} no longer there, so left out._"
    return gr.update(visible=True), head + "\n\n" + names, {"paths": sel, "mode": mode}


def del_do(state, playing, md_pick):
    """Second press: delete (or move to the Trash) exactly what the question showed."""
    import shutil
    state = state if isinstance(state, dict) else {}
    mode = state.get("mode", "trash")
    root = _audio_root()
    allowed = {v for _, v in deletable_books()}
    done, skipped, freed = [], [], 0
    for raw in state.get("paths", []):
        p = Path(raw)
        if not (p.exists() or p.is_symlink()):
            skipped.append(f"{p.name} – already gone")
            continue
        if not _deletable(raw, allowed):
            skipped.append(f"{p.name or p} – not a book in your Audiobooks folder")
            continue
        if _is_busy(p):
            skipped.append(f"{p.name} – it's being recorded right now")
            continue
        size = _tree_size(p)
        try:
            if mode == "forever":
                if p.is_dir() and not p.is_symlink():
                    shutil.rmtree(p)
                else:
                    p.unlink()
            else:
                _to_trash(p)
        except Exception as e:  # keep going with the others
            skipped.append(f"{p.name} – {e}")
            continue
        done.append(p.name)
        freed += size
    lines = []
    if done:
        n = len(done)
        if mode == "forever":
            try:
                where = "Your Mac" if os.stat(root).st_dev == os.stat(Path.home()).st_dev else "That drive"
                free = f" {where} now has **{_human(shutil.disk_usage(root).free)}** free."
            except (OSError, TypeError):
                free = ""
            lines.append(f"✅ **Deleted {n} book{'s' if n != 1 else ''}** – {_human(freed)} freed.{free}")
        else:
            lines.append(f"✅ **Moved {n} book{'s' if n != 1 else ''} to the Trash** ({_human(freed)}). To free the "
                         "space, right-click the Trash in the Dock and choose **Empty Trash**.")
    if skipped:
        lines.append("⚠️ Not deleted: " + md_escape("; ".join(skipped)))
    pick, _ = del_list("")
    a, d = list_files()
    # keep what the player and the Markdown preview show, unless that file was just deleted
    a_up = gr.update(choices=a) if playing in {v for _, v in a} else gr.update(choices=a, value=None)
    d_up = gr.update(choices=d) if md_pick in {v for _, v in d} else gr.update(choices=d, value=None)
    player = gr.update() if playing in {v for _, v in a} else gr.update(value=None, visible=False)
    return (pick, "\n\n".join(lines) or "Nothing was deleted.", gr.update(visible=False), {}, a_up, d_up,
            files_summary(a, d), player)


def refresh_my_files():
    return tuple(refresh_files()) + tuple(del_list())


_PACK_FILE = re.compile(r"^(\d+)([a-z]?) - ")


def _pack_chapters(folder):
    """A study pack's chapter files (01 - …, 02a - …) in reading order, without the contents file."""
    files = [p for p in Path(folder).glob("*.md") if _PACK_FILE.match(p.name) and int(_PACK_FILE.match(p.name)[1]) > 0]
    if not files:  # a book saved as small sections: parts › chapters › files, all numbered in reading order
        return sorted((p for p in Path(folder).rglob("*.md") if not p.name.startswith("00 - ")),
                      key=lambda p: p.relative_to(folder).parts)
    return sorted(files, key=lambda p: (int(_PACK_FILE.match(p.name)[1]), _PACK_FILE.match(p.name)[2]))


def _for_listening(md):
    """A study file's text without its details block and its "📚 Book › Chapter" line."""
    return re.sub(r"^> 📚 .*$", "", preview_md(md), count=1, flags=re.M)


def fresh_book(note=""):
    """Values for [author, cover, note, files, tool note, undo-replace, find note, clean preview] for a new text."""
    return "", None, note, None, "", None, "", ""


def md_file_to_book(path):
    """A saved Markdown file -> the One book screen, cleaned for listening.
    A study pack's contents file brings the whole book (all its chapter files, in order)."""
    if not path or not Path(path).exists():
        raise gr.Error("Choose a Markdown file first.")
    p = Path(path)
    try:
        if p.name.startswith("00 - Contents") and _pack_chapters(p.parent):
            files = _pack_chapters(p.parent)
            md = "\n\n".join(_for_listening(read_any(f)[0]) for f in files)
            name, note = p.parent.name, f"✅ **Whole book** from My files – {len(files)} chapter files"
        else:
            md = _for_listening(read_any(p)[0])
            name = re.sub(r"^\d+[a-z]?\s*[-–.]\s*", "", p.stem).strip() or p.stem
            if (p.parent / "00 - Contents.md").exists() and name.lower() != p.parent.name.lower():
                name = f"{p.parent.name} - {name}"
            note = f"✅ **From My files:** {md_escape(p.name)}"
    except Exception as e:
        raise gr.Error(str(e) or "Couldn't open that file.")
    if not md.strip():
        raise gr.Error("That file has no text to read.")
    lang = detect_lang(md)
    text, rep, _ = C.clean(md, "audiobook", S.get("clean_audio"))
    note += f" · about {len(md.split()):,} words"
    return (text, md, C.summary(rep, lang) + " _Press **Undo clean-up** to get everything back._", name, lang,
            gr.Tabs(selected="one")) + fresh_book(note)


# ================================================================ instant read
INSTANT_LANGS = [("Work it out for me", "auto"), ("తెలుగు  Telugu", "te"), ("English", "en")]
INSTANT_MAX = 30_000   # characters read in one go (about 50 min of Telugu) – longer texts: Make it an audiobook
INSTANT_AHEAD = 300    # seconds of speech made ahead of the listener, at most (keeps disk and memory small)
_TE_CHAR = re.compile(r"[ఀ-౿]")
_LATIN_WORD = re.compile(r"\b[A-Za-z]{2,}\b")
_LINK = re.compile(r"(?:https?://|www\.)\S+|(?<![\w.+-])[\w.+-]+@[\w-]+\.[\w.]+\b")
_CITE = re.compile(r"\[(?:\d{1,3}(?:\s*[,–-]\s*\d{1,3})*|[a-z]|citation needed|ఆధారం చూపాలి)\]", re.I)
_PIPE_STOP = re.compile(r"(?<=\S)\s*\|{1,2}(?=\s|$)")  # a | or || used as a full stop (Telugu danda typed as |)
_ZERO_WIDTH = re.compile("[‍️]")  # joiners: removed, not turned into spaces (they sit inside words)
_JUNK = re.compile(r"[\U0001F000-\U0001FAFF☀-➿#*_~`|<>{}\[\]]")  # emoji and stray symbols
_instant = {"warm": False}
_instant_lock = threading.Lock()
_instant_runs = {}        # browser window -> id of its latest reading (None after Stop); older readings stop
_instant_claimed = set()  # readings that a reading loop is already making (so no reading is made twice)
_instant_busy = set()     # readings between "still wanted?" and having sent their latest piece (Stop waits for them)
_instant_closing = [False]  # set at quit: no new readings
INSTANT_DIR = E.DATA / "instant"  # the pieces of sound for the page's player, kept only while needed
INSTANT_HERE = INSTANT_DIR / str(os.getpid())  # this copy of the app's pieces (all deleted at quit)


def _delete_runs(runs):
    """Delete the sound pieces of these readings."""
    for r in runs:
        if not r:
            continue
        try:
            for f in INSTANT_HERE.glob(f"{r}-*.wav"):
                f.unlink(missing_ok=True)
        except OSError:
            pass


def _wait_idle(runs, limit=0.6):
    """Wait a moment until these readings have sent the piece they are on, so 'Stopped' always comes after it and
    nothing is written after the clean-up."""
    runs = {r for r in runs if r}
    end = time.monotonic() + limit
    while runs and time.monotonic() < end:
        with _instant_lock:
            if not _instant_busy & runs:
                return
        time.sleep(0.02)


def _hold(me, key):
    """Is this still the window's current reading? Then mark it as sending (see _wait_idle) and say yes."""
    with _instant_lock:
        if _instant_runs.get(key) != me:
            return False
        _instant_busy.add(me)
        return True


def _release(me):
    with _instant_lock:
        _instant_busy.discard(me)


def instant_clean():
    """At launch: delete sound left behind by copies of the app that are no longer running (a crash, a forced quit)."""
    import shutil
    try:
        for d in INSTANT_DIR.iterdir():
            if d.is_file():
                d.unlink(missing_ok=True)
                continue
            if d == INSTANT_HERE:
                continue
            alive = False
            if d.name.isdigit():
                try:
                    os.kill(int(d.name), 0)
                    alive = True
                except (OSError, OverflowError, ValueError):
                    pass  # no such process (or another user's – not a copy of this app)
            if not alive or time.time() - d.stat().st_mtime > 24 * 3600:
                shutil.rmtree(d, ignore_errors=True)
    except OSError:
        pass


def instant_forget():
    """At quit: stop any reading and delete all of this copy's Instant read sound."""
    import shutil
    with _instant_lock:
        _instant_closing[0] = True
        for k in _instant_runs:
            _instant_runs[k] = None
        busy = set(_instant_busy)
    _wait_idle(busy)
    shutil.rmtree(INSTANT_HERE, ignore_errors=True)


def _para_lang(text, default):
    """Telugu if a paragraph has a real share of Telugu, English if it is mostly English, else `default`."""
    te = sum(1 for w in text.split() if _TE_CHAR.search(w))
    en = len(_LATIN_WORD.findall(text))
    if not te and not en:
        return default
    return "te" if te and te * 3 >= en else "en"


def _sentence_lang(sentence, choice, para_lang):
    """Which voice reads a sentence. Telugu letters always go to the Telugu voice (the English voice can't say
    them); in 'Work it out' a sentence of three or more English words with no Telugu goes to the English voice."""
    if _TE_CHAR.search(sentence):
        return "te"
    if choice != "auto":
        return choice
    latin = len(_LATIN_WORD.findall(sentence))
    return "en" if latin >= 3 or (latin and para_lang == "en") else para_lang


def tidy_for_listening(text):
    """Pasted text -> plain sentences: no Markdown symbols, web links, e-mail addresses, citation marks or emoji."""
    t = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    t = _ZERO_WIDTH.sub("", _CITE.sub("", t))
    t = E.md_to_speech(t)
    t = _PIPE_STOP.sub(".", t)
    t = _LINK.sub("", t)
    t = _JUNK.sub(" ", t)
    t = re.sub(r"\(\s*\)", "", t)
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r" *\n *", "\n", t)
    return re.sub(r"\n{3,}", "\n\n", t).strip()


_CHAT_STAMP = re.compile(r"\d{1,2}/\d{1,2}/\d{2,4},? \d{1,2}:\d{2}|\d{1,2}:\d{2}(?::\d{2})? ?[ap]\.?m\.?, \d{1,2}/\d{1,2}/\d{2,4}",
                         re.I)  # a chat export's time stamp at the start of a line: a new message


def _join_lines(para):
    """One paragraph -> one line. Short lines without an ending (lists, poems, chat messages, headlines) get a
    full stop, so each is read as its own sentence; so does every chat-export message. Wrapped text is simply
    joined: long lines (a PDF page), newspaper columns (lines of about the same width that end in a full stop, with
    a sentence end or comma inside), and wide English lines that go on with a small letter. Tuned on 77 real-life
    pastes (e-paper, WhatsApp, padyalu, songs, lists, addresses…)."""
    lines = [ln.strip() for ln in para.split("\n") if ln.strip()]
    if len(lines) < 2:
        return " ".join(lines)
    joined = "\n".join(lines)
    longest = max(len(ln) for ln in lines)
    wide = [len(ln) >= 0.65 * longest for ln in lines]
    prose = longest >= 20 and bool(re.search(r"(?<![\d\s])[.!?।](?:\s|$)", joined))
    headed = longest >= 35 and bool(re.match(r"[A-Z\d]", lines[0]))  # wrapped English headline or caption
    columns = (len(lines) >= 3 and longest >= 20 and all(wide[:-1])
               and bool(re.search(r"(?<!\s)[.!?।][\"'”’)\]]*$", lines[-1]))
               and not all(re.match(r"[A-Z\d]", ln) for ln in lines[1:])
               and (any(re.search(r"(?<![\d\s])[.!?।]\s+\S", ln) for ln in lines)
                    or (longest >= 35 and bool(re.search(r"(?<![\d\s])[.!?।](?=\s)|[,;](?=\s)", joined)))))
    out = []
    for i, ln in enumerate(lines):
        last = i == len(lines) - 1
        goes_on = (not last and wide[i] and bool(re.match(r"[a-z]", lines[i + 1]))
                   and (prose or (headed and (wide[i + 1] or i + 1 == len(lines) - 1))))
        new_msg = not last and bool(_CHAT_STAMP.match(lines[i + 1]))
        if (not last and (new_msg or (not columns and not goes_on and len(ln) < 50))
                and not re.search(r"[.!?।,;:…\-–—]$", ln)):
            ln += "."
        out.append(ln)
    return " ".join(out)


def _quick_cut(text, limit):
    """The opening bit to read: about `limit` characters, ending at a sentence end or comma where possible
    (a very early full stop – 'Dr.', 'Mr.' – is not used)."""
    if len(text) <= limit:
        return text
    lo = int(limit * 0.35)
    end = re.search(r"[.!?।](?=\s)", text[lo:])
    if end and lo + end.end() <= limit * 1.3:
        return text[:lo + end.end()]
    commas = [m.end() for m in re.finditer(r"[,;:–—](?=\s)", text[:int(limit * 1.4)]) if m.end() >= lo]
    if commas:
        return text[:min(commas, key=lambda c: abs(c - limit))]
    space = text.rfind(" ", 0, limit)
    return text[:space] if space > lo else text[:limit]


def instant_parts(text, choice):
    """([(lang, piece, ends a paragraph)], cut short?) in reading order. The first ~150 characters come in short
    pieces so the voice starts at once; at most INSTANT_MAX characters are read."""
    t = tidy_for_listening(text)
    whole = _para_lang(t, "en") if choice == "auto" else choice
    out, quick, total = [], 0, 0
    for para in re.split(r"\n\s*\n", t):
        norm = _join_lines(para)
        if not re.search(r"\w", norm):
            continue
        plang = _para_lang(norm, whole) if choice == "auto" else choice
        groups = []  # runs of sentences read by the same voice
        for s in re.split(r"(?<=[.!?;:।])\s+", norm):
            if not s.strip():
                continue
            lang = _sentence_lang(s, choice, plang)
            if groups and groups[-1][0] == lang:
                groups[-1][1] += " " + s
            else:
                groups.append([lang, s])
        for gi, (lang, g) in enumerate(groups):
            bits = []
            while quick < 150 and len(g) > 126:
                limit = 90 if quick < 40 else 180
                if len(g) <= limit * 1.4:
                    break
                cut = _quick_cut(g, limit)
                bits.append(cut.strip())
                quick += len(cut)
                g = g[len(cut):].strip()
            # English pieces are kept a little shorter than for books, so a new reading or Stop takes over quickly
            bits += [p for p, _ in E.pieces(g, lang, limit=None if lang == "te" else 220)] if g else []
            bits = [b for b in bits if re.search(r"\w", b)]
            for k, b in enumerate(bits):
                out.append((lang, b, gi == len(groups) - 1 and k == len(bits) - 1))
                quick += len(b)
                total += len(b)
                if total >= INSTANT_MAX:
                    out[-1] = (lang, b, True)
                    return out, True
    return out, False


def _estimate(parts, speed=1.0):
    """Seconds of listening (Telugu ~10, English ~15 characters a second at normal speed)."""
    return sum(len(p) / (10 if lang == "te" else 15) for lang, p, _ in parts) / max(float(speed or 1), 0.5)


def _voices_used(parts):
    langs = {lang for lang, _, _ in parts}
    return " + ".join(("తెలుగు" if lang == "te" else "English") for lang in ("te", "en") if lang in langs)


def _wav(samples):
    """float samples -> a small 16-bit WAV file in memory."""
    import io
    import wave
    import numpy as np
    pcm = (np.clip(samples, -1, 1) * 32767).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(E.SR)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


def warm_up():
    """Load both voices in the background when Instant read is opened, so the first word comes quickly."""
    if _instant["warm"]:
        return
    _instant["warm"] = True

    def go():
        try:
            E.synth("Hello.", "en", S["en_voice"], 1.0)
            E.synth("నమస్కారం.", "te", S["te_voice"], 1.0)
        except Exception:
            _instant["warm"] = False
    threading.Thread(target=go, daemon=True).start()


def _dur(seconds):
    return f"{max(1, int(seconds))} sec" if seconds < 60 else E.nice_duration(seconds / 60)


def instant_info(text, choice="auto"):
    parts, cut = instant_parts(text or "", choice)
    if not parts:
        return ""
    words = sum(len(p.split()) for _, p, _ in parts)
    secs = _estimate(parts)
    if cut:
        return (f"📝 Long text – Instant read reads the first **{words:,}** words (about **{_dur(secs)}**). "
                "For all of it, use **📖 Make it an audiobook**.")
    return f"📝 **{words:,}** words · {_voices_used(parts)} · about **{_dur(secs)}** of listening"


def _run_key(request):
    return getattr(request, "session_hash", None) or "-"


def _feed(run, durs=(), done=False, est=0.0):
    """What the page's player needs: which reading, how long each ready piece is, and where to fetch them."""
    import json
    from urllib.parse import quote
    return json.dumps({"run": run, "durs": list(durs), "done": done, "est": round(est, 1),
                       "base": f"/gradio_api/file={quote(str(INSTANT_HERE))}/{run}-"})


def instant_begin(text, request: gr.Request = None):
    """Step 1 of every reading: check there is something to read and tell any older reading to stop. The new
    reading's id goes to the page (i_run), so the reading loop started by this click reads this text."""
    if not re.search(r"\w", tidy_for_listening(text or "")):
        raise gr.Error("Paste some text first – తెలుగు or English.")
    if _instant_closing[0]:
        raise gr.Error("AK Book Works is closing.")
    run = uuid.uuid4().hex[:12]
    with _instant_lock:
        old = _instant_runs.get(_run_key(request))
        _instant_runs[_run_key(request)] = run
    _wait_idle([old])
    _delete_runs([old])
    INSTANT_HERE.mkdir(parents=True, exist_ok=True)
    return run, _feed(run), "⏳ Getting ready…"


def instant_stop(request: gr.Request = None):
    import json
    with _instant_lock:
        old = _instant_runs.get(_run_key(request))
        _instant_runs[_run_key(request)] = None
    _wait_idle([old])
    _delete_runs([old])
    return json.dumps({"stop": uuid.uuid4().hex[:8]}), "⏹ Stopped."


def instant_read(run, text, choice, en_voice, te_voice, speed, request: gr.Request = None):
    """Read pasted text aloud straight away: each piece is played on the page while the next is being made.
    Every way out yields first: a reading loop that ends without sending anything makes Gradio send empty values,
    which would reset the player (and an old reading's last status would come back over 'Stopped')."""
    key = _run_key(request)
    with _instant_lock:
        mine = bool(run) and _instant_runs.get(key) == run and run not in _instant_claimed
        if mine:
            _instant_claimed.add(run)
    if not mine:  # a newer reading or Stop took over before this one started
        yield gr.skip(), gr.skip()
        return
    yield from _instant_make(run, key, text, choice, en_voice, te_voice, speed)


def _instant_make(me, key, text, choice, en_voice, te_voice, speed):
    import traceback
    import numpy as np
    replaced = lambda: _instant_runs.get(key) != me  # noqa: E731 – a newer reading (or Stop) took over
    parts, cut = instant_parts(text or "", choice)
    if not parts:
        if _hold(me, key):
            try:
                yield _feed(me, (), True), "Nothing in that text can be read aloud."
            finally:
                _release(me)
        else:
            yield gr.skip(), gr.skip()
        return
    speed = min(max(float(speed or 1.0), 0.5), 2.0)
    est = _estimate(parts, speed)
    who = _voices_used(parts)
    later = " · only the first part – use 📖 Make it an audiobook for the rest" if cut else ""
    gap = np.zeros(int(E.SR * float(S.get("pause", 0.6) or 0)), dtype=np.float32)
    total = sum(len(p) for _, p, _ in parts)
    durs, buf, done, made, t_first, worked = [], [], 0, 0.0, None, set()
    try:
        for i, (lang, piece, end) in enumerate(parts):
            if replaced():
                yield gr.skip(), gr.skip()
                return
            try:
                samples = E.synth(piece, lang, te_voice if lang == "te" else en_voice, speed)
                worked.add(lang)
            except Exception as e:
                traceback.print_exc()
                if lang not in worked:  # this voice has not worked at all: say so instead of reading silence
                    name = "Telugu" if lang == "te" else "English"
                    raise gr.Error(str(e) if isinstance(e, vs_models.VoiceMissing) else
                                   f"The {name} voice couldn't start. Please quit AK Book Works and open it again.")
                samples = np.zeros(0, dtype=np.float32)  # skip a single bit the voice can't say
            done += len(piece)
            buf.append(samples)
            if end:
                buf.append(gap)
            ready = sum(len(b) for b in buf) / E.SR
            # The first part goes out once there are a couple of seconds of speech; then every piece as it is made.
            if not ready or (not durs and ready < 2 and i < len(parts) - 1):
                continue
            if not _hold(me, key):  # from here until this piece is sent, Stop waits for it
                yield gr.skip(), gr.skip()
                return
            try:
                chunk = np.concatenate(buf)
                buf = []
                try:
                    (INSTANT_HERE / f"{me}-{len(durs)}.wav").write_bytes(_wav(chunk))
                except OSError:
                    raise gr.Error("Couldn't play the reading – is the Mac's disk full?")
                durs.append(round(len(chunk) / E.SR, 4))
                made += durs[-1]
                t_first = t_first or time.monotonic()
                pct = int(done / max(total, 1) * 100)
                yield (_feed(me, durs, False, max(est, made)),
                       f"🔊 **Reading** ({who}) · {_dur(made)} ready · {pct}% prepared{later}")
            finally:
                _release(me)
            # Stay at most a few minutes ahead of the listener, so long texts don't fill the disk or memory.
            while made - (time.monotonic() - t_first) > INSTANT_AHEAD:
                if replaced():
                    yield gr.skip(), gr.skip()
                    return
                time.sleep(0.3)
    except gr.Error:
        if _hold(me, key):  # let the player finish what was made, then show the message
            try:
                yield _feed(me, durs, True, made), "⚠️ The reading stopped early."
            finally:
                _release(me)
        raise
    if not _hold(me, key):
        yield gr.skip(), gr.skip()
        return
    try:
        yield _feed(me, durs, True, made), (
            f"✅ **All of it is ready** – {_dur(made)} in all. Use the player to pause, go back or listen again."
            f"{later}" if made else "Nothing in that text could be read aloud.")
    finally:
        _release(me)


def clipboard_text():
    """Whatever was last copied on the Mac (⌘C), for 📋 Read what I copied."""
    try:
        r = subprocess.run(["pbpaste"], capture_output=True, timeout=5,
                           env={**os.environ, "LANG": "en_US.UTF-8", "LC_ALL": "en_US.UTF-8"})
        text = r.stdout.decode("utf-8", "replace").strip()
    except Exception:
        text = ""
    if not text:
        raise gr.Error("Nothing has been copied yet – select some text anywhere, press ⌘C, then try again.")
    return text


INSTANT_PLAYER = """
<div id="akbp" data-state="idle">
  <button id="akbp-back" type="button" title="Back 10 seconds">↺ 10</button>
  <button id="akbp-pp" type="button" title="Play / pause">▶</button>
  <button id="akbp-fwd" type="button" title="Forward 10 seconds">10 ↻</button>
  <div id="akbp-mid">
    <div id="akbp-bar" title="Jump to a point"><div id="akbp-ready"></div><div id="akbp-done"></div></div>
    <div id="akbp-time">Not playing</div>
  </div>
</div>
"""

# The page's own player (Web Audio): plays each piece of speech the moment it arrives, with no gaps. Only the
# pieces around the listening point are kept in memory; others are fetched again when needed. When nothing is
# playing for a few seconds the sound engine is put to rest, so the Mac can still go to sleep.
INSTANT_JS = """
<script>
window.AKB = (() => {
  const AHEAD = 90, BEHIND = 90;
  let ctx = null, run = null, base = "", durs = [], starts = [], done = false, est = 0;
  let bufs = new Map(), loading = new Set(), srcs = [];
  let nextIdx = 0, nextOff = 0, nextAt = null, anchorPos = 0, anchorCtx = 0, paused = false, quietSince = 0;
  const retired = new Set();
  const $ = id => document.getElementById(id);
  const now = () => ctx ? ctx.currentTime : 0;
  const readyEnd = () => durs.length ? starts[durs.length - 1] + durs[durs.length - 1] : 0;
  const scale = () => done ? readyEnd() : Math.max(readyEnd(), est);
  const schedEnd = () => nextIdx < durs.length ? starts[nextIdx] + nextOff : readyEnd();
  function pieceAt(p) {
    let lo = 0, hi = durs.length - 1, k = 0;
    while (lo <= hi) { const m = (lo + hi) >> 1; if (starts[m] <= p) { k = m; lo = m + 1; } else hi = m - 1; }
    return k;
  }
  function makeCtx() {
    if (!ctx) { const C = window.AudioContext || window.webkitAudioContext; if (C) ctx = new C(); }
    return ctx;
  }
  function unlock() {
    try {
      if (!makeCtx()) return;
      if (ctx.state !== "running" && !paused) ctx.resume();
      const s = ctx.createBufferSource(); s.buffer = ctx.createBuffer(1, 1, 22050); s.connect(ctx.destination); s.start(0);
    } catch (e) {}
  }
  function stopSources() {
    srcs.forEach(s => { try { s.onended = null; s.stop(); } catch (e) {} });
    srcs = [];
  }
  function position() {
    if (!durs.length) return 0;
    if (nextAt === null) return Math.min(anchorPos, readyEnd());
    return Math.max(0, Math.min(anchorPos + Math.max(0, now() - anchorCtx), schedEnd()));
  }
  function playAt(buf, at, off) {
    off = Math.max(0, Math.min(off, buf.duration - 0.001));
    const s = ctx.createBufferSource();
    s.buffer = buf; s.connect(ctx.destination); s.start(at, off); srcs.push(s);
    s.onended = () => { srcs = srcs.filter(x => x !== s); };
    return at + buf.duration - off;
  }
  function load(i) {
    if (bufs.has(i) || loading.has(i) || i >= durs.length) return;
    loading.add(i);
    const mine = run;
    fetch(base + i + ".wav")
      .then(r => { if (!r.ok) throw new Error("HTTP " + r.status); return r.arrayBuffer(); })
      .then(b => new Promise((ok, bad) => ctx.decodeAudioData(b, ok, bad)))
      .catch(e => {  // a missing piece is played as silence of the same length, so the timing stays right
        console.warn("AKB: piece", i, e);
        return ctx.createBuffer(1, Math.max(1, Math.round(durs[i] * ctx.sampleRate)), ctx.sampleRate);
      })
      .then(buf => { if (run !== mine) return; loading.delete(i); bufs.set(i, buf); pump(); });
  }
  function pump() {
    if (!run || !ctx || !durs.length) return;
    const p = position();
    for (const i of [...bufs.keys()])  // keep only what is near the listening point (nothing at nextIdx+ is playing)
      if ((i < nextIdx && starts[i] + durs[i] < p - BEHIND) || (i >= nextIdx && starts[i] > p + AHEAD + 10)) bufs.delete(i);
    for (let i = nextIdx; i < durs.length && starts[i] < p + AHEAD && loading.size < 4; i++) load(i);
    while (nextIdx < durs.length && bufs.has(nextIdx) && (nextAt === null || nextAt - now() < AHEAD)) {
      if (nextAt === null || nextAt < now() + 0.02) {  // starting, or it ran out and was waiting: go on from here
        const t = now() + 0.05;
        anchorPos = starts[nextIdx] + nextOff; anchorCtx = t; nextAt = t;
      }
      nextAt = playAt(bufs.get(nextIdx), nextAt, nextOff);
      nextIdx++; nextOff = 0;
    }
  }
  function reset(r) {
    stopSources();
    if (run) retired.add(run);
    run = r; base = ""; durs = []; starts = []; done = false; est = 0;
    bufs = new Map(); loading = new Set();
    nextIdx = 0; nextOff = 0; nextAt = null; anchorPos = 0; anchorCtx = now(); paused = false;
    if (ctx && r && ctx.state !== "running") ctx.resume();
    show();
  }
  function feed(f) {
    if (!f) return;  // Gradio can send an empty value: never let that stop a reading
    let d = null;
    try { d = JSON.parse(f); } catch (e) { return; }
    if (!d) return;
    if (d.stop) { reset(null); return; }
    if (!d.run || retired.has(d.run)) return;  // a late message from a reading that was replaced or stopped
    if (!makeCtx()) return;
    if (d.run !== run) reset(d.run);
    base = d.base || base; done = !!d.done; est = d.est || est;
    const ds = d.durs || [];
    for (let i = durs.length; i < ds.length; i++) { starts[i] = i ? starts[i - 1] + durs[i - 1] : 0; durs[i] = ds[i]; }
    pump(); show();
  }
  const finished = () => done && durs.length > 0 && position() >= readyEnd() - 0.05;
  function seek(to) {
    if (!ctx || !durs.length) return;
    to = Math.max(0, Math.min(to, readyEnd() - 0.05));
    stopSources();
    const k = pieceAt(to);
    nextIdx = k; nextOff = Math.max(0, to - starts[k]); nextAt = null; anchorPos = to; anchorCtx = now();
    if (!paused && ctx.state !== "running") ctx.resume();
    pump(); show();
  }
  function toggle() {
    if (!ctx || !durs.length) return;
    if (finished()) { paused = false; seek(0); }
    else if (paused || ctx.state !== "running") { paused = false; ctx.resume(); }
    else { paused = true; ctx.suspend(); }
    setTimeout(show, 60);
  }
  function fmt(t) { t = Math.max(0, Math.round(t)); return Math.floor(t / 60) + ":" + String(t % 60).padStart(2, "0"); }
  function show() {
    const box = $("akbp");
    const p = position(), end = readyEnd(), sc = scale() || 1;
    const state = !run ? "idle" : (done && !durs.length) ? "nothing" : !durs.length ? "loading" : finished() ? "finished"
      : (paused || (ctx && ctx.state !== "running")) ? "paused" : p >= schedEnd() - 0.05 ? "waiting" : "playing";
    // nothing to play for a few seconds: rest the sound engine, so the Mac can sleep
    if ((state === "idle" || state === "nothing" || state === "finished") && ctx && ctx.state === "running") {
      if (!quietSince) quietSince = Date.now();
      else if (Date.now() - quietSince > 3000) { ctx.suspend(); quietSince = 0; }
    } else quietSince = 0;
    if (!box) return;
    box.dataset.state = state;
    const pp = $("akbp-pp");
    pp.textContent = (state === "playing" || state === "waiting") ? "❚❚" : "▶";
    pp.title = state === "finished" ? "Play it again" : "Play / pause";
    $("akbp-ready").style.width = Math.min(100, 100 * end / sc) + "%";
    $("akbp-done").style.width = Math.min(100, 100 * p / sc) + "%";
    $("akbp-time").textContent = state === "idle" ? "Not playing" : state === "nothing" ? "Nothing to play"
      : state === "loading" ? "Starting…" : fmt(p) + " / " + (done ? fmt(end) : "~" + fmt(sc)) + (state === "finished" ? " ✓" : "");
  }
  document.addEventListener("click", e => {
    const b = e.target.closest && e.target.closest("#akbp-pp, #akbp-back, #akbp-fwd, #akbp-bar");
    if (!b) return;
    if (b.id === "akbp-pp") toggle();
    else if (b.id === "akbp-back") seek(position() - 10);
    else if (b.id === "akbp-fwd") seek(position() + 10);
    else { const r = b.getBoundingClientRect(); seek((e.clientX - r.left) / r.width * scale()); }
  });
  setInterval(() => { pump(); show(); }, 250);
  return { unlock, feed, toggle, seek, position, state: () => ({ run, pieces: durs.length, kept: bufs.size, done,
    pos: position(), ready: readyEnd(), ctx: ctx && ctx.state, paused }) };
})();
</script>
"""


def instant_to_book(text):
    """Send the pasted text to One book, to make a proper audiobook (with clean-up, chapters and a cover)."""
    md = (text or "").strip()
    if not md:
        raise gr.Error("Paste some text first.")
    first = next((l.strip(" #*") for l in md.splitlines() if l.strip(" #*")), "")
    name = first if len(first) <= 60 else " ".join(first[:60].split()[:-1]) + "…"
    lang = _para_lang(md, "en")
    text_, rep, _ = C.clean(md, "audiobook", S.get("clean_audio"))
    note = f"✅ **From Instant read** · about {len(md.split()):,} words"
    return (text_, md, C.summary(rep, lang) + " _Press **Undo clean-up** to get everything back._", name, lang,
            gr.Tabs(selected="one")) + fresh_book(note)


def unfinished():
    """What quitting now would interrupt, in words for the person ("" = nothing)."""
    lists = [j for j in E.jobs if j["state"] in ("waiting", "working")]
    out = []
    if _single["busy"]:
        out.append("A book is being recorded on One book. If you quit now it stops there, and it won't start again by "
                   "itself.")
    if lists:
        out.append(f"{len(lists)} item(s) on your lists are still being made. They'll start again next time you open "
                   f"{B.APP_NAME}.")
    if vs_models.SCAN["busy"]:
        out.append("The Telugu scanner is still downloading. Press its Download button again next time – it carries on "
                   "where it stopped.")
    return " ".join(out)


_quit_asked = [0.0]


def quit_app():
    left = unfinished()
    if left and time.time() - _quit_asked[0] > 20:
        _quit_asked[0] = time.time()
        return f"⚠️ {left} **Press Quit again to quit anyway.**"
    instant_forget()

    def bye():
        instant_forget()  # again, in case a piece was being written
        os._exit(0)
    threading.Timer(0.8, bye).start()
    return "👋 AK Book Works is closing…"


HELP = [
    ("📖", "Make one audiobook", "<b>One book</b> → add the file → check the text → pick a voice → <b>Make audiobook "
     "now</b>. Telugu works the same way – it's detected for you, or pick <b>తెలుగు</b> yourself."),
    ("🕒", "Make it in the background", "On <b>One book</b>, <b>Make it in the background</b> puts the checked text on "
     "the <b>Many books</b> list – with its name, author and cover – so you can start the next book straight away."),
    ("⚡", "Instant read", "Just want to hear something now? Copy any text – a Telugu news story, a WhatsApp "
     "message, a web page – and press <b>📋 Read what I copied</b> on <b>Instant read</b>. Or paste it in and press "
     "<b>▶ Read it now</b>. It starts in a moment and keeps reading while the rest is made; the gold button pauses, "
     "↺ 10 and 10 ↻ jump back or ahead, and you can tap the bar. Telugu words, numbers and dates are read by the "
     "Telugu voice; whole English sentences by the English narrator. Web links and emoji are skipped. Up to about "
     "50 minutes is read at a time – for longer texts, <b>📖 Make it an audiobook</b> sends the text to "
     "<i>One book</i>."),
    ("📚", "Make lots of audiobooks", "<b>Many books</b> → drop in all the files → <b>Add these books to the list</b>. "
     "English and Telugu can be mixed; each gets the right voice. Tap a row and the buttons for it appear: play, stop, try "
     "again, move up, show the file. If a sentence can't be read aloud, the book still gets finished and the sentence is listed in "
     "<i>Not read aloud.txt</i>."),
    ("🔎", "Fix a word everywhere", "Scans sometimes misread the same word all through a book. On <b>One book</b>, open "
     "<b>Find and replace</b> and type the word: you see how often it's there, and where. Then press <b>Replace all</b>; "
     "<b>Undo replace</b> puts it back."),
    ("📑", "Chapters", "Tick <b>A separate MP3 for each chapter</b> (on <i>One book</i> or in <i>Settings</i>) to get "
     "a folder with <i>01 - Chapter One.mp3, 02 - …</i> – great for long books. Press <b>Show chapters</b> under the "
     "text to see them first. Lines starting with <b>#</b> are chapter titles – add or remove a <b>#</b> to change "
     "them."),
    ("📄", "Which files work?", "<b>Ebooks:</b> EPUB, Kindle (.mobi, .azw, .azw3, .prc) and FB2. <b>Documents:</b> PDF, Word, RTF, "
     "OpenDocument, TXT and Markdown. <b>Slides and sheets:</b> PowerPoint, Excel, CSV, OpenDocument. <b>Web pages:</b> HTML and "
     "pages saved from Safari or Chrome. <b>Also:</b> comics (.cbz, .cbr), subtitles (.srt, .vtt) and Jupyter notebooks. "
     "Books locked by a shop (DRM) can't be read, and the app never unlocks them. "
     "<b>Photos and scanned pages work too</b>: English uses Apple's fast scanner, "
     "Telugu uses IndicOCR (by Bodhan AI &amp; AI4Bharat), which takes several seconds a page and has to be downloaded "
     "once – see <i>Settings</i> → <i>Hugging Face sign-in</i>."),
    ("📜", "Old Telugu PDFs", "PDFs made with old non-Unicode fonts (the text comes out as gibberish) are spotted "
     "automatically and re-read by scanning. If one still looks wrong, choose <b>Always scan every page</b> under "
     "<i>Scanning</i>."),
    ("🔌", "Let your AI read your books", "On <b>Books → Markdown</b>, press <b>Connect Claude</b> once, then quit Claude and open it "
     "again. Now you can say <i>“List my converted books”</i>, <i>“Explain section 3.2 of my evidence book”</i> or <i>“Where do my "
     "books talk about burden of proof?”</i> Claude reads only the small part it needs. Other AI apps that support MCP can use the "
     "same connection – copy the settings from <b>Connect another AI app</b>."),
    ("🧹", "What does Polish take out?", "Page numbers, lines repeated at the top of every page and website lines are removed. The cover, "
     "copyright and contents pages, adverts and the index are moved into one <b>Left out</b> note in the book's folder, so you can "
     "still look at them. The contents note checks that every word of the chapters was saved. Tables, formulas, code, footnotes and figure captions stay."),
    ("📝", "Books → Markdown", "One file shows the result straight away; several files are done one by one. Open the "
     "Markdown in Obsidian, Notion, Typora or any text editor. You get one file per chapter plus a contents file; "
     "each file starts with a small details block (book, author, chapter, pages, words), footnotes become proper "
     "notes, captions stay as one short line and page numbers stay as hidden markers. In <i>My files</i>, "
     "<b>Make audiobook</b> on a contents file reads the whole book."),
    ("📑", "Small study sections", "For big books (law, medicine, science): on <b>Books → Markdown</b> choose <b>Small "
     "sections</b>. The book becomes parts › chapters › small files, one topic in each (<b>Auto size</b>; untick it to choose the number of words), each with a line saying where "
     "it belongs and search words such as <i>s.302</i>. Open the <b>Study books</b> folder in Obsidian as a vault, or "
     "give Claude just the file you need – far fewer tokens than the whole book."),
    ("🧭", "Which file has my topic?", "Every converted book has a small file called <b>00 - Where is what</b>. It lists every "
     "chapter and topic, with the file it is in. Give an AI that one file first and it knows which small file to open. With "
     "<b>Connect Claude</b> you don't need to give it anything: just ask. Books you converted before version 2.0 have to be "
     "converted once more to get it."),
    ("🎨", "Dark mode and colours", "The window is dark by default; switch to light, or let it follow your Mac, in <i>Settings</i> → "
     "<b>Dark mode and colours</b>. A big update brings a new set of colours, and the logo changes with it. Like one best? Keep it there."),
    ("📂", "Auto folder", "Turn it on, then copy files into the watched folder in Finder. AK Book Works makes Markdown "
     "and/or audiobooks in the results folder by itself. An original moves into the <i>Done</i> folder only when everything from it "
     "is finished, or into <i>Not converted</i> if something went wrong. Tick "
     "<b>Keep working when AK Book Works is closed</b> and it carries on even when the app isn't open."),
    ("✨", "Clean-up", "Page numbers, running headers, the contents and copyright pages, the index, footnote numbers, "
     "web links, captions and scanning junk are removed for you. Open <b>Clean-up</b> on <i>One book</i> to preview "
     "what goes, untick anything you want to keep, or press <b>Undo clean-up</b>."),
    ("🎧", "Chapter samples", "Press <b>Chapter samples</b> to hear a few seconds from the start, middle and end of the "
     "book before recording it all."),
    ("🗑️", "Free up space", "Copied audiobooks to your phone? In <b>My files</b> → <b>Free up space</b>, tick one "
     "book or several (or <b>Select all</b>) and press <b>Delete the ticked books</b>. They go to the Trash, so you can "
     "still get them back – or choose <b>Delete for good</b> to free the space at once. A book that is being recorded "
     "can't be deleted."),
    ("📱", "Smart AudioBook Player", "Every audiobook is a folder with <code>cover.jpg</code> and numbered chapter "
     "files (or one M4B with chapters – see <i>Settings</i>). Copy the whole folder into the player's audiobook folder "
     "on your phone (OpenMTP works), then open the player's Library and press <b>Update</b>."),
    ("⏱", "How long does it take?", "About 15 minutes for every hour of English listening on a recent Mac, up to twice "
     "that on older ones; Telugu is faster. The "
     "button at the top right always shows what's being made – press it to jump there."),
    ("💛", "Credits", "AK Book Works is free, open-source software (AGPL-3.0). English voices: <b>Kokoro-82M</b> by hexgrad. "
     "Telugu voices: <b>indic-tiny-tts-telugu</b> by Sulabh Katiyar, trained on the <b>Rasa</b> dataset by AI4Bharat "
     "(both CC BY 4.0). Telugu scanner: <b>Built with IndicOCR from Bodhan AI / AI4Bharat.</b> The full list is in "
     "CREDITS.md on the project's page."),
    ("🔒", "Is anything uploaded?", "No. Everything happens on this Mac. (If you connect an AI, the parts it asks for go to that "
     "AI.) Press <b>Quit AK Book Works</b> at the bottom "
     "to close; anything unfinished starts again next time you open it."),
]
_FIRST = ("Books → Markdown", "Let your AI read your books", "Which file has my topic?", "Small study sections",
          "What does Polish take out?")
HELP.sort(key=lambda h: _FIRST.index(h[1]) if h[1] in _FIRST else len(_FIRST))


# ====================================================================== UI
CSS = """
/* ---- Instant read player */
#iplayerbox {padding: 0 !important; background: transparent !important; border: none !important;}
#akbp {display: flex; align-items: center; gap: 10px; padding: 14px 16px; margin: 6px 0 2px; border-radius: 18px;
  background: var(--akb-deep); color: #fff;}
#akbp button {border: none; cursor: pointer; border-radius: 999px; font-weight: 700; color: #fff;
  background: rgba(255,255,255,.14); padding: 8px 10px; min-width: 46px; font-size: 13px; transition: background .15s;}
#akbp button:hover {background: rgba(255,255,255,.26);}
#akbp #akbp-pp {width: 54px; height: 54px; min-width: 54px; font-size: 20px; color: var(--akb-ink); background: var(--akb-gold);}
#akbp #akbp-pp:hover {filter: brightness(1.08);}
#akbp-mid {flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 7px;}
#akbp-bar {position: relative; height: 10px; border-radius: 999px; background: rgba(255,255,255,.16); cursor: pointer;
  overflow: hidden;}
#akbp-ready {position: absolute; left: 0; top: 0; bottom: 0; width: 0; background: rgba(255,255,255,.28);
  transition: width .3s;}
#akbp-done {position: absolute; left: 0; top: 0; bottom: 0; width: 0; background: var(--akb-gold);}
#akbp #akbp-time {color: #fff !important;}
#akbp-time {font-size: 12.5px; line-height: 1.25; opacity: .9; font-variant-numeric: tabular-nums;}
#akbp[data-state=idle] {opacity: .6; filter: saturate(.6);}
#akbp[data-state=idle] button, #akbp[data-state=loading] #akbp-back, #akbp[data-state=loading] #akbp-fwd {
  pointer-events: none; opacity: .55;}
#akbp[data-state=loading] #akbp-pp, #akbp[data-state=waiting] #akbp-pp {animation: akbpulse 1s ease-in-out infinite;}
@keyframes akbpulse {50% {transform: scale(.9); opacity: .75;}}
#clipbtn {min-height: 48px; font-size: 16px !important;}
#igo {min-height: 48px; font-size: 16px !important;}
.ivoicehead {font-weight: 700; font-size: 13.5px; color: var(--akb-muted); padding: 10px 2px 0; margin-top: 4px;
  border-top: 1px dashed var(--akb-line);}
#istatus {min-height: 0 !important;}
:root {--akb-head: ui-rounded, "SF Pro Rounded", -apple-system, system-ui, sans-serif;}
.gradio-container > .main {width: 100% !important; max-width: 1440px !important;}
.gradio-container {width: 100% !important; max-width: 1440px !important; margin: auto !important; overflow-x: clip !important; overflow-y: visible !important;
  background: var(--akb-page) !important;}
::selection {background: rgba(var(--akb-b), .24);}
::-webkit-scrollbar {width: 10px; height: 10px;}
::-webkit-scrollbar-thumb {background: rgba(var(--akb-b), .28); border-radius: 10px; border: 2px solid transparent;
  background-clip: content-box;}
::-webkit-scrollbar-track {background: transparent;}
/* ---- top bar: logo, name and the live status button on a coloured banner */
#topbar {position: relative; overflow: hidden; align-items: center !important; flex-wrap: nowrap !important;
  gap: 14px !important; padding: 11px 18px !important; margin: 4px 0 6px !important; border-radius: 18px !important;
  background: var(--akb-deep) !important; border: none !important; box-shadow: none !important;}
#topbar::after {content: ""; position: absolute; right: 90px; top: 0; bottom: 0; width: 720px; max-width: 55%; pointer-events: none;
  background: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='360' height='120'%3E%3Cg fill='white'%3E%3Crect x='6' y='53' width='7' height='14' rx='3.5'/%3E%3Crect x='21' y='45' width='7' height='30' rx='3.5'/%3E%3Crect x='36' y='49' width='7' height='22' rx='3.5'/%3E%3Crect x='51' y='36' width='7' height='48' rx='3.5'/%3E%3Crect x='66' y='43' width='7' height='34' rx='3.5'/%3E%3Crect x='81' y='25' width='7' height='70' rx='3.5'/%3E%3Crect x='96' y='34' width='7' height='52' rx='3.5'/%3E%3Crect x='111' y='15' width='7' height='90' rx='3.5'/%3E%3Crect x='126' y='28' width='7' height='64' rx='3.5'/%3E%3Crect x='141' y='40' width='7' height='40' rx='3.5'/%3E%3Crect x='156' y='21' width='7' height='78' rx='3.5'/%3E%3Crect x='171' y='32' width='7' height='56' rx='3.5'/%3E%3Crect x='186' y='10' width='7' height='100' rx='3.5'/%3E%3Crect x='201' y='24' width='7' height='72' rx='3.5'/%3E%3Crect x='216' y='38' width='7' height='44' rx='3.5'/%3E%3Crect x='231' y='18' width='7' height='84' rx='3.5'/%3E%3Crect x='246' y='31' width='7' height='58' rx='3.5'/%3E%3Crect x='261' y='42' width='7' height='36' rx='3.5'/%3E%3Crect x='276' y='29' width='7' height='62' rx='3.5'/%3E%3Crect x='291' y='46' width='7' height='28' rx='3.5'/%3E%3Crect x='306' y='37' width='7' height='46' rx='3.5'/%3E%3Crect x='321' y='48' width='7' height='24' rx='3.5'/%3E%3Crect x='336' y='51' width='7' height='18' rx='3.5'/%3E%3Crect x='351' y='54' width='7' height='12' rx='3.5'/%3E%3C/g%3E%3C/svg%3E") center / 360px 120px repeat-x;
  opacity: .10; -webkit-mask-image: linear-gradient(90deg, transparent, #000 30%, #000 70%, transparent);
  mask-image: linear-gradient(90deg, transparent, #000 30%, #000 70%, transparent);}
#topbar > div, #topbar .block, #topbar .html-container, #topbar .prose {background: transparent !important;
  border: none !important; box-shadow: none !important; padding: 0 !important;}
#hero {display: flex; gap: 14px; align-items: center; color: #fff; position: relative; z-index: 1;}
#hero img {width: 60px; height: 60px; margin: -4px -2px -4px -6px; object-fit: contain;}
#hero h1 {font-size: 1.5rem; line-height: 1.2; margin: 0; color: #fff !important; letter-spacing: -.01em; font-family: var(--akb-head);
  display: flex; align-items: center; gap: 10px;}
#hero .ver {font-size: .72rem; font-weight: 700; padding: 2px 9px; border-radius: 999px; color: #2b1206; letter-spacing: .02em;
  background: var(--akb-gold); font-family: var(--font);}
#hero p {font-size: .9rem; margin: 3px 0 0; color: rgba(255,255,255,.86) !important;}
#statusbtn {position: relative; z-index: 1; flex: none !important; width: auto !important; max-width: 46%;
  background: rgba(0,0,0,.24) !important; border: 1px solid rgba(255,255,255,.30) !important; color: #fff !important;
  border-radius: 999px !important; font-weight: 600 !important; padding: 9px 18px !important; box-shadow: none !important;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;}
#statusbtn:hover {background: rgba(0,0,0,.38) !important;}
/* ---- tabs: pills along the top that stay there while you scroll */
#maintabs > .tab-wrapper {position: sticky; top: 0; z-index: 200; height: auto !important; padding: 6px 0 8px !important;
  background: var(--akb-page) !important; border: none !important;}
#maintabs > .tab-wrapper > .tab-container:not(.visually-hidden) {gap: 4px !important; height: auto !important; flex-wrap: wrap !important;
  overflow: visible !important; border: 1px solid var(--akb-line) !important; padding: 5px !important; border-radius: 16px !important;
  box-shadow: var(--akb-shadow); background: var(--akb-side) !important;}
#maintabs > .tab-wrapper > .tab-container::after {display: none !important;}
#maintabs > .tab-wrapper > .tab-container:not(.visually-hidden) > button {flex: 1 1 auto; justify-content: center; height: auto !important;}
button[role="tab"] {border-radius: 12px !important; border: none !important; padding: 9px 14px !important;
  font-weight: 600 !important; color: var(--akb-text) !important; transition: background .15s, color .15s;}
button[role="tab"]:hover {background: var(--akb-soft) !important;}
button[role="tab"][aria-selected="true"] {background: var(--akb-main) !important; color: #fff !important; box-shadow: none !important;}
button[role="tab"][aria-selected="true"]::after {display: none !important;}
/* ---- cards */
.step {border-radius: 20px !important; padding: 12px 10px 10px !important; border: 1px solid var(--akb-line) !important;
  box-shadow: var(--akb-shadow) !important; background: var(--akb-card) !important; margin-bottom: 14px !important;}
.step .step {border: none !important; box-shadow: none !important; padding: 0 !important; margin: 0 !important;
  background: transparent !important; border-radius: 0 !important;}
.step > .styler, .step .step > .styler {background: transparent !important; gap: 10px !important;}
.step .block, .step .form {background: transparent !important;}
.shead {padding: 2px 6px 2px !important;}
.sh {display: flex; gap: 12px; align-items: flex-start;}
.sh .n {flex: none; width: 30px; height: 30px; border-radius: 50%; display: grid; place-items: center; font-weight: 700;
  font-size: .95rem; color: #fff; background: var(--akb-main);
  font-family: var(--akb-head);}
.sh .n.icon {background: var(--akb-soft); box-shadow: none; border: 1px solid var(--akb-line); font-size: 1rem;}
.sh > div > b {display: block; font-size: 1.1rem; line-height: 30px; font-family: var(--akb-head);}
.sh code {font-size: .85em; padding: 0 5px; border-radius: 6px; background: var(--akb-soft);}
.sh small {display: block; color: var(--akb-muted); font-size: .88rem; line-height: 1.45; margin-top: -2px;}
.phead {padding: 4px 4px 2px !important;}
.ph h2 {font-size: 1.35rem; margin: 6px 0 2px; letter-spacing: -.01em; font-family: var(--akb-head);}
.ph p {color: var(--akb-muted); margin: 0 0 6px; font-size: .95rem; line-height: 1.5;}
/* ---- buttons */
button.primary, .big-btn {background: var(--akb-main) !important; color: #fff !important;
  border: none !important; box-shadow: none !important;
  transition: filter .15s, transform .1s;}
button.primary:hover, .big-btn:hover {filter: brightness(1.12);}
button.primary:active, .big-btn:active, button.secondary:active {transform: translateY(1px);}
.big-btn {font-size: 1.12rem !important; min-height: 54px !important; border-radius: 14px !important;}
button.secondary {background: var(--akb-soft) !important; border: 1px solid var(--akb-line) !important; box-shadow: none !important;}
button.secondary:hover {background: rgba(var(--akb-b), .13) !important;}
button.stop {background: rgba(220, 38, 38, .07) !important; color: #b42318 !important; border: 1px solid rgba(220, 38, 38, .28) !important;
  box-shadow: none !important;}
button.stop:hover {background: rgba(220, 38, 38, .14) !important;}
.dark button.stop {color: #fda29b !important;}
button:disabled, button[disabled] {opacity: .42 !important; cursor: not-allowed !important; filter: none !important;}
/* ---- inputs and drop zones */
textarea {font-size: 1.02rem !important; line-height: 1.6 !important;}
textarea:focus, input:focus {box-shadow: 0 0 0 3px rgba(var(--akb-b), .22) !important;}
.file-preview-holder, [data-testid="file-upload"], .upload-container {border-radius: 16px !important;}
.block:has(> button.upload-container), .block:has(> div > button.upload-container) {border: none !important; background: transparent !important;}
button.upload-container {border: 2px dashed rgba(var(--akb-b), .42) !important; border-radius: 16px !important;
  background: rgba(var(--akb-b), .04) !important;}
button.upload-container:hover {background: rgba(var(--akb-b), .10) !important;}
.block:has(.upload-container) {border: none !important; background: transparent !important;}
.block:has(> .empty), .block:has(audio), .block:has(img) {border: 1px solid var(--akb-line) !important; border-radius: 14px !important;}
.mdpreview {max-height: 460px; overflow-y: auto; border: 1px solid var(--akb-line); border-radius: 14px; padding: 10px 18px !important;}
#ver {opacity: .6; font-size: .85rem; text-align: center;}
/* ---- notes: a soft card that only shows when there is something to say */
.notecard.block:has(.md > *) {border-radius: 14px !important; padding: 10px 16px !important; margin-top: 2px;
  background: rgba(var(--akb-a), .09) !important;
  border: 1px solid rgba(var(--akb-a), .28) !important;}
.notecard ul {margin: 6px 0 2px 0 !important; padding-left: 4px !important; list-style: none !important;}
.notecard li {margin: 3px 0 !important; line-height: 1.5;}
.notecard em {opacity: .78;}
#toolnote, #actlog {max-height: 300px; overflow-y: auto;}
#toolnote ol {list-style: decimal !important; padding-left: 26px !important;}
/* ---- the line under the text: word count + handy buttons */
.wordsline {padding: 0 6px !important;}
.toolbar {gap: 6px !important;}
/* ---- lists */
.qsum.block {border-radius: 12px !important; padding: 8px 14px !important; background: var(--akb-soft) !important;}
.qbar {align-items: center !important; gap: 6px !important;}
.qbar .qsel {flex: 1 1 220px !important; min-width: 200px !important;}
.qbar button {flex: 0 1 auto !important;}
#delpick .wrap {display: flex !important; flex-direction: column !important; gap: 6px !important; max-height: 360px;
  overflow-y: auto; padding-right: 2px;}
#delpick .wrap label {width: 100% !important; justify-content: flex-start !important; padding: 9px 12px !important;
  border-radius: 10px !important; margin: 0 !important;}
#delpick .wrap label span {white-space: pre-wrap;}
#delmode .wrap {gap: 8px !important;}
#delconfirm {border: 1px solid rgba(220, 38, 38, .35) !important; background: rgba(220, 38, 38, .05) !important;
  border-radius: 12px !important; padding: 12px 14px !important; margin-top: 4px;}
.dark #delconfirm {background: rgba(220, 38, 38, .10) !important;}
.listbar {justify-content: flex-end;}
.table-wrap th, table thead th {background: var(--akb-soft) !important;}
.table-wrap td, .table-wrap th, .table-wrap span {font-family: inherit !important;}
/* ---- folder rows: slim buttons next to the path */
.folderrow {align-items: flex-end !important; gap: 8px !important;}
.folderrow > button {flex: 0 0 auto !important; height: 42px !important; min-height: 42px !important;
  margin-bottom: 4px !important; border-radius: 12px !important;}
/* ---- settings: the save button stays in view */
#savebar {position: sticky; bottom: 14px; z-index: 150;}
/* ---- help */
.helpgrid {display: grid; grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); gap: 14px;}
.helpcard {background: var(--akb-card); border: 1px solid var(--akb-line); border-radius: 16px; padding: 14px 16px;
  box-shadow: var(--akb-shadow);}
.helpcard h4 {margin: 0 0 6px; font-size: 1.04rem; display: flex; gap: 8px; align-items: center; font-family: var(--akb-head);}
.helpcard p {margin: 0; font-size: .93rem; line-height: 1.55;}
/* ---- bottom bar */
#footer {justify-content: center; gap: 8px; margin-top: 10px;}
#footer button {flex: 0 1 220px !important; background: transparent !important;}
.foldersbar {margin: 0 0 12px !important;}
footer {display: none !important;}
/* ---- 1.6: quieter labels, outlined choices, softer drop zones */
span[data-testid="block-info"] {background: transparent !important; color: var(--akb-muted) !important; box-shadow: none !important;
  padding: 0 2px 2px !important; font-size: .84rem !important; font-weight: 650 !important; letter-spacing: .01em;}
[data-testid="block-label"] {background: var(--akb-soft) !important; color: var(--akb-muted) !important;
  border: 1px solid var(--akb-line) !important; box-shadow: none !important;}
[data-testid="block-label"] svg {opacity: .7;}
fieldset .wrap > label {background: transparent !important; border: 1px solid var(--akb-line) !important;
  border-radius: 10px !important; box-shadow: none !important; transition: background .15s, border-color .15s;}
fieldset .wrap > label:hover {background: var(--akb-soft) !important;}
fieldset .wrap > label.selected {background: rgba(var(--akb-b), .13) !important; border-color: rgba(var(--akb-b), .6) !important;}
fieldset .wrap > label.selected, fieldset .wrap > label.selected span {color: var(--body-text-color) !important;}
.stackradio .wrap {flex-direction: column !important; gap: 6px !important;}
.stackradio .wrap label {width: 100% !important; justify-content: flex-start !important; padding: 9px 12px !important;}
.hint {padding: 0 4px !important;}
.hint p {color: var(--akb-muted) !important; font-size: .88rem !important; margin: 0 !important;}
.linkbtn {align-self: flex-start; background: transparent !important; border: 1px dashed rgba(var(--akb-b), .45) !important;
  box-shadow: none !important; margin: 2px 4px 4px !important; width: auto !important; flex: none !important;}
.linkbtn:hover {background: rgba(var(--akb-b), .08) !important;}
.virtual-row, .virtual-row *, .header-cell, .header-cell * {font-family: var(--font) !important;}
.ph h2 {font-size: 1.28rem !important;}
.chips {display: flex; flex-wrap: wrap; gap: 6px; padding: 2px 2px 4px;}
.chips span {font-size: .78rem; font-weight: 600; line-height: 1; padding: 6px 10px; border-radius: 999px; cursor: default;
  color: var(--akb-muted); background: var(--akb-soft); border: 1px solid var(--akb-line);}
/* ---- 2.0: separate, rounded buttons inside cards, and less of everything */
html {scrollbar-gutter: stable;}
#lookcss {display: none !important;}
.step button.sm, .step button.lg {border-radius: 11px !important;}
.step .row {gap: 8px !important;}
.step .row:has(> button) {padding: 0 6px 4px !important;}
.step > .styler > button.sm {width: auto !important; align-self: flex-start; margin: 0 6px 4px !important; padding-left: 16px; padding-right: 16px;}
.step > .styler > button.big-btn, .step > .styler > button#clipbtn {width: calc(100% - 12px) !important; margin: 0 6px 4px !important;}
.foldersbar button {min-width: 0 !important; width: auto !important; padding: 7px 13px !important; border-radius: 11px !important;}
.phead {padding-top: 0 !important;}
button.upload-container .wrap {padding-top: 26px !important; font-size: 0 !important; color: rgba(var(--akb-b), .75) !important;}  /* its label says it */
button.upload-container .or {display: none !important;}
button.upload-container .icon-wrap {width: 34px !important; height: 34px !important; margin: 0 !important;}
.prose table, .prose tr, .prose th, .prose td {border-color: var(--akb-line) !important;}
.mdpreview .mdpreview, .mdpreview > .prose {border: none !important; padding: 0 !important; max-height: none !important;}
@media (max-width: 1040px) {#hero p {display: none;} #hero img {width: 46px; height: 46px;}
  #maintabs > .tab-wrapper > .tab-container:not(.visually-hidden) > button {flex: 0 1 auto; padding: 8px 11px !important;}}
"""
THEME = gr.themes.Soft(primary_hue="teal", secondary_hue="amber", neutral_hue="zinc", radius_size="lg",
                       font=[gr.themes.Font("-apple-system"), gr.themes.Font("system-ui"), gr.themes.Font("sans-serif")],
                       font_mono=[gr.themes.Font("ui-monospace"), gr.themes.Font("Menlo"), gr.themes.Font("monospace")]).set(
    button_primary_text_color="white", block_title_text_weight="600", block_label_text_weight="600")


def set_mode(mode):
    """Dark, light, or the same as the Mac – remembered, and used for the window's title bar too."""
    E.save_settings(mode=mode)
    B.set_window_mode(mode)


def page_colour():
    """The page behind everything, so the window doesn't flash while it opens."""
    light, dark = look.SETS[look.chosen(B.VERSION, S.get("look"))][4:6]
    return light if S.get("mode") == "light" else dark


def colours():
    """This version's colours (each update brings its own, see look.py), or the set picked in Settings."""
    css = look.css(look.chosen(B.VERSION, S.get("look")), B.VERSION)
    return "<style>" + css.replace("; ", " !important; ").replace(";}", " !important;}") + "</style>"   # over the start-up colours


with gr.Blocks(title=B.APP_NAME) as demo:
    def hero_html():
        return (f"""<div id="hero"><img src="{B.logo_data_uri()}" alt="logo"><div class="txt">"""
                f"""<h1>{B.APP_NAME} <span class="ver">v{B.VERSION}</span></h1>"""
                "<p>Your books as clean Markdown for your AI, and as audiobooks – English &amp; తెలుగు, all on your Mac.</p>"
                "</div></div>")

    with gr.Row(elem_id="topbar", equal_height=True):
        hero = gr.HTML(hero_html(), padding=False, scale=1)
        status_btn = gr.Button(status_text(), elem_id="statusbtn", scale=0)
    look_css = gr.HTML(colours(), padding=False, elem_id="lookcss")
    refreshers = []

    with gr.Tabs(elem_id="maintabs", overflow_behavior="wrap") as tabs:
        # ---------------------------------------------------------- markdown
        with gr.Tab("📝 Books → Markdown", id="md"):
            page_head("Any book → clean Markdown, chapter by chapter", "Ebooks, PDFs, scans and documents become small, "
                      "tidy files that your AI can read and you can open in Obsidian. The clutter goes; the topics stay.")
            with gr.Row(equal_height=False):
                with gr.Column(scale=3, min_width=420):
                    with gr.Group(elem_classes="step"):
                        step_head(1, "Add your books", "English or తెలుగు. Add one, or many at once.")
                        d_files = gr.File(label="Drag books here, or click to choose", file_count="multiple",
                                          file_types=ALL_TYPES, type="filepath", height=150)
                        gr.HTML(TYPE_CHIPS)
                        d_go = gr.Button("📝 Convert to Markdown", variant="primary", elem_classes="big-btn")
                        d_note = gr.Markdown(elem_classes="notecard")
                    with gr.Group(elem_classes="step"):
                        d_dir, d_dir_row = folder_row("Save Markdown files to", S["md_dir"], visible=S.get("md_layout") != "sections",
                                                      with_row=True)
                        with gr.Column(visible=S.get("md_layout") == "sections") as d_vault_col:
                            d_vault = folder_row("Save study books to (open this folder in Obsidian as your books vault)",
                                                 S["vault_dir"])
                            _gd = gdrive_books()
                            if _gd:
                                d_gdrive = gr.Button("☁️ Use Google Drive › Obsidian Books", size="sm", elem_classes="linkbtn")
                                d_gdrive.click(lambda: _gd, None, d_vault)
                with gr.Column(scale=2, min_width=340):
                    with gr.Group(elem_classes="step"):
                        step_head(2, "Options")
                        d_clean = gr.Checkbox(value=S.get("md_clean", True), label="✨ Polish: remove page headers and "
                                              "numbers, and move copyright, contents, index and adverts to a “Left out” note")
                        d_layout = gr.Radio(LAYOUTS, value=S.get("md_layout", "sections"), label="Split the book into",
                                            elem_classes="stackradio")
                        d_maxwords = gr.Number(value=int(S.get("md_max_words") or 0), precision=0, minimum=0,
                                               label="Split chapters longer than this many words (0 = never)",
                                               visible=S.get("md_layout") == "chapters")
                        d_secauto = gr.Checkbox(value=S.get("md_section_auto", True), visible=S.get("md_layout") == "sections",
                                                label="🪄 Auto size: one topic in each small file. Short topics stay together, "
                                                      "long ones are cut")
                        d_secwords = gr.Slider(500, 4000, value=int(S.get("md_section_words") or 1500), step=100,
                                               label="Words in each small file",
                                               visible=S.get("md_layout") == "sections" and not S.get("md_section_auto", True))
                        d_scan = gr.Radio(list(SCAN_MODES), value=SCAN_LABEL[S["scan_mode"]], label="Scanning")
            with gr.Column(visible=False) as d_result_col:
                with gr.Group(elem_classes="step"):
                    step_head("👀", "Result")
                    with gr.Tabs():
                        with gr.Tab("Preview"):
                            d_preview = gr.Markdown(elem_classes="mdpreview")
                        with gr.Tab("Full Markdown text"):
                            d_raw = gr.Textbox(label="Full Markdown text", show_label=True, lines=14, max_lines=24,
                                               buttons=["copy"])
                    with gr.Row():
                        d_file = gr.File(label="Download", interactive=False, file_count="multiple", scale=2)
                        with gr.Column(scale=1):
                            d_open = gr.Button("📂 Open the folder in Finder")
                            d_to_book = gr.Button("🎧 Turn this into an audiobook")
            with gr.Group(elem_classes="step"):
                step_head("🔌", "Let your AI read these books", "Your AI asks for just the chapter or section it needs, so you "
                          "use far fewer tokens. The connection runs only on this Mac, even when this app is closed.")
                c_state = gr.Markdown(elem_classes="notecard")
                c_add = gr.Button("🔌 Connect Claude", variant="primary", visible=False, elem_classes="big-btn")
                with gr.Accordion("Connect another AI app", open=False):
                    gr.Markdown("Any AI app that supports **MCP** can use your books. Copy this into its MCP settings:")
                    c_json = gr.Textbox(label="For most AI apps", show_label=True, lines=9, max_lines=14, buttons=["copy"], interactive=False)
                    c_line = gr.Textbox(label="For Claude Code, in Terminal", show_label=True, lines=2, buttons=["copy"], interactive=False)
            c_add.click(connect_claude, None, [c_state, c_add])
            demo.load(connect_view, None, [c_state, c_add, c_json, c_line], show_progress="hidden")
            with gr.Group(elem_classes="step"):
                step_head("📋", "Markdown list", "Several files, and very long PDFs, are converted here one by one.")
                d_refresh, d_outs = queue_controls("markdown")
            refreshers.append((d_refresh, d_outs))
            d_go_event = d_go.click(convert_md_ui, [d_files, d_scan, d_dir, d_vault, d_clean, d_layout, d_maxwords,
                                                    d_secauto, d_secwords], [d_preview, d_raw, d_file, d_note, d_result_col])
            d_clean.change(lambda v: E.save_settings(md_clean=bool(v)), d_clean, None)
            d_secwords.release(lambda v: E.save_settings(md_section_words=max(300, int(v or 1500))), d_secwords, None)
            d_maxwords.change(lambda v: E.save_settings(md_max_words=int(v or 0)), d_maxwords, None)
            for changed in (d_layout, d_secauto):
                changed.change(layout_view, [d_layout, d_secauto], [d_maxwords, d_secauto, d_secwords, d_dir_row, d_vault_col],
                               show_progress="hidden")
            d_secauto.input(lambda v: E.save_settings(md_section_auto=bool(v)), d_secauto, None)
            d_open.click(lambda: _last_folder.get("md") and subprocess.run(["open", _last_folder["md"]]) and None)

        # ---------------------------------------------------------- one book
        with gr.Tab("📖 One book", id="one"):
            s_original = gr.State("")
            s_before = gr.State(None)
            page_head("One book → audiobook", "Check the text, pick a voice, and get a folder of MP3 chapters with a cover.")
            with gr.Row(equal_height=False):
                with gr.Column(scale=3, min_width=440):
                    with gr.Group(elem_classes="step"):
                        step_head(1, "Add your book", "An ebook, PDF or document (EPUB, Kindle, PDF, Word, TXT…) or photos / "
                                  "scans of pages – English or తెలుగు. Several photos are read in name order as one book.")
                        s_files = gr.File(label="Drag files here, or click to choose", file_count="multiple",
                                          file_types=ALL_TYPES, type="filepath", height=130)
                        s_note = gr.Markdown(elem_classes="notecard")
                    with gr.Group(elem_classes="step"):
                        step_head(2, "Check the text", "This is exactly what will be read aloud – fix anything you "
                                  "like. Lines starting with <code>#</code> are chapter titles.")
                        s_lang = gr.Radio(LANG_CHOICES, value="en", label="Language of this text")
                        s_clean_report = gr.Markdown(elem_classes="notecard")
                        with gr.Accordion("✨ Clean-up – preview, choose, undo", open=False):
                            s_clean_opts = gr.CheckboxGroup(C.option_choices("audiobook"),
                                                            value=S.get("clean_audio") or C.DEFAULTS["audiobook"],
                                                            label="Remove these")
                            with gr.Row():
                                s_clean_prev = gr.Button("👀 Preview what would go")
                                s_clean_go = gr.Button("✨ Clean up now", variant="primary")
                                s_clean_undo = gr.Button("↩️ Undo clean-up")
                            s_clean_html = gr.HTML()
                        with gr.Accordion("🔎 Find and replace – fix a word everywhere at once", open=False):
                            with gr.Row():
                                s_find = gr.Textbox(label="Find", placeholder="e.g. a word the scan misread", scale=1)
                                s_repl = gr.Textbox(label="Replace with", placeholder="the right word", scale=1)
                            with gr.Row():
                                s_replace = gr.Button("🔁 Replace all", variant="primary")
                                s_replace_undo = gr.Button("↩️ Undo replace", visible=False)
                            s_find_note = gr.Markdown()
                        s_text = gr.Textbox(label="Text to read aloud", show_label=True, lines=16, max_lines=28, buttons=["copy"],
                                            placeholder="Your book's text will appear here… (or type English / తెలుగు here)")
                        s_words = gr.Markdown(words_info(""), elem_classes="wordsline")
                        with gr.Row(elem_classes="toolbar", equal_height=True, visible=False) as s_tools:
                            s_chapters_btn = gr.Button("📑 Show chapters", size="sm", min_width=60)
                            s_save_text = gr.Button("💾 Save text", size="sm", min_width=60)
                            s_clear = gr.Button("🧹 Start over", size="sm", min_width=60)
                        s_tool_note = gr.Markdown(elem_classes="notecard", elem_id="toolnote")
                with gr.Column(scale=2, min_width=340):
                    with gr.Group(elem_classes="step"):
                        step_head(3, "Choose a voice")
                        s_en, s_te, s_speed = voice_controls("en", stacked=True)
                        with gr.Row():
                            s_sample_btn = gr.Button("🔊 Hear this voice", size="sm", min_width=60)
                            s_chsamples_btn = gr.Button("🎧 Chapter samples", size="sm", min_width=60)
                        s_sample = gr.Audio(label="Voice sample", type="numpy", autoplay=True, visible=False)
                        s_chs = [gr.Audio(type="numpy", visible=False) for _ in range(4)]
                    with gr.Group(elem_classes="step"):
                        step_head(4, "Make your audiobook", "A book folder ready for Smart AudioBook Player: a cover "
                                  "and one numbered MP3 per chapter.")
                        s_title = gr.Textbox(label="Book name", placeholder="e.g. My Favourite Book")
                        s_author = gr.Textbox(label="Author (optional)")
                        s_cover = gr.Image(label="Cover (optional – one is made for you)", type="pil", height=150,
                                           sources=["upload", "clipboard"])
                        s_chapters = gr.Checkbox(value=S["chapters"],
                                                 label="A separate MP3 for each chapter (best for audiobook apps)")
                        s_make = gr.Button("📚 Make audiobook now", variant="primary", elem_classes="big-btn")
                        with gr.Row():
                            s_bg = gr.Button("🕒 Make it in the background", size="sm", min_width=60, scale=3)
                            s_stop = gr.Button("⏹ Stop", variant="stop", size="sm", min_width=60, scale=2, visible=False)
                        s_status = gr.Markdown(elem_classes="notecard")
                        s_audio = gr.Audio(label="Your audiobook", type="filepath", visible=False)
                        s_show = gr.Button("📂 Show the book folder", visible=False, size="sm", min_width=60)
            fresh_outs = [s_author, s_cover, s_note, s_files, s_tool_note, s_before, s_find_note, s_clean_html]
            s_files.upload(load_single, s_files,
                           [s_text, s_title, s_author, s_cover, s_note, s_lang, s_original, s_clean_report, s_clean_html,
                            s_tool_note, s_before])
            s_lang.change(show_voices, s_lang, [s_en, s_te])
            for c in (s_text, s_lang, s_speed):
                c.change(lambda t, l, sp: (words_info(t, l, sp), gr.update(visible=bool((t or "").strip()))),
                         [s_text, s_lang, s_speed], [s_words, s_tools], show_progress="hidden")
            s_clean_opts.change(lambda v: E.save_settings(clean_audio=v), s_clean_opts, None)
            s_clean_prev.click(clean_preview, [s_original, s_text, s_clean_opts, s_lang], [s_clean_report, s_clean_html])
            s_clean_go.click(clean_apply, [s_original, s_text, s_clean_opts, s_lang],
                             [s_text, s_original, s_clean_report, s_clean_html])
            s_clean_undo.click(clean_undo, [s_original, s_text], [s_text, s_clean_report, s_clean_html])
            s_find.change(lambda t, f: find_count(t, f) if len(f or "") > 1 else "", [s_text, s_find], s_find_note,
                          show_progress="hidden", trigger_mode="always_last")   # counts while you type
            s_before.change(lambda b: gr.update(visible=b is not None), s_before, s_replace_undo, show_progress="hidden")
            s_replace.click(replace_all, [s_text, s_find, s_repl, s_original], [s_text, s_original, s_before, s_find_note])
            s_replace_undo.click(replace_undo, [s_before, s_text], [s_text, s_original, s_before, s_find_note])
            s_chapters_btn.click(show_chapters, [s_text, s_title, s_chapters], s_tool_note)
            s_save_text.click(save_text, [s_text, s_title], s_tool_note)
            s_clear.click(start_over, None,
                          [s_files, s_text, s_title, s_author, s_cover, s_note, s_lang, s_original, s_clean_report,
                           s_clean_html, s_tool_note, s_before, s_find_note, s_find, s_repl, s_audio, s_status, s_show,
                           s_sample] + s_chs)
            s_sample_btn.click(lambda l, e, t, sp: gr.update(value=E.preview(l, t if l == "te" else e, sp), visible=True),
                               [s_lang, s_en, s_te, s_speed], s_sample)
            s_chsamples_btn.click(make_samples, [s_text, s_lang, s_en, s_te, s_speed], s_chs)
            s_chapters.change(lambda v: E.save_settings(chapters=v), s_chapters, None)
            s_make.click(make_single, [s_text, s_title, s_author, s_cover, s_lang, s_en, s_te, s_speed],
                         [s_audio, s_status, s_show, s_stop]).then(lambda: gr.update(visible=_single["busy"]), None, s_stop,
                                                                   show_progress="hidden")
            s_bg.click(queue_single, [s_text, s_title, s_author, s_cover, s_lang, s_en, s_te, s_speed], s_status)
            s_stop.click(stop_single, None, s_status)
            s_show.click(lambda: open_existing(_last_folder["path"], "That book folder was deleted or moved."))

            def to_book(md, files):
                if not (md or "").strip():
                    raise gr.Error("Convert a file first.")
                lang = detect_lang(md)
                if _last_folder.get("ebook") and EBOOK_MARK not in md:   # so its chapters and footnotes are handled as a book's own
                    md = f"{EBOOK_MARK}\n\n{md}"
                text, rep, _ = C.clean(md, "audiobook", S.get("clean_audio"))
                first = (files or [None])[0]
                name = Path(_last_folder.get("md") or first or "").name if (first or _last_folder.get("md")) else ""
                return (for_screen(text).replace(EBOOK_MARK, "").lstrip(), md, C.summary(rep, lang), name.replace(".md", ""), lang, gr.Tabs(selected="one"),
                        _last_folder.get("author") or "",
                        *fresh_book(f"✅ **From Books → Markdown** · about {len(md.split()):,} words")[1:])

            d_to_book.click(to_book, [d_raw, d_file], [s_text, s_original, s_clean_report, s_title, s_lang, tabs] + fresh_outs)

        # ------------------------------------------------------- instant read
        with gr.Tab("⚡ Instant read", id="instant") as i_tab:
            page_head("Instant read", "Paste any text – <b>తెలుగు</b> or English – and hear it at once. "
                      "Nothing is saved.")
            with gr.Row(equal_height=False):
                with gr.Column(scale=3, min_width=380):
                    with gr.Group(elem_classes="step"):
                        step_head("1", "Your text", "Copied something? Press <b>📋 Read what I copied</b>. "
                                  "Or paste it below with <b>⌘V</b> and press <b>▶ Read it now</b>.")
                        i_clip = gr.Button("📋 Read what I copied", variant="primary", elem_id="clipbtn")
                        i_text = gr.Textbox(label="Text to read", show_label=True, lines=14, max_lines=28,
                                            buttons=["copy"], elem_id="itext",
                                            placeholder="ఇక్కడ తెలుగు వచనాన్ని పేస్ట్ చేయండి…\n"
                                                        "Or paste English text here.")
                        i_info = gr.Markdown(elem_classes="wordsline")
                        with gr.Row(elem_classes="toolbar", equal_height=True):
                            i_clear = gr.Button("🧹 Clear", size="sm", min_width=60)
                            i_book = gr.Button("📖 Make it an audiobook", size="sm", min_width=60)
                with gr.Column(scale=2, min_width=320):
                    with gr.Group(elem_classes="step"):
                        step_head("2", "Listen", "It starts in a moment and keeps reading while the rest is made. "
                                  "Web links and emoji are skipped.")
                        with gr.Row(equal_height=True):
                            i_go = gr.Button("▶ Read it now", variant="primary", scale=3, min_width=60, elem_id="igo")
                            i_stop = gr.Button("⏹ Stop", variant="stop", scale=1, min_width=60, elem_id="istop")
                        gr.HTML(INSTANT_PLAYER, elem_id="iplayerbox")
                        i_status = gr.Markdown(elem_id="istatus")
                        i_feed = gr.Textbox(visible="hidden", elem_id="ifeed")
                        i_run = gr.Textbox(visible="hidden", elem_id="irun")
                        gr.HTML("<div class='ivoicehead'>🎙️ Language, voice and speed</div>")
                        i_lang = gr.Radio(INSTANT_LANGS, value="auto", label="Language")
                        i_en, i_te, i_speed = voice_controls("auto", stacked=True)
            i_tab.select(warm_up, None, None, show_progress="hidden")
            i_text.change(instant_info, [i_text, i_lang], i_info, show_progress="hidden", trigger_mode="always_last")
            i_lang.change(instant_info, [i_text, i_lang], i_info, show_progress="hidden")
            i_in = [i_text, i_lang, i_en, i_te, i_speed]
            # Every start goes through instant_begin, which tells an older reading to finish (at its next piece) and
            # the new one starts at once ("multiple"; instant_read makes sure no reading is made twice). It only
            # updates the hidden feed;
            # the player on the page (INSTANT_JS) fetches and plays each piece as soon as it is ready.
            # The little js steps wake the page's sound up while the click is fresh (browsers want a click first).
            i_out = [i_feed, i_status]
            i_go.click(instant_begin, i_text, [i_run] + i_out, show_progress="hidden",
                       js="(t) => { window.AKB && AKB.unlock(); return t; }").success(
                instant_read, [i_run] + i_in, i_out, trigger_mode="multiple", concurrency_id="instant_read",
                show_progress="hidden")
            i_clip.click(clipboard_text, None, i_text, show_progress="hidden",
                         js="() => { window.AKB && AKB.unlock(); return []; }").success(
                instant_begin, i_text, [i_run] + i_out, show_progress="hidden").success(
                instant_read, [i_run] + i_in, i_out, trigger_mode="multiple", concurrency_id="instant_read",
                show_progress="hidden")
            i_feed.change(None, i_feed, None, js="(f) => { window.AKB && AKB.feed(f); return []; }")
            i_stop.click(instant_stop, None, i_out)
            i_clear.click(instant_stop, None, i_out).then(lambda: ("", "", ""), None, [i_text, i_info, i_status])
            i_book.click(instant_stop, None, i_out).then(
                instant_to_book, i_text, [s_text, s_original, s_clean_report, s_title, s_lang, tabs] + fresh_outs)

        # -------------------------------------------------------- many books
        with gr.Tab("📚 Many books", id="many"):
            page_head("Many books at once", "Each file becomes its <b>own audiobook</b>, one after another – "
                      "English and Telugu can be mixed.")
            with gr.Row(equal_height=False):
                with gr.Column(scale=3, min_width=420):
                    with gr.Group(elem_classes="step"):
                        step_head(1, "Add books", "EPUB, Kindle, FB2, PDF, Word, web pages, text and more – one file per book.")
                        m_files = gr.File(label="Drag book files here, or click to choose", file_count="multiple",
                                          file_types=BOOK_TYPES, type="filepath", height=190)
                with gr.Column(scale=2, min_width=340):
                    with gr.Group(elem_classes="step"):
                        step_head(2, "Language and voices")
                        m_lang = gr.Radio(LANG_CHOICES_AUTO, value="auto", label="Language of these books")
                        m_en, m_te, m_speed = voice_controls("auto", stacked=True)
                        with gr.Row():
                            m_sample_btn = gr.Button("🔊 English voice", size="sm", min_width=60)
                            m_sample_te = gr.Button("🔊 Telugu voice", size="sm", min_width=60)
                        m_sample = gr.Audio(label="Voice sample", type="numpy", autoplay=True, visible=False)
            m_add = gr.Button("➕ Add these books to the list", variant="primary", elem_classes="big-btn")
            with gr.Group(elem_classes="step"):
                step_head(3, "Your audiobook list", "Tap a row to choose it, then use the buttons under the list.")
                m_refresh, m_outs = queue_controls("audio")
            refreshers.append((m_refresh, m_outs))

            def add_books(files, lang, en, te, speed):
                if not files:
                    raise gr.Error("Please add at least one book file first.")
                for f in files:
                    E.add_job(f, "audio", lang=lang, voice_en=en, voice_te=te, speed=speed)
                gr.Info(f"Added {len(files)} book(s).")
                return (None,) + m_refresh()

            m_lang.change(lambda l: show_voices(l) * 2, m_lang, [m_en, m_te, m_sample_btn, m_sample_te], show_progress="hidden")
            m_sample_btn.click(lambda e, sp: gr.update(value=E.preview("en", e, sp), visible=True), [m_en, m_speed],
                               m_sample)
            m_sample_te.click(lambda t, sp: gr.update(value=E.preview("te", t, sp), visible=True), [m_te, m_speed],
                              m_sample)
            m_add.click(add_books, [m_files, m_lang, m_en, m_te, m_speed], [m_files] + m_outs, show_progress="hidden")

        # ------------------------------------------------------- auto folder
        with gr.Tab("📂 Auto folder", id="auto"):
            page_head("Auto folder – drop files in, get results out", "Copy PDFs, books or documents into the "
                      "<b>watched folder</b>; results appear by themselves and the originals move to its <b>Done</b> folder.")
            a_state = gr.Markdown(elem_classes="notecard")
            with gr.Row(equal_height=False):
                with gr.Column(scale=3, min_width=420):
                    with gr.Group(elem_classes="step"):
                        step_head(1, "Folders")
                        a_on = gr.Checkbox(value=S["watch_on"], label="✅ Watch the folder (checks every few seconds)")
                        a_bg = gr.Checkbox(value=S.get("bg_watch", False) and autosync.is_on(),
                                           label="🌙 Keep working when AK Book Works is closed (a tiny helper checks "
                                                 "the folder every 2 minutes)")
                        a_notify = gr.Checkbox(value=S.get("notify", True),
                                               label="🔔 Show a Mac notification when a book is ready")
                        a_in = folder_row("Watched folder (put files here)", S["watch_in"])
                        a_out = folder_row("Results folder", S["watch_out"])
                with gr.Column(scale=2, min_width=340):
                    with gr.Group(elem_classes="step"):
                        step_head(2, "What to make")
                        a_make = gr.CheckboxGroup(["Markdown (.md)", "Audiobook (MP3)"],
                                                  value=[("Markdown (.md)" if m.startswith("Markdown") else "Audiobook (MP3)")
                                                         for m in S["watch_make"]], label="What should it make?")
                        a_style = gr.Markdown(elem_classes="hint")
                        a_lang = gr.Radio(LANG_CHOICES_AUTO, value=S["watch_lang"], label="Audiobook language")
                        a_en, a_te, a_speed = voice_controls("auto", stacked=True)
            a_save = gr.Button("💾 Save and apply", variant="primary", elem_classes="big-btn")
            with gr.Group(elem_classes="step"):
                step_head("📋", "What's happened")
                a_log = gr.Markdown("\n\n".join(E.activity) or "_Nothing yet._", elem_id="actlog")
                a_refresh, a_outs = queue_controls("audio", source="watch")
            refreshers.append((a_refresh, a_outs))

            def watch_state():
                if not S["watch_on"]:
                    return "⏸ **Auto folder is off.** Tick *Watch the folder* and press **Save and apply** to turn it on."
                where = (f"Markdown goes to your books vault `{S['vault_dir']}` as small sections; other results to "
                         f"`{S['watch_out']}`." if S.get("md_layout") == "sections" else f"Results go to `{S['watch_out']}`.")
                bg = " · 🌙 Keeps working when the app is closed." if S.get("bg_watch") and autosync.is_on() else ""
                return f"👀 **Watching** `{S['watch_in']}`. {where}{bg}"

            def style_note():
                name = dict((v, k.split(" – ")[0]) for k, v in LAYOUTS).get(S.get("md_layout"), "")
                return f"Markdown style: **{name}** – change it on the *Books → Markdown* screen."

            def save_watch(on, bg, notify, fin, fout, make, lang, en, te, speed):
                if Path(fin).expanduser().resolve() == Path(fout).expanduser().resolve():
                    raise gr.Error("The watched folder and the results folder must be different folders.")
                if on and not make:
                    raise gr.Error("Choose at least one thing to make (Markdown or Audiobook).")
                save_settings(watch_on=on, watch_in=fin, watch_out=fout, watch_make=make, watch_lang=lang,
                              en_voice=en, te_voice=te, speed=speed, notify=bool(notify))
                if bool(bg) != (S.get("bg_watch", False) and autosync.is_on()):
                    ok = autosync.switch(bool(bg))
                    save_settings(bg_watch=bool(bg) and ok)
                    if bg and not ok:
                        gr.Warning("The Mac didn't let the helper start. Try again, or keep the app open instead.")
                    E.log("🌙 Helper " + ("on – the auto folder keeps working when the app is closed" if bg and ok else "off"))
                Path(S["watch_in"]).mkdir(parents=True, exist_ok=True)
                Path(S["watch_out"]).mkdir(parents=True, exist_ok=True)
                E.log("⚙️ Settings saved" + (" – watching now" if on else " – auto folder is off"))
                gr.Info("Saved.")
                return watch_state()

            a_lang.change(show_voices, a_lang, [a_en, a_te])
            a_save.click(save_watch, [a_on, a_bg, a_notify, a_in, a_out, a_make, a_lang, a_en, a_te, a_speed], a_state)
            demo.load(watch_state, None, a_state)
            demo.load(style_note, None, a_style)
            d_layout.change(lambda l: (save_settings(md_layout=l), style_note())[1], d_layout, a_style, show_progress="hidden")

        # ---------------------------------------------------------- my files
        with gr.Tab("🎧 My files", id="files") as f_tab:
            page_head("Everything you've made")
            with gr.Row(elem_classes="qbar foldersbar"):
                f_summary = gr.Markdown(elem_classes="qsel")
                f_open_v = gr.Button("📂 Study books", size="sm")
                f_open_a = gr.Button("📂 Audiobooks", size="sm")
                f_open_m = gr.Button("📂 Markdown", size="sm")
                f_open_w = gr.Button("📂 Auto-folder results", size="sm")
                f_refresh = gr.Button("🔄 Refresh", size="sm")
            with gr.Row(equal_height=False):
                with gr.Column(min_width=380):
                    with gr.Group(elem_classes="step"):
                        step_head("🎧", "Audiobooks & recordings")
                        f_audio_pick = gr.Dropdown(label="Choose one to play")
                        f_audio = gr.Audio(type="filepath", label="Play", visible=False)
                        f_show_a = gr.Button("📂 Show in Finder", size="sm", min_width=60)
                with gr.Column(min_width=380):
                    with gr.Group(elem_classes="step"):
                        step_head("📝", "Markdown files")
                        f_md_pick = gr.Dropdown(label="Choose one to read")
                        with gr.Row():
                            f_open_md = gr.Button("📝 Open", size="sm", min_width=60)
                            f_show_m = gr.Button("📂 Show in Finder", size="sm", min_width=60)
                            f_md_to_book = gr.Button("🎧 Make audiobook", size="sm", min_width=60)
            with gr.Group(elem_classes="step"):
                step_head("👀", "Markdown preview")
                f_md = gr.Markdown(elem_classes="mdpreview")
            with gr.Accordion("🗑️ Free up space – delete audiobooks you've copied to your phone", open=False):
                gr.Markdown("Tick the ones to delete from your Mac. Only your Audiobooks folder is listed.", elem_classes="hint")
                f_del_pick = gr.CheckboxGroup(label="Your audiobooks – newest first", elem_id="delpick")
                with gr.Row(elem_classes="qbar"):
                    f_del_all = gr.Button("☑️ Select all", size="sm", min_width=60)
                    f_del_none = gr.Button("✖️ Clear", size="sm", min_width=60)
                f_del_mode = gr.Radio(DEL_MODES, value="trash", show_label=False, elem_id="delmode")
                f_del_go = gr.Button("🗑️ Delete the ticked books…", variant="stop")
                with gr.Column(visible=False, elem_id="delconfirm") as f_del_confirm:
                    f_del_msg = gr.Markdown()
                    with gr.Row():
                        f_del_yes = gr.Button("Yes, delete them", variant="stop")
                        f_del_no = gr.Button("No, keep them", variant="secondary")
                f_del_note = gr.Markdown(elem_classes="notecard")
                f_del_state = gr.State({})
            my_files_outs = [f_audio_pick, f_md_pick, f_summary, f_del_pick, f_del_note]
            f_tab.select(refresh_my_files, None, my_files_outs)
            f_refresh.click(refresh_my_files, None, my_files_outs)
            hide_confirm = lambda: (gr.update(visible=False), {})  # noqa: E731
            f_del_pick.change(hide_confirm, None, [f_del_confirm, f_del_state], show_progress="hidden")
            f_del_mode.change(hide_confirm, None, [f_del_confirm, f_del_state], show_progress="hidden")
            f_del_all.click(del_select_all, None, f_del_pick)
            f_del_none.click(lambda: gr.update(value=[]), None, f_del_pick)
            f_del_go.click(del_ask, [f_del_pick, f_del_mode], [f_del_confirm, f_del_msg, f_del_state])
            f_del_no.click(lambda: (gr.update(visible=False), {}, "👍 Nothing was deleted."), None,
                           [f_del_confirm, f_del_state, f_del_note])
            f_del_yes.click(del_do, [f_del_state, f_audio_pick, f_md_pick],
                            [f_del_pick, f_del_note, f_del_confirm, f_del_state, f_audio_pick, f_md_pick, f_summary,
                             f_audio])
            f_audio_pick.change(lambda p: gr.update(value=p, visible=True) if p and Path(p).exists()
                                else gr.update(value=None, visible=False), f_audio_pick, f_audio)
            f_md_pick.change(lambda p: preview_md(Path(p).read_text(encoding="utf-8")[:200000]) if p and Path(p).exists() else "",
                             f_md_pick, f_md)
            f_show_a.click(reveal, f_audio_pick, None)
            f_open_a.click(lambda: open_in_finder(S["audio_dir"]))
            f_open_md.click(open_file, f_md_pick, None)
            f_show_m.click(reveal, f_md_pick, None)
            f_md_to_book.click(md_file_to_book, f_md_pick,
                               [s_text, s_original, s_clean_report, s_title, s_lang, tabs] + fresh_outs)
            f_open_m.click(lambda: open_in_finder(S["md_dir"]))
            f_open_v.click(lambda: open_in_finder(S["vault_dir"]))
            f_open_w.click(lambda: open_in_finder(S["watch_out"]))

        # ---------------------------------------------------------- settings
        with gr.Tab("⚙️ Settings", id="settings"):
            page_head("Settings", "Used everywhere in the app – press <b>Save settings</b> at the bottom "
                      "when you're done.")
            with gr.Group(elem_classes="step"):
                step_head("📁", "Where things are saved")
                g_audio = folder_row("Audiobooks", S["audio_dir"])
                g_md = folder_row("Markdown files", S["md_dir"])
                g_vault = folder_row("Study books – small sections (your books vault)", S["vault_dir"])
            with gr.Group(elem_classes="step"):
                step_head("🎧", "Audiobooks")
                g_quality = gr.Radio(QUALITY, value=int(S["bitrate"]), label="Sound quality")
                g_pause = gr.Slider(0, 2, value=float(S["pause"]), step=0.1, label="Pause between paragraphs (seconds)")
                g_chapters = gr.Checkbox(value=S["chapters"], label="Make a separate MP3 for each chapter "
                                         "(chapters are found from headings like “Chapter 3” or “# Title”)")
                g_format = gr.Radio([("MP3 – one numbered file per chapter (works everywhere)", "mp3"),
                                     ("M4B – one file with chapter markers", "m4b"),
                                     ("Both", "both")], value=S.get("audio_format", "mp3"),
                                    label="Audiobook format (both work in Smart AudioBook Player)")
                g_en, g_te, g_speed = voice_controls("auto")
                gr.Markdown("_These voices and speed are the starting choices on the other screens._")
            with gr.Group(elem_classes="step"):
                step_head("✨", "Clean-up")
                g_autoclean = gr.Checkbox(value=S.get("auto_clean", True),
                                          label="Clean books automatically (One book, Many books and Auto folder)")
                g_clean_audio = gr.CheckboxGroup(C.option_choices("audiobook"),
                                                 value=S.get("clean_audio") or C.DEFAULTS["audiobook"],
                                                 label="For audiobooks, remove")
                g_clean_study = gr.CheckboxGroup(C.option_choices("study"),
                                                 value=S.get("clean_study") or C.DEFAULTS["study"],
                                                 label="For study Markdown, tidy")
            with gr.Group(elem_classes="step"):
                step_head("🔍", "Reading PDFs and scans")
                g_scan = gr.Radio(list(SCAN_MODES), value=SCAN_LABEL[S["scan_mode"]], label="Scanning")
                g_pdf = gr.Radio(list(PDF_ENGINES), value=PDF_ENGINE_LABEL.get(S.get("pdf_engine", "standard")),
                                 label="PDF reader (for PDFs with text; scanned pages always use the scanner)")
                g_awake = gr.Checkbox(value=S["keep_awake"], label="Keep my Mac awake while it's working")
            with gr.Accordion("🔑 Hugging Face sign-in – for the Telugu scanner", open=False):
                gr.Markdown("The Telugu scanner (IndicOCR) is free but locked until you sign in once:\n"
                            "1. Open **[the IndicOCR page](https://huggingface.co/bodhan-ai/indic-ocr)** and sign in (or "
                            "make a free account). Read the terms, fill in the short form (for Company you can write *Personal*) – it goes to "
                            "the scanner's makers – and press **Agree and access repository**.\n"
                            "2. Open **[your Hugging Face keys](https://huggingface.co/settings/tokens/new?tokenType=read)**, "
                            "type any name (e.g. *AK Book Works*), press **Create token**, then **Copy**.\n"
                            "3. Paste it below and press **Sign in**. It's kept only on this Mac.")
                hf_status = gr.Markdown()
                with gr.Row(equal_height=True):
                    hf_token = gr.Textbox(label="Hugging Face key (starts with hf_)", type="password", scale=4)
                    hf_login = gr.Button("🔑 Sign in", variant="primary", scale=1)
                    hf_logout = gr.Button("Sign out", scale=1)
                gr.Markdown("4. Download the scanner (about 1.8 GB, only once). The app keeps working meanwhile.")
                scan_status = gr.Markdown()
                scan_get = gr.Button("⬇️ Download the Telugu scanner", variant="primary")
            with gr.Accordion("🎨 Dark mode and colours", open=False):
                g_mode = gr.Radio([("🌙 Dark", "dark"), ("☀️ Light", "light"), ("🖥 Same as my Mac", "system")],
                                  value=S.get("mode", "dark"), label="Dark or light")
                g_mode.change(set_mode, g_mode, None, show_progress="hidden", js="""(v) => {document.body.classList.toggle('dark',
                              v === 'dark' || (v === 'system' && matchMedia('(prefers-color-scheme: dark)').matches)); return v}""")
                g_look = gr.Radio([(f"New colours with every big update (this one: {look.for_version(B.VERSION)})", look.AUTO)] +
                                  [(n, n) for n in look.SETS], value=S.get("look", look.AUTO), label="Colours of this window")
                g_look.change(lambda v: (E.save_settings(look=v), colours())[1], g_look, look_css, show_progress="hidden")
            with gr.Accordion("🖼 Your logo", open=False):
                gr.Markdown("Add a picture (PNG, JPG or HEIC – a square one looks best). It's used at the top of this "
                            "window and as the app icon in your Dock, Launchpad and Applications.")
                with gr.Row():
                    g_logo = gr.Image(type="filepath", label="New logo", height=180, scale=2,
                                      sources=["upload", "clipboard"])
                    with gr.Column(scale=1):
                        g_logo_use = gr.Button("✅ Use this logo", variant="primary")
                        g_logo_reset = gr.Button("↩️ Back to the AK logo")
            g_save = gr.Button("💾 Save settings", variant="primary", elem_classes="big-btn", elem_id="savebar")

            def use_logo(path):
                if not path:
                    raise gr.Error("Add a picture first.")
                B.set_logo(path)
                gr.Info("Logo updated. The app icon may take a moment to refresh in the Dock.")
                return hero_html()

            def reset_logo():
                B.LOGO.unlink(missing_ok=True)
                B.make_default_logo()
                B.apply_icon_to_app()
                B.set_dock_icon()
                return hero_html()

            g_logo_use.click(use_logo, g_logo, hero)
            g_logo_reset.click(reset_logo, None, hero)

            def hf_state():
                try:
                    from huggingface_hub import whoami
                    return f"✅ **Signed in** as **{whoami().get('name', 'you')}**."
                except Exception:
                    return "🔒 **Not signed in yet.**"

            def scan_state():
                import vs_ocr_te
                if vs_models.SCAN["busy"]:
                    return (f"⏳ **Downloading the Telugu scanner… {vs_models.SCAN['percent']}%** "
                            "You can keep using the app meanwhile.")
                return ("✅ **The Telugu scanner is installed.**" if vs_ocr_te.available()
                        else "📥 **The Telugu scanner isn't downloaded yet.**")

            def scan_download():
                import vs_ocr_te
                if not vs_ocr_te.available():
                    vs_models.scanner_start()  # goes on by itself; pressing the button again just shows how far it is
                while vs_models.SCAN["busy"]:
                    yield scan_state(), gr.update(interactive=False)
                    time.sleep(1)
                problem = vs_models.SCAN["error"]
                yield (f"⚠️ **The scanner could not be downloaded.** {problem}" if problem else scan_state(),
                       gr.update(interactive=True))

            def hf_do_login(token):
                token = (token or "").strip()
                if not token.startswith("hf_"):
                    raise gr.Error("That doesn't look like a Hugging Face key – it should start with hf_.")
                from huggingface_hub import login
                try:
                    login(token=token, add_to_git_credential=False, skip_if_logged_in=False)
                except Exception as e:
                    raise gr.Error(f"Hugging Face didn't accept that key: {str(e)[:120]}")
                gr.Info("Signed in.")
                return "", hf_state()

            def hf_do_logout():
                from huggingface_hub import logout
                try:
                    logout()
                except Exception:
                    pass
                return hf_state()

            hf_login.click(hf_do_login, hf_token, [hf_token, hf_status])
            hf_logout.click(hf_do_logout, None, hf_status)
            demo.load(hf_state, None, hf_status)
            scan_get.click(scan_download, None, [scan_status, scan_get], concurrency_limit=1)
            demo.load(scan_state, None, scan_status)

            def folder_warning():
                bad = [Path(S[k]) for k in ("audio_dir", "md_dir") if not E.folder_ok(S[k])]
                if bad:
                    gr.Warning("The app can't use this folder: " + " and ".join(html.escape(str(b)) for b in bad) + ". If you "
                               "pressed <b>Don't Allow</b>, open the Mac's System Settings → Privacy &amp; Security → Files "
                               "&amp; Folders, switch it on for AK Book Works, then open the app again. Or choose another "
                               "folder in <b>Settings</b>.", duration=None)
            demo.load(folder_warning)

            def save_all(audio, md, vault, q, pause, chapters, fmt, en, te, speed, scan, awake, autoclean, c_audio, c_study, pdf):
                save_settings(audio_dir=audio, md_dir=md, vault_dir=vault, bitrate=int(q), pause=float(pause),
                              chapters=chapters, audio_format=fmt, en_voice=en, te_voice=te, speed=float(speed),
                              scan_mode=SCAN_MODES[scan], keep_awake=awake, auto_clean=autoclean, clean_audio=c_audio,
                              clean_study=c_study, pdf_engine=PDF_ENGINES.get(pdf, "standard"))
                gr.Info("Settings saved.")
                folder_warning()
                return chapters, scan, c_audio, S["md_dir"], S["vault_dir"]

            g_save.click(save_all, [g_audio, g_md, g_vault, g_quality, g_pause, g_chapters, g_format, g_en, g_te, g_speed,
                                    g_scan, g_awake, g_autoclean, g_clean_audio, g_clean_study, g_pdf],
                         [s_chapters, d_scan, s_clean_opts, d_dir, d_vault])
            d_go_event.then(lambda: (S["md_dir"], S["vault_dir"]), None, [g_md, g_vault], show_progress="hidden")

        # -------------------------------------------------------------- help
        with gr.Tab("❓ Help", id="help"):
            page_head("Quick answers")
            gr.HTML('<div class="helpgrid">' + "".join(
                f'<div class="helpcard"><h4><span>{icon}</span>{title}</h4><p>{body}</p></div>'
                for icon, title, body in HELP) + "</div>", padding=False)

    with gr.Row(elem_id="footer"):
        quit_btn = gr.Button("⏻ Quit AK Book Works", size="sm")
    quit_note = gr.Markdown()
    quit_btn.click(quit_app, None, quit_note)
    with gr.Accordion(f"{B.APP_NAME} · version {B.VERSION} · what's new", open=False):
        gr.Markdown((B.APP_DIR / "CHANGELOG.md").read_text(encoding="utf-8"))
    demo.load(hero_html, None, hero)

    def status_go():
        """The status button jumps to whatever is being made (or to My files when nothing is)."""
        active = _active()
        target = ("one" if _single["busy"] else "many" if "audio" in active else "md" if "markdown" in active
                  else "files")
        files = refresh_my_files() if target == "files" else (gr.update(),) * 5
        return (gr.Tabs(selected=target),) + tuple(files)

    status_btn.click(status_go, None, [tabs] + my_files_outs)
    demo.load(status_text, None, status_btn)

    def current_settings():
        make = [("Markdown (.md)" if m.startswith("Markdown") else "Audiobook (MP3)") for m in S["watch_make"]]
        scan = SCAN_LABEL[S["scan_mode"]]
        return [S["watch_on"], S["watch_in"], S["watch_out"], make, S["watch_lang"], S["en_voice"], S["te_voice"],
                S["speed"], S["audio_dir"], S["md_dir"], int(S["bitrate"]), float(S["pause"]), S["chapters"],
                S["en_voice"], S["te_voice"], S["speed"], scan, S["keep_awake"], S["chapters"], scan, S["md_dir"],
                S["en_voice"], S["te_voice"], S["speed"], S["en_voice"], S["te_voice"], S["speed"],
                S.get("audio_format", "mp3"), S.get("auto_clean", True),
                S.get("clean_audio") or C.DEFAULTS["audiobook"], S.get("clean_study") or C.DEFAULTS["study"],
                S.get("clean_audio") or C.DEFAULTS["audiobook"], S.get("md_clean", True), S.get("md_layout", "sections"),
                int(S.get("md_max_words") or 0), PDF_ENGINE_LABEL.get(S.get("pdf_engine", "standard")),
                S["vault_dir"], S["vault_dir"], S.get("md_section_auto", True), int(S.get("md_section_words") or 1500), S.get("bg_watch", False) and autosync.is_on(),
                S.get("notify", True)]

    demo.load(current_settings, None,
              [a_on, a_in, a_out, a_make, a_lang, a_en, a_te, a_speed, g_audio, g_md, g_quality, g_pause, g_chapters,
               g_en, g_te, g_speed, g_scan, g_awake, s_chapters, d_scan, d_dir,
               s_en, s_te, s_speed, m_en, m_te, m_speed,
               g_format, g_autoclean, g_clean_audio, g_clean_study,
               s_clean_opts, d_clean, d_layout, d_maxwords, g_pdf, g_vault, d_vault, d_secauto, d_secwords, a_bg,
               a_notify])

    timer = gr.Timer(3)
    all_outs = [o for _, outs in refreshers for o in outs] + [a_log, status_btn, s_stop]

    def tick():
        vals = []
        for fn, _ in refreshers:
            r = fn()
            vals.extend(r if isinstance(r, tuple) else [r])
        vals.append("\n\n".join(E.activity) or "_Nothing yet._")
        vals.append(status_text())
        vals.append(gr.update(visible=_single["busy"]))
        return vals

    timer.tick(tick, None, all_outs, show_progress="hidden")


KEY = secrets.token_urlsafe(24)  # new every time the app starts; only the app's own window is given it


class LocalOnly:
    """Only this app's own window may use the app.

    The window opens /?key=… once and gets a cookie; requests without it are refused, so other people's accounts on
    this Mac and other programs can't read files or press buttons through the app. Requests must also be addressed to
    this Mac and come from the app's own page, so a web page open in a browser can't send it commands either."""

    def __init__(self, app):
        self.app = app

    @staticmethod
    async def _answer(scope, send, status, text, headers=()):
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", b"text/plain; charset=utf-8"), (b"cache-control", b"no-store"),
                                *headers]})
        await send({"type": "http.response.body", "body": text.encode()})

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        h = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        host, origin = h.get("host", ""), h.get("origin")
        if (host.rsplit(":", 1)[0] not in ("127.0.0.1", "localhost")
                or (origin is not None and origin != f"http://{host}")
                or h.get("sec-fetch-site") in ("cross-site", "same-site")):
            await self._answer(scope, send, 403, "AK Book Works only answers its own window.")
            return
        port = host.rsplit(":", 1)[-1]
        cookies = [c.strip().partition("=") for c in h.get("cookie", "").split(";")]
        if any(n == f"akbw{port}" and secrets.compare_digest(v.encode(), KEY.encode()) for n, _, v in cookies):
            await self.app(scope, receive, send)
            return
        path, query = scope.get("path", ""), parse_qs(scope.get("query_string", b"").decode("latin-1"))
        if path == "/" and secrets.compare_digest(query.get("key", [""])[0].encode(), KEY.encode()):
            cookie = f"akbw{port}={KEY}; Path=/; HttpOnly; SameSite=Strict"
            mode = S.get("mode")   # dark or light; anything else follows the Mac
            place = f"/?__theme={mode}" if mode in ("dark", "light") else "/"
            await self._answer(scope, send, 303, "", [(b"location", place.encode()), (b"set-cookie", cookie.encode())])
            return
        if path == "/gradio_api/startup-events":  # Gradio checks this by itself while starting
            await self.app(scope, receive, send)
            return
        await self._answer(scope, send, 401, "Please open AK Book Works from your Applications folder.")


def window_url(port):
    return f"http://127.0.0.1:{port}/?key={KEY}"


def launch(port=7860, browser=False, block=True):
    """Start the app's local server. Used by the Mac app window (desktop.py) and for testing in a browser."""
    from starlette.middleware import Middleware
    instant_clean()  # sound left over from a crash or a forced quit
    INSTANT_DIR.mkdir(parents=True, exist_ok=True)
    for d in (S["audio_dir"], S["md_dir"], S["watch_out"]):
        E.folder_ok(d)
    if block:
        print("Open this address:", window_url(port), flush=True)
    if browser:
        import webbrowser
        threading.Timer(4, webbrowser.open, [window_url(port)]).start()
    return demo.queue(default_concurrency_limit=4).launch(
        app_kwargs={"middleware": [Middleware(LocalOnly)]},
        server_name="127.0.0.1", server_port=port, prevent_thread_lock=not block,
        allowed_paths=[*(S[k] for k in E.FOLDER_KEYS), str(INSTANT_DIR)],
        inbrowser=False, theme=THEME, css=look.css(look.chosen(B.VERSION, S.get("look")), B.VERSION) + CSS, head=INSTANT_JS, footer_links=[], show_error=True, quiet=True,
    )


if __name__ == "__main__":
    launch(port=int(os.environ.get("AKB_PORT", 7860)), browser="--no-browser" not in sys.argv)
