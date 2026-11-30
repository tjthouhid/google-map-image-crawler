# Worker brief

> Standing rules every worker reads before its task. At most 60 lines.
> Written by tjforge from docs/PROJECT-PROFILE.md; keep the two in step.

## Stack
- Python 3.10+, Playwright (Chromium, sync API), stdlib http.server
- No database: photos/ folders + photos/state.json

## Where things live
- core.py - pure helpers (input parsing, URLs, RateLimiter, State); no network/browser
- maps_photos.py - Playwright page logic (open place, gallery, collect, download) + CLI
- web_app.py - HTTP API (/api/*), Runner with one worker thread
- web/index.html - the whole UI (vanilla HTML/CSS/JS)
- test_core.py - unit tests for core.py

## Patterns to copy
- Pure helper + test - core.search_url and its test in test_core.py
- API endpoint - Handler.do_POST in web_app.py
- UI state - render() in web/index.html (poll /api/status, redraw)

## Coding rules
- Type hints on public functions; `from __future__ import annotations`
- Keep core.py free of Playwright and network imports
- Only the worker thread touches Playwright; guard shared state with Runner.lock
- Escape all scraped text in the UI with esc()
- Ruff clean: `.venv/bin/ruff check . && .venv/bin/ruff format --check .`

## Tests
- One file: `.venv/bin/python -m unittest test_core`
- Quiet wrapper: `.claude/tjforge/quiet-test.sh <command>`
- Isolation suites (always run): none
- Never run: long real scrapes, deleting photos/ or .browser-profile/

## Never
- Wait in a shell loop, or pipe a command that starts background processes.
- Commit photos/, .browser-profile/, urls.txt or .venv/.
- Read the whole plan, build notes or the decisions log.
- Add Co-Authored-By trailers or "Generated with" footers.
