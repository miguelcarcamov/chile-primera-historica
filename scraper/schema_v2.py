"""Schema v2: constraints, normalization, views, triggers and indexes.

Changes with respect to v1 (see README, "Esquema v2"):
  * 1NF   referees.variants (a `|` list) -> referee_names
  * 2NF   standings.table_kind / source_id depend on (stage_id, table_idx) -> standing_tables (which absorbs `validation`)
  * 3NF   matches.stadium / city -> stadiums (stadium determines city); matches.referee text -> referee_raw (provenance)
  * derived counts (clubs.n_seasons, referees.n_matches, players.n_goals, seasons.n_matches ...) leave the base tables and
          become views, so they cannot go stale
  * dates are ISO 8601 in matches.match_date; the original text of anything converted is kept in date_text
  * match_id is a content hash of (stage, home, away, k-th meeting) instead of a build-order counter; the old id stays
          in matches.legacy_match_id
  * NOT NULL / CHECK / UNIQUE constraints, composite foreign keys, indexes, triggers
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

from .dates import clean_iso
from .normalize import SCHEMA as V1, to_int
from .teams import slug

PHASES = ("league", "group", "playoff", "promotion_relegation", "cup")
VSTATUS = ("ok", "goals_only", "mismatch", "no_matches")


def _d(table: str, col: str) -> str:
    return next(d for c, _, d in V1[table]["cols"] if c == col)


def cols(table: str, *names: str, extra=()):
    out = [(n, next(t for c, t, _ in V1[table]["cols"] if c == n), _d(table, n)) for n in names]
    return out + list(extra)


# --------------------------------------------------------------------------- tables
SCHEMA: dict[str, dict] = {
    "sources": {"desc": V1["sources"]["desc"], "cols": cols("sources", "source_id", "wiki", "title", "revid", "rev_timestamp", "url"),
                "notnull": {"source_id", "wiki", "title", "revid", "url"}, "checks": ["wiki IN ('en', 'es')"]},
    "seasons": {"desc": V1["seasons"]["desc"] + " Los conteos y la validación están en la vista v_seasons.",
                "cols": cols("seasons", "season_id", "year"), "notnull": {"season_id", "year"},
                "checks": ["year BETWEEN 1933 AND 2100"]},
    "tournaments": {"desc": V1["tournaments"]["desc"], "cols": cols("tournaments", "tournament_id", "season_id", "name", "source_id"),
                    "notnull": {"tournament_id", "season_id", "name", "source_id"}, "unique": [["season_id", "name"]],
                    "fks": [(("season_id",), "seasons", ("season_id",)), (("source_id",), "sources", ("source_id",))]},
    "stages": {"desc": V1["stages"]["desc"], "pk": ["stage_id"],
               "cols": cols("stages", "stage_id", "tournament_id", "name", "phase") + [("position", "INTEGER", "Orden de aparición en la página")],
               "notnull": {"stage_id", "tournament_id", "name", "phase", "position"},
               "checks": [f"phase IN ({', '.join(repr(p) for p in PHASES)})"], "unique": [["tournament_id", "name"]],
               "fks": [(("tournament_id",), "tournaments", ("tournament_id",))]},
    "clubs": {"desc": "Un club (identidad estable a través de cambios de nombre). Temporadas y partidos están en v_clubs.",
              "cols": cols("clubs", "club_id", "name", "wiki_title"), "notnull": {"club_id", "name"}},
    "club_eras": {"desc": V1["club_eras"]["desc"], "pk": ["club_id", "first_season"],
                  "cols": cols("club_eras", "club_id", "first_season", "last_season", "name", "note"),
                  "notnull": {"club_id", "first_season", "last_season", "name"}, "checks": ["first_season <= last_season"],
                  "fks": [(("club_id",), "clubs", ("club_id",))]},
    "club_names": {"desc": V1["club_names"]["desc"], "pk": ["club_id", "name"],
                   "cols": cols("club_names", "club_id", "name", "first_season", "last_season", "n_rows"),
                   "notnull": {"club_id", "name"}, "fks": [(("club_id",), "clubs", ("club_id",))]},
    "referees": {"desc": "Un árbitro (una persona, aunque Wikipedia lo escriba de varias maneras; ver referee_names). Totales en v_referees.",
                 "cols": cols("referees", "referee_id", "name"), "notnull": {"referee_id", "name"}},
    "referee_names": {"desc": "Cada manera en que las fuentes escriben el nombre de un árbitro.", "pk": ["referee_id", "name"],
                      "cols": [("referee_id", "TEXT", "FK referees"), ("name", "TEXT", "Variante tal como aparece")],
                      "notnull": {"referee_id", "name"}, "fks": [(("referee_id",), "referees", ("referee_id",))]},
    "players": {"desc": "Goleadores. La identidad sale del artículo de Wikipedia al que enlaza la ficha del partido; sin enlace no hay identidad. Totales en v_players.",
                "cols": cols("players", "player_id", "name"), "notnull": {"player_id", "name"}},
    "stadiums": {"desc": "Un estadio y su ciudad. El nombre sale de la fuente (el más frecuente); la ciudad es la más frecuente entre las fichas, sin paréntesis ni región.",
                 "cols": [("stadium_id", "TEXT", "Slug del nombre, sin el prefijo 'Estadio'"), ("name", "TEXT", "Nombre"),
                          ("city", "TEXT", "Ciudad o comuna")],
                 "notnull": {"stadium_id", "name"}},
    "matches": {
        "desc": V1["matches"]["desc"], "pk": ["match_id"],
        "cols": [
            ("match_id", "TEXT", "Identificador estable: hash del partido (fase, local, visita, n.º de enfrentamiento); no cambia al agregar otros partidos"),
            ("legacy_match_id", "TEXT", "Identificador de la versión 1 (año-correlativo); solo para equivalencias"),
            *cols("matches", "stage_id", "home_club_id", "away_club_id", "home_goals", "away_goals", "leg", "round", "venue_known",
                  "ht_home", "ht_away", "awarded", "played_home", "played_away", "aet", "pen_home", "pen_away"),
            ("match_date", "TEXT", "Fecha ISO 8601 (AAAA-MM-DD). Vacía si la fuente no la trae o no se pudo interpretar"),
            ("date_text", "TEXT", "Texto original de la fecha cuando no era ISO (convertida o con el año inferido de la temporada); vacío si ya era ISO"),
            ("stadium_id", "TEXT", "FK stadiums"),
            ("referee_id", "TEXT", "FK referees"),
            ("referee_raw", "TEXT", "Árbitro tal como lo escribe la fuente"),
            ("var_info", "TEXT", "Árbitros de VAR según la ficha, si los trae"),
            ("attendance", "INTEGER", "Asistencia declarada por la ficha; 0 = a puertas cerradas (2020-21)"),
            *cols("matches", "has_note", "note", "source_id", "source_block", "crosscheck", "detail_source_id", "correction"),
        ],
        "notnull": {"match_id", "stage_id", "home_club_id", "away_club_id", "home_goals", "away_goals", "leg", "venue_known",
                    "awarded", "aet", "has_note", "source_id"},
        "checks": ["home_goals >= 0", "away_goals >= 0", "home_club_id <> away_club_id", "leg >= 1",
                   "venue_known IN (0, 1)", "awarded IN (0, 1)", "aet IN (0, 1)", "has_note IN (0, 1)",
                   "(pen_home IS NULL) = (pen_away IS NULL)", "ht_home IS NULL OR ht_home <= home_goals", "ht_away IS NULL OR ht_away <= away_goals",
                   "attendance IS NULL OR attendance BETWEEN 0 AND 250000",
                   "match_date IS NULL OR match_date GLOB '[12][0-9][0-9][0-9]-[01][0-9]-[0-3][0-9]'"],
        "unique": [["legacy_match_id"]],
        "fks": [(("stage_id",), "stages", ("stage_id",)), (("home_club_id",), "clubs", ("club_id",)), (("away_club_id",), "clubs", ("club_id",)),
                (("stadium_id",), "stadiums", ("stadium_id",)), (("referee_id",), "referees", ("referee_id",)),
                (("source_id",), "sources", ("source_id",)), (("detail_source_id",), "sources", ("source_id",))]},
    "goals": {"desc": V1["goals"]["desc"], "pk": ["match_id", "n"],
              "cols": [*cols("goals", "match_id", "n", "club_id"), ("player_name", "TEXT", _d("goals", "player")),
                       *cols("goals", "minute", "minute_int", "penalty", "own_goal", "player_id")],
              "notnull": {"match_id", "n", "club_id", "penalty", "own_goal"},
              "checks": ["n >= 1", "penalty IN (0, 1)", "own_goal IN (0, 1)", "minute_int IS NULL OR minute_int BETWEEN 0 AND 130"],
              "fks": [(("match_id",), "matches", ("match_id",)), (("club_id",), "clubs", ("club_id",)), (("player_id",), "players", ("player_id",))]},
    "standing_tables": {
        "desc": "Una tabla de posiciones de Wikipedia (dentro de una fase) con su contraste contra los partidos: reproduce la antigua tabla validation.",
        "pk": ["stage_id", "table_idx"],
        "cols": [("stage_id", "TEXT", "FK stages"), ("table_idx", "INTEGER", "Número de la tabla dentro de la fase"),
                 *cols("standings", "table_kind", "source_id"),
                 ("validation_status", "TEXT", "ok | goals_only | mismatch | no_matches; vacío si la tabla no se contrastó"),
                 *[(("validation_" + c) if c == "detail" else c, t, d) for c, t, d in cols("validation", "scope", "n_teams", "n_matches", "n_mismatched", "detail")]],
        "notnull": {"stage_id", "table_idx", "table_kind", "source_id"},
        "checks": [f"validation_status IS NULL OR validation_status IN ({', '.join(repr(s) for s in VSTATUS)})"],
        "fks": [(("stage_id",), "stages", ("stage_id",)), (("source_id",), "sources", ("source_id",))]},
    "standings": {"desc": V1["standings"]["desc"], "pk": ["stage_id", "table_idx", "club_id"],
                  "cols": cols("standings", "stage_id", "table_idx", "club_id", "pos", "pld", "w", "d", "l", "gf", "ga", "pts", "win_points",
                               "adjust_points", "status"),
                  "notnull": {"stage_id", "table_idx", "club_id"}, "checks": ["pos IS NULL OR pos >= 1", "pld IS NULL OR pld >= 0"],
                  "fks": [(("stage_id", "table_idx"), "standing_tables", ("stage_id", "table_idx")), (("club_id",), "clubs", ("club_id",))]},
    "discrepancies": {"desc": V1["discrepancies"]["desc"], "pk": ["match_id"],
                      "cols": cols("discrepancies", "match_id", "en_score", "kind", "es_home_club_id", "es_away_club_id", "es_score", "es_date",
                                   "table_supports", "published", "external_supports", "external_evidence", "es_source_id"),
                      "notnull": {"match_id", "kind"},
                      "fks": [(("match_id",), "matches", ("match_id",)), (("es_home_club_id",), "clubs", ("club_id",)),
                              (("es_away_club_id",), "clubs", ("club_id",)), (("es_source_id",), "sources", ("source_id",))]},
    "crosschecks": {"desc": V1["crosscheck"]["desc"], "pk": ["tournament_id"],
                    "cols": [c for c in V1["crosscheck"]["cols"]], "notnull": {"tournament_id"},
                    "fks": [(("tournament_id",), "tournaments", ("tournament_id",))]},
}
ORDER = list(SCHEMA)
KEEP_EMPTY = {("stages", "name")}

# --------------------------------------------------------------------------- views
VIEWS = {
    "v_matches": """
SELECT m.match_id, s.season_id, s.year, t.name AS tournament, st.phase, st.name AS stage,
       m.home_club_id, COALESCE(he.name, hc.name) AS home, m.home_goals, m.away_goals, COALESCE(ae.name, ac.name) AS away, m.away_club_id,
       m.leg, m.round, m.venue_known, m.awarded, m.played_home, m.played_away, m.ht_home, m.ht_away, m.aet, m.pen_home, m.pen_away,
       m.match_date, m.date_text, sd.name AS stadium, sd.city, m.referee_id, r.name AS referee, m.var_info, m.attendance, m.has_note,
       m.crosscheck, m.source_block, src.url AS source_url
FROM matches m
JOIN stages st USING (stage_id) JOIN tournaments t USING (tournament_id) JOIN seasons s USING (season_id)
JOIN clubs hc ON hc.club_id = m.home_club_id JOIN clubs ac ON ac.club_id = m.away_club_id
LEFT JOIN club_eras he ON he.club_id = m.home_club_id AND s.year BETWEEN he.first_season AND he.last_season
LEFT JOIN club_eras ae ON ae.club_id = m.away_club_id AND s.year BETWEEN ae.first_season AND ae.last_season
JOIN sources src ON src.source_id = m.source_id
LEFT JOIN stadiums sd ON sd.stadium_id = m.stadium_id
LEFT JOIN referees r ON r.referee_id = m.referee_id""",
    "v_standings": """
SELECT s.season_id, s.year, t.name AS tournament, st.phase, st.name AS stage, x.table_idx, tb.table_kind,
       x.pos, x.club_id, COALESCE(ce.name, c.name) AS club, x.pld, x.w, x.d, x.l, x.gf, x.ga, x.pts, x.win_points,
       x.adjust_points, x.status, tb.validation_status
FROM standings x
JOIN standing_tables tb USING (stage_id, table_idx)
JOIN stages st USING (stage_id) JOIN tournaments t USING (tournament_id) JOIN seasons s USING (season_id)
JOIN clubs c USING (club_id)
LEFT JOIN club_eras ce ON ce.club_id = x.club_id AND s.year BETWEEN ce.first_season AND ce.last_season""",
    "v_seasons": """
SELECT s.season_id, s.year,
       (SELECT count(*) FROM tournaments t WHERE t.season_id = s.season_id) AS n_tournaments,
       (SELECT count(*) FROM matches m JOIN stages st USING (stage_id) JOIN tournaments t USING (tournament_id) WHERE t.season_id = s.season_id) AS n_matches,
       COALESCE((SELECT CASE WHEN COALESCE(sum(tb.validation_status <> 'no_matches'), 0) = 0 THEN 'unverified'
                             WHEN sum(tb.validation_status = 'mismatch') > 0 THEN 'mismatch'
                             WHEN sum(tb.validation_status = 'goals_only') > 0 THEN 'goals_only'
                             WHEN sum(tb.validation_status = 'ok') = count(*) THEN 'ok'
                             ELSE 'partial' END
                 FROM standing_tables tb JOIN stages st USING (stage_id) JOIN tournaments t USING (tournament_id)
                 WHERE t.season_id = s.season_id AND tb.validation_status IS NOT NULL), 'unverified') AS validation
FROM seasons s""",
    "v_clubs": """
SELECT c.club_id, c.name, c.wiki_title, min(s.year) AS first_season, max(s.year) AS last_season, count(DISTINCT s.year) AS n_seasons, count(*) AS n_matches
FROM clubs c
JOIN matches m ON c.club_id IN (m.home_club_id, m.away_club_id)
JOIN stages st USING (stage_id) JOIN tournaments t USING (tournament_id) JOIN seasons s USING (season_id)
GROUP BY c.club_id""",
    "v_referees": """
SELECT r.referee_id, r.name, count(*) AS n_matches, min(s.year) AS first_year, max(s.year) AS last_year
FROM referees r JOIN matches m USING (referee_id) JOIN stages st USING (stage_id) JOIN tournaments t USING (tournament_id) JOIN seasons s USING (season_id)
GROUP BY r.referee_id""",
    "v_players": """
SELECT p.player_id, p.name, sum(g.own_goal = 0) AS n_goals, sum(g.penalty = 1 AND g.own_goal = 0) AS n_penalties, min(s.year) AS first_year, max(s.year) AS last_year
FROM players p JOIN goals g USING (player_id) JOIN matches m USING (match_id)
JOIN stages st ON st.stage_id = m.stage_id JOIN tournaments t USING (tournament_id) JOIN seasons s USING (season_id)
GROUP BY p.player_id""",
}

# --------------------------------------------------------------------------- triggers
TRIGGERS = {
    "trg_goals_club_ins": """BEFORE INSERT ON goals WHEN NOT EXISTS
  (SELECT 1 FROM matches m WHERE m.match_id = NEW.match_id AND NEW.club_id IN (m.home_club_id, m.away_club_id))
BEGIN SELECT RAISE(ABORT, 'goals.club_id must be the home or away club of the match'); END""",
    "trg_goals_club_upd": """BEFORE UPDATE OF match_id, club_id ON goals WHEN NOT EXISTS
  (SELECT 1 FROM matches m WHERE m.match_id = NEW.match_id AND NEW.club_id IN (m.home_club_id, m.away_club_id))
BEGIN SELECT RAISE(ABORT, 'goals.club_id must be the home or away club of the match'); END""",
    "trg_matches_clubs_upd": """BEFORE UPDATE OF home_club_id, away_club_id ON matches WHEN EXISTS
  (SELECT 1 FROM goals g WHERE g.match_id = NEW.match_id AND g.club_id NOT IN (NEW.home_club_id, NEW.away_club_id))
BEGIN SELECT RAISE(ABORT, 'a goal of this match belongs to a club that would no longer play it'); END""",
    "trg_matches_id_immutable": """BEFORE UPDATE OF match_id ON matches
BEGIN SELECT RAISE(ABORT, 'match_id is permanent'); END""",
    "trg_matches_date_in_season_ins": """BEFORE INSERT ON matches WHEN NEW.match_date IS NOT NULL AND NOT EXISTS
  (SELECT 1 FROM stages st JOIN tournaments t USING (tournament_id) JOIN seasons s USING (season_id)
   WHERE st.stage_id = NEW.stage_id AND CAST(substr(NEW.match_date, 1, 4) AS INTEGER) BETWEEN s.year AND s.year + 1)
BEGIN SELECT RAISE(ABORT, 'match_date falls outside the season (year or year+1)'); END""",
    "trg_matches_date_in_season_upd": """BEFORE UPDATE OF match_date, stage_id ON matches WHEN NEW.match_date IS NOT NULL AND NOT EXISTS
  (SELECT 1 FROM stages st JOIN tournaments t USING (tournament_id) JOIN seasons s USING (season_id)
   WHERE st.stage_id = NEW.stage_id AND CAST(substr(NEW.match_date, 1, 4) AS INTEGER) BETWEEN s.year AND s.year + 1)
BEGIN SELECT RAISE(ABORT, 'match_date falls outside the season (year or year+1)'); END""",
    "trg_referee_names_canonical": """AFTER INSERT ON referees
BEGIN INSERT OR IGNORE INTO referee_names (referee_id, name) VALUES (NEW.referee_id, NEW.name); END""",
}

# --------------------------------------------------------------------------- indexes (what the site and the SQL examples filter and join on)
INDEXES = [
    "CREATE INDEX ix_tournaments_season ON tournaments(season_id)",
    "CREATE INDEX ix_stages_tournament ON stages(tournament_id)",
    "CREATE INDEX ix_matches_stage ON matches(stage_id)",
    "CREATE INDEX ix_matches_home ON matches(home_club_id, away_club_id)",
    "CREATE INDEX ix_matches_away ON matches(away_club_id, home_club_id)",
    "CREATE INDEX ix_matches_date ON matches(match_date) WHERE match_date IS NOT NULL",
    "CREATE INDEX ix_matches_referee ON matches(referee_id) WHERE referee_id IS NOT NULL",
    "CREATE INDEX ix_matches_stadium ON matches(stadium_id) WHERE stadium_id IS NOT NULL",
    "CREATE INDEX ix_goals_player ON goals(player_id) WHERE player_id IS NOT NULL",
    "CREATE INDEX ix_goals_club ON goals(club_id)",
    "CREATE INDEX ix_standings_club ON standings(club_id)",
    "CREATE INDEX ix_club_names_name ON club_names(name)",
]


# --------------------------------------------------------------------------- DDL
def ddl(name: str, spec: dict) -> str:
    pk = spec.get("pk") or [spec["cols"][0][0]]
    nn = spec.get("notnull", set())
    lines = [f'"{c}" {t}{" NOT NULL" if c in nn else ""}' for c, t, _ in spec["cols"]]
    lines.append(f"PRIMARY KEY ({', '.join(pk)})")
    lines += [f"UNIQUE ({', '.join(u)})" for u in spec.get("unique", [])]
    lines += [f"CHECK ({c})" for c in spec.get("checks", [])]
    lines += [f"FOREIGN KEY ({', '.join(c)}) REFERENCES {rt}({', '.join(rc)})" for c, rt, rc in spec.get("fks", [])]
    return f"CREATE TABLE {name} (\n  " + ",\n  ".join(lines) + "\n)"


# --------------------------------------------------------------------------- v1 rows -> v2 rows
def _city(c: str) -> str:
    c = re.sub(r"\([^)]*\)", "", c or "").split(",")[0]
    return re.sub(r"\s+", " ", c).strip()


def transform(T: dict, issues: list | None = None) -> dict:
    issues = issues if issues is not None else []
    out: dict[str, list] = {k: [] for k in SCHEMA}
    season_of_stage = {}
    year_of_season = {s["season_id"]: s["year"] for s in T["seasons"]}
    tour_season = {t["tournament_id"]: t["season_id"] for t in T["tournaments"]}
    for st in T["stages"]:
        season_of_stage[st["stage_id"]] = tour_season[st["tournament_id"]]

    out["sources"] = T["sources"]
    out["seasons"] = [{"season_id": s["season_id"], "year": s["year"]} for s in T["seasons"]]
    out["tournaments"] = T["tournaments"]
    out["stages"] = [{**{k: v for k, v in s.items() if k != "ord"}, "position": s["ord"]} for s in T["stages"]]
    out["clubs"] = [{k: c.get(k) for k in ("club_id", "name", "wiki_title")} for c in T["clubs"]]
    out["club_eras"], out["club_names"] = T["club_eras"], T["club_names"]
    out["players"] = [{"player_id": p["player_id"], "name": p["name"]} for p in T["players"]]
    out["crosschecks"] = T["crosscheck"]

    # referees: 1NF
    out["referees"] = [{"referee_id": r["referee_id"], "name": r["name"]} for r in T["referees"]]
    seen = set()
    for r in T["referees"]:
        for v in [r["name"], *[x.strip() for x in (r.get("variants") or "").split("|")]]:
            if v and (r["referee_id"], v) not in seen:
                seen.add((r["referee_id"], v))
                out["referee_names"].append({"referee_id": r["referee_id"], "name": v})

    # stadiums: 3NF (stadium -> city). Identity = canonical alias (config/stadiums.yaml) or the cleaned name; a name used in
    # several cities ("Municipal") gets the city appended, so that stadium_id determines city by construction.
    import yaml
    alias = yaml.safe_load((Path(__file__).resolve().parent.parent / "config" / "stadiums.yaml").read_text()) or []

    def fold(x: str) -> str:
        return " ".join(re.findall(r"[a-z0-9]+", __import__("unicodedata").normalize("NFKD", x).encode("ascii", "ignore").decode().lower()))

    def core_city(m: dict) -> tuple[str, str]:
        name = re.sub(r"^(estadio|stadium)\s+", "", (m.get("stadium") or "").strip(), flags=re.I)
        city = _city(m.get("city") or "")
        if "," in name:                                   # "Estadio Nacional, Santiago"
            name, tail = name.rsplit(",", 1)
            city = city or tail.strip()
        return name.strip(), city

    def alias_of(core: str, city: str):
        for a in alias:
            if fold(core) in a["names"] and (not a.get("cities") or not city or fold(city) in a["cities"]):
                return a
        return None
    rows = [(m, *core_city(m)) for m in T["matches"] if m.get("stadium")]
    cities_of = defaultdict(Counter)
    for m, core, city in rows:
        if not alias_of(core, city) and slug(core) and city:
            cities_of[slug(core)][city] += 1
    generic = {k for k, c in cities_of.items() if sum(1 for n in c.values() if n >= 3) >= 2}

    def stadium_key(core: str, city: str):
        a = alias_of(core, city)
        if a:
            return a["id"]
        k = slug(core)
        return (f"{k}-{slug(city)}" if k in generic and city else k) or None
    names, cities, sid_of = defaultdict(Counter), defaultdict(Counter), {}
    for m, core, city in rows:
        k = stadium_key(core, city)
        if k:
            sid_of[m["match_id"]] = k
            names[k][core] += 1
            if city:
                cities[k][city] += 1
    for k in sorted(names):
        a = next((a for a in alias if a["id"] == k), None)
        nm = names[k].most_common(1)[0][0]
        out["stadiums"].append({"stadium_id": k, "name": a["name"] if a else (f"{nm} ({cities[k].most_common(1)[0][0]})" if k in {f"{slug(n)}-{slug(c)}" for n in names[k] for c in cities[k]} and slug(nm) in generic and cities[k] else nm),
                                "city": a["city"] if a else (cities[k].most_common(1)[0][0] if cities[k] else None)})

    # stable match ids: hash of (stage, home, away, k-th meeting ordered by date then leg then source order)
    order = sorted(range(len(T["matches"])), key=lambda i: (T["matches"][i]["stage_id"], T["matches"][i]["home_club_id"],
                                                             T["matches"][i]["away_club_id"], T["matches"][i].get("date") or "~", T["matches"][i]["leg"], i))
    idmap, counter = {}, Counter()
    for i in order:
        m = T["matches"][i]
        key = (m["stage_id"], m["home_club_id"], m["away_club_id"])
        counter[key] += 1
        idmap[m["match_id"]] = hashlib.sha1("|".join([*key, str(counter[key])]).encode()).hexdigest()[:12]
    assert len(set(idmap.values())) == len(idmap), "match id collision"

    for m in T["matches"]:
        sid = season_of_stage[m["stage_id"]]
        year = year_of_season[sid]
        iso, text = clean_iso(m.get("date") or "", sid, year)
        if iso and not (year <= int(iso[:4]) <= year + 1):
            issues.append({"page": m.get("page", ""), "issue": f"{m['match_id']} date {iso} is outside season {sid}; kept as text only"})
            iso, text = None, (m.get("date") or "").strip()
        elif not iso and (m.get("date") or "").strip():
            text = m["date"].strip()
        from .es import CLOSED_DOORS
        raw_att = m.get("attendance")
        att = 0 if isinstance(raw_att, str) and CLOSED_DOORS.search(raw_att) else to_int(raw_att)
        ref_raw = (m.get("referee") or "").strip()
        if ref_raw and re.fullmatch(r"[\d.,\s]+", ref_raw):                     # a figure in the referee field is an attendance
            att = att if att is not None else to_int(ref_raw)
            ref_raw = ""
        out["matches"].append({
            **{k: m.get(k) for k in ("stage_id", "home_club_id", "away_club_id", "home_goals", "away_goals", "leg", "round",
                                      "venue_known", "ht_home", "ht_away", "awarded", "played_home", "played_away", "aet", "pen_home",
                                      "pen_away", "has_note", "note", "source_id", "source_block", "crosscheck", "detail_source_id", "correction")},
            "match_id": idmap[m["match_id"]], "legacy_match_id": m["match_id"],
            "match_date": iso, "date_text": text or None, "stadium_id": sid_of.get(m["match_id"]),
            "referee_id": m.get("referee_id") if ref_raw else None, "referee_raw": ref_raw or None,
            "var_info": m.get("var") or None, "attendance": att})
    # a goal list that disagrees with the final score is a data issue worth listing (awarded matches have no played score)
    gcount = Counter((g["match_id"], g.get("club_id")) for g in T["goals"])
    gmatch = {g["match_id"] for g in T["goals"]}
    for m in T["matches"]:
        if m["match_id"] in gmatch and not m.get("awarded") and m.get("home_goals") is not None and not m.get("pen_home") and not m.get("aet"):
            h, a = gcount[(m["match_id"], m["home_club_id"])], gcount[(m["match_id"], m["away_club_id"])]
            if (h, a) != (int(m["home_goals"]), int(m["away_goals"])):
                issues.append({"page": "", "issue": f"{m['match_id']}: goal list gives {h}-{a} but the score is {m['home_goals']}-{m['away_goals']}"})
    out["goals"] = []
    for g in T["goals"]:
        mi = g.get("minute_int")
        if mi is not None and not 0 <= mi <= 130:           # e.g. "241'" is a typo in the source: keep the text, drop the number
            issues.append({"page": "", "issue": f"{g['match_id']} goal {g['n']} ({g.get('player')}): minute '{g.get('minute')}' is not a valid minute"})
            mi = None
        out["goals"].append({**{k: g.get(k) for k in ("n", "club_id", "minute", "penalty", "own_goal", "player_id")}, "minute_int": mi,
                             "match_id": idmap[g["match_id"]], "player_name": g.get("player")})
    out["discrepancies"] = [{**d, "match_id": idmap[d["match_id"]]} for d in T["discrepancies"]]

    # standing tables: 2NF
    val = {(v["stage_id"], v["table_idx"]): v for v in T["validation"]}
    tabs = {}
    for r in T["standings"]:
        tabs.setdefault((r["stage_id"], r["table_idx"]), {"stage_id": r["stage_id"], "table_idx": r["table_idx"],
                                                          "table_kind": r["table_kind"], "source_id": r["source_id"]})
    for k, t in tabs.items():
        v = val.get(k)
        if v:
            t.update(validation_status=v["status"], scope=v.get("scope"), n_teams=v.get("n_teams"), n_matches=v.get("n_matches"),
                     n_mismatched=v.get("n_mismatched"), validation_detail=v.get("detail"))
    out["standing_tables"] = sorted(tabs.values(), key=lambda t: (t["stage_id"], t["table_idx"]))
    out["standings"] = [{k: r.get(k) for k in ("stage_id", "table_idx", "club_id", "pos", "pld", "w", "d", "l", "gf", "ga", "pts",
                                                "win_points", "adjust_points", "status")} for r in T["standings"]]
    return out


# --------------------------------------------------------------------------- writers
def write(T2: dict, out: Path, sqlite_name: str = "primera.sqlite") -> None:
    out.mkdir(parents=True, exist_ok=True)
    for stale in ("validation.csv", "crosscheck.csv"):
        (out / stale).unlink(missing_ok=True)
    for name in ORDER:
        cs = [c for c, _, _ in SCHEMA[name]["cols"]]
        with (out / f"{name}.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=cs, extrasaction="ignore")
            w.writeheader()
            for r in T2[name]:
                w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in cs})

    db = out / sqlite_name
    db.unlink(missing_ok=True)
    con = sqlite3.connect(db)
    con.execute("PRAGMA foreign_keys = ON")
    for name in ORDER:
        con.execute(ddl(name, SCHEMA[name]))
    for name in ORDER:
        cs = [c for c, _, _ in SCHEMA[name]["cols"]]
        rows = [[(None if r.get(c) in ("", None) and (name, c) not in KEEP_EMPTY else r.get(c)) for c in cs] for r in T2[name]]
        con.executemany(f"INSERT {'OR IGNORE ' if name == 'referee_names' else ''}INTO {name} VALUES ({','.join('?' * len(cs))})", rows)
    # triggers are created after the bulk load; the load itself was already validated by CHECK and FK constraints
    # and the two data-dependent triggers are validated by replaying them as queries
    bad_goal = con.execute("SELECT count(*) FROM goals g JOIN matches m USING (match_id) WHERE g.club_id NOT IN (m.home_club_id, m.away_club_id)").fetchone()[0]
    bad_date = con.execute("""SELECT count(*) FROM matches m JOIN stages st USING (stage_id) JOIN tournaments t USING (tournament_id) JOIN seasons s USING (season_id)
                              WHERE m.match_date IS NOT NULL AND CAST(substr(m.match_date,1,4) AS INTEGER) NOT BETWEEN s.year AND s.year + 1""").fetchone()[0]
    if bad_goal or bad_date:
        raise SystemExit(f"data violates trigger rules: {bad_goal} goals with a foreign club, {bad_date} dates outside the season")
    for tname, body in TRIGGERS.items():
        con.execute(f"CREATE TRIGGER {tname} {body}")
    for v, sql in VIEWS.items():
        con.execute(f"CREATE VIEW {v} AS {sql}")
    for ix in INDEXES:
        con.execute(ix)
    con.execute("PRAGMA user_version = 2")
    con.execute("ANALYZE")
    bad = con.execute("PRAGMA foreign_key_check").fetchall()
    ok = con.execute("PRAGMA integrity_check").fetchone()[0]
    con.commit()
    con.close()
    if bad or ok != "ok":
        raise SystemExit(f"integrity: {ok}; foreign key violations: {bad[:5]}")
    (out / "datapackage.json").write_text(json.dumps(datapackage(), ensure_ascii=False, indent=1))


def datapackage() -> dict:
    ftype = {"TEXT": "string", "INTEGER": "integer"}
    res = []
    for name in ORDER:
        spec = SCHEMA[name]
        nn = spec.get("notnull", set())
        schema = {"fields": [{"name": c, "type": ftype[t], **({"description": d} if d else {}),
                              **({"constraints": {"required": True}} if c in nn else {})} for c, t, d in spec["cols"]],
                  "primaryKey": spec.get("pk") or [spec["cols"][0][0]], "missingValues": [""]}
        if spec.get("fks"):
            schema["foreignKeys"] = [{"fields": list(c), "reference": {"resource": rt, "fields": list(rc)}} for c, rt, rc in spec["fks"]]
        res.append({"name": name, "path": f"{name}.csv", "format": "csv", "encoding": "utf-8", "description": spec["desc"], "schema": schema})
    res.append({"name": "primera-sqlite", "path": "primera.sqlite", "format": "sqlite",
                "description": "Las mismas tablas en SQLite (esquema v2): restricciones NOT NULL/CHECK/UNIQUE, claves foráneas (también compuestas), "
                               "índices, disparadores y las vistas " + ", ".join(VIEWS) + "."})
    base = json.loads(json.dumps({}))
    return {
        "name": "chile-primera-historica", "version": "2.0.0",
        "title": "Primera División de Chile: resultados y tablas desde 1933",
        "licenses": [{"name": "CC-BY-SA-4.0", "path": "https://creativecommons.org/licenses/by-sa/4.0/", "title": "Creative Commons Attribution Share-Alike 4.0"}],
        "sources": [{"title": "English Wikipedia, páginas de temporada de la Primera División de Chile",
                     "path": "https://en.wikipedia.org/wiki/Category:Primera_Divisi%C3%B3n_de_Chile_seasons"},
                    {"title": "Wikipedia en español, temporadas de la Primera División de Chile y sus anexos de resultados",
                     "path": "https://es.wikipedia.org/wiki/Categor%C3%ADa:Temporadas_de_la_Primera_Divisi%C3%B3n_de_Chile"}],
        "resources": res,
    }
