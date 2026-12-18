"""Schema v2: constraints, triggers, views, indexes and the date normalizer."""
import csv
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from scraper.dates import clean_iso, parse_date

HERE = Path(__file__).resolve().parent


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    out = tmp_path_factory.mktemp("v2")
    subprocess.run([sys.executable, "-m", "scraper.build", "--offline", "--raw", str(HERE / "raw"), "--out", str(out)],
                   check=True, cwd=HERE.parent)
    con = sqlite3.connect(out / "primera.sqlite")
    con.execute("PRAGMA foreign_keys = ON")
    return con, out


def test_dates():
    assert parse_date("12 April 1984") == ("1984-04-12", "parsed")
    assert parse_date("March 21, 1998") == ("1998-03-21", "parsed")
    assert parse_date("16 de noviembre del 2002") == ("2002-11-16", "parsed")
    assert parse_date("6 de agosto", "1995", 1995) == ("1995-08-06", "inferred")
    assert parse_date("14 de enero", "2013-14", 2013) == ("2014-01-14", "inferred")     # split season: Jan-Jun is the second year
    assert parse_date("31 de agosto", "2013-14", 2013) == ("2013-08-31", "inferred")
    assert parse_date("2019-02-30") == (None, "")                                          # impossible date
    assert parse_date("Dom") == (None, "")
    assert clean_iso("2019-06-13") == ("2019-06-13", "")                                   # ISO in: nothing to preserve
    assert clean_iso("13 June 2019") == ("2019-06-13", "13 June 2019")                     # converted: original kept


def test_version_integrity_and_fks(db):
    con, _ = db
    assert con.execute("PRAGMA user_version").fetchone()[0] == 2
    assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert con.execute("PRAGMA foreign_key_check").fetchall() == []


def test_dates_are_iso_in_csv(db):
    _, out = db
    for r in csv.DictReader(open(out / "matches.csv", encoding="utf-8")):
        assert r["match_date"] == "" or re.fullmatch(r"[12]\d{3}-[01]\d-[0-3]\d", r["match_date"])


def test_1nf_2nf_3nf_shape(db):
    con, _ = db
    cols = lambda t: {r[1] for r in con.execute(f"PRAGMA table_info({t})")}
    assert "variants" not in cols("referees") and "referee_names" in {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert not {"table_kind", "source_id"} & cols("standings") and {"table_kind", "validation_status"} <= cols("standing_tables")
    assert not {"stadium", "city"} & cols("matches") and "stadium_id" in cols("matches")
    assert not {"n_seasons", "n_matches", "n_goals"} & (cols("clubs") | cols("referees") | cols("players"))
    # stadium determines city (3NF)
    assert con.execute("SELECT count(*) FROM (SELECT stadium_id FROM stadiums GROUP BY 1 HAVING count(DISTINCT city) > 1)").fetchone()[0] == 0


def test_views_agree_with_tables(db):
    con, _ = db
    n = lambda q: con.execute(q).fetchone()[0]
    assert n("SELECT count(*) FROM v_matches") == n("SELECT count(*) FROM matches")
    assert n("SELECT count(*) FROM v_standings") == n("SELECT count(*) FROM standings")
    assert n("SELECT sum(n_matches) FROM v_seasons") == n("SELECT count(*) FROM matches")
    assert n("SELECT sum(n_matches) FROM v_referees") == n("SELECT count(*) FROM matches WHERE referee_id IS NOT NULL")


def _fails(con, sql, *args):
    with pytest.raises(sqlite3.IntegrityError):
        con.execute(sql, args)
    con.rollback()


def test_check_constraints_reject_bad_rows(db):
    con, _ = db
    m = con.execute("SELECT stage_id, home_club_id, away_club_id FROM matches LIMIT 1").fetchone()
    ins = "INSERT INTO matches (match_id, stage_id, home_club_id, away_club_id, home_goals, away_goals, leg, venue_known, awarded, aet, has_note, source_id{x}) " \
          "VALUES ('t', ?, ?, ?, {h}, {a}, 1, 1, 0, 0, 0, (SELECT source_id FROM sources LIMIT 1){y})"
    _fails(con, ins.format(x="", y="", h=-1, a=0), *m)                          # negative goals
    _fails(con, ins.format(x="", y="", h=1, a=0), m[0], m[1], m[1])             # a club against itself
    _fails(con, ins.format(x=", attendance", y=", 999999", h=1, a=0), *m)       # impossible attendance
    _fails(con, ins.format(x=", match_date", y=", '12 April 1984'", h=1, a=0), *m)   # not ISO
    _fails(con, ins.format(x=", pen_home", y=", 4", h=1, a=0), *m)              # half a shoot-out


def test_triggers(db):
    con, _ = db
    mid, home, away = con.execute("SELECT match_id, home_club_id, away_club_id FROM matches LIMIT 1").fetchone()
    other = con.execute("SELECT club_id FROM clubs WHERE club_id NOT IN (?, ?) LIMIT 1", (home, away)).fetchone()[0]
    ins = "INSERT INTO goals (match_id, n, club_id, penalty, own_goal) VALUES (?, 99, ?, 0, 0)"
    _fails(con, ins, mid, other)                                                                     # goal for a club not in the match
    con.execute(ins, (mid, home))                                                                    # ... but fine for a club that plays it
    _fails(con, "UPDATE goals SET club_id = ? WHERE match_id = ? AND n = 99", other, mid)
    _fails(con, "UPDATE matches SET match_id = 'x' WHERE match_id = ?", mid)                         # ids are permanent
    _fails(con, "UPDATE matches SET match_date = '1800-01-01' WHERE match_id = ?", mid)              # outside the season
    con.rollback()


def test_indexes_are_used(db):
    con, _ = db
    plan = " ".join(r[3] for r in con.execute("EXPLAIN QUERY PLAN SELECT * FROM matches WHERE referee_id = 'x'"))
    assert "ix_matches_referee" in plan
    plan = " ".join(r[3] for r in con.execute("EXPLAIN QUERY PLAN SELECT * FROM goals WHERE player_id = 'x'"))
    assert "ix_goals_player" in plan
