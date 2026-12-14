"""W11 acceptance: mart_insights (pipeline/insights.py)."""

import pytest
from helpers import scalar

from pipeline import insights
from pipeline.site_data import fixture_marts


def test_zscore():
    assert insights.zscore(5.0, [1.0, 2.0, 3.0]) == pytest.approx(3.0)
    assert insights.zscore(1.0, [2.0, 2.0]) is None  # no spread
    assert insights.zscore(1.0, [2.0]) is None


def test_top_z_needs_enough_values():
    assert insights.top_z([1, 2, 3]) is None
    assert insights.top_z([1, 1, 1, 1, 50]) > 1.5


def _f(kind, score):
    return {"kind": kind, "subject": kind, "year": None, "score": score}


def test_rank_caps_one_kind_in_the_top():
    facts = [_f("a", 10 - i * 0.1) for i in range(6)] + [_f("b", 1.0), _f("c", 0.5)]
    ranked = insights.rank(facts, top=5, per_kind=3)
    assert [f["kind"] for f in ranked[:5]] == ["a", "a", "a", "b", "c"]
    assert len(ranked) == len(facts)
    assert len(insights.rank(facts, max_rows=4)) == 4


@pytest.fixture(scope="module")
def con(fixture_db_path):
    return fixture_marts(fixture_db_path)


def test_insights_table(con):
    n = scalar(con, "SELECT count(*) FROM mart_insights")
    assert 0 < n <= insights.MAX_ROWS
    assert scalar(con, "SELECT count(DISTINCT rank) FROM mart_insights") == n
    assert scalar(con, "SELECT count(*) FROM mart_insights WHERE headline IS NULL OR headline = ''") == 0
    assert scalar(con, "SELECT count(*) FROM mart_insights WHERE headline LIKE '%{%'") == 0  # every template filled
    assert scalar(con, "SELECT max(score) FROM mart_insights") <= insights.SCORE_CAP
    worst = scalar(con, "SELECT max(c) FROM (SELECT kind, count(*) c FROM mart_insights WHERE rank <= 10 GROUP BY 1)")
    assert worst <= insights.TOP10_MAX_PER_KIND


def test_year_outliers_skip_partial_years(con):
    bad = scalar(con, """SELECT count(*) FROM mart_insights i JOIN mart_year_profile p USING (year)
                         WHERE i.kind LIKE 'year_%' AND p.partial_year""")
    assert bad == 0


def test_superlatives_present(con):
    kinds = {k for (k,) in con.execute("SELECT DISTINCT kind FROM mart_insights").fetchall()}
    assert {"binge", "staple"} <= kinds
