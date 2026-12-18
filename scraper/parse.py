"""Turn one season page's wikitext into standings rows and match rows.

Handles the formats used on English Wikipedia across 1933-today:
  * {{#invoke:Sports table}}           modern standings module
  * {{Fb cl team}} / {{Fb cl2 team}}    older standings templates
  * hand-made wikitable standings       (Pos/Team/Pld/W/D/L/GF/GA/Pts)
  * {{#invoke:Sports results}}          modern results matrix
  * hand-made wikitable results matrix  (full = home/away known; triangular = venue unknown)
  * {{Football box}} and variants       single matches (play-offs, finals, some full seasons)
"""
from __future__ import annotations

import re
from dataclasses import dataclass, asdict, field

import mwparserfromhell as mwp

from .wikitext import (Section, clean, find_tables, first_link, parse_scores,
                       parse_table, split_sections, team_ref, has_note)

GENERIC = {"standings", "table", "league table", "final table", "classification",
           "results", "scores", "results table", "matches", "fixtures",
           "fixtures and results", "season", "tabla", "resultados", "positions"}

FBOX_NAMES = {"football box", "footballbox", "football box collapsible",
              "footballbox collapsible", "footballbox_collapsible", "fb box", "football box 2"}
FBCL_NAMES = {"fb cl team", "fb cl2 team", "fb cl3 team", "fb cl team 2pts", "fb cl2 team 2pts"}


@dataclass
class TeamRef:
    link: str | None
    label: str


@dataclass
class StandingRow:
    section: str
    table_idx: int
    source: str
    pos: int
    team_link: str | None
    team_label: str
    pld: int | None
    w: int | None
    d: int | None
    l: int | None
    gf: int | None
    ga: int | None
    pts: int | None
    win_points: int | None
    adjust_points: int = 0
    status: str = ""


@dataclass
class Goal:
    side: str             # home | away (the side the goal counts for)
    player: str
    minute: str
    penalty: bool = False
    own_goal: bool = False
    link: str = ""        # article title of the scorer


MIN_RE = re.compile(r"^\d{1,3}(?:\+\d{1,2})?['′]?$")


def box_goals(raw: str, side: str) -> list[Goal]:
    """goals1/goals2 of a Football box: '*[[Player|Short]] {{goal|26}} {{pengoal|60}} {{goal|45|o.g.}}'."""
    out = []
    for line in re.split(r"<br\s*/?>|\n", raw or ""):
        code = mwp.parse(line)
        ts = [t for t in code.filter_templates() if str(t.name).strip().lower() in ("goal", "pengoal", "ogoal", "owngoal")]
        if not ts:
            continue
        rest = line
        for t in ts:
            rest = rest.replace(str(t), " ")
        player = clean(rest).strip(" *,-")
        link = next((str(w.title).strip() for w in mwp.parse(rest).filter_wikilinks()
                     if not re.match(r"^(file|image|category)", str(w.title).strip(), re.I)), "")
        for t in ts:
            name = str(t.name).strip().lower()
            vals = [str(p.value).strip() for p in t.params if not p.showkey]
            mins = [v.replace("'", "").replace("′", "") for v in vals if MIN_RE.match(v)]
            flags = " ".join(v.lower() for v in vals if v and not MIN_RE.match(v))
            pen = name == "pengoal" or "pen" in flags
            og = name in ("ogoal", "owngoal") or "o.g" in flags or flags.strip() in ("og", "a.g.")
            for mi in mins or [""]:
                out.append(Goal(side, player, mi, pen, og, link))
    return out


def start_date(raw: str) -> str:
    """{{Start date|2019|6|13|df=y}} -> 2019-06-13; anything else is cleaned text."""
    m = re.search(r"\{\{\s*(?:start[ -]date|dts|date)\s*\|\s*(\d{4})\s*\|\s*(\d{1,2})\s*\|\s*(\d{1,2})", raw or "", re.I)
    return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}" if m else clean(raw or "")


@dataclass
class MatchRow:
    section: str
    source: str           # matrix_module | matrix_wikitable | footballbox | leg_template | tie_wikitable
    block_idx: int
    home_link: str | None
    home_label: str
    away_link: str | None
    away_label: str
    home_goals: int
    away_goals: int
    venue_known: bool
    leg: int = 1
    has_note: bool = False
    date: str = ""
    stadium: str = ""
    referee: str = ""
    attendance: str = ""
    extra: str = ""       # aet / penalties / raw cell
    goals: list = field(default_factory=list)   # Football box goals1/goals2 -> [Goal]
    note: str = ""        # footnote text from the source (module match_X_Y_note), e.g. "awarded ... originally ended 14-1"


@dataclass
class PageResult:
    standings: list[StandingRow] = field(default_factory=list)
    matches: list[MatchRow] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)
    transclusions: list[str] = field(default_factory=list)


def section_key(path: tuple[str, ...]) -> str:
    keep = [p for p in path if p.strip().lower() not in GENERIC]
    return " > ".join(keep)


def _int(v) -> int | None:
    if v is None:
        return None
    m = re.search(r"[-−–]?\d+", clean(str(v)).replace("−", "-").replace("–", "-"))
    return int(m.group(0)) if m else None


def _p(t: mwp.wikicode.Template, name: str, default=None):
    return str(t.get(name).value).strip() if t.has(name) else default


def _tname(t) -> str:
    return re.sub(r"\s+", " ", str(t.name).strip().replace("_", " ")).lower()


# --------------------------------------------------------------------------- module: Sports table

def _codes(t) -> list[str]:
    """Team codes of a Sports table/results module: team1=..., team2=... or team_order=A, B, C."""
    if t.has("team_order"):
        return [c.strip() for c in clean(_p(t, "team_order")).split(",") if c.strip()]
    codes, i = [], 1
    while t.has(f"team{i}"):
        codes.append(_p(t, f"team{i}"))
        i += 1
    return codes


def sports_table(t, sec: str, idx: int) -> list[StandingRow]:
    codes = _codes(t)
    winp = _int(_p(t, "winpoints")) or 3
    drawp = _int(_p(t, "drawpoints"))
    drawp = 1 if drawp is None else drawp
    rows = []
    for pos, c in enumerate(codes, 1):
        name = _p(t, f"name_{c}", c)
        w, d, l = (_int(_p(t, f"{k}_{c}", "0")) or 0 for k in ("win", "draw", "loss"))
        adj = (_int(_p(t, f"adjust_points_{c}")) or 0) + (_int(_p(t, f"startpoints_{c}")) or 0)
        link, label = team_ref(name)
        rows.append(StandingRow(sec, idx, "sports_table", pos, link, label, w + d + l, w, d, l,
                                _int(_p(t, f"gf_{c}", "0")), _int(_p(t, f"ga_{c}", "0")),
                                winp * w + drawp * d + adj, winp, adj, (_p(t, f"status_{c}") or "")))
    return rows


# --------------------------------------------------------------------------- module: Sports results

def sports_results(t, sec: str, idx: int) -> list[MatchRow]:
    codes = _codes(t)
    cs = set(codes)
    names = {c: team_ref(_p(t, f"name_{c}", c)) for c in codes}
    out = []
    notes = {}
    for prm in t.params:
        key = str(prm.name).strip()
        if key.startswith("match_") and key.endswith("_note"):
            notes[key[6:-5]] = clean(str(prm.value))
    for prm in t.params:
        key = str(prm.name).strip()
        if not key.startswith("match_") or key.endswith("_note"):
            continue
        rest = key[6:]
        pair = None
        for c in sorted(cs, key=len, reverse=True):
            if rest.startswith(c + "_") and rest[len(c) + 1:] in cs:
                pair = (c, rest[len(c) + 1:])
                break
        if not pair:
            continue
        val = str(prm.value)
        for leg, s in enumerate(parse_scores(val), 1):
            h, a = names[pair[0]], names[pair[1]]
            nt = notes.get(rest, "")
            out.append(MatchRow(sec, "matrix_module", idx, h[0], h[1], a[0], a[1], s.home, s.away,
                                True, leg, s.note or bool(nt), note=nt))
    return out


# --------------------------------------------------------------------------- Football box

def football_box(t, sec: str, idx: int) -> list[MatchRow]:
    sc = parse_scores(_p(t, "score", ""))
    if not sc and clean(_p(t, "score1", "")).isdigit() and clean(_p(t, "score2", "")).isdigit():
        sc = parse_scores(f"{clean(_p(t, 'score1'))}–{clean(_p(t, 'score2'))}")   # |score1= 0 |score2= 1
    if not sc:
        return []
    h = team_ref(_p(t, "team1", ""))
    a = team_ref(_p(t, "team2", ""))
    extra = []
    if t.has("aet") and clean(_p(t, "aet")):
        extra.append("aet")
    pen = _p(t, "penaltyscore") or _p(t, "penalties")
    if pen and clean(pen):
        extra.append("pens " + clean(pen))
    raw_score = clean(_p(t, "score", ""))
    if re.search(r"a\.?e\.?t", raw_score, re.I):
        extra.append("aet")
    leg = 2 if re.search(r"2nd|second|vuelta", clean(_p(t, "round", "")), re.I) else 1
    row = MatchRow(sec, "footballbox", idx, h[0], h[1], a[0], a[1], sc[0].home, sc[0].away, True, leg,
                   sc[0].note, start_date(_p(t, "date", "")), clean(_p(t, "stadium", "")),
                   clean(_p(t, "referee", "")), clean(_p(t, "attendance", "")), "; ".join(extra))
    row.goals = box_goals(_p(t, "goals1", ""), "home") + box_goals(_p(t, "goals2", ""), "away")
    return [row]


# --------------------------------------------------------------------------- knockout ties

def _pos(t, i: int) -> str:
    return str(t.get(i).value).strip() if t.has(i) else ""


def leg_result(t, sec: str, idx: int) -> list[MatchRow]:
    """{{TwoLegResult|team1|flag|agg|team2|flag|leg1|leg2}} and {{OneLegResult|team1|flag|score|team2}}.
    Scores are always written team1-first; leg 1 is at team1's ground, leg 2 at team2's."""
    a, b = team_ref(_pos(t, 1)), team_ref(_pos(t, 4))
    if not a[1] or not b[1]:
        return []
    out = []
    if _tname(t).startswith("twoleg"):
        for leg, raw in ((1, _pos(t, 6)), (2, _pos(t, 7))):
            sc = parse_scores(raw)
            if not sc:
                continue
            s = sc[0]
            h, v, hg, vg = (a, b, s.home, s.away) if leg == 1 else (b, a, s.away, s.home)
            out.append(MatchRow(sec, "leg_template", idx, h[0], h[1], v[0], v[1], hg, vg, True, leg, s.note,
                                extra=clean(raw).replace(f"{s.home}–{s.away}", "").strip()))
    else:
        sc = parse_scores(_pos(t, 3))
        if sc:
            out.append(MatchRow(sec, "leg_template", idx, a[0], a[1], b[0], b[1], sc[0].home, sc[0].away,
                                False, 1, sc[0].note, extra="single match, venue not stated"))
    return out


TIE_HOME = {"home", "home team", "team 1", "local", "team1"}
TIE_AWAY = {"visitor", "away", "away team", "team 2", "visita", "team2", "visiting team"}


def wikitable_ties(tbl, sec: str, idx: int) -> list[MatchRow]:
    """Hand-made knockout tables: Home | Visitor | 1st leg | 2nd leg | Aggregate (scores home-column first)."""
    if not tbl.rows:
        return []
    hdr = [clean(c.text).strip().lower() for c in tbl.rows[0]]
    hi = next((j for j, h in enumerate(hdr) if h in TIE_HOME), None)
    ai = next((j for j, h in enumerate(hdr) if h in TIE_AWAY), None)
    legs = [j for j, h in enumerate(hdr) if re.match(r"^(1st|2nd|first|second) ?leg$|^(ida|vuelta)$", h)]
    single = [j for j, h in enumerate(hdr) if h in {"score", "result", "resultado"}]
    if hi is None or ai is None or not (legs or single):
        return []
    out = []
    for r in tbl.rows[1:]:
        if len(r) <= max([hi, ai] + legs + single):
            continue
        a, b = team_ref(r[hi].text), team_ref(r[ai].text)
        if not a[1] or not b[1]:
            continue
        for leg, j in enumerate(legs or single, 1):
            sc = parse_scores(r[j].text)
            if not sc:
                continue
            s = sc[0]
            h, v, hg, vg = (a, b, s.home, s.away) if leg == 1 else (b, a, s.away, s.home)
            out.append(MatchRow(sec, "tie_wikitable", idx, h[0], h[1], v[0], v[1], hg, vg, True, leg, s.note))
    return out


def wikitable_pairs(tbl, sec: str, idx: int) -> list[MatchRow]:
    """Header-less lists `TeamA | score | TeamB | [score]` (e.g. 1969-84 inter-zone games).
    Read as: leg 1 A at home (A-first score), leg 2 B at home (B-first score), Wikipedia's
    home-first convention. The venue is not labelled, so venue_known is False."""
    rows = tbl.rows
    if len(rows) < 2 or any(c.header for r in rows for c in r):
        return []
    good = []
    for r in rows:
        if len(r) not in (3, 4) or not first_link(r[0].text) or not first_link(r[2].text):
            return []
        s1 = parse_scores(r[1].text)
        s2 = parse_scores(r[3].text) if len(r) == 4 else []
        if not s1:
            return []
        good.append((team_ref(r[0].text), team_ref(r[2].text), s1[0], s2[0] if s2 else None))
    out = []
    for a, b, s1, s2 in good:
        out.append(MatchRow(sec, "pair_wikitable", idx, a[0], a[1], b[0], b[1], s1.home, s1.away, False, 1,
                            s1.note, extra="pair list, venue assumed"))
        if s2:
            out.append(MatchRow(sec, "pair_wikitable", idx, b[0], b[1], a[0], a[1], s2.home, s2.away, False, 2,
                                s2.note, extra="pair list, venue assumed"))
    return out


# --------------------------------------------------------------------------- Fb cl team templates

def fbcl(tpls, sec: str, idx: int) -> list[StandingRow]:
    rows = []
    for k, t in enumerate(tpls, 1):
        link, label = team_ref(_p(t, "t", ""))
        w, d, l = (_int(_p(t, x)) for x in ("w", "d", "l"))
        two = "2pts" in _tname(t)
        adj = _int(_p(t, "adj") or _p(t, "pts_adj")) or 0
        rows.append(StandingRow(sec, idx, "fb_cl_team", _int(_p(t, "p")) or k, link, label,
                                (w or 0) + (d or 0) + (l or 0), w, d, l, _int(_p(t, "gf")), _int(_p(t, "ga")),
                                None, 2 if two else None, adj))
    return rows


# --------------------------------------------------------------------------- wikitables

COLS = {
    "pos": {"pos", "#", "position", "rank", "p.", "nº", "no."},
    "team": {"team", "club", "equipo", "teams", "clubs"},
    "pld": {"pld", "pl", "gp", "pj", "mp", "played", "j", "g", "games", "p"},
    "w": {"w", "won", "pg", "wins"},
    "d": {"d", "drawn", "pe", "draws", "t"},
    "l": {"l", "lost", "pp", "losses"},
    "gf": {"gf", "f", "goals for", "+"},
    "ga": {"ga", "a", "gc", "goals against", "-", "−"},
    "pts": {"pts", "points", "pts.", "puntos"},
}


def _hdr_map(row) -> dict[str, int]:
    m = {}
    for j, c in enumerate(row):
        h = clean(c.text).strip().lower()
        for k, names in COLS.items():
            if h in names and k not in m:
                m[k] = j
                break
    return m


def wikitable_standings(tbl, sec: str, idx: int) -> list[StandingRow]:
    if not tbl.rows:
        return []
    hm = _hdr_map(tbl.rows[0])
    if not {"team", "w", "d", "l"} <= hm.keys():
        return []
    rows = []
    for k, r in enumerate(tbl.rows[1:], 1):
        if len(r) <= max(hm.values()):
            continue
        link, label = team_ref(r[hm["team"]].text)
        w, d, l = (_int(r[hm[x]].text) for x in ("w", "d", "l"))
        if not label or w is None:
            continue
        g = lambda key: _int(r[hm[key]].text) if key in hm else None
        rows.append(StandingRow(sec, idx, "wikitable", g("pos") or k, link, label,
                                g("pld") if "pld" in hm else (w + (d or 0) + (l or 0)),
                                w, d, l, g("gf"), g("ga"), g("pts"), None))
    return rows


def wikitable_matrix(tbl, sec: str, idx: int) -> tuple[list[MatchRow], str | None]:
    """Detect and parse a cross-table of results. Rows are home teams."""
    rows = tbl.rows
    if len(rows) < 4:
        return [], None
    header = rows[0]
    cols = header[1:]
    n = len(cols)
    body = [r for r in rows[1:] if len(r) >= n + 1]
    if n < 3 or not (n - 1 <= len(body) <= n + 1):
        return [], None
    # must look like scores
    cells = [c.text for r in body for c in r[1:n + 1]]
    nonempty = [c for c in cells if clean(c)]
    scored = [c for c in nonempty if parse_scores(c)]
    if not nonempty or len(scored) / len(nonempty) < 0.6:
        return [], None
    # if a standings-like header exists this is not a matrix
    if {"w", "d", "l"} <= _hdr_map(header).keys():
        return [], None
    row_teams = [team_ref(r[0].text) for r in body]
    col_links = [first_link(c.text) for c in cols]
    filled = {(i, j) for i, r in enumerate(body) for j, c in enumerate(r[1:n + 1]) if parse_scores(c.text)}
    upper = all(j > i for i, j in filled)
    lower = all(j < i for i, j in filled)
    full = not (upper or lower)
    issue = None
    # map column index -> row team (positional, checked against links when available)
    col_team = []
    for j in range(n):
        lt = col_links[j]
        hit = next((rt for rt in row_teams if lt and rt[0] == lt), None)
        if hit is None:
            if j < len(row_teams):
                hit = row_teams[j]
                if lt and row_teams[j][0] and lt != row_teams[j][0]:
                    issue = f"matrix column/row link mismatch: {lt} vs {row_teams[j][0]}"
            else:
                hit = (lt, clean(cols[j].text))
        col_team.append(hit)
    if full and len(body) == n:
        # the empty diagonal says which column belongs to which row. When the header links disagree with the row
        # order (en.wikipedia 1945 lists the columns COL, BAD but the rows Bádminton, Colo-Colo) the body follows
        # the row order, so trust the diagonal over the header.
        def diag_bad(mapping):
            return sum(1 for i, rt in enumerate(row_teams)
                       for j, ct in enumerate(mapping) if ct[0] == rt[0] and ct[1] == rt[1] and (i, j) in filled)
        if diag_bad(col_team) and not diag_bad(row_teams[:n]):
            col_team = list(row_teams[:n])
            issue = "matrix header order differs from row order; columns assigned by the empty diagonal"
    out = []
    for i, r in enumerate(body):
        for j, c in enumerate(r[1:n + 1]):
            for leg, s in enumerate(parse_scores(c.text), 1):
                h, a = row_teams[i], col_team[j]
                if h[0] == a[0] and h[1] == a[1]:
                    continue
                vk = full and leg == 1 and len(parse_scores(c.text)) == 1
                out.append(MatchRow(sec, "matrix_wikitable", idx, h[0], h[1], a[0], a[1],
                                    s.home, s.away, vk, leg, s.note,
                                    extra="" if vk else ("triangular" if not full else "multi-score cell")))
    return out, issue


# --------------------------------------------------------------------------- page

def parse_page(wikitext: str) -> PageResult:
    res = PageResult()
    block = 0
    for s in split_sections(wikitext):
        sec = section_key(s.path)
        code = mwp.parse(s.text)
        fbcl_rows = []
        for t in code.filter_templates(recursive=True):
            nm = _tname(t)
            if nm.startswith("#invoke:sports table"):
                block += 1
                res.standings += sports_table(t, sec, block)
            elif nm.startswith("#invoke:sports results"):
                block += 1
                res.matches += sports_results(t, sec, block)
            elif nm in FBOX_NAMES:
                block += 1
                res.matches += football_box(t, sec, block)
            elif nm in ("twolegresult", "onelegresult", "twoleg result", "oneleg result"):
                block += 1
                res.matches += leg_result(t, sec, block)
            elif nm in FBCL_NAMES:
                fbcl_rows.append(t)
            elif re.search(r"(table|results|standings|tabla)$", nm) and " " in nm and \
                    re.match(r"^:?\d{4}", nm):
                res.transclusions.append(str(t.name).strip())
        if fbcl_rows:
            block += 1
            res.standings += fbcl(fbcl_rows, sec, block)
        for raw in find_tables(s.text):
            tbl = parse_table(raw)
            block += 1
            st = wikitable_standings(tbl, sec, block)
            if st:
                res.standings += st
                continue
            ties = wikitable_ties(tbl, sec, block) or wikitable_pairs(tbl, sec, block)
            if ties:
                res.matches += ties
                continue
            mt, issue = wikitable_matrix(tbl, sec, block)
            res.matches += mt
            if issue:
                res.issues.append(f"[{sec}] {issue}")
    return res


def to_dicts(rows) -> list[dict]:
    return [asdict(r) for r in rows]
