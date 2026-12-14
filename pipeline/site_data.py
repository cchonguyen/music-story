"""Mart rows for the site's data loaders. `uv run python -m pipeline.site_data <name>` prints JSON;
`--parquet <view>` writes one of PARQUET_EXPORTS as Parquet to stdout."""

from __future__ import annotations

import datetime as dt
import decimal
import importlib
import json
import os
import sys
import tempfile
from pathlib import Path

import duckdb

from pipeline import config

# The site only shows the top of these marts; trimming here keeps page data small on real history.
SITE_FILTERS = {
    "artist_year": "rank <= 50",
    "track_year": "rank <= 50",
    "binge": "window_plays >= 15",
    "genre_xray": "plays >= 2",
}
INPUT_TABLES = [
    "plays", "skips", "sessions", "dim_artist", "dim_album", "dim_track", "bridge_track_artist",
    "track_genre", "genre_map", "enr_deezer_track", "enr_lastfm_tags", "enr_spotify_artist",
    "enr_mb_artist", "enr_artist_genre_llm", "enr_discogs_artist", "fixture_scenarios",
]


# Python steps that build marts after the SQL marts (pipeline step 08 onward), in order.
POST_MART_STEPS = ["pipeline.story", "pipeline.insights"]


def _post_marts(con: duckdb.DuckDBPyConnection) -> None:
    for name in POST_MART_STEPS:
        importlib.import_module(name).run(con)


def _copy_fixture_inputs(con: duckdb.DuckDBPyConnection, fixture_db_path: Path) -> None:
    con.execute(f"ATTACH '{fixture_db_path}' AS fx (READ_ONLY)")
    fx_tables = {
        r[0]
        for r in con.execute(
            "SELECT table_name FROM duckdb_tables() WHERE database_name = 'fx'"
        ).fetchall()
    }
    for t in INPUT_TABLES:
        if t in fx_tables:
            con.execute(f"CREATE TABLE {t} AS SELECT * FROM fx.{t}")
    con.execute("DETACH fx")


def fixture_marts(fixture_db_path: Path, mart_file: str | None = None) -> duckdb.DuckDBPyConnection:
    """Copy of the fixture's input tables with marts built (one file, or all in name order).
    When building all marts for the default fixture DB, caches the materialized DuckDB file
    so 16+ Observable Framework loaders do not rebuild every mart 16 times."""
    marts = config.SQL_DIR / "marts"
    files = [marts / mart_file] if mart_file else sorted(marts.glob("*.sql"))
    if mart_file is None and fixture_db_path == config.FIXTURE_DB and fixture_db_path.exists():
        cache_db = config.REPO_ROOT / "build" / "fixture_marts_cache.duckdb"
        steps = [config.REPO_ROOT / (m.replace(".", "/") + ".py") for m in POST_MART_STEPS]
        src_mtime = max([fixture_db_path.stat().st_mtime, *[f.stat().st_mtime for f in [*files, *steps]]])
        if cache_db.exists() and cache_db.stat().st_mtime >= src_mtime:
            return duckdb.connect(str(cache_db), read_only=True)
        cache_db.parent.mkdir(parents=True, exist_ok=True)
        tmp_db = cache_db.with_name(f"{cache_db.name}.{os.getpid()}.tmp")
        try:
            con = duckdb.connect(str(tmp_db))
            _copy_fixture_inputs(con, fixture_db_path)
            for f in files:
                con.execute(f.read_text())
            _post_marts(con)
            con.close()
            os.replace(tmp_db, cache_db)
        except BaseException:
            tmp_db.unlink(missing_ok=True)
            raise
        return duckdb.connect(str(cache_db), read_only=True)

    con = duckdb.connect()
    _copy_fixture_inputs(con, fixture_db_path)
    for f in files:
        con.execute(f.read_text())
    if mart_file is None:
        _post_marts(con)
    return con


# Parquet exports for DuckDB-Wasm pages: view name -> sort order. Sorting groups repeated names,
# which shrinks the dictionary-encoded Zstd file.
PARQUET_EXPORTS = {
    "explorer_plays": "artist, album, title, day",
    "mart_genre_xray": "artist_norm, title_norm, parent_genre, style",
}
MAX_PARQUET_BYTES = 20 * 1024 * 1024  # 20 MiB safety ceiling below Cloudflare Workers 25 MiB limit


def _site_con(db: Path | None) -> duckdb.DuckDBPyConnection:
    db = db or (Path(os.environ["SITE_DB"]) if os.environ.get("SITE_DB") else None)
    if db is not None:
        return duckdb.connect(str(db), read_only=True)
    return fixture_marts(config.FIXTURE_DB)


def mart_rows(name: str, db: Path | None = None) -> list[dict]:
    if not name.isidentifier():
        raise ValueError(f"bad mart name: {name!r}")
    con = _site_con(db)
    try:
        table, where = name, f"WHERE {SITE_FILTERS[name]}" if name in SITE_FILTERS else ""
        cur = con.execute(f"SELECT * FROM mart_{table} {where} ORDER BY ALL")
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    finally:
        con.close()


def parquet_bytes(name: str, db: Path | None = None, max_bytes: int = MAX_PARQUET_BYTES) -> bytes:
    """One of PARQUET_EXPORTS as a Zstd Parquet file."""
    order = PARQUET_EXPORTS[name]
    con = _site_con(db)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / f"{name}.parquet"
            con.execute(f"COPY (SELECT * FROM {name} ORDER BY {order}) TO '{out}' "
                        "(FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 122880)")
            data = out.read_bytes()
            if len(data) > max_bytes:
                raise ValueError(
                    f"Parquet export {name!r} is {len(data)} bytes, exceeding max_bytes={max_bytes}"
                )
            return data
    finally:
        con.close()


def _json_default(o):
    if isinstance(o, (dt.date, dt.datetime, dt.time)):
        return o.isoformat()
    if isinstance(o, decimal.Decimal):
        return float(o)
    raise TypeError(type(o))


def main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[0] == "--parquet":
        sys.stdout.buffer.write(parquet_bytes(argv[1]))
        return 0
    if len(argv) != 1:
        print("usage: python -m pipeline.site_data <name> | --parquet <view>", file=sys.stderr)
        return 2
    if argv[0] == "track_genre_sheet":
        from pipeline import track_sheet

        con = _site_con(None)
        try:
            rows = track_sheet.rows(con)
        finally:
            con.close()
        json.dump(rows, sys.stdout, default=_json_default, separators=(",", ":"))
        return 0
    if argv[0] == "artist_genre_sheet":
        from pipeline import artist_sheet

        con = _site_con(None)
        try:
            rows = artist_sheet.rows(con)
        finally:
            con.close()
        json.dump(rows, sys.stdout, default=_json_default, separators=(",", ":"))
        return 0
    json.dump(mart_rows(argv[0]), sys.stdout, default=_json_default, separators=(",", ":"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
