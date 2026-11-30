#!/usr/bin/env python3
"""Download photos of businesses from Google Maps, slowly, from a list.

Usage:
    python maps_photos.py urls.txt
    python maps_photos.py urls.txt --max-photos 12 --min-delay 10 --max-delay 25

Each line of the input file is either a Google Maps URL or a business name /
address ("Dishoom Shoreditch London"). Photos are saved to
photos/<business>-<id>/001.jpg, 002.jpg ...

Stop it any time with Ctrl+C; run the same command again and it resumes.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from core import (
    RateLimiter,
    State,
    ext_for,
    folder_name,
    is_place_photo,
    parse_inputs,
    photo_key,
    search_url,
    sleep_with_countdown,
    upgrade_url,
)

try:
    from playwright.sync_api import Error as PlaywrightError
    from playwright.sync_api import TimeoutError as PlaywrightTimeout
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover
    sys.exit("Playwright is not installed. Run:\n  pip install -r requirements.txt\n  playwright install chromium")


class BlockedError(Exception):
    """Google showed a CAPTCHA / 'unusual traffic' page."""


class NoPlaceError(Exception):
    """Couldn't find a place page for this input."""


# --------------------------------------------------------------------------
# Page helpers
# --------------------------------------------------------------------------
BLOCK_MARKERS = ("unusual traffic", "not a robot", "detected unusual")


def is_blocked(page) -> bool:
    url = page.url
    if "/sorry/" in url or "recaptcha" in url:
        return True
    try:
        text = page.inner_text("body", timeout=1500).lower()
    except (PlaywrightError, PlaywrightTimeout):
        return False
    return any(m in text for m in BLOCK_MARKERS)


def check_blocked(page) -> None:
    if is_blocked(page):
        raise BlockedError(page.url)


def handle_consent(page) -> None:
    """Dismiss Google's cookie/consent wall (common in the UK/EU), rejecting extras."""
    if "consent.google" not in page.url and page.locator('form[action*="consent"]').count() == 0:
        return
    for label in ("Reject all", "Reject All", "Decline all"):
        btn = page.get_by_role("button", name=label)
        if btn.count():
            btn.first.click()
            page.wait_for_load_state("domcontentloaded")
            return


def place_name(page, timeout_s: float = 15.0) -> str | None:
    """Wait for a place page and return its title (the h1 that isn't 'Results')."""
    end = time.monotonic() + timeout_s
    while time.monotonic() < end:
        for h in page.locator("h1").all_inner_texts():
            h = h.strip()
            if h and h.lower() != "results":
                return h
        page.wait_for_timeout(500)
    return None


def open_place(page, query: str) -> str:
    page.goto(search_url(query), wait_until="domcontentloaded", timeout=45_000)
    handle_consent(page)
    check_blocked(page)
    try:
        page.wait_for_selector('h1, div[role="feed"]', timeout=20_000)
    except PlaywrightTimeout:
        check_blocked(page)
        raise NoPlaceError("page never showed a place or results list") from None

    # An address/name search can land on a list of results: take the first one.
    feed = page.locator('div[role="feed"] a[href*="/maps/place/"]')
    if feed.count():
        feed.first.click()
        page.wait_for_load_state("domcontentloaded")

    check_blocked(page)
    name = place_name(page)
    if not name:
        raise NoPlaceError("no place title found")
    return name


GALLERY_SELECTORS = (
    'button[jsaction*="heroHeaderImage"]',
    'button[aria-label*="Photo of" i]',
    'button[aria-label^="Photos" i]',
    'button[role="tab"]:has-text("Photos")',
    'a[aria-label*="photos" i]',
)


def open_gallery(page) -> bool:
    for sel in GALLERY_SELECTORS:
        loc = page.locator(sel)
        if loc.count():
            try:
                loc.first.click(timeout=4000)
                page.wait_for_timeout(1500)
                return True
            except (PlaywrightError, PlaywrightTimeout):
                continue
    return False


COLLECT_JS = """
() => {
  const out = new Set();
  document.querySelectorAll('img').forEach(i => { if (i.src) out.add(i.src); });
  document.querySelectorAll('[style*="background-image"]').forEach(e => {
    const m = (e.style.backgroundImage || '').match(/url\\("?([^")]+)"?\\)/);
    if (m) out.add(m[1]);
  });
  return [...out];
}
"""


def collect_photo_urls(page, limiter: RateLimiter, want: int) -> list[str]:
    """Scroll the photo gallery, gathering unique place-photo URLs until we have `want`."""
    found: dict[str, str] = {}
    stale_rounds = 0
    for _ in range(40):
        before = len(found)
        for u in page.evaluate(COLLECT_JS):
            if is_place_photo(u):
                found.setdefault(photo_key(u), u)
        if len(found) >= want:
            break
        stale_rounds = stale_rounds + 1 if len(found) == before else 0
        if stale_rounds >= 3:
            break
        page.mouse.move(200, 600)  # gallery lives in the left-hand panel
        page.mouse.wheel(0, 1400)
        page.wait_for_timeout(int(limiter.tiny(0.8, 1.6) * 1000))
    return list(found.values())[:want]


def download_all(context, urls: list[str], dest: Path, size: int, limiter: RateLimiter) -> int:
    dest.mkdir(parents=True, exist_ok=True)
    saved = 0
    for u in urls:
        try:
            resp = context.request.get(
                upgrade_url(u, size),
                headers={"Referer": "https://www.google.com/"},
                timeout=30_000,
            )
        except (PlaywrightError, PlaywrightTimeout) as e:
            print(f"    skip one photo ({e.__class__.__name__})")
            continue
        if not resp.ok or len(resp.body()) < 2000:  # tiny = placeholder, not a photo
            continue
        saved += 1
        ext = ext_for(resp.headers.get("content-type"))
        (dest / f"{saved:03d}.{ext}").write_bytes(resp.body())
        time.sleep(limiter.tiny())
    return saved


def scrape_place(context, page, query: str, out_dir: Path, args, limiter: RateLimiter) -> tuple[str, str, int]:
    name = open_place(page, query)
    page_url = page.url
    limiter_pause(limiter)
    open_gallery(page)  # if no gallery button we still harvest whatever photos are on the page
    check_blocked(page)
    urls = collect_photo_urls(page, limiter, args.max_photos)
    if not urls:
        return name, page_url, 0
    dest = out_dir / folder_name(name, query)
    n = download_all(context, urls, dest, args.size, limiter)
    (dest / "source.txt").write_text(f"input: {query}\nname: {name}\nurl: {page_url}\nphotos: {n}\n", "utf-8")
    return name, page_url, n


def limiter_pause(limiter: RateLimiter) -> None:
    time.sleep(limiter.tiny(1.0, 2.5))


# --------------------------------------------------------------------------
# Main loop
# --------------------------------------------------------------------------
def wait_out_block(page, limiter: RateLimiter, attempt: int, headed: bool) -> None:
    total = limiter.backoff(attempt)
    print(f"  ! Google is showing a CAPTCHA / unusual-traffic page (block #{attempt}).")
    if headed:
        print("    You can solve the CAPTCHA in the browser window; I'll continue as soon as it clears.")
    end = time.monotonic() + total
    while time.monotonic() < end:
        sleep_with_countdown(min(5, end - time.monotonic()), "cooling down")
        if headed:
            try:
                if not is_blocked(page):
                    return
            except (PlaywrightError, PlaywrightTimeout):
                pass


def run(args) -> int:
    queries = parse_inputs(args.input)
    if args.limit:
        queries = queries[: args.limit]
    if not queries:
        print("No inputs found in", args.input)
        return 1

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    state = State(out_dir / "state.json")
    limiter = RateLimiter(args.min_delay, args.max_delay, args.long_every, args.long_min, args.long_max)

    todo = [q for q in queries if not state.should_skip(q)]
    print(f"{len(queries)} inputs, {len(queries) - len(todo)} already done, {len(todo)} to go.")
    if not todo:
        return 0

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            args.profile,
            headless=args.headless,
            locale="en-GB",
            timezone_id="Europe/London",
            viewport={"width": 1280, "height": 900},
        )
        page = context.pages[0] if context.pages else context.new_page()
        consecutive_blocks = 0
        try:
            for i, q in enumerate(todo, 1):
                print(f"[{i}/{len(todo)}] {q}")
                while True:
                    try:
                        name, url, n = scrape_place(context, page, q, out_dir, args, limiter)
                        consecutive_blocks = 0
                        if n:
                            print(f"  saved {n} photos -> {name}")
                            state.record(q, "done", name=name, url=url, photos=n)
                        else:
                            print(f"  no photos found for {name}")
                            state.record(q, "no_photos", name=name, url=url)
                        break
                    except BlockedError:
                        consecutive_blocks += 1
                        if consecutive_blocks > args.max_blocks:
                            print(
                                f"\nBlocked {consecutive_blocks} times in a row, stopping so you don't get a worse ban."
                            )
                            print("Wait a few hours (or switch network), then run the same command to resume.")
                            return 2
                        wait_out_block(page, limiter, consecutive_blocks, not args.headless)
                    except (NoPlaceError, PlaywrightError, PlaywrightTimeout) as e:
                        print(f"  failed: {e.__class__.__name__}: {str(e).splitlines()[0][:120]}")
                        state.record(q, "failed", error=f"{e.__class__.__name__}: {str(e)[:200]}")
                        if args.debug:
                            dbg = out_dir / "_debug"
                            dbg.mkdir(exist_ok=True)
                            try:
                                page.screenshot(path=str(dbg / f"{folder_name('fail', q)}.png"))
                            except PlaywrightError:
                                pass
                        break
                if i < len(todo):
                    sleep_with_countdown(limiter.next_delay(), "next place in")
        except KeyboardInterrupt:
            print("\nStopped. Run the same command again to resume.")
            return 130
        finally:
            context.close()

    print("\nFinished.", state.summary())
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Slowly download Google Maps photos for a list of businesses.")
    ap.add_argument("input", help="text/.csv file: one Maps URL or address per line")
    ap.add_argument("--out", default="photos", help="output folder (default: photos)")
    ap.add_argument("--max-photos", type=int, default=8, help="photos per place (default 8)")
    ap.add_argument("--size", type=int, default=2048, help="longest side in px to request (default 2048)")
    ap.add_argument("--min-delay", type=float, default=8, help="min seconds between places (default 8)")
    ap.add_argument("--max-delay", type=float, default=18, help="max seconds between places (default 18)")
    ap.add_argument("--long-every", type=int, default=10, help="extra-long pause every N places (0=off)")
    ap.add_argument("--long-min", type=float, default=60, help="extra pause min seconds (default 60)")
    ap.add_argument("--long-max", type=float, default=150, help="extra pause max seconds (default 150)")
    ap.add_argument("--max-blocks", type=int, default=3, help="stop after this many CAPTCHAs in a row")
    ap.add_argument("--headless", action="store_true", help="hide the browser window (more likely to be blocked)")
    ap.add_argument("--profile", default=".browser-profile", help="browser profile dir (keeps cookies between runs)")
    ap.add_argument("--limit", type=int, default=0, help="only process the first N inputs (for testing)")
    ap.add_argument("--debug", action="store_true", help="save a screenshot when a place fails")
    return ap


if __name__ == "__main__":
    sys.exit(run(build_parser().parse_args()))
