"""W11 acceptance: year profile, eras and session archetypes (pipeline/story.py)."""

from itertools import pairwise

import pytest
from helpers import scalar

from pipeline import story
from pipeline.site_data import fixture_marts

# ---------------------------------------------------------------- pure functions

def test_segment_finds_obvious_break():
    a, b = [1.0, 0.0], [0.0, 1.0]
    err, runs = story.segment([a, a, a, b, b, b], 2)
    assert runs == [(0, 3), (3, 6)]
    assert err == pytest.approx(0.0)


def test_segment_respects_min_length():
    a, b = [1.0, 0.0], [0.0, 1.0]
    _err, runs = story.segment([a, b, b, b, b, b], 2, min_len=2)
    assert all(j - i >= 2 for i, j in runs)
    with pytest.raises(ValueError):
        story.segment([a, b, a], 2, min_len=2)


def test_choose_eras_stops_when_gain_is_small():
    a, b, c = [1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]
    assert story.choose_eras([a] * 4 + [b] * 4 + [c] * 4) == [(0, 4), (4, 8), (8, 12)]
    assert story.choose_eras([a] * 6) == [(0, 6)]  # no variation: one era
    assert story.choose_eras([a, b, a]) == [(0, 3)]  # too short to split into two runs of 2


def test_archetype_order():
    assert story.archetype(10, 0, 30, 14, 7) == "Deep dive"
    assert story.archetype(20, 0, 90, 14, 3) == "Marathon"
    assert story.archetype(4, 6, 10, 14, 1) == "Crate digging"
    assert story.archetype(4, 0, 10, 2, 1) == "Night owl"
    assert story.archetype(2, 0, 5, 14, 1) == "Quick hit"
    assert story.archetype(8, 1, 40, 14, 2) == "Steady set"
    assert story.archetype(10, 0, 30, 2, 7) == "Deep dive"  # earlier archetypes win over the hour


def test_entropy():
    assert story.entropy([1, 1, 1, 1]) == pytest.approx(1.3862943611)
    assert story.entropy([5]) == 0.0
    assert story.entropy([]) == 0.0


# ---------------------------------------------------------------- fixture tables

@pytest.fixture(scope="module")
def con(fixture_db_path):
    return fixture_marts(fixture_db_path)


def test_year_profile_one_row_per_year(con):
    assert scalar(con, "SELECT count(*) FROM mart_year_profile") == scalar(con, "SELECT count(*) FROM mart_year")
    assert scalar(con, "SELECT count(*) FROM mart_year_profile WHERE effective_artists > artists") == 0
    assert scalar(con, "SELECT count(*) FROM mart_year_profile WHERE top10_share NOT BETWEEN 0 AND 1") == 0
    assert scalar(con, "SELECT count(*) FROM mart_year_profile WHERE top_artist IS NULL") == 0
    # only the first and last year of the history can be partial
    partial = con.execute("SELECT year FROM mart_year_profile WHERE partial_year ORDER BY year").fetchall()
    lo, hi = con.execute("SELECT min(year), max(year) FROM mart_year_profile").fetchone()
    assert {y for (y,) in partial} <= {lo, hi}


def test_eras_are_contiguous_and_cover_every_year(con):
    eras = con.execute("SELECT start_year, end_year, years FROM mart_eras ORDER BY era").fetchall()
    years = [y for (y,) in con.execute("SELECT DISTINCT year FROM mart_genre_year ORDER BY 1").fetchall()]
    assert eras, "no eras"
    assert eras[0][0] == years[0] and eras[-1][1] == years[-1]
    for (_s1, e1, _n1), (s2, _e2, _n2) in pairwise(eras):
        assert s2 == e1 + 1
    assert sum(n for *_x, n in eras) == len(years)
    assert len(eras) <= story.ERA_MAX
    if len(eras) > 1:
        assert all(n >= story.ERA_MIN_YEARS for *_x, n in eras)


def test_era_names_and_artists(con):
    assert scalar(con, "SELECT count(*) FROM mart_eras WHERE top_parent_genre IS NULL OR top_artist IS NULL") == 0
    assert scalar(con, "SELECT count(*) FROM mart_eras WHERE era > 1 AND shift_from_previous IS NULL") == 0
    assert scalar(con, "SELECT max(rank) FROM mart_era_artist") <= story.ERA_TOP_ARTISTS


def test_archetypes_cover_every_session_with_plays(con):
    sessions = scalar(con, "SELECT count(*) FROM sessions WHERE n_plays > 0")
    assert scalar(con, "SELECT sum(sessions) FROM mart_session_archetype") == sessions
    assert scalar(con, "SELECT count(*) FROM mart_session_archetype WHERE archetype NOT IN "
                       "('Deep dive', 'Marathon', 'Crate digging', 'Night owl', 'Quick hit', 'Steady set')") == 0
    bad = scalar(con, "SELECT count(*) FROM (SELECT year, sum(session_share) s FROM mart_session_archetype "
                      "GROUP BY 1) WHERE abs(s - 1) > 0.01")
    assert bad == 0
