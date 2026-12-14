"""W11: story statistics. Builds the year profile, listening eras and session archetypes from plays.

Runs as pipeline step 08, after the SQL marts, and also inside `site_data.fixture_marts`:
    uv run python -m pipeline.build_pipeline --from 08

Tables (all rebuilt on every run):
  mart_year_profile       one row per year: volume, diversity, habits, top artist and genre
  mart_eras               contiguous runs of years with a similar style mix, named by what defines them
  mart_era_artist         the top artists of each era, with their lift over the whole history
  mart_session_archetype  sessions per year and archetype (deep dive, marathon, crate digging, ...)
  mart_parent_year        parent-genre share per year, for the Story page's stream graph

Thresholds were calibrated on the real history on 2026-12-14 (18,946 sessions, 2007 to 2026). They are
constants on purpose, so a rebuild with more data does not change what an archetype means.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Sequence

import duckdb

# Eras: split years where the style mix changes. A further split must explain at least this share
# of the total variation, or the search stops. Real data: K=5 (the next split explains only 3.4%).
ERA_MIN_GAIN = 0.05
ERA_MIN_YEARS = 2
ERA_MAX = 7
# A style or artist names an era only when it is big enough to matter inside it.
ERA_STYLE_MIN_SHARE = 0.03
ERA_SIGNATURE_POOL = 20  # signature artist: highest lift among the era's top 20 by plays
ERA_TOP_ARTISTS = 5

# Session archetypes, checked in this order (first match wins). Real-data quantiles: median session
# 3 plays and 13 minutes, p90 18 plays and 70 minutes, p90 skip rate 0.5.
DEEP_DIVE_MIN_PLAYS = 5
DEEP_DIVE_ARTIST_SHARE = 0.6
MARATHON_MIN_MINUTES = 60
MARATHON_MIN_PLAYS = 15
CRATE_DIG_MIN_EVENTS = 5
CRATE_DIG_SKIP_RATE = 0.5
NIGHT_HOURS = (0, 5)  # start hour in [0, 5) local
QUICK_HIT_MAX_PLAYS = 3
ARCHETYPES = ["Deep dive", "Marathon", "Crate digging", "Night owl", "Quick hit", "Steady set"]


# ---------------------------------------------------------------- eras (pure functions)

def _sse(vectors: Sequence[Sequence[float]], i: int, j: int) -> float:
    seg = vectors[i:j]
    n = len(seg)
    total = 0.0
    for k in range(len(seg[0])):
        mean = sum(v[k] for v in seg) / n
        total += sum((v[k] - mean) ** 2 for v in seg)
    return total


def segment(vectors: Sequence[Sequence[float]], k: int, min_len: int = ERA_MIN_YEARS) -> tuple[float, list[tuple[int, int]]]:
    """Best split of the rows into k contiguous runs (each at least min_len) by within-run squared error.
    Returns (error, [(start, end_exclusive), ...]). Exact dynamic programme; n is ~20 years."""
    n = len(vectors)
    if k * min_len > n:
        raise ValueError(f"cannot split {n} rows into {k} runs of at least {min_len}")
    inf = float("inf")
    cost = [[inf] * (n + 1) for _ in range(n + 1)]
    for i in range(n):
        for j in range(i + min_len, n + 1):
            cost[i][j] = _sse(vectors, i, j)
    best = [[inf] * (n + 1) for _ in range(k + 1)]
    back = [[0] * (n + 1) for _ in range(k + 1)]
    best[0][0] = 0.0
    for kk in range(1, k + 1):
        for j in range(1, n + 1):
            for i in range(j - min_len + 1):
                c = best[kk - 1][i] + cost[i][j]
                if c < best[kk][j]:
                    best[kk][j], back[kk][j] = c, i
    runs, j = [], n
    for kk in range(k, 0, -1):
        i = back[kk][j]
        runs.append((i, j))
        j = i
    return best[k][n], runs[::-1]


def choose_eras(vectors: Sequence[Sequence[float]], min_gain: float = ERA_MIN_GAIN,
                min_len: int = ERA_MIN_YEARS, max_eras: int = ERA_MAX) -> list[tuple[int, int]]:
    """Add eras while each extra split explains at least min_gain of the total variation."""
    n = len(vectors)
    if n < 2 * min_len:
        return [(0, n)]
    total = _sse(vectors, 0, n)
    if total == 0:
        return [(0, n)]
    chosen = [(0, n)]
    prev = total
    for k in range(2, min(max_eras, n // min_len) + 1):
        err, runs = segment(vectors, k, min_len)
        if (prev - err) / total < min_gain:
            break
        chosen, prev = runs, err
    return chosen


# ---------------------------------------------------------------- tables

YEAR_PROFILE_SQL = f"""
CREATE OR REPLACE TABLE mart_year_profile AS
WITH p AS (
    SELECT *, year(started_at_local) AS year FROM plays
),
bounds AS (SELECT min(started_at_local::DATE) AS lo, max(started_at_local::DATE) AS hi FROM p),
span AS (
    -- days of the year inside the whole history: only the first and last year can be partial
    SELECT year, count(DISTINCT started_at_local::DATE) AS active_days,
           least(any_value(hi), make_date(year::INT, 12, 31))
             - greatest(any_value(lo), make_date(year::INT, 1, 1)) + 1 AS covered_days,
           make_date(year::INT, 12, 31) - make_date(year::INT, 1, 1) + 1 AS year_days
    FROM p, bounds GROUP BY 1
),
ay AS (SELECT year, artist_id, count(*) AS n FROM p GROUP BY 1, 2),
yt AS (SELECT year, sum(n) AS total FROM ay GROUP BY 1),
ent AS (
    SELECT ay.year, -sum(n / total * ln(n / total)) AS h
    FROM ay JOIN yt USING (year) GROUP BY 1
),
top10 AS (
    SELECT year, sum(n) AS n FROM (
        SELECT *, row_number() OVER (PARTITION BY year ORDER BY n DESC, artist_id) AS r FROM ay
    ) WHERE r <= 10 GROUP BY 1
),
top_artist AS (
    SELECT year, arg_max(artist_id, n) AS artist_id, max(n) AS n FROM ay GROUP BY 1
),
gy AS (
    SELECT year, parent_genre, style, sum(plays_weighted) AS w FROM mart_genre_year GROUP BY 1, 2, 3
),
gent AS (
    SELECT gy.year, -sum(w / t * ln(w / t)) AS h
    FROM gy JOIN (SELECT year, sum(w) AS t FROM gy GROUP BY 1) USING (year)
    WHERE w > 0 GROUP BY 1
),
top_parent AS (
    SELECT year, arg_max(parent_genre, w) AS parent_genre, max(w) / sum(w) AS share
    FROM (SELECT year, parent_genre, sum(w) AS w FROM gy GROUP BY 1, 2) GROUP BY 1
),
top_style AS (
    SELECT year, arg_max(style, w) AS style FROM gy WHERE style <> parent_genre GROUP BY 1
),
habits AS (
    SELECT year,
           avg((hour(started_at_local) >= {NIGHT_HOURS[0]} AND hour(started_at_local) < {NIGHT_HOURS[1]})::INT) AS night_share,
           avg((dayofweek(started_at_local) IN (0, 6))::INT) AS weekend_share,
           avg(coalesce(shuffle, false)::INT) FILTER (WHERE source <> 'lastfm') AS shuffle_share,
           avg(dt.is_remix::INT) AS remix_share
    FROM p JOIN dim_track dt USING (track_id) GROUP BY 1
)
SELECT m.year,
       s.covered_days < s.year_days AS partial_year,
       s.covered_days,
       s.active_days,
       m.plays,
       round(m.plays / s.covered_days, 2) AS plays_per_day,
       round(m.listen_hours, 1) AS listen_hours,
       m.artists,
       m.new_artists,
       round(m.new_artists / m.artists, 3) AS new_artist_share,
       round(exp(e.h), 1) AS effective_artists,
       round(t.n / m.plays, 3) AS top10_share,
       round(exp(g.h), 1) AS effective_styles,
       sk.skip_rate,
       round(h.night_share, 3) AS night_share,
       round(h.weekend_share, 3) AS weekend_share,
       round(h.shuffle_share, 3) AS shuffle_share,
       round(h.remix_share, 3) AS remix_share,
       se.median_minutes AS median_session_minutes,
       a.name AS top_artist,
       ta.n AS top_artist_plays,
       tp.parent_genre AS top_parent_genre,
       round(tp.share, 3) AS top_parent_share,
       ts.style AS top_style
FROM mart_year m
JOIN span s USING (year)
JOIN ent e USING (year)
JOIN top10 t USING (year)
JOIN top_artist ta USING (year)
JOIN dim_artist a ON a.artist_id = ta.artist_id
LEFT JOIN gent g USING (year)
LEFT JOIN top_parent tp USING (year)
LEFT JOIN top_style ts USING (year)
LEFT JOIN mart_skip_rate sk USING (year)
LEFT JOIN mart_sessions_year se USING (year)
LEFT JOIN habits h USING (year)
ORDER BY m.year
"""

SESSION_FEATURES_SQL = """
WITH per_artist AS (
    SELECT session_id, artist_id, count(*) AS n FROM plays GROUP BY 1, 2
),
top AS (SELECT session_id, max(n) AS top_n FROM per_artist GROUP BY 1)
SELECT s.session_id, year(s.started_at_local) AS year, hour(s.started_at_local) AS start_hour,
       s.n_plays, s.n_skips, epoch(s.ended_at_utc - s.started_at_utc) / 60.0 AS minutes,
       s.listen_ms, coalesce(t.top_n, 0) AS top_n
FROM sessions s LEFT JOIN top t USING (session_id)
"""


def archetype(n_plays: int, n_skips: int, minutes: float, start_hour: int, top_artist_plays: int) -> str:
    """The first archetype a session matches, in ARCHETYPES order."""
    if n_plays >= DEEP_DIVE_MIN_PLAYS and top_artist_plays / n_plays >= DEEP_DIVE_ARTIST_SHARE:
        return "Deep dive"
    if minutes >= MARATHON_MIN_MINUTES and n_plays >= MARATHON_MIN_PLAYS:
        return "Marathon"
    events = n_plays + n_skips
    if events >= CRATE_DIG_MIN_EVENTS and n_skips / events >= CRATE_DIG_SKIP_RATE:
        return "Crate digging"
    if NIGHT_HOURS[0] <= start_hour < NIGHT_HOURS[1]:
        return "Night owl"
    if n_plays <= QUICK_HIT_MAX_PLAYS:
        return "Quick hit"
    return "Steady set"


def build_archetypes(con: duckdb.DuckDBPyConnection) -> None:
    agg: dict[tuple[int, str], list[float]] = defaultdict(lambda: [0, 0, 0.0])
    for _sid, year, hour, n_plays, n_skips, minutes, listen_ms, top_n in con.execute(SESSION_FEATURES_SQL).fetchall():
        if n_plays == 0:
            continue  # all-skip sessions have no plays to describe
        a = agg[(year, archetype(n_plays, n_skips, minutes, hour, top_n))]
        a[0] += 1
        a[1] += n_plays
        a[2] += listen_ms / 3.6e6
    con.execute("""CREATE OR REPLACE TABLE mart_session_archetype (
        year BIGINT, archetype VARCHAR, archetype_order INTEGER, sessions BIGINT, plays BIGINT,
        listen_hours DOUBLE, session_share DOUBLE, hour_share DOUBLE)""")
    rows = [(y, name, ARCHETYPES.index(name), int(v[0]), int(v[1]), round(v[2], 2)) for (y, name), v in agg.items()]
    if rows:
        con.executemany("INSERT INTO mart_session_archetype VALUES (?, ?, ?, ?, ?, ?, NULL, NULL)", rows)
    con.execute("""UPDATE mart_session_archetype m SET
        session_share = round(m.sessions / t.s, 4), hour_share = round(m.listen_hours / nullif(t.h, 0), 4)
        FROM (SELECT year, sum(sessions) AS s, sum(listen_hours) AS h FROM mart_session_archetype GROUP BY 1) t
        WHERE t.year = m.year""")


def _style_vectors(con: duckdb.DuckDBPyConnection) -> tuple[list[int], list[str], list[list[float]], list[float]]:
    rows = con.execute("""SELECT year, parent_genre || ' / ' || style AS g, sum(plays_weighted)
                          FROM mart_genre_year GROUP BY 1, 2""").fetchall()
    years = sorted({r[0] for r in rows})
    styles = sorted({r[1] for r in rows})
    w = {(y, g): v for y, g, v in rows}
    vectors, totals = [], []
    for y in years:
        v = [w.get((y, g), 0.0) for g in styles]
        t = sum(v)
        totals.append(t)
        vectors.append([x / t if t else 0.0 for x in v])
    return years, styles, vectors, totals


def build_eras(con: duckdb.DuckDBPyConnection) -> None:
    con.execute("""CREATE OR REPLACE TABLE mart_eras (
        era INTEGER, start_year BIGINT, end_year BIGINT, years INTEGER, plays BIGINT, listen_hours DOUBLE,
        top_parent_genre VARCHAR, top_parent_share DOUBLE, top_style VARCHAR, top_style_share DOUBLE,
        signature_style VARCHAR, signature_parent VARCHAR, signature_share DOUBLE, signature_lift DOUBLE,
        top_artist VARCHAR, top_artist_plays BIGINT, signature_artist VARCHAR, signature_artist_lift DOUBLE,
        shift_from_previous DOUBLE)""")
    con.execute("""CREATE OR REPLACE TABLE mart_era_artist (
        era INTEGER, rank INTEGER, artist VARCHAR, plays BIGINT, era_share DOUBLE, lift DOUBLE)""")
    years, styles, vectors, totals = _style_vectors(con)
    if not years:
        return
    runs = choose_eras(vectors)
    grand = sum(totals)
    overall = [sum(v[k] * t for v, t in zip(vectors, totals)) / grand for k in range(len(styles))]

    artist_rows = con.execute("""SELECT year(p.started_at_local) AS y, a.name, count(*) FROM plays p
                                 JOIN dim_artist a USING (artist_id) GROUP BY 1, 2""").fetchall()
    artist_total: dict[str, int] = defaultdict(int)
    for _y, name, n in artist_rows:
        artist_total[name] += n
    all_plays = sum(artist_total.values())
    vol = {r[0]: r[1:] for r in con.execute("SELECT year, plays, listen_hours FROM mart_year").fetchall()}

    prev_mix = None
    for era, (i, j) in enumerate(runs, 1):
        ys = years[i:j]
        wsum = sum(totals[i:j])
        mix = [sum(vectors[r][k] * totals[r] for r in range(i, j)) / wsum for k in range(len(styles))]
        parents: dict[str, float] = defaultdict(float)
        for g, s in zip(styles, mix):
            parents[g.split(" / ")[0]] += s
        top_parent = max(parents, key=parents.get)
        specific = [(s, g) for g, s in zip(styles, mix) if g.split(" / ")[0] != g.split(" / ")[1]]
        top_style_share, top_style = max(specific) if specific else (0.0, None)
        cands = [(s / o, s, g) for g, s, o in zip(styles, mix, overall)
                 if s >= ERA_STYLE_MIN_SHARE and o > 0 and g.split(" / ")[0] != g.split(" / ")[1]]
        lift, sig_share, sig = max(cands) if cands else (None, None, None)

        era_artists: dict[str, int] = defaultdict(int)
        for y, name, n in artist_rows:
            if ys[0] <= y <= ys[-1]:
                era_artists[name] += n
        era_plays = sum(era_artists.values())
        ranked = sorted(era_artists.items(), key=lambda kv: (-kv[1], kv[0]))
        top_artist, top_n = ranked[0] if ranked else (None, 0)
        lifts = [((n / era_plays) / (artist_total[a] / all_plays), a) for a, n in ranked[:ERA_SIGNATURE_POOL]]
        sig_artist_lift, sig_artist = max(lifts) if lifts else (None, None)
        for rank, (a, n) in enumerate(ranked[:ERA_TOP_ARTISTS], 1):
            con.execute("INSERT INTO mart_era_artist VALUES (?, ?, ?, ?, ?, ?)",
                        [era, rank, a, n, round(n / era_plays, 4),
                         round((n / era_plays) / (artist_total[a] / all_plays), 2)])

        shift = None
        if prev_mix is not None:
            shift = round(0.5 * sum(abs(a - b) for a, b in zip(mix, prev_mix)), 3)  # total variation distance
        prev_mix = mix
        plays = sum(vol[y][0] for y in ys if y in vol)
        hours = sum(vol[y][1] for y in ys if y in vol)
        con.execute(
            "INSERT INTO mart_eras VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [era, ys[0], ys[-1], len(ys), plays, round(hours, 1), top_parent, round(parents[top_parent], 3),
             top_style.split(" / ")[1] if top_style else None, round(top_style_share, 3),
             sig.split(" / ")[1] if sig else None, sig.split(" / ")[0] if sig else None,
             round(sig_share, 3) if sig else None, round(lift, 2) if lift else None,
             top_artist, top_n, sig_artist, round(sig_artist_lift, 2) if sig_artist_lift else None, shift])


PARENT_YEAR_SQL = """
CREATE OR REPLACE TABLE mart_parent_year AS
SELECT year, parent_genre, round(sum(plays_weighted), 1) AS plays_weighted,
       round(sum(plays_weighted) / sum(sum(plays_weighted)) OVER (PARTITION BY year), 4) AS share
FROM mart_genre_year GROUP BY 1, 2 ORDER BY 1, 2
"""


def run(con: duckdb.DuckDBPyConnection) -> None:
    con.execute(YEAR_PROFILE_SQL)
    con.execute(PARENT_YEAR_SQL)  # small enough for the Story page's first load (genre_year is ~290 KB)
    build_eras(con)
    build_archetypes(con)


def entropy(counts: Sequence[float]) -> float:
    """Shannon entropy (nats) of a count vector; exp() of it is the 'effective number' used above."""
    total = sum(counts)
    return -sum(c / total * math.log(c / total) for c in counts if c > 0) if total else 0.0
