"""W11: mart_insights. Candidate facts about the listening history, ranked by how unusual they are.

Runs as pipeline step 08b, after pipeline/story.py:
    uv run python -m pipeline.build_pipeline --from 08

Every fact is scored against Charlie's own baseline, never a global norm:
  - year outliers: a year's rate against the other full years (z-score; partial years are skipped),
  - superlatives (biggest binge, longest comeback, ...): the top item against the whole distribution
    of its kind (z-score of log counts),
  - shifts (era changes, genre surges, archetype peaks): the change against all changes of that kind.
The headline and body are templates filled from the data, so copy always matches the current build.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence

import duckdb

MAX_ROWS = 100
YEAR_Z_MIN = 1.5  # a year outlier must be this far from the other full years
SCORE_CAP = 6.0
TOP10_MAX_PER_KIND = 3
MIN_YEARS_FOR_Z = 5
STYLE_SURGE_MIN_SHARE = 0.03  # a genre surge must reach this share of the year
COMEBACK_MIN_PLAYS = 50
SURGE_MIN_RATIO = 2.0  # a genre surge at least doubles its share

# metric -> (label, unit formatter, text when high, text when low)
YEAR_METRICS: dict[str, tuple[str, Callable[[float], str], str, str]] = {
    "plays_per_day": ("plays a day", lambda v: f"{v:.1f}",
                      "{year} was your busiest listening year: {value} plays a day, against {baseline} in a typical year.",
                      "{year} was your quietest year: {value} plays a day, against {baseline} in a typical year."),
    "effective_artists": ("effective artists", lambda v: f"{v:.0f}",
                          "{year} was your most spread-out year, as varied as {value} equally loved artists (typical: {baseline}).",
                          "{year} was your most focused year, as narrow as {value} equally loved artists (typical: {baseline})."),
    "top10_share": ("share of plays from your top 10 artists", lambda v: f"{100 * v:.0f}%",
                    "In {year} your top 10 artists took {value} of your plays (typical: {baseline}).",
                    "In {year} your top 10 artists took only {value} of your plays (typical: {baseline})."),
    "new_artist_share": ("share of artists heard for the first time", lambda v: f"{100 * v:.0f}%",
                         "{year} was a discovery year: {value} of the artists you played were new to you (typical: {baseline}).",
                         "{year} was a loyal year: only {value} of the artists you played were new (typical: {baseline})."),
    "effective_styles": ("effective styles", lambda v: f"{v:.0f}",
                         "{year} had your widest genre mix, about {value} styles in balance (typical: {baseline}).",
                         "{year} had your narrowest genre mix, about {value} styles in balance (typical: {baseline})."),
    "night_share": ("share of plays between midnight and 5 am", lambda v: f"{100 * v:.0f}%",
                    "{year} was your night-owl year: {value} of plays came between midnight and 5 am (typical: {baseline}).",
                    "In {year} you almost never listened after midnight: {value} of plays (typical: {baseline})."),
    "weekend_share": ("share of plays on weekends", lambda v: f"{100 * v:.0f}%",
                      "{year} was a weekend year: {value} of plays fell on Saturday or Sunday (typical: {baseline}).",
                      "{year} was a weekday year: only {value} of plays fell on weekends (typical: {baseline})."),
    "skip_rate": ("skip rate", lambda v: f"{100 * v:.0f}%",
                  "{year} was your pickiest year: you skipped {value} of Spotify tracks (typical: {baseline}).",
                  "{year} was your most patient year: you skipped only {value} of Spotify tracks (typical: {baseline})."),
    "shuffle_share": ("share of Spotify plays on shuffle", lambda v: f"{100 * v:.0f}%",
                      "{year} was your shuffle year: {value} of Spotify plays were on shuffle (typical: {baseline}).",
                      "In {year} you picked almost every track yourself: {value} on shuffle (typical: {baseline})."),
    "remix_share": ("share of plays that were remixes", lambda v: f"{100 * v:.0f}%",
                    "{year} was your remix year: {value} of plays were remixes (typical: {baseline}).",
                    "{year} stuck to originals: only {value} of plays were remixes (typical: {baseline})."),
    "median_session_minutes": ("median session length", lambda v: f"{v:.0f} minutes",
                               "In {year} your sessions ran long: a median of {value} (typical: {baseline}).",
                               "In {year} your sessions were short: a median of {value} (typical: {baseline})."),
}


def zscore(value: float, others: Sequence[float]) -> float | None:
    """z of value against the other values (sample standard deviation). None when undefined."""
    vals = [v for v in others if v is not None]
    if len(vals) < 2:
        return None
    mean = sum(vals) / len(vals)
    sd = math.sqrt(sum((v - mean) ** 2 for v in vals) / (len(vals) - 1))
    return None if sd == 0 else (value - mean) / sd


def top_z(values: Sequence[float]) -> float | None:
    """z of the largest value against the whole distribution, on a log scale (counts are skewed)."""
    logs = [math.log1p(v) for v in values if v is not None and v >= 0]
    if len(logs) < MIN_YEARS_FOR_Z:
        return None
    return zscore(max(logs), logs)


def _fact(kind, subject, year, value, baseline, z, headline, body=""):
    score = min(abs(z), SCORE_CAP) if z is not None else 0.0
    return {"kind": kind, "subject": subject, "year": year, "value": value, "baseline": baseline,
            "z": None if z is None else round(z, 2), "score": round(score, 3), "headline": headline, "body": body}


def year_outliers(con: duckdb.DuckDBPyConnection) -> list[dict]:
    rows = con.execute(f"SELECT year, partial_year, {', '.join(YEAR_METRICS)} FROM mart_year_profile ORDER BY year").fetchall()
    full = [r for r in rows if not r[1]]
    out = []
    for idx, metric in enumerate(YEAR_METRICS, 2):
        label, fmt, high, low = YEAR_METRICS[metric]
        series = [(r[0], r[idx]) for r in full if r[idx] is not None]
        if len(series) < MIN_YEARS_FOR_Z:
            continue
        # only the most extreme year in each direction: the copy says "your busiest year", so it must be true
        extremes = {max(series, key=lambda t: (t[1], -t[0])), min(series, key=lambda t: (t[1], t[0]))}
        for year, v in sorted(extremes):
            others = [w for y, w in series if y != year]
            z = zscore(v, others)
            if z is None or abs(z) < YEAR_Z_MIN:
                continue
            base = sorted(others)[len(others) // 2]  # median of the other full years
            text = (high if z > 0 else low).format(year=year, value=fmt(v), baseline=fmt(base))
            out.append(_fact(f"year_{metric}", label, year, v, base, z, text))
    return out


def superlatives(con: duckdb.DuckDBPyConnection) -> list[dict]:
    out = []
    binges = con.execute("""SELECT b.window_plays, b.window_start, t.title, a.name FROM mart_binge b
        JOIN dim_track t USING (track_id) JOIN dim_artist a ON a.artist_id = t.primary_artist_id
        ORDER BY b.window_plays DESC, b.window_start, t.title""").fetchall()
    if binges:
        n, start, title, artist = binges[0]
        z = top_z([b[0] for b in binges])
        out.append(_fact("binge", f"{title} by {artist}", start.year, n, None, z,
                         f"Your biggest binge: {title} by {artist}, {n} plays in two weeks from {start:%B %d, %Y}.",
                         f"Out of {len(binges)} binges, none came close."))

    arcs = con.execute("""SELECT a.name, x.years_active, x.plays, x.first_year, x.last_year FROM mart_artist_arc x
        JOIN dim_artist a USING (artist_id) ORDER BY x.years_active DESC, x.plays DESC, a.name""").fetchall()
    if arcs:
        name, years, plays, first, last = arcs[0]
        span = last - first + 1
        z = top_z([r[1] for r in arcs])
        tied = [r[0] for r in arcs if r[1] == years]
        if len(tied) > 1:
            others = ", ".join(tied[1:4]) + (f" and {len(tied) - 4} more" if len(tied) > 4 else "")
            headline = (f"{name} leads your most constant artists: played in {years} of {span} years, "
                        f"with {plays:,} plays in all.")
            body = f"Just as constant: {others}."
        else:
            headline = f"{name} is your most constant artist: played in {years} of {span} years, {plays:,} plays in all."
            body = ""
        out.append(_fact("staple", name, None, years, None, z, headline, body))

    comebacks = con.execute("""SELECT a.name, x.longest_gap_years, x.comeback_year, x.plays FROM mart_artist_arc x
        JOIN dim_artist a USING (artist_id) WHERE x.comeback_year IS NOT NULL AND x.plays >= ?
        ORDER BY x.longest_gap_years DESC, x.plays DESC, a.name""", [COMEBACK_MIN_PLAYS]).fetchall()
    gaps = [r[0] for r in con.execute("SELECT longest_gap_years FROM mart_artist_arc WHERE plays >= ?",
                                      [COMEBACK_MIN_PLAYS]).fetchall()]
    if comebacks:
        name, gap, year, plays = comebacks[0]
        out.append(_fact("comeback", name, year, gap, None, top_z(gaps),
                         f"The longest comeback: {name} returned in {year} after {gap} silent years."))

    anthems = con.execute("""SELECT e.later_plays, e.window_plays, e.window_start, t.title, a.name
        FROM mart_earworm_halflife e JOIN dim_track t USING (track_id)
        JOIN dim_artist a ON a.artist_id = t.primary_artist_id WHERE e.archetype = 'Canonized Anthem'
        ORDER BY e.later_plays DESC, t.title""").fetchall()
    if anthems:
        later, window, start, title, artist = anthems[0]
        z = top_z([r[0] for r in con.execute("SELECT later_plays FROM mart_earworm_halflife").fetchall()])
        out.append(_fact("anthem", f"{title} by {artist}", start.year, later, window, z,
                         f"{title} by {artist} outlived its binge: {window} plays in two weeks in {start.year}, "
                         f"then {later} more since."))
    return out


def era_facts(con: duckdb.DuckDBPyConnection) -> list[dict]:
    eras = con.execute("""SELECT era, start_year, end_year, top_parent_genre, signature_style, signature_artist,
        signature_artist_lift, shift_from_previous FROM mart_eras ORDER BY era""").fetchall()
    out = []
    shifts = [e[7] for e in eras if e[7] is not None]
    prev = None
    for era, start, end, parent, style, artist, lift, shift in eras:
        if shift is not None and prev is not None:
            z = zscore(shift, [s for s in shifts if s != shift]) if len(shifts) > 2 else None
            out.append(_fact("era_shift", f"era {era}", start, shift, None, z if z is not None else 1.0,
                             f"Your taste turned in {start}: {round(100 * shift)}% of your genre mix changed "
                             f"from {prev[1]}–{prev[2]} to {start}–{end}.",
                             f"The new era leans {parent}" + (f", with {style} as its signature sound." if style else ".")))
        if artist and lift:
            out.append(_fact("era_artist", artist, start, lift, 1.0, math.log2(lift) if lift > 1 else 0.0,
                             f"{artist} defines {start}–{end}: {lift:.1f}× more of your listening then than across all years."))
        prev = (era, start, end)
    return out


def genre_surges(con: duckdb.DuckDBPyConnection) -> list[dict]:
    """The biggest one-year jump of each style that at least doubled and reached STYLE_SURGE_MIN_SHARE,
    scored against every jump of a style that mattered (3%+ share in either year)."""
    rows = con.execute("""WITH s AS (
            SELECT year, style, parent_genre, sum(plays_weighted) / sum(sum(plays_weighted)) OVER (PARTITION BY year) AS share
            FROM mart_genre_year WHERE style <> parent_genre GROUP BY 1, 2, 3)
        SELECT year, style, parent_genre, share, coalesce(lag(share) OVER (PARTITION BY style ORDER BY year), 0) AS prev
        FROM s ORDER BY year, style""").fetchall()
    first_year = min((r[0] for r in rows), default=None)
    jumps = [share - prev for y, _s, _p, share, prev in rows
             if y != first_year and max(share, prev) >= STYLE_SURGE_MIN_SHARE]
    best: dict[str, tuple] = {}
    for year, style, parent, share, prev in rows:
        if year == first_year or share < STYLE_SURGE_MIN_SHARE or share < SURGE_MIN_RATIO * prev:
            continue
        if style not in best or share - prev > best[style][3] - best[style][4]:
            best[style] = (year, style, parent, share, prev)
    out = []
    for year, style, parent, share, prev in best.values():
        z = zscore(share - prev, jumps)
        if z is None or z < YEAR_Z_MIN:
            continue
        verb = "arrived" if prev < STYLE_SURGE_MIN_SHARE else "surged"
        out.append(_fact("genre_surge", style, year, round(share, 3), round(prev, 3), z,
                         f"{style.capitalize()} {verb} in {year}: from {100 * prev:.0f}% to "
                         f"{100 * share:.0f}% of your listening in one year.", f"Part of {parent}."))
    return out


ARCHETYPE_PLURAL = {"Deep dive": "deep dives", "Marathon": "marathons", "Crate digging": "crate-digging sessions",
                    "Night owl": "night-owl sessions", "Quick hit": "quick hits", "Steady set": "steady sets"}


def archetype_peaks(con: duckdb.DuckDBPyConnection) -> list[dict]:
    rows = con.execute("""SELECT m.year, m.archetype, m.session_share FROM mart_session_archetype m
        JOIN mart_year_profile p USING (year) WHERE NOT p.partial_year ORDER BY m.archetype, m.year""").fetchall()
    out = []
    for arche in sorted({r[1] for r in rows}):
        series = [(y, s) for y, a, s in rows if a == arche]
        if len(series) < MIN_YEARS_FOR_Z:
            continue
        year, share = max(series, key=lambda t: (t[1], -t[0]))
        z = zscore(share, [s for y, s in series if y != year])
        if z is None or z < YEAR_Z_MIN:
            continue
        base = sorted(s for y, s in series if y != year)[(len(series) - 1) // 2]
        out.append(_fact("archetype_peak", arche, year, share, base, z,
                         f"{year} was the year of {ARCHETYPE_PLURAL.get(arche, arche.lower())}: {100 * share:.0f}% of your sessions "
                         f"(typical: {100 * base:.0f}%)."))
    return out


def rank(facts: list[dict], max_rows: int = MAX_ROWS, top: int = 10, per_kind: int = TOP10_MAX_PER_KIND) -> list[dict]:
    """Order by score, but let no kind take more than per_kind of the first `top` places."""
    ordered = sorted(facts, key=lambda f: (-f["score"], f["kind"], str(f["subject"]), f["year"] or 0))
    head, rest, counts = [], [], {}
    for f in ordered:
        if len(head) < top and counts.get(f["kind"], 0) < per_kind:
            head.append(f)
            counts[f["kind"]] = counts.get(f["kind"], 0) + 1
        else:
            rest.append(f)
    return (head + rest)[:max_rows]


def run(con: duckdb.DuckDBPyConnection) -> None:
    facts = year_outliers(con) + superlatives(con) + era_facts(con) + genre_surges(con) + archetype_peaks(con)
    con.execute("""CREATE OR REPLACE TABLE mart_insights (
        rank INTEGER, kind VARCHAR, subject VARCHAR, year BIGINT, value DOUBLE, baseline DOUBLE,
        z DOUBLE, score DOUBLE, headline VARCHAR, body VARCHAR)""")
    for i, f in enumerate(rank(facts), 1):
        con.execute("INSERT INTO mart_insights VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [i, f["kind"], f["subject"], f["year"], f["value"], f["baseline"], f["z"], f["score"],
                     f["headline"], f["body"]])
