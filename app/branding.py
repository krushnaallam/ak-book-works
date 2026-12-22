"""Name, version and logo for AK Book Works. Change the logo with set_logo(path)."""
import base64
import io
import shutil
import subprocess
import tempfile
from pathlib import Path

APP_NAME = "AK Book Works"
APP_DIR = Path(__file__).resolve().parent
ROOT = APP_DIR.parent
VERSION = (APP_DIR / "VERSION").read_text(encoding="utf-8").strip()
BRAND = ROOT / "branding"
BRAND.mkdir(exist_ok=True)
LOGO = BRAND / "logo.png"
ICNS = BRAND / "AppIcon.icns"
_WHERE = ROOT / "installed_app.txt"  # written by install.sh
INSTALLED_APP = Path(_WHERE.read_text(encoding="utf-8").strip() if _WHERE.exists() else f"/Applications/{APP_NAME}.app")


LOGO_STYLE = "built-in 2"   # change this when the built-in logo is redrawn, so older copies of it are replaced
_MARK = BRAND / "logo-style.txt"   # "built-in N", or "custom" once a person picks their own picture
# 8×8 thumbnail of the built-in logo used up to 1.6 (to tell it apart from a person's own picture)
_OLD_BUILT_IN = bytes.fromhex(
    "00000000262659142a26663c2d296c3d2d296c3d2e2a6e3c262666140000000017175116292768ea302d74ff39357fff3a3581ff393380ff"
    "332b7aea22225c1623235b402e2b71ff474487ffb7b5d0ffbfbdd5ff514a92ff382f81ff2f276d4123235e412f2c74ff484389ff625c94f1"
    "645c96f14e4692ff393084ff2e267042231f5e412e2972ff36307bfd574d86f7594d88f73c3286fd392e83ff2e267042231f5a412d2770ff"
    "c19361fcbc8e5ffbbc8e60fbc39564fc382b82ff2e2270421d13441a2b246dec2f2775ff372c78ff392d7bff362a80ff362880ed251c551b"
    "000000001911441e221b5a49251f5d4a291f604a291f614922194c1e00000000")


def _is_old_built_in(path):
    from PIL import Image
    try:
        thumb = Image.open(path).convert("RGBA").resize((8, 8), Image.BOX).tobytes()
    except Exception:
        return False
    return sum(abs(a - b) for a, b in zip(thumb, _OLD_BUILT_IN)) / len(_OLD_BUILT_IN) < 6


def make_default_logo(out=None):
    """The AK Book Works logo: an open book with a sound wave rising from it, under an 'AK' monogram."""
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
    S2 = 2048  # draw big, shrink at the end for smooth edges
    k = S2 / 1024

    def P(x, y):
        return (x * k, y * k)

    def mix(a, b, t):
        return tuple(int(a[c] + (b[c] - a[c]) * t) for c in range(len(a)))

    def vgrad(top, bottom, y0=0, y1=1024):  # vertical gradient over the whole canvas
        g = Image.new("RGBA", (S2, S2))
        gd = ImageDraw.Draw(g)
        for y in range(S2):
            t = min(max((y / k - y0) / max(y1 - y0, 1), 0), 1)
            gd.line([(0, y), (S2, y)], fill=mix(top, bottom, t))
        return g

    def hgrad(left, right, x0, x1):
        g = Image.new("RGBA", (S2, S2))
        gd = ImageDraw.Draw(g)
        for x in range(S2):
            t = min(max((x / k - x0) / max(x1 - x0, 1), 0), 1)
            gd.line([(x, 0), (x, S2)], fill=mix(left, right, t))
        return g

    def glow(box, color, alpha, blur):
        m = Image.new("L", (S2, S2), 0)
        ImageDraw.Draw(m).ellipse([*P(*box[:2]), *P(*box[2:])], fill=alpha)
        layer = Image.new("RGBA", (S2, S2), color + (0,))
        layer.putalpha(m.filter(ImageFilter.GaussianBlur(blur * k)))
        return layer

    def shape(draw_fn):
        m = Image.new("L", (S2, S2), 0)
        draw_fn(ImageDraw.Draw(m))
        return m

    def paint(img, fill, m):
        layer = Image.new("RGBA", (S2, S2), (0, 0, 0, 0))
        layer.paste(fill, (0, 0), m)
        return Image.alpha_composite(img, layer)

    def curve(p0, p1, p2, n=48):  # quadratic bezier, in 1024 units
        pts = []
        for i in range(n + 1):
            t = i / n
            pts.append(P((1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * p1[0] + t * t * p2[0],
                         (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * p1[1] + t * t * p2[1]))
        return pts

    # ---- the tile: deep indigo to violet, a cool glow at the top and warm light behind the book
    tile = shape(lambda d: d.rounded_rectangle([*P(100, 100), *P(924, 924)], radius=186 * k, fill=255))
    bg = Image.new("RGBA", (S2, S2))
    bd = ImageDraw.Draw(bg)
    a, b = (16, 19, 62), (80, 46, 186)
    for i in range(S2 * 2):
        bd.line([(i, 0), (0, i)], fill=mix(a, b, min(i / (S2 * 2), 1)) + (255,), width=2)
    bg = Image.alpha_composite(bg, glow((40, 0, 700, 500), (112, 104, 255), 70, 150))
    bg = Image.alpha_composite(bg, glow((330, 400, 694, 700), (255, 190, 90), 60, 90))
    bg = Image.alpha_composite(bg, vgrad((255, 255, 255, 20), (255, 255, 255, 0), 100, 460))  # soft light on top
    img = Image.new("RGBA", (S2, S2), (0, 0, 0, 0))
    img.paste(bg, (0, 0), tile)
    shadow = Image.new("RGBA", (S2, S2), (0, 0, 0, 0))
    shadow.paste((8, 6, 40, 120), (0, int(16 * k)), tile.filter(ImageFilter.GaussianBlur(30 * k)))
    img = Image.alpha_composite(shadow, img)
    rim = shape(lambda d: d.rounded_rectangle([*P(102, 102), *P(922, 922)], radius=184 * k, outline=255,
                                              width=int(3 * k)))
    img = paint(img, (255, 255, 255, 46), rim)

    # ---- the open book: a gold cover, a few page edges, then two cream pages curving up from the spine
    def page(side, dy=0, grow=0):
        sx = 1 if side == "r" else -1
        top = curve((512, 676 + dy), (512 + sx * 110, 622 + dy), (512 + sx * (262 + grow), 640 + dy))
        bot = curve((512 + sx * (262 + grow), 746 + dy + grow * .4), (512 + sx * 110, 728 + dy), (512, 782 + dy))
        return top + bot

    img = Image.alpha_composite(img, glow((250, 770, 774, 846), (8, 6, 34), 130, 16))  # the book's shadow
    cover = shape(lambda d: (d.polygon(page("l", 30, 16), fill=255), d.polygon(page("r", 30, 16), fill=255)))
    img = paint(img, vgrad((231, 146, 48, 255), (184, 98, 26, 255), 650, 830), cover)
    for dy, tone in ((20, (238, 214, 168, 255)), (10, (248, 232, 198, 255))):  # page edges
        edge = shape(lambda d, dy=dy: (d.polygon(page("l", dy, 4), fill=255), d.polygon(page("r", dy, 4), fill=255)))
        img = paint(img, tone, edge)
    for side in ("l", "r"):
        m = shape(lambda d, side=side: d.polygon(page(side), fill=255))
        light, dark = (255, 251, 240, 255), (226, 212, 186, 255)
        img = paint(img, hgrad(light, dark, 250, 512) if side == "l" else hgrad(dark, light, 512, 774), m)
    d = ImageDraw.Draw(img)
    for off in (34, 62):  # faint lines of text on the pages
        for sx in (-1, 1):
            d.line(curve((512 + sx * 26, 676 + off - 6), (512 + sx * 110, 624 + off), (512 + sx * 232, 640 + off)),
                   fill=(196, 170, 128, 150), width=int(5 * k))
    d.line([P(512, 676), P(512, 782)], fill=(150, 104, 52, 255), width=int(6 * k))  # spine

    # ---- the sound wave: rounded bars rising from the book, gold at the foot, almost white at the top
    heights = (70, 150, 108, 228, 168, 122, 64)
    base, w, pitch = 610, 32, 52
    bars = shape(lambda d: [d.rounded_rectangle([*P(512 + (i - 3) * pitch - w / 2, base - h),
                                                 *P(512 + (i - 3) * pitch + w / 2, base)], radius=w / 2 * k, fill=255)
                            for i, h in enumerate(heights)])
    halo = Image.new("RGBA", (S2, S2), (255, 196, 96, 0))
    halo.putalpha(bars.filter(ImageFilter.GaussianBlur(22 * k)).point(lambda v: int(v * .55)))
    img = Image.alpha_composite(img, halo)
    img = paint(img, vgrad((255, 246, 222, 255), (245, 170, 62, 255), base - 230, base), bars)

    # ---- the AK monogram
    try:
        font = ImageFont.truetype("/System/Library/Fonts/SFNSRounded.ttf", int(196 * k))
        font.set_variation_by_name("Heavy")
    except Exception:
        try:
            font = ImageFont.truetype("/System/Library/Fonts/Avenir Next.ttc", int(196 * k), index=8)
        except Exception:
            font = ImageFont.load_default()
    for dy, fill, blur in ((10, (6, 4, 36, 130), 12), (0, (255, 255, 255, 255), 0)):
        t = Image.new("RGBA", (S2, S2), (0, 0, 0, 0))
        ImageDraw.Draw(t).text(P(512, 262 + dy), "AK", font=font, fill=fill, anchor="mm")
        img = Image.alpha_composite(img, t.filter(ImageFilter.GaussianBlur(blur * k)) if blur else t)

    img.resize((1024, 1024), Image.LANCZOS).save(out or LOGO)
    if out is None:
        _MARK.write_text(LOGO_STYLE, encoding="utf-8")


def logo_path():
    mark = _MARK.read_text(encoding="utf-8").strip() if _MARK.exists() else ""
    if LOGO.exists() and mark not in (LOGO_STYLE, "custom"):
        if mark or _is_old_built_in(LOGO):
            LOGO.unlink()  # an older built-in logo: draw the new one
        else:
            _MARK.write_text("custom", encoding="utf-8")  # a picture the person chose: keep it
    if not LOGO.exists():
        make_default_logo()
    return LOGO


def logo_data_uri(size=96):
    from PIL import Image
    im = Image.open(logo_path()).convert("RGBA")
    im.thumbnail((size * 2, size * 2))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def build_icns():
    """Turn the logo into a macOS .icns app icon."""
    from PIL import Image
    src = Image.open(logo_path()).convert("RGBA")
    side = max(src.size)  # pad to a square so nothing is cut off
    square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    square.paste(src, ((side - src.width) // 2, (side - src.height) // 2))
    with tempfile.TemporaryDirectory() as tmp:
        iconset = Path(tmp) / "AppIcon.iconset"
        iconset.mkdir()
        for px in (16, 32, 128, 256, 512):
            square.resize((px, px), Image.LANCZOS).save(iconset / f"icon_{px}x{px}.png")
            square.resize((px * 2, px * 2), Image.LANCZOS).save(iconset / f"icon_{px}x{px}@2x.png")
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(ICNS)], check=True)
    return ICNS


def apply_icon_to_app(app_path=INSTALLED_APP):
    """Put the current icon on the installed app (Finder, Dock and Launchpad)."""
    build_icns()
    if not app_path.exists():
        return False
    res = app_path / "Contents" / "Resources"
    if res.exists():
        try:
            shutil.copy(ICNS, res / "AppIcon.icns")
        except Exception:
            pass
    try:
        from AppKit import NSImage, NSWorkspace
        NSWorkspace.sharedWorkspace().setIcon_forFile_options_(NSImage.alloc().initWithContentsOfFile_(str(ICNS)),
                                                               str(app_path), 0)
    except Exception:
        pass
    subprocess.run(["touch", str(app_path)])
    return True


def set_dock_icon():
    try:
        from AppKit import NSApplication, NSImage
        NSApplication.sharedApplication().setApplicationIconImage_(
            NSImage.alloc().initWithContentsOfFile_(str(logo_path())))
    except Exception:
        pass


def set_logo(image_file):
    """Use a new picture as the logo everywhere."""
    from PIL import Image
    try:
        import pillow_heif
        pillow_heif.register_heif_opener()
    except Exception:
        pass
    im = Image.open(image_file).convert("RGBA")
    im.thumbnail((1024, 1024))
    im.save(LOGO)
    _MARK.write_text("custom", encoding="utf-8")
    apply_icon_to_app()
    set_dock_icon()
