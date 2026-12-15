"""Audiobook packaging for Smart AudioBook Player (and any audiobook app).

Layout:  <audiobook folder>/<Book Title>/cover.jpg + 01 - Chapter.mp3, 02 - …  (and/or <Book Title>.m4b)
Tags:    title = chapter, album = book, artist/album artist = author, genre = Audiobook,
         track = n/total, composer = narrator voice, embedded cover.
"""
import io
import subprocess
import tempfile
from pathlib import Path

COVER_PX = 1000


def _ffmpeg():
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def make_cover(title, author="", picture=None):
    """-> JPEG bytes. Uses the book's own picture when there is one, otherwise draws a cover
    (with proper Telugu text shaping)."""
    from PIL import Image
    if picture is not None:
        im = picture.convert("RGB")
        im.thumbnail((COVER_PX, COVER_PX * 1.5))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=88)
        return buf.getvalue()
    import pymupdf
    from PIL import ImageDraw
    import html
    bg = Image.new("RGB", (COVER_PX, COVER_PX))
    d = ImageDraw.Draw(bg)
    top, bot = (24, 28, 78), (62, 44, 140)
    for y in range(COVER_PX):
        t = y / COVER_PX
        d.line([(0, y), (COVER_PX, y)], fill=tuple(int(top[c] + (bot[c] - top[c]) * t) for c in range(3)))
    d.rectangle([60, 60, COVER_PX - 60, COVER_PX - 60], outline=(236, 178, 74), width=6)
    buf = io.BytesIO()
    bg.save(buf, "PNG")
    doc = pymupdf.open()
    page = doc.new_page(width=COVER_PX, height=COVER_PX)
    page.insert_image(page.rect, stream=buf.getvalue())
    size = 84 if len(title) < 30 else 64 if len(title) < 60 else 48
    body = (f"<p class='t'>{html.escape(title)}</p>" + (f"<p class='a'>{html.escape(author)}</p>" if author else "")
            + "<p class='b'>AK Book Works</p>")
    css = (f".t {{font-family: sans-serif; font-size: {size}px; font-weight: bold; color: white; text-align: center;"
           f" line-height: 1.25; margin-top: 230px}} .a {{font-family: sans-serif; font-size: 44px; color: #ecb24a;"
           f" text-align: center; margin-top: 40px}} .b {{font-family: sans-serif; font-size: 26px; color: #b8b4e8;"
           f" text-align: center; margin-top: 90px}}"
           " * {font-family: 'Kohinoor Telugu', 'Telugu Sangam MN', 'Helvetica Neue', sans-serif}")
    page.insert_htmlbox(pymupdf.Rect(110, 100, COVER_PX - 110, COVER_PX - 100), body, css=css)
    pix = page.get_pixmap(dpi=72)
    return pix.tobytes("jpeg", jpg_quality=88)


def tag_mp3(path, chapter, book, author, track, total, narrator, cover_jpg, lang):
    from mutagen.id3 import APIC, COMM, ID3, TALB, TCOM, TCON, TIT2, TLAN, TPE1, TPE2, TRCK
    from mutagen.mp3 import MP3
    audio = MP3(str(path))
    if audio.tags is None:
        audio.add_tags()
    t = audio.tags
    t.add(TIT2(encoding=3, text=chapter))
    t.add(TALB(encoding=3, text=book))
    if author:
        t.add(TPE1(encoding=3, text=author))
        t.add(TPE2(encoding=3, text=author))
    t.add(TRCK(encoding=3, text=f"{track}/{total}"))
    t.add(TCON(encoding=3, text="Audiobook"))
    t.add(TCOM(encoding=3, text=narrator))
    t.add(TLAN(encoding=3, text="tel" if lang == "te" else "eng"))
    t.add(COMM(encoding=3, lang="eng", desc="", text=f"Narrated by {narrator} – made with AK Book Works"))
    if cover_jpg:
        t.add(APIC(encoding=3, mime="image/jpeg", type=3, desc="Cover", data=cover_jpg))
    audio.save(v2_version=3)


def make_m4b(mp3s, chapter_titles, book, author, narrator, cover_jpg, out_path, bitrate=64):
    """Join the chapter MP3s into one M4B with named chapters (shown by Smart AudioBook Player)."""
    from mutagen.mp3 import MP3
    from mutagen.mp4 import MP4, MP4Cover, MP4FreeForm
    ff = _ffmpeg()
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        lst = tmp / "list.txt"
        lst.write_text("".join(f"file '{str(Path(p).resolve()).replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'\n" for p in mp3s),
                       encoding="utf-8")
        meta = [";FFMETADATA1", f"title={book}", f"album={book}", f"artist={author}", f"album_artist={author}",
                "genre=Audiobook", f"composer={narrator}"]
        pos = 0
        esc = lambda s: s.replace("\\", "\\\\").replace("=", "\\=").replace(";", "\\;").replace("#", "\\#").replace("\n", " ")
        for p, title in zip(mp3s, chapter_titles):
            dur = int(MP3(str(p)).info.length * 1000)
            meta += ["[CHAPTER]", "TIMEBASE=1/1000", f"START={pos}", f"END={pos + dur}", f"title={esc(title)}"]
            pos += dur
        (tmp / "meta.txt").write_text("\n".join(meta) + "\n", encoding="utf-8")
        tmp_out = tmp / "book.m4b"
        cmd = [ff, "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-i", str(tmp / "meta.txt"),
               "-map", "0:a", "-map_metadata", "1", "-map_chapters", "1", "-c:a", "aac", "-b:a", f"{max(48, bitrate)}k",
               "-movflags", "+faststart", "-f", "ipod", str(tmp_out)]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError("couldn't make the M4B: " + r.stderr.strip()[-300:])
        a = MP4(str(tmp_out))
        if a.tags is None:
            a.add_tags()
        a.tags["\xa9nam"] = [book]
        a.tags["\xa9alb"] = [book]
        if author:
            a.tags["\xa9ART"] = [author]
            a.tags["aART"] = [author]
        a.tags["\xa9gen"] = ["Audiobook"]
        a.tags["\xa9wrt"] = [narrator]
        a.tags["stik"] = [2]  # "audiobook" media kind
        a.tags["----:com.apple.iTunes:NARRATOR"] = [MP4FreeForm(narrator.encode("utf-8"))]
        if cover_jpg:
            a.tags["covr"] = [MP4Cover(cover_jpg, imageformat=MP4Cover.FORMAT_JPEG)]
        a.save()
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        import shutil
        shutil.move(str(tmp_out), str(out_path))
    return out_path
