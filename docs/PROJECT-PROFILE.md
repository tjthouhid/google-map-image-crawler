# Project Profile

> The engineering contract for this project. Written by tjforge, owned by the
> team. Edit it directly; Claude reads it before every change.
> Tags: (detected) from the repo, (user) stated by the user, (default) tjforge default.

## Product
- What it is: a local tool that downloads Google Maps photos for a list of places (URLs or names/addresses), slowly, to avoid blocks (detected)
- Who uses it: one person on their own PC; open-source on GitHub for anyone to run locally (user)
- Surfaces: CLI (`maps_photos.py`) and a local web UI (`web_app.py` + `web/index.html`) (detected)

## Stack
- Language and runtime: Python 3.10+ (developed on 3.15) (detected)
- Framework: none; stdlib `http.server` for the UI (detected)
- Data store: files only: `photos/<place>-<id>/NNN.jpg` and `photos/state.json` (detected)
- Hosting / deploy: none; runs on 127.0.0.1 only (detected)
- Key libraries: Playwright (Chromium, sync API) (detected)

## System design
- Style: small modular script; no service split, one process (default: one user, one machine)
- Modules and ownership: `core.py` pure helpers (parsing, URLs, rate limiting, state); `maps_photos.py` Playwright page logic + CLI loop; `web_app.py` HTTP API + job runner; `web/index.html` UI (detected)
- Dependency direction: `web_app.py` -> `maps_photos.py` -> `core.py`; `core.py` imports nothing project-level and never touches network or browser (detected)
- Data flow: input list -> queue -> one worker opens each place in Chromium -> collects photo URLs -> downloads -> writes folder + state.json (detected)
- API style and error shape: JSON over POST/GET under `/api/*`; errors as `{"error": "..."}` with 4xx (detected)
- Background work: exactly one worker thread owns Playwright (sync API is not thread-safe) (detected)
- Failure handling: per-place failures recorded as `failed` and retried next run; CAPTCHA -> exponential backoff, stop after N consecutive blocks (detected)
- Config and secrets: CLI flags and UI settings; no secrets (detected)
- Observability: console log + UI activity log; `--debug` saves failure screenshots (detected)
- Revisit when: more than one concurrent user or remote hosting is needed (default)

## Coding standards
- Types: type hints on public functions; `from __future__ import annotations` (detected)
- Format / lint: Ruff (`ruff format`, `ruff check`), zero warnings (user)
- Naming and file layout: flat top-level modules, snake_case, UI assets under `web/` (detected)
- Error handling: catch Playwright/NoPlace errors per place and record them; never bare `except` except the worker's last-resort guard that keeps the server alive (detected)
- Comments and docs: module docstrings with usage; comments explain why (detected)
- Dependency policy: stdlib first; only Playwright at runtime; Ruff as dev tool (user)

## Verify
- Test: `.venv/bin/python -m unittest test_core`
- Lint: `.venv/bin/ruff check . && .venv/bin/ruff format --check .`
- Typecheck: none (default: add mypy if the codebase grows)
- Build: none
- Tests are required for: everything in `core.py` (parsing, URL handling, rate limits, state) (default)
- Run one test file: `.venv/bin/python -m unittest test_core`
- Isolation suites (workers always run these): none
- Destructive commands (workers never run these): deleting `photos/` or `.browser-profile/`; long real scrapes against Google (rate limits)

## Git
- Default branch and branching: `main`; solo repo, small commits (default)
- Commit style: Conventional Commits, imperative subject <= 72 chars (default)
- AI attribution: none. No Co-Authored-By trailers, no "Generated with" footers.
- Pull request rules: optional for a solo repo (default)
- Never commit: `photos/`, `.browser-profile/`, `urls.txt`, `.venv/` (user)

## Security, performance, accessibility
- Security: server binds 127.0.0.1 only; `/photos/` serving is path-checked to the output dir; HTML escapes all scraped text (detected)
- Performance budget: polite scraping over speed: 8-18 s between places by default (detected)
- Accessibility: UI keyboard-usable, labelled inputs, reduced-motion respected (default)

## Model routing
- Lead of a multi-task build: Sonnet 5.5 (Opus 5.5 for a mostly risky build), fresh session per group
- Fill (default worker): Sonnet 5.5 (`tj-builder`, `Explore`)
- Build (risky parts only): Opus 5.5 (`tj-implementer`, `tj-reviewer`)
- Scout (lookups, test runs; trial): Haiku 5.5 (`tj-scout`)
- Advisor (rulings, hard root causes; on call): Fable 5.2 (`tj-architect`)
- Project-specific overrides: Google page selectors and block handling are Build tier (they break silently)

## Decisions log
In `docs/decisions-log.md`, so workers do not read it on every task.
