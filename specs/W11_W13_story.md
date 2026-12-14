# W11 stats and W13 story

Approved by Charlie on 2026-12-14: story text may live in the public repo, the real database may be
copied to the cloud for aggregate-only calibration, and the Story page replaces the home page.

## Goal
Turn the marts into a told story: when your taste changed (eras), how varied each year was, what
kind of listening sessions you have, and a ranked list of the most unusual facts in 19.5 years.
The Story page leads with those, and the current home dashboard moves to an Overview page.

## Do not build
- New data fetches or API calls.
- Changes to the existing chapter pages (Artists, Songs, Genres, Habits, Places, Explorer).
- Free-form generated prose that goes stale after a rebuild: copy is written as templates and filled
  from the marts at build time, so the numbers always match the data.

## Slices
| Slice | Tag | What | Target files |
|---|---|---|---|
| 16 | CORE / DATA | `pipeline/story.py` (step 08): `mart_year_profile`, `mart_eras`, `mart_era_artist`, `mart_session_archetype` | `pipeline/story.py`, `tests/test_story.py`, `pipeline/build_pipeline.py`, `pipeline/site_data.py`, 4 loaders |
| 17 | CORE / DATA | `pipeline/insights.py` (step 08b): `mart_insights`, candidate facts scored against your own baseline, with headline and body text | `pipeline/insights.py`, `tests/test_insights.py`, `pipeline/build_pipeline.py`, `pipeline/site_data.py`, 1 loader |
| 18 | UI / VISUAL | Story page at `/` (eras, genre stream, archetypes, top insights); old home moves to `/overview` | `site/src/index.md`, `site/src/overview.md`, `site/observablehq.config.js`, `tests/test_site_pages.py` |

## Contracts
- Eras: contiguous runs of years, each at least 2 years, found by exact dynamic programming over
  yearly style-share vectors (parent / style). A split is kept only while it explains at least 5% of
  the total variation (max 7 eras). Each era is named by its top parent genre, its signature style
  (highest lift, at least 3% share) and its signature artist (highest lift among its top 20).
- Year profile: `effective_artists = exp(Shannon entropy)` of plays per artist, `effective_styles` the
  same over weighted styles, `top10_share`, `new_artist_share`, habits shares, `partial_year` when the
  year is cut by the first or last day of the history. Rates, not totals, are compared across years.
- Session archetypes, first match wins: Deep dive (5+ plays, one artist 60%+), Marathon (60+ min and
  15+ plays), Crate digging (5+ events, half skipped), Night owl (starts 00:00 to 04:59), Quick hit
  (1 to 3 plays), Steady set. Thresholds are constants calibrated on real quantiles (median session
  3 plays / 13 min, p90 18 plays / 70 min, p90 skip rate 0.5).
- Insights: each candidate fact carries `kind`, `subject`, `value`, `baseline`, `z` (or a percentile
  score for one-off facts), `score`, `headline`, `body`. Partial years are excluded from year
  outliers. At most 100 rows, ranked by score, no more than 3 from one kind in the top 10.

## Verify
`uv run pytest -q`, `uv run ruff check`, `npm run lint`, `cd site && npm run build`, and on the real
database `uv run python -m pipeline.build_pipeline --from 05` then the site build with `SITE_DB`.
