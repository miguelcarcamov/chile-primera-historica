"""Parsers added after running on the full set of real pages (knockout ties, modern modules, pair lists)."""
from scraper.parse import parse_page

TWO_LEG = (
    "==Playoffs==\n"
    "{{TwoLeg start}}\n"
    "{{TwoLegResult|'''[[Cobresal]]'''||4–3|[[Cobreloa]]||2–2|2–1}}\n"
    "{{end}}\n"
    '{| class="wikitable"\n'
    "!Match!!Home!!Visitor!!1st Leg!!2nd Leg!!Aggregate\n"
    "|-\n"
    "|1||[[Unión San Felipe]]||'''[[Cobreloa]]'''||0–2||1–2||1–4\n"
    "|}\n"
)


def test_two_leg_template_and_tie_table():
    r = parse_page(TWO_LEG)
    tl = [(m.home_link, m.away_link, m.home_goals, m.away_goals, m.leg) for m in r.matches if m.source == "leg_template"]
    assert tl == [("Cobresal", "Cobreloa", 2, 2, 1), ("Cobreloa", "Cobresal", 1, 2, 2)]
    tw = [(m.home_link, m.away_link, m.home_goals, m.away_goals) for m in r.matches if m.source == "tie_wikitable"]
    assert tw == [("Unión San Felipe", "Cobreloa", 0, 2), ("Cobreloa", "Unión San Felipe", 2, 1)]


def test_team_order_module_and_season_links():
    txt = ("{{#invoke:Sports table|main|style=WDL\n|team_order=CC, UCH\n"
           "|win_CC=2|draw_CC=0|loss_CC=0|gf_CC=3|ga_CC=1\n|win_UCH=0|draw_UCH=0|loss_UCH=2|gf_UCH=1|ga_UCH=3\n"
           "|name_CC=[[2013–14 Colo-Colo season|Colo-Colo]]\n|name_UCH=[[Club Universidad de Chile|U. de Chile]]\n}}")
    r = parse_page(txt)
    assert [(s.team_label, s.pts) for s in r.standings] == [("Colo-Colo", 6), ("U. de Chile", 0)]
    assert r.standings[0].team_link is None          # a club-season article is not a club identity
    assert r.standings[1].team_link == "Club Universidad de Chile"


def test_pair_list():
    txt = ('{| class="wikitable"\n|-\n|[[Huachipato|HUA]]||0–0||[[Audax Italiano|AUD]]||2–1\n'
           "|-\n|[[Unión La Calera|ULC]]||1–3||[[Deportes Magallanes|MAG]]\n|}")
    r = parse_page(txt)
    got = [(m.home_link, m.away_link, m.home_goals, m.away_goals, m.venue_known) for m in r.matches]
    assert got == [("Huachipato", "Audax Italiano", 0, 0, False), ("Audax Italiano", "Huachipato", 2, 1, False),
                   ("Unión La Calera", "Deportes Magallanes", 1, 3, False)]
