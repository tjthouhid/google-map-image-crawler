# Decisions log

> One line per architectural or design decision. Newest last.
> Workers do not read this file; the lead copies what a task needs into its brief.

2026-11-30 - Bare `/maps/place/<name>/` URLs are rewritten to a name search - they open an empty place panel
2026-11-30 - Web UI uses stdlib http.server + one worker thread, no Flask - zero new runtime deps; Playwright sync API needs one thread
2026-11-30 - UI default port 8811 - 8765 is taken by Logi Plugin Service on the dev Mac
2026-11-30 - Ruff for format + lint - user accepted tjforge contract
