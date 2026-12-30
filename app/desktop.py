"""AK Book Works – the Mac app. Starts the engine and shows it in its own window (no browser needed)."""
import json
import os
import socket
import threading
import sys
import time
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(APP_DIR))
os.chdir(APP_DIR)

LOG = APP_DIR.parent / "data" / "log.txt"
LOG.parent.mkdir(exist_ok=True)
sys.stdout = sys.stderr = open(LOG, "a", buffering=1, encoding="utf-8")
print(f"\n--- started {time.ctime()} ---")


def free_port(preferred=7860):
    for port in [preferred] + list(range(7861, 7900)):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return port
    return preferred


SIZE = APP_DIR.parent / "data" / "window.json"   # the size you left the window at
SMALLEST = (860, 620)


def title_bar():
    from AppKit import NSMakeRect, NSWindow, NSWindowStyleMaskTitled
    return int(NSWindow.frameRectForContentRect_styleMask_(NSMakeRect(0, 0, 100, 100), NSWindowStyleMaskTitled).size.height) - 100


def remember_size(wide, high, _timer=[None]):
    """Called while the window is being resized: saves the size once it has stopped changing."""
    if _timer[0]:
        _timer[0].cancel()
    _timer[0] = threading.Timer(.6, lambda: SIZE.write_text(json.dumps([int(wide), int(high) - title_bar()]), encoding="utf-8"))
    _timer[0].daemon = True
    _timer[0].start()


def window_size():
    """The size from last time, or one that suits this Mac's screen – never bigger than fits on it."""
    try:
        from AppKit import NSScreen
        room = NSScreen.mainScreen().visibleFrame().size
        wide, high = int(room.width), int(room.height) - title_bar()
    except Exception:
        wide, high = 1280, 800
    try:
        w, h = json.loads(SIZE.read_text(encoding="utf-8"))
        w, h = int(w), int(h)
    except Exception:
        w, h = min(1480, int(wide * .9)), min(1120, int(high * .96))
    return max(SMALLEST[0], min(w, wide)), max(SMALLEST[1], min(h, high))


def main():
    import webview

    import app as ui
    import branding as B

    port = free_port()
    ui.launch(port=port, browser=False, block=False)
    for _ in range(100):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                break
        time.sleep(0.1)

    B.set_window_mode(ui.S.get("mode"))
    width, height = window_size()
    window = webview.create_window(B.APP_NAME, ui.window_url(port), width=width, height=height, min_size=SMALLEST,
                                   background_color=ui.page_colour(), text_select=True)
    window.events.resized += remember_size

    def on_closing():  # runs for the close button, ⌘Q and the Dock's Quit
        left = ui.unfinished()
        msg = f"{left} Quit anyway?"
        if not left:
            ok = True
        elif threading.current_thread() is threading.main_thread():
            # Closing is handled on the main thread: ask there directly. (window.create_confirmation_dialog waits
            # for the main thread to show the question – which is this thread – so it would freeze the app.)
            from webview.platforms.cocoa import BrowserView
            ok = bool(BrowserView.display_confirmation_dialog("Quit", "Cancel", msg))
        else:
            ok = window.create_confirmation_dialog("Still working", msg)
        if ok:
            try:
                ui.instant_forget()  # delete Instant read's temporary sound (⌘Q never comes back to the end of main)
            except Exception:
                pass
        return ok

    window.events.closing += on_closing
    webview.settings["ALLOW_DOWNLOADS"] = True
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
    webview.start(B.set_dock_icon)
    try:
        ui.instant_forget()  # delete Instant read's temporary sound
    except Exception:
        pass
    os._exit(0)


if __name__ == "__main__":
    main()
