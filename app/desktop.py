"""AK Book Works – the Mac app. Starts the engine and shows it in its own window (no browser needed)."""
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

    window = webview.create_window(B.APP_NAME, ui.window_url(port), width=1180, height=900,
                                   min_size=(860, 620), background_color="#1b1f4b", text_select=True)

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
