"""The app's colours. Every big update (2.0, 2.1, 2.2 …) brings the next set by itself; Settings can pin one you like."""
import colorsys

# name: (dark ink, main colour, bright colour, accent, page in light mode, page in dark mode, card in dark mode)
SETS = {
    "Red and bronze": ("#4a1a1e", "#96303a", "#b0744a", "#c59a66", "#f8f5f2", "#161211", "#211b19"),
    "Peacock": ("#073b3a", "#0f766e", "#14a394", "#f2a33c", "#f5f8f7", "#0c1414", "#142020"),
    "Ocean": ("#0b2a4a", "#1d5fa8", "#2f86d9", "#f0b13e", "#f5f8fb", "#0b1118", "#131c27"),
    "Forest": ("#1c3a20", "#3b7a3f", "#5aa356", "#e0a030", "#f6f9f5", "#0e140f", "#172019"),
    "Terracotta": ("#4a1d12", "#b4472a", "#dd6b45", "#2f8f83", "#faf7f4", "#17100d", "#241915"),
    "Rosewood": ("#47152b", "#a3335f", "#cf5485", "#e3a53f", "#fbf6f8", "#160d11", "#23161b"),
    "Violet": ("#14174a", "#4338b8", "#7048e8", "#f2b24c", "#f7f6fc", "#0c0e20", "#171a32"),   # the look of 1.x
}
AUTO = "auto"
ACCENTS = ("#5aa9e6", "#ef7d5b", "#9bbf4d", "#c98be0")   # small updates (2.0.1, 2.0.2 …) keep the colours, with another accent


def for_version(version):
    """2.0 -> the first set, 2.1 -> the second … Small fixes (2.0.1) keep the set."""
    major, minor = (int(x) for x in (version.split(".") + ["0"])[:2])
    return list(SETS)[max(0, (major - 2) * 10 + minor) % len(SETS)]


def chosen(version, setting=AUTO):
    return setting if setting in SETS else for_version(version)


def rgb(color):
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


def _mix(a, b, t):
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(rgb(a), rgb(b)))


def _light(color, lightness):
    h, _, s = colorsys.rgb_to_hls(*(x / 255 for x in rgb(color)))
    return "#" + "".join(f"{round(x * 255):02x}" for x in colorsys.hls_to_rgb(h, lightness, min(s, .62)))


def css(name, version="0.0.0"):
    """All the colours as CSS variables: the app's own (--akb-…) and the ones Gradio's parts use."""
    ink, main, bright, accent, page, dpage, dcard = SETS[name]
    if fix := int((version.split(".") + ["0", "0"])[2]):
        accent = ACCENTS[(fix - 1) % len(ACCENTS)]
    steps = dict(zip((50, 100, 200, 300, 400, 500, 600, 700, 800, 900, 950),
                     (.97, .93, .86, .76, .60, .48, .40, .33, .26, .20, .13)))
    shades = "".join(f"--primary-{k}: {_light(main, v)}; " for k, v in steps.items())
    b, m, i, a = (", ".join(map(str, rgb(c))) for c in (bright, main, ink, accent))
    both = (f"--akb-ink: {ink}; --akb-main: {main}; --akb-bright: {bright}; --akb-gold: {accent}; --akb-b: {b}; --akb-m: {m}; "
            f"--akb-i: {i}; --akb-a: {a}; --akb-deep: {_mix(ink, main, .38)}; "
            f"--button-primary-background-fill: {main}; --button-primary-background-fill-hover: {_mix(main, ink, .25)}; "
            f"--checkbox-border-color-selected: {main}; --checkbox-border-color-focus: {bright}; --input-border-color-focus: {bright}; "
            f"--loader-color: {bright}; --slider-color: {bright}; --color-accent: {main}; --link-text-color: {main}; ")
    return (f":root, .gradio-container {{{shades}{both}"
            f"--akb-card: #ffffff; --akb-page: {page}; --akb-side: {_mix(page, main, .045)}; --akb-soft: {_mix(page, main, .06)}; "
            f"--akb-line: rgba({m}, .16); --akb-muted: {_mix(ink, '#8a8f98', .62)}; --akb-text: {_mix(ink, '#111417', .55)}; "
            f"--akb-on: {main}; --body-background-fill: {page}; --checkbox-background-color-selected: {main}; "
            f"--checkbox-border-color: rgba({i}, .38); --akb-shadow: 0 1px 2px rgba({i}, .07);}}\n"
            f".dark, .dark .gradio-container, .dark .gradio-container .contain {{{both}--akb-card: {dcard}; --akb-page: {dpage}; --akb-side: {_mix(dpage, dcard, .55)}; "
            f"--akb-soft: {_mix(dcard, bright, .10)}; --akb-line: rgba({b}, .22); --akb-muted: {_mix('#aab2b8', bright, .10)}; "
            f"--akb-text: #eef2f2; --akb-on: {_light(bright, .68)}; --link-text-color: {_light(bright, .68)}; "
            f"--body-background-fill: {dpage}; --background-fill-primary: {_mix(dpage, dcard, .6)}; "
            f"--background-fill-secondary: {_mix(dpage, dcard, .3)}; --block-background-fill: {dcard}; "
            f"--table-even-background-fill: {dcard}; --table-odd-background-fill: {_mix(dcard, '#ffffff', .03)}; "
            f"--input-background-fill: {_mix(dcard, '#ffffff', .05)}; --border-color-primary: rgba({b}, .22); "
            f"--checkbox-background-color-selected: {main}; --checkbox-border-color: rgba(255, 255, 255, .34); "
            "--akb-shadow: none;}\n")
