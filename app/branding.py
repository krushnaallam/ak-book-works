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


def make_default_logo():
    """The AK Book Works logo: an open book with sound waves rising from it, under an 'AK' monogram."""
    import math
    from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont
    S2 = 2048  # draw big, shrink at the end for smooth edges
    k = S2 / 1024

    def P(x, y):
        return (x * k, y * k)

    # background: diagonal indigo -> violet with a soft glow
    grad = Image.new("RGB", (S2, S2))
    gd = ImageDraw.Draw(grad)
    top, bot = (24, 28, 78), (62, 44, 140)
    for i in range(S2 * 2):
        t = min(i / (S2 * 2), 1)
        col = tuple(int(top[c] + (bot[c] - top[c]) * t) for c in range(3))
        gd.line([(i, 0), (0, i)], fill=col, width=2)
    glow = Image.new("L", (S2, S2), 0)
    ImageDraw.Draw(glow).ellipse([*P(120, 40), *P(900, 700)], fill=70)
    glow = glow.filter(ImageFilter.GaussianBlur(160 * k))
    grad = Image.composite(Image.new("RGB", (S2, S2), (120, 110, 230)), grad, glow)

    mask = Image.new("L", (S2, S2), 0)  # macOS-style rounded square with margin
    ImageDraw.Draw(mask).rounded_rectangle([*P(100, 100), *P(924, 924)], radius=185 * k, fill=255)
    img = Image.new("RGBA", (S2, S2), (0, 0, 0, 0))
    img.paste(grad, (0, 0), mask)

    # soft drop shadow behind the tile
    shadow = Image.new("RGBA", (S2, S2), (0, 0, 0, 0))
    sm = mask.filter(ImageFilter.GaussianBlur(28 * k))
    shadow.paste((0, 0, 0, 110), (0, int(14 * k)), sm)
    img = Image.alpha_composite(shadow, img)
    d = ImageDraw.Draw(img)

    gold_hi, gold_lo = (255, 214, 120), (232, 150, 52)

    def gold_fill(poly):
        layer = Image.new("RGBA", (S2, S2), (0, 0, 0, 0))
        m = Image.new("L", (S2, S2), 0)
        ImageDraw.Draw(m).polygon(poly, fill=255)
        g = Image.new("RGBA", (S2, S2))
        gdraw = ImageDraw.Draw(g)
        y0, y1 = min(p[1] for p in poly), max(p[1] for p in poly)
        for y in range(int(y0), int(y1) + 1):
            t = (y - y0) / max(y1 - y0, 1)
            gdraw.line([(0, y), (S2, y)], fill=tuple(int(gold_hi[c] + (gold_lo[c] - gold_hi[c]) * t) for c in range(3)) + (255,))
        layer.paste(g, (0, 0), m)
        return layer

    def curve(p0, p1, p2, n=40):  # quadratic bezier
        return [((1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * p1[0] + t * t * p2[0],
                 (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * p1[1] + t * t * p2[1]) for t in (i / n for i in range(n + 1))]

    # open book: two pages that curve up from the spine
    spine_top, spine_bot = P(512, 690), P(512, 790)
    left = curve(spine_top, P(400, 630), P(262, 660)) + [P(262, 760)] + curve(P(262, 760), P(400, 730), spine_bot)[1:]
    right = curve(spine_top, P(624, 630), P(762, 660)) + [P(762, 760)] + curve(P(762, 760), P(624, 730), spine_bot)[1:]
    img = Image.alpha_composite(img, gold_fill(left))
    img = Image.alpha_composite(img, gold_fill(right))
    d = ImageDraw.Draw(img)
    d.line([spine_top, spine_bot], fill=(40, 34, 100, 255), width=int(10 * k))
    for off in (28, 52):  # page lines
        d.line(curve(P(500, 690 + off), P(400, 630 + off), P(285, 655 + off)), fill=(205, 125, 40, 200), width=int(5 * k))
        d.line(curve(P(524, 690 + off), P(624, 630 + off), P(739, 655 + off)), fill=(205, 125, 40, 200), width=int(5 * k))

    # sound waves rising from the book
    cx, cy = P(512, 640)
    for r, alpha in ((70, 255), (125, 200), (180, 140)):
        rr = r * k
        d.arc([cx - rr, cy - rr, cx + rr, cy + rr], start=215, end=325, fill=(255, 226, 150, alpha), width=int(16 * k))

    # AK monogram
    try:
        font = ImageFont.truetype("/System/Library/Fonts/SFNSRounded.ttf", int(250 * k))
        font.set_variation_by_name("Heavy")
    except Exception:
        try:
            font = ImageFont.truetype("/System/Library/Fonts/Avenir Next.ttc", int(250 * k), index=8)
        except Exception:
            font = ImageFont.load_default()
    txt = Image.new("RGBA", (S2, S2), (0, 0, 0, 0))
    ImageDraw.Draw(txt).text(P(512, 330), "AK", font=font, fill=(255, 255, 255, 255), anchor="mm")
    sh = Image.new("RGBA", (S2, S2), (0, 0, 0, 0))
    ImageDraw.Draw(sh).text(P(512, 338), "AK", font=font, fill=(10, 8, 40, 120), anchor="mm")
    img = Image.alpha_composite(img, sh.filter(ImageFilter.GaussianBlur(10 * k)))
    img = Image.alpha_composite(img, txt)

    img.resize((1024, 1024), Image.LANCZOS).save(LOGO)


def logo_path():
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
    apply_icon_to_app()
    set_dock_icon()
