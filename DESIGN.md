# Design Brief

> The design contract for this project. Written by tjforge, followed for every
> screen. Change it here first, then in code.

## Surface and stance
Product app / internal tool (local web UI). Restrained: density, clarity, speed. Motion only as feedback.

## Direction
- Name: Workbench (existing UI, documented as-is)
- Mood: a quiet print-shop job sheet: warm paper greys, one blue for action, status colours carry meaning
- Audience: one person running a long scrape and glancing at progress
- Why this fits: long-running job, so the page must read at a glance; status colour does the work; no decoration competes with photo thumbnails

## Palette
| Role | Hex (light / dark) | Use |
|---|---|---|
| Background | #f6f5f2 / #141413 | page |
| Surface | #ffffff / #1d1d1b | panels, items |
| Text | #1d1d1b / #ecebe7 | body; muted #6b6a66 / #9b9a95 |
| Accent | #1f6feb | primary buttons, focus, running |
| Signal | ok #1a7f37, warn #9a6700, bad #c62828 | done, no photos, failed |

## Typography
- Display: system UI stack (-apple-system, Segoe UI), 650 weight for headings and big numbers
- Text: same stack, 14px / 1.45
- Mono / caption: ui-monospace, 12px, for URLs and the log
- Scale: 11 / 12 / 13 / 14 / 16 / 28

## Layout
- Grid: 360px sidebar (import + settings) + fluid main (progress, list, log); single column under 900px
- Spacing scale: 4 / 8 / 12 / 16 / 20 / 24
- Layout-breaking moment: running item pinned to top with accent ring
- Breakpoints: 375 / 768 / 1440 / 1920

## Motion
- Signature: pulsing green dot while the worker runs
- Durations and easings: 200-400 ms ease for bar width and toast
- Scroll behaviour: log auto-scrolls only when already at bottom
- Reduced-motion fallback: dot stops pulsing

## Brand
- Logo / wordmark: plain text "Maps Photo Grabber"
- Voice: short, literal, tells you what happens next ("Pausing before next place · 12s", "Added 3, skipped 1")
- Banned phrases: marketing copy, "Oops", exclamation marks

## Interaction
- Cursor and hover language: borders darken on hover; thumbnails zoom-in cursor -> lightbox
- States: disabled buttons at 45% opacity; empty list explains the next step; errors shown inline in red under the item
- Touch behaviour: same controls, no hover-only actions

## Imagery
Only the scraped place photos, as 64px square thumbnails.

## Sections or screens
1. Header - title, live activity + countdown, Stop, Start (N)
2. Import - textarea, drop zone, redo checkbox, Add to queue
3. Settings - numeric inputs applied on Start
4. Progress - finished count, photos saved, ETA, stacked status bar, filter tabs, item list
5. Activity log

## Tokens
CSS custom properties at the top of web/index.html (`:root` and dark-mode media query).

## Never
Gradients, glass, emoji icons, decorative illustrations, colour that doesn't mean a status.
