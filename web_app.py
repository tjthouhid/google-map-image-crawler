#!/usr/bin/env python3
"""Web UI for the Maps photo grabber.

    .venv/bin/python web_app.py            # opens http://127.0.0.1:8811

Paste or upload a list of Google Maps URLs / business names, press Start, and
watch each place get processed. Uses the same scraper and the same
photos/state.json as maps_photos.py, so the CLI and the UI share progress.
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import unquote, urlparse

from core import RateLimiter, State, folder_name, parse_text
from maps_photos import (
    BlockedError,
    NoPlaceError,
    PlaywrightError,
    PlaywrightTimeout,
    is_blocked,
    scrape_place,
    sync_playwright,
)

HERE = Path(__file__).parent
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
DEFAULT_SETTINGS = {
    "max_photos": 8,
    "size": 2048,
    "min_delay": 8.0,
    "max_delay": 18.0,
    "long_every": 10,
    "long_min": 60.0,
    "long_max": 150.0,
    "max_blocks": 3,
    "headless": False,
}


class Runner:
    """Owns the job list and a single worker thread that drives Playwright."""

    def __init__(self, out_dir: Path, profile: str):
        self.out_dir = out_dir
        self.profile = profile
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.state = State(out_dir / "state.json")
        self.lock = threading.Lock()
        self.stop_event = threading.Event()
        self.thread: threading.Thread | None = None
        self.settings = dict(DEFAULT_SETTINGS)
        self.items: list[dict] = []
        self.next_id = 1
        self.log: list[dict] = []
        self.activity = "Idle"
        self.wait_until: float | None = None  # epoch seconds of current countdown
        # Show earlier results (from the CLI or previous UI runs) as history.
        for q, info in self.state.items.items():
            self._append(q, info.get("status", "failed"), info)

    # ---- job list ------------------------------------------------------
    def _append(self, query: str, status: str, info: dict | None = None) -> dict:
        info = info or {}
        item = {
            "id": self.next_id,
            "query": query,
            "status": status,
            "name": info.get("name"),
            "url": info.get("url"),
            "photos": info.get("photos", 0),
            "error": info.get("error"),
        }
        self.next_id += 1
        self.items.append(item)
        return item

    def add(self, text: str, csv_mode: bool, redo: bool) -> dict:
        added = skipped = 0
        with self.lock:
            by_query = {it["query"]: it for it in self.items}
            for q in parse_text(text, csv_mode):
                it = by_query.get(q)
                if it and it["status"] in ("queued", "running"):
                    skipped += 1
                elif it and it["status"] in State.SKIP and not redo:
                    skipped += 1
                elif it:
                    it.update(status="queued", error=None)
                    added += 1
                else:
                    by_query[q] = self._append(q, "queued")
                    added += 1
        self._log(f"Added {added} place(s)" + (f", skipped {skipped} already done/queued" if skipped else ""))
        return {"added": added, "skipped": skipped}

    def retry(self, item_id: int | None) -> None:
        with self.lock:
            for it in self.items:
                if (item_id is None and it["status"] == "failed") or it["id"] == item_id:
                    if it["status"] != "running":
                        it.update(status="queued", error=None)

    def remove(self, item_id: int | None, which: str | None) -> None:
        with self.lock:
            if which == "finished":
                self.items = [it for it in self.items if it["status"] in ("queued", "running")]
            elif which == "queued":
                self.items = [it for it in self.items if it["status"] != "queued"]
            else:
                self.items = [it for it in self.items if it["id"] != item_id or it["status"] == "running"]

    def update_settings(self, new: dict) -> None:
        with self.lock:
            for k, default in DEFAULT_SETTINGS.items():
                if k in new:
                    self.settings[k] = type(default)(new[k])
            if self.settings["max_delay"] < self.settings["min_delay"]:
                self.settings["max_delay"] = self.settings["min_delay"]

    # ---- status for the page -------------------------------------------
    def _log(self, msg: str) -> None:
        with self.lock:
            self.log.append({"t": time.time(), "msg": msg})
            self.log = self.log[-300:]
        print(msg)

    def _set(self, it: dict, **kw) -> None:
        with self.lock:
            it.update(kw)

    def photos_for(self, it: dict) -> list[str]:
        if not it.get("name") or it["status"] not in ("done", "no_photos"):
            return []
        folder = self.out_dir / folder_name(it["name"], it["query"])
        if not folder.is_dir():
            return []
        files = sorted(p.name for p in folder.iterdir() if p.suffix.lower() in IMAGE_EXT)
        return [f"/photos/{folder.name}/{f}" for f in files]

    def status(self) -> dict:
        with self.lock:
            items = [dict(it) for it in self.items]
            log = list(self.log[-80:])
            settings = dict(self.settings)
        for it in items:
            it["thumbs"] = self.photos_for(it)
        counts: dict[str, int] = {}
        for it in items:
            counts[it["status"]] = counts.get(it["status"], 0) + 1
        return {
            "running": self.is_running(),
            "stopping": self.stop_event.is_set() and self.is_running(),
            "activity": self.activity,
            "wait_left": max(0, int(self.wait_until - time.time())) if self.wait_until else None,
            "items": items,
            "counts": counts,
            "log": log,
            "settings": settings,
            "out_dir": str(self.out_dir.resolve()),
        }

    # ---- worker ---------------------------------------------------------
    def is_running(self) -> bool:
        return bool(self.thread and self.thread.is_alive())

    def start(self) -> bool:
        if self.is_running():
            return False
        self.stop_event.clear()
        self.thread = threading.Thread(target=self._work, daemon=True)
        self.thread.start()
        return True

    def stop(self) -> None:
        if self.is_running():
            self.stop_event.set()
            self._log("Stopping after the current step…")

    def _wait(self, seconds: float, label: str, page=None, headed: bool = False) -> bool:
        """Interruptible countdown. Returns False if the user pressed Stop.
        With `page`, also returns early once a CAPTCHA has been cleared."""
        self.activity = label
        self.wait_until = time.time() + seconds
        try:
            while time.time() < self.wait_until:
                if self.stop_event.wait(min(2, self.wait_until - time.time())):
                    return False
                if page is not None and headed:
                    try:
                        if not is_blocked(page):
                            return True
                    except (PlaywrightError, PlaywrightTimeout):
                        pass
            return True
        finally:
            self.wait_until = None

    def _next_queued(self) -> dict | None:
        with self.lock:
            for it in self.items:
                if it["status"] == "queued":
                    it["status"] = "running"
                    return it
        return None

    def _work(self) -> None:
        s = dict(self.settings)
        args = SimpleNamespace(max_photos=s["max_photos"], size=s["size"])
        limiter = RateLimiter(s["min_delay"], s["max_delay"], s["long_every"], s["long_min"], s["long_max"])
        headed = not s["headless"]
        self._log("Starting browser…")
        self.activity = "Starting browser"
        try:
            with sync_playwright() as p:
                context = p.chromium.launch_persistent_context(
                    self.profile,
                    headless=s["headless"],
                    locale="en-GB",
                    timezone_id="Europe/London",
                    viewport={"width": 1280, "height": 900},
                )
                page = context.pages[0] if context.pages else context.new_page()
                try:
                    self._loop(context, page, args, limiter, headed, s["max_blocks"])
                finally:
                    context.close()
        except Exception as e:  # keep the server alive whatever happens
            self._log(f"Worker crashed: {e.__class__.__name__}: {e}")
            with self.lock:
                for it in self.items:
                    if it["status"] == "running":
                        it.update(status="queued")
        finally:
            self.activity = "Idle"
            self._log("Stopped." if self.stop_event.is_set() else "All done.")

    def _loop(self, context, page, args, limiter, headed: bool, max_blocks: int) -> None:
        consecutive_blocks = 0
        first = True
        while not self.stop_event.is_set():
            it = self._next_queued()
            if it is None:
                return
            if not first:
                # Pause *before* the next place, so Stop during the pause is instant.
                self._set(it, status="queued")
                if not self._wait(limiter.next_delay(), "Pausing before next place"):
                    return
                self._set(it, status="running")
            first = False
            q = it["query"]
            self.activity = f"Working on: {q}"
            self._log(f"→ {q}")
            while True:
                try:
                    name, url, n = scrape_place(context, page, q, self.out_dir, args, limiter)
                    consecutive_blocks = 0
                    status = "done" if n else "no_photos"
                    self._set(it, status=status, name=name, url=url, photos=n, error=None)
                    self.state.record(q, status, name=name, url=url, photos=n)
                    self._log(f"  saved {n} photos → {name}" if n else f"  no photos found for {name}")
                    break
                except BlockedError:
                    consecutive_blocks += 1
                    if consecutive_blocks > max_blocks:
                        self._set(it, status="queued")
                        self._log(
                            f"Blocked {consecutive_blocks} times in a row. Stopping so the block doesn't get worse. "
                            "Wait a few hours (or switch network), then press Start again."
                        )
                        self.stop_event.set()
                        return
                    self._set(it, status="blocked")
                    self._log(
                        f"  Google is showing a CAPTCHA (block #{consecutive_blocks})."
                        + (" Solve it in the browser window to continue right away." if headed else "")
                    )
                    if not self._wait(limiter.backoff(consecutive_blocks), "Cooling down after CAPTCHA", page, headed):
                        self._set(it, status="queued")
                        return
                    self._set(it, status="running")
                except (NoPlaceError, PlaywrightError, PlaywrightTimeout) as e:
                    msg = f"{e.__class__.__name__}: {str(e).splitlines()[0][:160]}"
                    self._set(it, status="failed", error=msg)
                    self.state.record(q, "failed", error=msg)
                    self._log(f"  failed: {msg}")
                    break


# --------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------
def make_handler(runner: Runner):
    index_html = HERE / "web" / "index.html"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):  # keep the console for scraper output
            pass

        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code: int = 200) -> None:
            self._send(code, json.dumps(obj).encode(), "application/json")

        def do_GET(self):
            path = urlparse(self.path).path
            if path in ("/", "/index.html"):
                return self._send(200, index_html.read_bytes(), "text/html; charset=utf-8")
            if path == "/api/status":
                return self._json(runner.status())
            if path.startswith("/photos/"):
                rel = Path(unquote(path[len("/photos/") :]))
                target = (runner.out_dir / rel).resolve()
                root = runner.out_dir.resolve()
                if root in target.parents and target.is_file() and target.suffix.lower() in IMAGE_EXT:
                    ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
                    return self._send(200, target.read_bytes(), ctype)
            self._send(404, b"not found", "text/plain")

        def do_POST(self):
            path = urlparse(self.path).path
            try:
                n = int(self.headers.get("Content-Length") or 0)
                data = json.loads(self.rfile.read(n) or b"{}")
            except (ValueError, json.JSONDecodeError):
                return self._json({"error": "bad json"}, 400)
            if path == "/api/add":
                return self._json(runner.add(data.get("text", ""), bool(data.get("csv")), bool(data.get("redo"))))
            if path == "/api/start":
                if "settings" in data:
                    runner.update_settings(data["settings"])
                return self._json({"started": runner.start()})
            if path == "/api/stop":
                runner.stop()
                return self._json({"ok": True})
            if path == "/api/retry":
                runner.retry(data.get("id"))
                return self._json({"ok": True})
            if path == "/api/remove":
                runner.remove(data.get("id"), data.get("which"))
                return self._json({"ok": True})
            if path == "/api/settings":
                runner.update_settings(data)
                return self._json({"ok": True})
            self._json({"error": "not found"}, 404)

    return Handler


def main() -> None:
    ap = argparse.ArgumentParser(description="Web UI for the Maps photo grabber.")
    ap.add_argument("--port", type=int, default=8811)
    ap.add_argument("--out", default="photos", help="output folder (default: photos)")
    ap.add_argument("--profile", default=".browser-profile", help="browser profile dir")
    ap.add_argument("--no-open", action="store_true", help="don't open the page in your browser")
    a = ap.parse_args()

    runner = Runner(Path(a.out), a.profile)
    try:
        server = ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(runner))
    except OSError as e:
        if e.errno in (48, 98):  # address already in use (macOS, Linux)
            raise SystemExit(
                f"Port {a.port} is already in use. Is the UI already running? "
                f"Open http://127.0.0.1:{a.port}, or start on another port: --port {a.port + 1}"
            ) from None
        raise
    url = f"http://127.0.0.1:{a.port}"
    print(f"Maps photo grabber UI: {url}  (Ctrl+C to quit)")
    if not a.no_open:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down…")
        runner.stop()
        if runner.thread:
            runner.thread.join(timeout=15)


if __name__ == "__main__":
    main()
