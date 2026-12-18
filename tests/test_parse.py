import csv
import sqlite3
import subprocess
import sys
from pathlib import Path

from scraper.parse import parse_page
from scraper.wikitext import clean, parse_scores

HERE = Path(__file__).parent
FX = HERE / "fixtures"


def test_clean_nested_link_in_nowrap():
    assert clean("{{nowrap|[[Club Universidad de Chile|Universidad de Chile]]}}") == "Universidad de Chile"


def test_scores():
    assert [(s.home, s.away) for s in parse_scores("[[Chilean football derby|1–0]]")] == [(1, 0)]
    assert [(s.home, s.away) for s in parse_scores("2–1<br />0–0")] == [(2, 1), (0, 0)]
    assert parse_scores("17 March 1999") == []
    assert parse_scores("1–2{{efn|awarded}}")[0].note


def test_1933_real_page():
    r = parse_page((FX / "1933.wiki").read_text())
    league = [m for m in r.matches if m.source == "matrix_wikitable"]
    assert len(league) == 28 and not any(m.venue_known for m in league)   # single round, triangular
    assert len(r.standings) == 8 and r.standings[0].pts == 12             # 2 points per win
    po = [m for m in r.matches if m.source == "footballbox"]
    assert len(po) == 1 and po[0].referee == "C. Fanta" and po[0].section == "Championship play-off"


def test_mixed_formats():
    r = parse_page((FX / "synthetic_mixed.wiki").read_text())
    ap = [s for s in r.standings if s.section == "Torneo Apertura"]
    assert [s.pos for s in ap] == [1, 2, 2, 4]                            # rowspan handled
    assert ap[-1].team_label == "U. Católica"                             # (R) stripped
    assert len([m for m in r.matches if m.source == "matrix_wikitable"]) == 6
    assert all(m.venue_known for m in r.matches if m.source == "matrix_wikitable")
    cl = [s for s in r.standings if s.source == "fb_cl_team"]
    assert len(cl) == 2 and cl[0].pts is None
    fb = [m for m in r.matches if m.source == "footballbox"][0]
    assert (fb.home_goals, fb.away_goals) == (3, 3) and "pens 4–2" in fb.extra and "aet" in fb.extra


def test_build_and_validation(tmp_path):
    subprocess.run([sys.executable, "-m", "scraper.build", "--offline", "--raw", str(HERE / "raw"),
                    "--out", str(tmp_path)], check=True, cwd=HERE.parent)
    val = list(csv.DictReader(open(tmp_path / "standing_tables.csv")))
    st = {v["stage_id"]: v["validation_status"] for v in val if v["validation_status"]}
    print(st)
    assert st["1933-campeonato--main"] == "ok"                 # real 1933 data: matrix reproduces the table
    assert st["1999-apertura--torneo-apertura"] == "ok"
    assert st["2018-campeonato--main"] in ("mismatch", "goals_only")   # excerpt is inconsistent on purpose
    clubs = {t["club_id"] for t in csv.DictReader(open(tmp_path / "clubs.csv"))}
    assert "deportes-magallanes" in clubs and "c-d-magallanes" not in clubs   # redirect merge
    ms = list(csv.DictReader(open(tmp_path / "matches.csv")))
    assert len({m["match_id"] for m in ms}) == len(ms)
    assert all(m["home_club_id"] in clubs and m["away_club_id"] in clubs for m in ms)
    con = sqlite3.connect(tmp_path / "primera.sqlite")
    assert con.execute("PRAGMA foreign_key_check").fetchall() == []
    assert con.execute("SELECT count(*) FROM v_matches").fetchone()[0] == len(ms)
