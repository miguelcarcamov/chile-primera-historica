"""Flat parse output -> normalized tables (CSV + SQLite + datapackage.json).

    seasons ─< tournaments ─< stages ─< matches  >─ clubs ─< club_names
                                     └─< standings >─┘
    sources (one Wikipedia page revision) is referenced by matches, standings and tournaments.
"""
from __future__ import annotations

import csv
import json
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

import yaml

from .teams import slug

# --------------------------------------------------------------------------- schema
# (name, sqlite type, description). The first column is the primary key unless PK says otherwise.
SCHEMA: dict[str, dict] = {
    "sources": {
        "desc": "Una revisión exacta de una página de Wikipedia usada como fuente.",
        "cols": [
            ("source_id", "TEXT", "Slug del título de la página"),
            ("wiki", "TEXT", "en | es"),
            ("title", "TEXT", "Título de la página"),
            ("revid", "INTEGER", "ID de la revisión usada"),
            ("rev_timestamp", "TEXT", "Fecha de esa revisión (UTC)"),
            ("url", "TEXT", "Enlace permanente a la revisión"),
        ],
    },
    "seasons": {
        "desc": "Una temporada de Primera División.",
        "cols": [
            ("season_id", "TEXT", "1933, 2013-14, ..."),
            ("year", "INTEGER", "Año de inicio"),
            ("n_tournaments", "INTEGER", "Torneos con datos en la temporada"),
            ("n_matches", "INTEGER", "Partidos registrados"),
            ("validation", "TEXT", "ok | goals_only | partial | mismatch | unverified (peor estado de sus tablas)"),
        ],
    },
    "tournaments": {
        "desc": "Un torneo dentro de una temporada (Campeonato, Apertura, Clausura, Transición, ...).",
        "cols": [
            ("tournament_id", "TEXT", "season_id + torneo"),
            ("season_id", "TEXT", "FK seasons"),
            ("name", "TEXT", "Campeonato | Apertura | Clausura | Transición | Metropolitano | Provincial"),
            ("source_id", "TEXT", "FK sources: página de la que sale"),
        ],
    },
    "stages": {
        "desc": "Una fase de un torneo: la sección de la página de la que salen sus partidos y tablas.",
        "cols": [
            ("stage_id", "TEXT", "tournament_id + sección"),
            ("tournament_id", "TEXT", "FK tournaments"),
            ("name", "TEXT", "Ruta de encabezados de la sección en Wikipedia ('' = sección principal)"),
            ("phase", "TEXT", "league | group | playoff | promotion_relegation | cup"),
            ("ord", "INTEGER", "Orden de aparición en la página"),
        ],
    },
    "clubs": {
        "desc": "Un club. La identidad sale del artículo de Wikipedia al que enlazan las fuentes.",
        "cols": [
            ("club_id", "TEXT", "Slug estable del artículo"),
            ("name", "TEXT", "Nombre corto para mostrar"),
            ("wiki_title", "TEXT", "Artículo en English Wikipedia"),
            ("first_season", "INTEGER", "Primer año con datos"),
            ("last_season", "INTEGER", "Último año con datos"),
            ("n_seasons", "INTEGER", "Temporadas con datos"),
        ],
    },
    "players": {
        "pk": ["player_id"],
        "desc": "Goleadores. La identidad sale del artículo de Wikipedia al que enlaza la ficha del partido; sin enlace no hay identidad.",
        "cols": [
            ("player_id", "TEXT", "Slug del título del artículo (sin la desambiguación entre paréntesis)"),
            ("name", "TEXT", "Nombre completo según el título del artículo"),
            ("n_goals", "INTEGER", "Goles con identidad en la base (penales incluidos, autogoles no)"),
        ],
    },
    "club_eras": {
        "desc": "Nombre oficial de un club en cada época (curado a mano en config/club_history.yaml, solo clubes con cambios conocidos).",
        "pk": ["club_id", "first_season"],
        "cols": [
            ("club_id", "TEXT", "FK clubs"),
            ("first_season", "INTEGER", "Primer año con este nombre"),
            ("last_season", "INTEGER", "Último año con este nombre"),
            ("name", "TEXT", "Nombre del club en esa época"),
            ("note", "TEXT", "Fusiones y otros hechos del club"),
        ],
    },
    "club_names": {
        "desc": "Cada forma en que una fuente escribe el nombre de un club, con el período en que se usa.",
        "pk": ["club_id", "name"],
        "cols": [
            ("club_id", "TEXT", "FK clubs"),
            ("name", "TEXT", "Nombre tal como aparece"),
            ("first_season", "INTEGER", ""),
            ("last_season", "INTEGER", ""),
            ("n_rows", "INTEGER", "Veces que aparece"),
        ],
    },
    "matches": {
        "desc": "Un partido.",
        "cols": [
            ("match_id", "TEXT", "season_id + correlativo (estable para una misma revisión)"),
            ("stage_id", "TEXT", "FK stages"),
            ("home_club_id", "TEXT", "FK clubs. Local nominal: ver venue_known"),
            ("away_club_id", "TEXT", "FK clubs"),
            ("home_goals", "INTEGER", "Goles en los 90' (o 120' si aet)"),
            ("away_goals", "INTEGER", ""),
            ("leg", "INTEGER", "1, 2, ... cuando el mismo cruce se repite en la misma celda o llave"),
            ("round", "INTEGER", "Fecha (jornada), cuando la fuente la indica"),
            ("venue_known", "INTEGER", "1 si la fuente dice quién fue local; 0 en matrices triangulares, listas sin encabezado y partidos únicos"),
            ("ht_home", "INTEGER", "Goles del local al entretiempo (es.wikipedia)"),
            ("ht_away", "INTEGER", ""),
            ("awarded", "INTEGER", "1 si el resultado oficial fue dado por secretaría (p. ej. 3-0 por alinear extranjeros de más); home_goals/away_goals es el oficial"),
            ("played_home", "INTEGER", "Goles del local en cancha, cuando difiere del oficial (partidos adjudicados)"),
            ("played_away", "INTEGER", ""),
            ("aet", "INTEGER", "1 si hubo alargue"),
            ("pen_home", "INTEGER", "Penales del local en una definición a penales"),
            ("pen_away", "INTEGER", ""),
            ("date", "TEXT", "Fecha tal como la trae la fuente (solo Football box)"),
            ("stadium", "TEXT", ""),
            ("city", "TEXT", ""),
            ("referee", "TEXT", "Árbitro principal, tal como lo escribe la fuente"),
            ("referee_id", "TEXT", "FK referees (variantes de escritura unificadas)"),
            ("var", "TEXT", "Árbitro VAR (desde 2022)"),
            ("attendance", "INTEGER", "Público"),
            ("has_note", "INTEGER", "1 si la celda tiene nota al pie (p. ej. partido adjudicado): revisar la fuente"),
            ("note", "TEXT", "Texto de la nota al pie de la fuente, cuando la trae (p. ej. 'adjudicado ... terminó 14-1')"),
            ("source_id", "TEXT", "FK sources: página de la que sale el resultado"),
            ("source_block", "TEXT", "matrix_module | matrix_wikitable | footballbox | leg_template | tie_wikitable | pair_wikitable | es_matchsheet | es_fixture_table"),
            ("crosscheck", "TEXT", "en_only (sin contraparte en es) | agree (en y es coinciden) | conflict (marcadores distintos: ver discrepancies) | es_only (falta en en, agregado desde es)"),
            ("detail_source_id", "TEXT", "FK sources: página de es.wikipedia de la que salen fecha/estadio/árbitro/goles, si aplica"),
            ("correction", "TEXT", "Si el marcador se corrigió por una verificación externa (config/external_checks.yaml): fuente y evidencia"),
        ],
    },
    "referees": {
        "desc": "Un árbitro. Unifica variantes de escritura (tildes, iniciales, segundos nombres, erratas).",
        "cols": [
            ("referee_id", "TEXT", "Slug del nombre más usado"),
            ("name", "TEXT", "Nombre más usado"),
            ("variants", "TEXT", "Todas las formas en que aparece"),
            ("n_matches", "INTEGER", "Partidos dirigidos con datos"),
        ],
    },
    "goals": {
        "desc": "Un gol, con minuto y marca de penal o autogol (es.wikipedia, fichas de partido).",
        "pk": ["match_id", "n"],
        "cols": [
            ("match_id", "TEXT", "FK matches"),
            ("n", "INTEGER", "Orden dentro del partido"),
            ("club_id", "TEXT", "FK clubs: equipo al que se le cuenta el gol"),
            ("player", "TEXT", "Jugador tal como aparece (autogol: el jugador rival)"),
            ("minute", "TEXT", "Minuto tal como aparece (p. ej. 90+2); vacío si la fuente no lo trae"),
            ("minute_int", "INTEGER", "Minuto base (90+2 -> 90)"),
            ("penalty", "INTEGER", "1 si fue de penal"),
            ("own_goal", "INTEGER", "1 si fue autogol"),
            ("player_id", "TEXT", "FK players: identidad según el artículo de Wikipedia enlazado; vacío si la ficha no enlaza al jugador"),
        ],
    },
    "discrepancies": {
        "desc": "Partidos en que English y Spanish Wikipedia dan marcadores distintos. Se publica el de en; revisar la fuente.",
        "pk": ["match_id"],
        "cols": [
            ("match_id", "TEXT", "FK matches"),
            ("en_score", "TEXT", "Marcador en en.wikipedia"),
            ("kind", "TEXT", "awarded (en trae el 3-0 oficial adjudicado, es el marcador jugado; la tabla confirma el oficial) | score (mismo cruce, otro marcador) | opponent (mismo local o visita y marcador, otro rival) | venue (es invierte local/visita o da otro marcador para un cruce que en ya tiene) | en_duplicate (en lista el partido dos veces, invertido; se eliminó la copia y match_id apunta al que se conservó)"),
            ("es_home_club_id", "TEXT", "Local según es"),
            ("es_away_club_id", "TEXT", "Visita según es"),
            ("es_score", "TEXT", "Marcador en es.wikipedia"),
            ("es_date", "TEXT", ""),
            ("table_supports", "TEXT", "Qué marcador cuadra mejor con la tabla oficial: en | es | neither. Si es 'es', matches publica el de es"),
            ("published", "TEXT", "Qué versión quedó en matches: en | es. Prioridad: verificación externa (CFDB) > tabla oficial > es > en"),
            ("external_supports", "TEXT", "Si la tabla no decide: versión (en|es) que respaldan RSSSF/CFDB, ver config/external_checks.yaml"),
            ("external_evidence", "TEXT", "Qué dicen las fuentes externas consultadas"),
            ("es_source_id", "TEXT", "FK sources"),
        ],
    },
    "crosscheck": {
        "desc": "Resumen del contraste en vs es por torneo (solo fase regular).",
        "pk": ["tournament_id"],
        "cols": [
            ("tournament_id", "TEXT", "FK tournaments"),
            ("n_en", "INTEGER", "Partidos de fase regular en en"),
            ("n_es", "INTEGER", "Partidos de fase regular en es"),
            ("agree", "INTEGER", "Mismo partido, mismo marcador"),
            ("score_conflict", "INTEGER", "Mismo cruce, marcador distinto"),
            ("opponent_conflict", "INTEGER", "Mismo local (o visita) y marcador, distinto rival"),
            ("venue_conflict", "INTEGER", "es tiene el cruce con otra localía/marcador y en ya lo tiene"),
            ("en_duplicate_dropped", "INTEGER", "Copias invertidas de un mismo partido en en, eliminadas"),
            ("es_internal_conflict", "INTEGER", "es se contradice (tabla de fechas vs ficha): se usa la ficha"),
            ("only_es_not_added", "INTEGER", "Partidos solo en es no agregados porque en ya tiene el torneo completo"),
            ("only_en", "INTEGER", ""),
            ("only_es", "INTEGER", "Agregados desde es (en tenía el torneo pero no ese partido)"),
            ("only_es_no_en", "INTEGER", "Agregados desde es (en no tenía partidos del torneo)"),
            ("unresolved_club", "INTEGER", "Filas de es con un club que no se pudo identificar"),
        ],
    },
    "standings": {
        "desc": "Una fila de una tabla de posiciones tal como la publica la fuente.",
        "pk": ["stage_id", "table_idx", "club_id"],
        "cols": [
            ("stage_id", "TEXT", "FK stages"),
            ("table_idx", "INTEGER", "Número de bloque en la página (una fase puede tener varias tablas)"),
            ("table_kind", "TEXT", "regular | aggregate (tabla acumulada o de descenso)"),
            ("club_id", "TEXT", "FK clubs"),
            ("pos", "INTEGER", ""),
            ("pld", "INTEGER", ""), ("w", "INTEGER", ""), ("d", "INTEGER", ""), ("l", "INTEGER", ""),
            ("gf", "INTEGER", ""), ("ga", "INTEGER", ""),
            ("pts", "INTEGER", "Puntos oficiales (incluye descuentos y bonificaciones)"),
            ("win_points", "INTEGER", "2 o 3 puntos por victoria"),
            ("adjust_points", "INTEGER", "Descuentos/bonificaciones"),
            ("status", "TEXT", "Marca de la fuente: C campeón, R descenso, ..."),
            ("source_id", "TEXT", "FK sources"),
        ],
    },
    "validation": {
        "desc": "Contraste de cada tabla publicada contra la suma de sus partidos.",
        "pk": ["stage_id", "table_idx"],
        "cols": [
            ("stage_id", "TEXT", "FK stages"),
            ("table_idx", "INTEGER", ""),
            ("status", "TEXT", "ok | goals_only (G/E/P cuadran, goles no) | mismatch | no_matches"),
            ("scope", "TEXT", "section (partidos de la misma sección) | tournament (todo el torneo: incluye interzonales)"),
            ("n_teams", "INTEGER", ""), ("n_matches", "INTEGER", ""), ("n_mismatched", "INTEGER", ""),
            ("detail", "TEXT", "Primeras diferencias: tabla vs partidos"),
        ],
    },
}

FKS = {
    "tournaments": [("season_id", "seasons", "season_id"), ("source_id", "sources", "source_id")],
    "stages": [("tournament_id", "tournaments", "tournament_id")],
    "club_names": [("club_id", "clubs", "club_id")],
    "club_eras": [("club_id", "clubs", "club_id")],
    "standings": [("stage_id", "stages", "stage_id"), ("club_id", "clubs", "club_id"),
                  ("source_id", "sources", "source_id")],
    "validation": [("stage_id", "stages", "stage_id")],
    "goals": [("match_id", "matches", "match_id"), ("club_id", "clubs", "club_id"), ("player_id", "players", "player_id")],
    "matches": [("stage_id", "stages", "stage_id"), ("home_club_id", "clubs", "club_id"),
                ("away_club_id", "clubs", "club_id"), ("source_id", "sources", "source_id"),
                ("referee_id", "referees", "referee_id")],
    "discrepancies": [("match_id", "matches", "match_id"), ("es_source_id", "sources", "source_id")],
    "crosscheck": [("tournament_id", "tournaments", "tournament_id")],
}

VIEWS = {
    "v_matches": """
SELECT m.match_id, s.season_id, s.year, t.name AS tournament, st.phase, st.name AS stage,
       m.home_club_id, COALESCE(he.name, hc.name) AS home, m.home_goals, m.away_goals, COALESCE(ae.name, ac.name) AS away, m.away_club_id,
       m.leg, m.round, m.venue_known, m.awarded, m.played_home, m.played_away, m.ht_home, m.ht_away, m.aet, m.pen_home, m.pen_away, m.date, m.stadium,
       m.city, m.referee_id, r.name AS referee, m.var, m.attendance, m.has_note, m.crosscheck, m.source_block, src.url AS source_url
FROM matches m
JOIN stages st USING (stage_id) JOIN tournaments t USING (tournament_id) JOIN seasons s USING (season_id)
JOIN clubs hc ON hc.club_id = m.home_club_id JOIN clubs ac ON ac.club_id = m.away_club_id
LEFT JOIN club_eras he ON he.club_id = m.home_club_id AND s.year BETWEEN he.first_season AND he.last_season
LEFT JOIN club_eras ae ON ae.club_id = m.away_club_id AND s.year BETWEEN ae.first_season AND ae.last_season
JOIN sources src ON src.source_id = m.source_id
LEFT JOIN referees r ON r.referee_id = m.referee_id""",
    "v_standings": """
SELECT s.season_id, s.year, t.name AS tournament, st.phase, st.name AS stage, x.table_idx, x.table_kind,
       x.pos, x.club_id, COALESCE(ce.name, c.name) AS club, x.pld, x.w, x.d, x.l, x.gf, x.ga, x.pts, x.win_points,
       x.adjust_points, x.status
FROM standings x
JOIN stages st USING (stage_id) JOIN tournaments t USING (tournament_id) JOIN seasons s USING (season_id)
JOIN clubs c USING (club_id)
LEFT JOIN club_eras ce ON ce.club_id = x.club_id AND s.year BETWEEN ce.first_season AND ce.last_season""",
}


# --------------------------------------------------------------------------- helpers

PLAYER_TITLES: dict = {}


def player_id(link: str) -> str:
    """Slug of the full Wikipedia article title: '(footballer, born 1954)' stays in the id because it is what
    tells two namesakes apart. The display name drops it. '' when the match sheet does not link the player."""
    title = (link or "").split("#")[0].strip()
    pid = slug(title)
    if pid:
        PLAYER_TITLES.setdefault(pid, re.sub(r"\s*\([^)]*\)\s*$", "", title).strip())
    return pid


def season_label(title: str) -> tuple[str, int]:
    m = re.match(r"^(\d{4})(?:[–-](\d{2,4}))?", title)
    y = int(m.group(1))
    return (f"{y}-{m.group(2)[-2:]}" if m.group(2) else str(y)), y


def parse_extra(extra: str) -> tuple[int, int | None, int | None]:
    aet = int("aet" in (extra or ""))
    m = re.search(r"pens?\s*(\d+)\s*[–-]\s*(\d+)", extra or "")
    return aet, (int(m.group(1)) if m else None), (int(m.group(2)) if m else None)


def to_int(v):
    if v in (None, ""):
        return None
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, int):
        return v
    m = re.sub(r"[^\d]", "", str(v))
    return int(m) if m else None


# --------------------------------------------------------------------------- main

def normalize(pages: list[dict], standings: list[dict], matches: list[dict], validation: list[dict],
              reg, discrepancies=(), crosscheck=()) -> dict[str, list[dict]]:
    T: dict[str, list[dict]] = {k: [] for k in SCHEMA}

    src_of = {}
    for p in pages:
        wiki = p.get("wiki", "en")
        sid = ("es-" if wiki == "es" else "") + slug(p["title"])
        src_of[p["title"]] = sid
        T["sources"].append({"source_id": sid, "wiki": wiki, "title": p["title"], "revid": p["revid"],
                             "rev_timestamp": p["timestamp"],
                             "url": f"https://{wiki}.wikipedia.org/w/index.php?title="
                                    f"{p['title'].replace(' ', '_')}&oldid={p['revid']}"})

    tours, stages = {}, {}
    def stage_of(r) -> str:
        season, year = (r["season_label"], r["year"]) if r.get("season_label") else season_label(r["page"])
        tid = f"{season}-{slug(r['tournament'])}"
        if tid not in tours:
            tours[tid] = {"tournament_id": tid, "season_id": season, "name": r["tournament"],
                          "source_id": src_of[r["page"]], "_year": year}
        sec = r["section"] or ""
        sgid = f"{tid}--{slug(sec) or 'main'}"
        if sgid not in stages:
            stages[sgid] = {"stage_id": sgid, "tournament_id": tid, "name": sec, "phase": r["phase"],
                            "ord": len(stages)}
        return sgid

    seq = defaultdict(int)
    id_of_order = {}
    for m in matches:
        sg = stage_of(m)
        season = tours[stages[sg]["tournament_id"]]["season_id"]
        seq[season] += 1
        mid = f"{season}-{seq[season]:04d}"
        id_of_order[m["_order"]] = mid
        aet, ph, pa = parse_extra(m.get("extra", ""))
        es_only = m.get("wiki") == "es"
        xc = "es_only" if es_only else "conflict" if m.get("_es_conflict") else "agree" if m.get("es_page") else "en_only"
        T["matches"].append({
            "match_id": mid, "stage_id": sg,
            "home_club_id": m["home_id"], "away_club_id": m["away_id"],
            "home_goals": m["home_goals"], "away_goals": m["away_goals"], "leg": m["leg"],
            "round": to_int(m.get("round")), "ht_home": m.get("ht_home"), "ht_away": m.get("ht_away"),
            "venue_known": int(bool(m["venue_known"])), "awarded": int(bool(m.get("awarded"))),
            "played_home": m.get("played_home"), "played_away": m.get("played_away"), "aet": aet, "pen_home": ph, "pen_away": pa,
            "date": m.get("date", ""), "stadium": m.get("stadium", ""), "city": m.get("city", ""),
            "referee": m.get("referee", ""), "var": m.get("var", ""),
            "attendance": to_int(m.get("attendance")), "has_note": int(bool(m.get("has_note"))),
            "note": m.get("note", ""),
            "source_id": src_of[m["page"]], "source_block": m["source"], "crosscheck": xc,
            "detail_source_id": src_of.get(m.get("es_page"), "") if m.get("es_page") else "",
            "correction": m.get("correction", "")})
        for n, g in enumerate(m.get("_goals") or [], 1):
            mi = re.match(r"\d+", g.minute or "")
            T["goals"].append({"match_id": mid, "n": n,
                               "club_id": m["home_id"] if g.side == "home" else m["away_id"],
                               "player": g.player, "minute": g.minute, "minute_int": int(mi.group(0)) if mi else None,
                               "penalty": int(g.penalty), "own_goal": int(g.own_goal),
                               "player_id": player_id(getattr(g, "link", ""))})
    T["players"] = []
    cnt = Counter(g["player_id"] for g in T["goals"] if g["player_id"] and not g["own_goal"])
    for pid, title in sorted(PLAYER_TITLES.items()):
        T["players"].append({"player_id": pid, "name": title, "n_goals": cnt.get(pid, 0)})
    from . import referees as refs
    rid, T["referees"] = refs.build(Counter(m["referee"] for m in T["matches"] if m["referee"]))
    for m in T["matches"]:
        m["referee_id"] = rid.get(m["referee"]) if m["referee"] else None
    for d in discrepancies:
        T["discrepancies"].append({"match_id": id_of_order[d["en_match_order"]], "en_score": d["en_score"],
                                   "es_score": d["es_score"], "es_date": d["es_date"], "kind": d["kind"],
                                   "table_supports": d.get("table_supports", ""),
                                   "published": d.get("published", "en"),
                                   "external_supports": d.get("external_supports", ""),
                                   "external_evidence": d.get("external_evidence", ""),
                                   "es_home_club_id": d["home_club_id"], "es_away_club_id": d["away_club_id"],
                                   "es_source_id": src_of[d["es_page"]]})

    for r in standings:
        sg = stage_of(r)
        T["standings"].append({**{k: r.get(k) for k in ("table_idx", "table_kind", "pos", "pld", "w", "d", "l",
                                                        "gf", "ga", "pts", "win_points", "adjust_points", "status")},
                               "stage_id": sg, "club_id": r["team_id"], "source_id": src_of[r["page"]]})

    # a club may appear twice in the same table only through a parse error: keep the first, report it
    seen = set()
    dedup = []
    for r in T["standings"]:
        k = (r["stage_id"], r["table_idx"], r["club_id"])
        if k in seen:
            print("  duplicate club in one table:", k)
            continue
        seen.add(k)
        dedup.append(r)
    T["standings"] = dedup

    for v in validation:
        sg = stage_of({"page": v["page"], "section": v["section"], "tournament": v["tournament"], "phase": v["phase"]})
        T["validation"].append({**{k: v[k] for k in ("table_idx", "status", "scope", "n_teams", "n_matches",
                                                      "n_mismatched", "detail")}, "stage_id": sg})

    for c in crosscheck:
        tid = f"{c['season_id']}-{slug(c['tournament'])}"
        if tid in tours:
            T["crosscheck"].append({"tournament_id": tid, **{k: c.get(k, 0) for k in
                                    ("n_en", "n_es", "agree", "score_conflict", "opponent_conflict",
                                     "venue_conflict", "en_duplicate_dropped", "es_internal_conflict", "only_en", "only_es", "only_es_no_en",
                                     "only_es_not_added", "unresolved_club")}})
    T["tournaments"] = sorted(({k: v for k, v in t.items() if not k.startswith("_")} for t in tours.values()),
                              key=lambda t: (t["season_id"], t["tournament_id"]))
    T["stages"] = list(stages.values())

    # seasons
    by_season = defaultdict(lambda: {"tours": set(), "n": 0, "val": []})
    for t in tours.values():
        by_season[(t["season_id"], t["_year"])]["tours"].add(t["tournament_id"])
    tour_season = {t["tournament_id"]: t["season_id"] for t in tours.values()}
    stage_season = {s["stage_id"]: tour_season[s["tournament_id"]] for s in stages.values()}
    n_by_season = defaultdict(int)
    for m in T["matches"]:
        n_by_season[stage_season[m["stage_id"]]] += 1
    val_by_season = defaultdict(list)
    for v in T["validation"]:
        val_by_season[stage_season[v["stage_id"]]].append(v["status"])
    for (sid, year), d in sorted(by_season.items(), key=lambda x: x[0][1]):
        st = val_by_season[sid]
        checked = [x for x in st if x != "no_matches"]
        val = ("unverified" if not checked else "mismatch" if "mismatch" in checked else
               "goals_only" if "goals_only" in checked else "ok" if len(checked) == len(st) else "partial")
        T["seasons"].append({"season_id": sid, "year": year, "n_tournaments": len(d["tours"]),
                             "n_matches": n_by_season[sid], "validation": val})
    T["seasons"].sort(key=lambda s: (s["year"], s["season_id"]))

    # clubs and the names they appear under
    names = defaultdict(lambda: {"years": [], "n": 0})
    def see(cid, label, year):
        d = names[(cid, label)]
        d["years"].append(year)
        d["n"] += 1
    for m in matches:
        y = m.get("year") or season_label(m["page"])[1]
        see(m["home_id"], m["home_label"], y)
        see(m["away_id"], m["away_label"], y)
    for r in standings:
        see(r["team_id"], r["team_label"], season_label(r["page"])[1])
    for t in reg.table():
        T["clubs"].append({k: t[k] for k in ("name", "wiki_title", "first_season", "last_season", "n_seasons")}
                          | {"club_id": t["team_id"]})
    T["club_names"] = [{"club_id": c, "name": n, "first_season": min(d["years"]), "last_season": max(d["years"]),
                        "n_rows": d["n"]} for (c, n), d in sorted(names.items()) if n]
    hist = yaml.safe_load((Path(__file__).resolve().parent.parent / "config" / "club_history.yaml").read_text()) or {}
    T["club_eras"] = []
    known = {c["club_id"] for c in T["clubs"]}
    for cid, h in sorted(hist.items()):
        if cid not in known:          # partial builds (tests, fixtures) don't contain every club
            continue
        if h.get("short_name"):
            next(c for c in T["clubs"] if c["club_id"] == cid)["name"] = h["short_name"]
        for e in h["eras"]:
            T["club_eras"].append({"club_id": cid, "first_season": e["from"], "last_season": e["to"],
                                   "name": e["name"], "note": " ".join(h.get("note", "").split())})
    return T


def write(T: dict[str, list[dict]], out: Path, sqlite_name: str = "primera.sqlite"):
    out.mkdir(parents=True, exist_ok=True)
    for name, spec in SCHEMA.items():
        cols = [c for c, _, _ in spec["cols"]]
        with (out / f"{name}.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
            w.writeheader()
            for r in T[name]:
                w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in cols})

    db = out / sqlite_name
    db.unlink(missing_ok=True)
    con = sqlite3.connect(db)
    con.execute("PRAGMA foreign_keys = ON")
    for name, spec in SCHEMA.items():
        pk = spec.get("pk") or [spec["cols"][0][0]]
        cols = [f'"{c}" {t}' for c, t, _ in spec["cols"]]
        fks = [f'FOREIGN KEY ("{c}") REFERENCES {rt}("{rc}")' for c, rt, rc in FKS.get(name, [])]
        con.execute(f"CREATE TABLE {name} ({', '.join(cols + [f'PRIMARY KEY ({', '.join(pk)})'] + fks)})")
    for name in ["sources", "seasons", "tournaments", "stages", "clubs", "club_names", "club_eras", "referees", "matches",
                 "standings", "validation", "players", "goals", "discrepancies", "crosscheck"]:
        cols = [c for c, _, _ in SCHEMA[name]["cols"]]
        con.executemany(f"INSERT INTO {name} VALUES ({','.join('?' * len(cols))})",
                        [[r.get(c) if r.get(c) != "" or c in ("date", "stadium", "referee", "name", "status", "detail")
                          else None for c in cols] for r in T[name]])
    for v, sql in VIEWS.items():
        con.execute(f"CREATE VIEW {v} AS {sql}")
    con.execute("CREATE INDEX ix_m_stage ON matches(stage_id)")
    con.execute("CREATE INDEX ix_m_home ON matches(home_club_id)")
    con.execute("CREATE INDEX ix_m_away ON matches(away_club_id)")
    bad = con.execute("PRAGMA foreign_key_check").fetchall()
    con.commit()
    con.close()
    if bad:
        raise SystemExit(f"foreign key violations: {bad[:5]}")
    (out / "datapackage.json").write_text(json.dumps(datapackage(), ensure_ascii=False, indent=1))


def datapackage() -> dict:
    ftype = {"TEXT": "string", "INTEGER": "integer"}
    res = []
    for name, spec in SCHEMA.items():
        schema = {"fields": [{"name": c, "type": ftype[t], **({"description": d} if d else {})}
                             for c, t, d in spec["cols"]],
                  "primaryKey": spec.get("pk") or spec["cols"][0][0]}
        if name in FKS:
            schema["foreignKeys"] = [{"fields": c, "reference": {"resource": rt, "fields": rc}}
                                     for c, rt, rc in FKS[name]]
        res.append({"name": name, "path": f"{name}.csv", "format": "csv", "encoding": "utf-8",
                    "description": spec["desc"], "schema": schema})
    res.append({"name": "primera-sqlite", "path": "primera.sqlite", "format": "sqlite",
                "description": "Las mismas tablas en una base SQLite, con claves foráneas y las vistas "
                               "v_matches y v_standings (partidos y tablas con nombres y temporada)."})
    return {
        "name": "chile-primera-historica",
        "title": "Primera División de Chile: resultados y tablas desde 1933",
        "licenses": [{"name": "CC-BY-SA-4.0", "path": "https://creativecommons.org/licenses/by-sa/4.0/",
                      "title": "Creative Commons Attribution Share-Alike 4.0"}],
        "sources": [{"title": "English Wikipedia, páginas de temporada de la Primera División de Chile",
                     "path": "https://en.wikipedia.org/wiki/Category:Primera_Divisi%C3%B3n_de_Chile_seasons"},
                    {"title": "Wikipedia en español, temporadas de la Primera División de Chile y sus anexos de resultados",
                     "path": "https://es.wikipedia.org/wiki/Categor%C3%ADa:Temporadas_de_la_Primera_Divisi%C3%B3n_de_Chile"}],
        "resources": res,
    }
