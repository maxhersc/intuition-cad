"""
ai_CAD — desktop app.

Launches the multi-agent pipeline GUI in a native OS window (pywebview),
backed by the same local server the web GUI uses. On macOS the window uses
WKWebView, on Windows Edge WebView2, on Linux GTK WebKit — no browser and no
bundled Chromium.

    python desktop.py            # real pipeline (needs an NVIDIA key + Fusion)
    python desktop.py --demo     # scripted demo — no key or Fusion needed

The window and the pipeline talk over a Flask server bound to localhost on a
random free port; nothing is exposed off-machine.
"""

import argparse
import socket
import threading
import time
import urllib.request

import gui_server

WINDOW_TITLE = "ai_CAD"


def _free_port() -> int:
    """Grab an unused localhost port so we never collide with another app."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _serve(host: str, port: int) -> None:
    gui_server.app.run(host=host, port=port, threaded=True,
                       debug=False, use_reloader=False)


def _wait_until_up(url: str, timeout: float = 15.0) -> bool:
    """Block until the local server answers, so the window opens on a ready page."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1):
                return True
        except Exception:  # noqa: BLE001 — server not up yet
            time.sleep(0.15)
    return False


def start_backend(demo: bool = False) -> str:
    """Start the Flask backend on a daemon thread; return its localhost URL."""
    gui_server.DEMO = demo
    host, port = "127.0.0.1", _free_port()
    threading.Thread(target=_serve, args=(host, port), daemon=True).start()
    url = f"http://{host}:{port}/"
    if not _wait_until_up(url):
        raise RuntimeError("ai_CAD backend did not start in time.")
    return url


def main():
    parser = argparse.ArgumentParser(description="ai_CAD desktop app")
    parser.add_argument("--demo", action="store_true",
                        help="scripted run — no NVIDIA key or Fusion needed")
    args = parser.parse_args()

    url = start_backend(demo=args.demo)
    print(f"  ai_CAD desktop  ·  {'demo' if args.demo else gui_server.llm.MODEL}")

    import webview
    webview.create_window(
        WINDOW_TITLE, url,
        width=1180, height=800, min_size=(760, 560),
    )
    webview.start()


if __name__ == "__main__":
    main()
