"""Pure helpers: input parsing, rate limiting, progress state, URL handling.

Nothing in here touches the network or a browser, so it is unit-testable.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import random
import re
import time
from pathlib import Path
from urllib.parse import quote_plus, unquote_plus, urlparse


# --------------------------------------------------------------------------
# Input
# --------------------------------------------------------------------------
def parse_inputs(path: str | Path) -> list[str]:
    """Read business URLs / addresses, one per line (or first column of a .csv).

    Blank lines and lines starting with '#' are ignored. Duplicates are removed
    (order kept).
    """
    path = Path(path)
    return parse_text(path.read_text(encoding="utf-8-sig"), csv_mode=path.suffix.lower() == ".csv")


def parse_text(text: str, csv_mode: bool = False) -> list[str]:
    """Same rules as parse_inputs, for text pasted or uploaded in the web UI."""
    items: list[str] = []
    if csv_mode:
        for row in csv.reader(io.StringIO(text.lstrip("\ufeff"))):
            if row and row[0].strip():
                items.append(row[0].strip())
    else:
        for line in text.lstrip("\ufeff").splitlines():
            line = line.strip()
            if line:
                items.append(line)
    seen: set[str] = set()
    out: list[str] = []
    for it in items:
        if it.startswith("#") or it in seen:
            continue
        seen.add(it)
        out.append(it)
    return out


def search_url(query: str) -> str:
    """Turn an input line into a URL to open. URLs pass through unchanged."""
    q = query.strip()
    if re.match(r"^https?://", q, re.I):
        # A bare /maps/place/<name>/ link (no @coords, no data= place id) opens an
        # empty panel, so search for the name instead.
        m = re.match(r"^https?://[^/]+/maps/place/([^/@?]+)/?(?:\?.*)?$", q, re.I)
        if m:
            name = unquote_plus(m.group(1))
            return f"https://www.google.com/maps/search/{quote_plus(name)}?hl=en"
        return q
    return f"https://www.google.com/maps/search/{quote_plus(q)}?hl=en"


def slugify(text: str, fallback: str = "place") -> str:
    s = re.sub(r"[^\w\s-]", "", text, flags=re.UNICODE).strip()
    s = re.sub(r"[\s_-]+", "_", s)[:60].strip("_")
    return s or fallback


def folder_name(place_name: str, key: str) -> str:
    """Deterministic, collision-proof folder name: <name>-<6 hex of the input>."""
    h = hashlib.sha1(key.encode("utf-8")).hexdigest()[:6]
    return f"{slugify(place_name)}-{h}"


# --------------------------------------------------------------------------
# Photo URL handling
# --------------------------------------------------------------------------
_PHOTO_PATH_PREFIXES = ("/p/", "/gps-cs", "/gps-proxy", "/places/", "/geougc")


def is_place_photo(url: str) -> bool:
    """True for Google-hosted *place* photos; False for avatars, icons, maps tiles."""
    try:
        u = urlparse(url)
    except ValueError:
        return False
    host = (u.hostname or "").lower()
    if not host.endswith("googleusercontent.com"):
        return False
    return u.path.startswith(_PHOTO_PATH_PREFIXES)


def photo_key(url: str) -> str:
    """Identity of a photo regardless of the requested size suffix (=w203-h152...)."""
    return url.split("=")[0]


def upgrade_url(url: str, size: int = 2048) -> str:
    """Rewrite the size suffix so we download a large version, not the thumbnail."""
    return f"{photo_key(url)}=s{int(size)}"


def ext_for(content_type: str | None) -> str:
    ct = (content_type or "").lower()
    if "png" in ct:
        return "png"
    if "webp" in ct:
        return "webp"
    if "gif" in ct:
        return "gif"
    return "jpg"


# --------------------------------------------------------------------------
# Rate limiting
# --------------------------------------------------------------------------
class RateLimiter:
    """Randomised politeness delays.

    * after every place: sleep uniform(min_delay, max_delay)
    * after every `long_every` places: an extra uniform(long_min, long_max)
    * on a block (CAPTCHA / "unusual traffic"): exponential backoff
    """

    def __init__(
        self,
        min_delay: float = 8.0,
        max_delay: float = 18.0,
        long_every: int = 10,
        long_min: float = 60.0,
        long_max: float = 150.0,
        backoff_base: float = 600.0,
        backoff_cap: float = 3600.0,
        rng: random.Random | None = None,
    ):
        if min_delay < 0 or max_delay < min_delay:
            raise ValueError("need 0 <= min_delay <= max_delay")
        self.min_delay, self.max_delay = min_delay, max_delay
        self.long_every, self.long_min, self.long_max = long_every, long_min, long_max
        self.backoff_base, self.backoff_cap = backoff_base, backoff_cap
        self.rng = rng or random.Random()
        self.places_done = 0

    def next_delay(self) -> float:
        """Call once after finishing each place; returns seconds to sleep."""
        self.places_done += 1
        d = self.rng.uniform(self.min_delay, self.max_delay)
        if self.long_every and self.places_done % self.long_every == 0:
            d += self.rng.uniform(self.long_min, self.long_max)
        return d

    def backoff(self, attempt: int) -> float:
        """attempt starts at 1. 10 min, 20 min, 40 min ... capped, with jitter."""
        base = min(self.backoff_base * (2 ** (attempt - 1)), self.backoff_cap)
        return base * self.rng.uniform(0.9, 1.2)

    def tiny(self, lo: float = 0.4, hi: float = 1.2) -> float:
        """Short human-ish pause between in-page actions."""
        return self.rng.uniform(lo, hi)


def sleep_with_countdown(seconds: float, label: str = "waiting", sleep=time.sleep) -> None:
    end = time.monotonic() + seconds
    while True:
        left = end - time.monotonic()
        if left <= 0:
            break
        print(f"\r  {label}: {int(left)}s ", end="", flush=True)
        sleep(min(5, left))
    print("\r" + " " * 40 + "\r", end="", flush=True)


# --------------------------------------------------------------------------
# Progress / resume
# --------------------------------------------------------------------------
class State:
    """Tiny JSON progress file so a stopped run resumes where it left off."""

    SKIP = {"done", "no_photos"}  # statuses we never redo; 'failed' is retried

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.items: dict[str, dict] = {}
        if self.path.exists():
            try:
                self.items = json.loads(self.path.read_text("utf-8")).get("items", {})
            except (json.JSONDecodeError, OSError):
                # Corrupt file: keep a copy, start fresh rather than crash.
                self.path.replace(self.path.with_suffix(".json.bak"))
                self.items = {}

    def should_skip(self, key: str) -> bool:
        return self.items.get(key, {}).get("status") in self.SKIP

    def record(self, key: str, status: str, **info) -> None:
        self.items[key] = {"status": status, **info}
        self.save()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"items": self.items}, indent=2, ensure_ascii=False), "utf-8")
        os.replace(tmp, self.path)  # atomic: a crash can't leave half a file

    def summary(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for v in self.items.values():
            out[v["status"]] = out.get(v["status"], 0) + 1
        return out
