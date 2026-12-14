# Task Progress & Single-Slice Work Lock

> Rule: Mark only ONE task line at a time with the active work tag.
> `STATE.md` is the wave ledger. This file holds only the slices of the current wave. Completed
> slices move to `.spec/archive/HISTORY.md`.

- [x] **Slice 5** `[CORE / DATA]`: Real `build_pipeline` once the Spotify fetch completes; record counts and Gate checks (verified 2026-11-03, see STATE.md) — Target files: `STATE.md`, `docs/PROJECT.md` | Coords: [510, 520]
- [x] **Slice 6** `[UI / VISUAL]`: Real-data site build and deploy behind Access (deployed 2026-11-03, see STATE.md) — Target files: `site/src/*.md`, `site/observablehq.config.js`, `STATE.md` | Coords: [510, 560]
- [x] **Slice 14** `[CORE / DATA]` : Artist genre sheet export and import, spec `specs/W14_artist_sheet.md` (PR #44, issue #45) — Target files: `pipeline/artist_sheet.py`, `tests/test_artist_sheet.py`, `specs/W14_artist_sheet.md`, `.spec/PROGRESS.md` | Coords: [510, 570]
- [x] **Slice 15** `[UI / VISUAL]` : Artist genre sheet browser CSV export button, PR #49, issue #53 — Target files: `pipeline/site_data.py`, `site/src/artists.md`, `site/src/data/artist_genre_sheet.json.sh`, `tests/test_site_data.py`, `.spec/PROGRESS.md`, `.spec/SESSION_HANDOFF.md`, `.gitignore` | Coords: [510, 580]
- [x] **Slice 16: W11 story stats (year profile, eras, session archetypes)** [CORE / DATA] Target files: pipeline/story.py, tests/test_story.py, pipeline/build_pipeline.py, pipeline/site_data.py | (PR #73) | Verify: uv run pytest -q
- [x] **Slice 17: W11 mart_insights ranked facts** [CORE / DATA] Target files: pipeline/insights.py, tests/test_insights.py, pipeline/site_data.py, pipeline/build_pipeline.py | Verify: uv run pytest -q
- [x] **Slice 18: W13 Story home page** [UI / VISUAL] Target files: site/src/index.md, site/src/overview.md, site/observablehq.config.js, tests/test_site_pages.py | Verify: cd site && npm run build
