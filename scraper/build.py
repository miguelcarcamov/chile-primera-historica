"""raw/ wikitext  ->  normalized data/*.csv + data/primera.sqlite (see scraper/normalize.py)

    python -m scraper.build              # resolves redirects online (cached in raw/redirects.json)
    python -m scraper.build --offline    # use the cache only
"""
from __future__ import annotations

import argparse
import csv
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
import yaml

from .fetch import safe
from .parse import parse_page
from . import es as es_src
from .normalize import normalize, write
from .teams import TeamRegistry, slug

ROOT = Path(__file__).resolve().parent.parent
RAW, DATA = ROOT / "raw", ROOT / "data"

PLAYOFF = re.compile(r"play-?offs?|liguilla|final|semi|quarter|knockout|octavos|cuartos|desempate|tie-?break"
                     r"|pre-libertadores|pre-sudamericana|copa libertadores|copa sudamericana|playoff", re.I)
PROMO = re.compile(r"relegation|promotion|promoci[oó]n|descenso|ascenso", re.I)
GROUP = re.compile(r"\bgroup\b|\bgrupo\b|\bzone\b|\bzona\b|\bconference\b", re.I)
CUP = re.compile(r"\b(copa|cup|torneo de invierno|polla)\b(?!.*(libertadores|sudamericana))", re.I)
AGGREGATE = re.compile(r"aggregate|overall|cumulative|acumulad|annual table|tabla anual|relegation table", re.I)


def classify_phase(section: str) -> str:
    if PROMO.search(section):
        return "promotion_relegation"
    if CUP.search(section) and not re.search(r"libertadores|sudamericana", section, re.I):
        return "cup"                 # side cups printed on the season page (not league matches)
    if PLAYOFF.search(section):
        return "playoff"
    if GROUP.search(section):
        return "group"
    return "league"


def tournament_of(title: str, section: str) -> str:
    m = re.search(r"Apertura|Clausura", title)
    if m:
        return m.group(0)
    m = re.search(r"Apertura|Clausura|Transici[oó]n|Transition|Metropolitano|Provincial", section)
    if m:
        return {"Transition": "Transición", "Transicion": "Transición"}.get(m.group(0), m.group(0))
    return "Campeonato"


CUP_PAGE = re.compile(r"^\d{4}(?:[–-]\d{2})? Copa ")


def cup_name(title: str) -> str:
    return re.sub(r"^\d{4}(?:[–-]\d{2})?\s*", "", title)       # "2019 Copa Chile" -> "Copa Chile"


def season_meta(title: str) -> dict:
    m = re.match(r"^(\d{4})(?:[–-](\d{2,4}))?", title)
    y = int(m.group(1))
    label = f"{y}-{m.group(2)[-2:]}" if m.group(2) else str(y)
    return {"season_id": slug(title), "year": y, "season_label": label}


def substitute_templates(text: str, templates: dict[str, str]) -> str:
    def body(t: str) -> str:
        oi = re.findall(r"<onlyinclude>(.*?)</onlyinclude>", t, re.S)
        if oi:
            return "\n".join(oi)
        return re.sub(r"<noinclude>.*?</noinclude>", "", t, flags=re.S)

    def rep(m):
        name = m.group(1).strip()
        key = name[1:] if name.startswith(":") else "Template:" + name
        return "\n" + body(templates[key]) + "\n" if key in templates else m.group(0)

    return re.sub(r"\{\{\s*(:?\d{4}[^{}|]*?)\s*(?:\|[^{}]*)?\}\}", rep, text)


def write_csv(path: Path, rows: list[dict], cols: list[str]):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in cols})


SOURCE_RANK = {"footballbox": 0, "leg_template": 1, "tie_wikitable": 2, "pair_wikitable": 2, "matrix_module": 3, "matrix_wikitable": 4}


TABLE_SOURCES = {"matrix_module", "matrix_wikitable", "tie_wikitable", "pair_wikitable"}


def dedup(matches: list[dict]) -> list[dict]:
    """Inside one page/tournament the same match can be listed by several blocks (results matrix,
    knockout table, Football box). Within a group of identical (teams, score) rows, the true number
    of matches is the largest count coming from any single source; keep that many rows, preferring
    the richest source (Football box carries date/stadium/referee)."""
    groups = defaultdict(list)
    for m in matches:
        groups[(m["page"], m["tournament"], m["home_id"], m["away_id"], m["home_goals"], m["away_goals"])].append(m)
    keep = []
    for rows in groups.values():
        # table-like blocks hold many matches: a repeat inside one block is real, across blocks a copy.
        # Football boxes / leg templates hold one match per block: count them per source.
        per = Counter((r["source"], r["block_idx"] if r["source"] in TABLE_SOURCES else 0) for r in rows)
        n = max(per.values())
        keep += sorted(rows, key=lambda r: (SOURCE_RANK.get(r["source"], 9), r["_order"]))[:n]
    keep.sort(key=lambda r: r["_order"])
    return keep


def infer_win_points(r: dict):
    if r["win_points"] or r["pts"] is None or r["w"] is None or r["d"] is None:
        return r["win_points"]
    base = r["pts"] - (r["adjust_points"] or 0)
    for wp in (3, 2):
        if wp * r["w"] + r["d"] == base:
            return wp
    return None


def validate(page, section, table: list[dict], matches: list[dict]) -> dict:
    agg = defaultdict(lambda: Counter())
    for m in matches:
        h, a, hg, ag = m["home_id"], m["away_id"], m["home_goals"], m["away_goals"]
        for t, gf, ga in ((h, hg, ag), (a, ag, hg)):
            agg[t]["gf"] += gf
            agg[t]["ga"] += ga
            agg[t]["w" if gf > ga else "d" if gf == ga else "l"] += 1
    bad, wdl_bad = [], 0
    for r in table:
        c = agg.get(r["team_id"], Counter())
        exp = {k: r[k] for k in ("w", "d", "l", "gf", "ga") if r[k] is not None}
        got = {k: c[k] for k in exp}
        if exp != got:
            bad.append(f"{r['team_id']}: table {exp} vs matches {got}")
            wdl_bad += any(exp.get(k) != got.get(k) for k in ("w", "d", "l") if k in exp)
    if not matches:
        status, bad = "no_matches", []
    elif not bad:
        status = "ok"
    elif wdl_bad == 0:
        status = "goals_only"        # every W/D/L matches; only goal totals differ (typos or carried-over goals)
    else:
        status = "mismatch"
    return {"page": page, "section": section, "status": status, "n_teams": len(table),
            "n_matches": len(matches), "n_mismatched": len(bad), "detail": " ; ".join(bad[:6])}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--raw", default=str(RAW))
    ap.add_argument("--out", default=str(DATA))
    a = ap.parse_args()
    raw, out = Path(a.raw), Path(a.out)

    man = json.loads((raw / "manifest.json").read_text())
    templates = {t["title"]: (raw / "templates" / f"{safe(t['title'])}.wiki").read_text()
                 for t in man.get("templates", [])}
    reg = TeamRegistry(online=not a.offline, cache=raw / "redirects.json")

    parsed = []
    for p in sorted(man["pages"], key=lambda x: x["title"]):
        text = (raw / "pages" / f"{safe(p['title'])}.wiki").read_text()
        res = parse_page(substitute_templates(text, templates))
        if not res.matches and not any(r.pld for r in res.standings):    # empty or future season
            print("  skipped (no tables):", p["title"])
            continue
        parsed.append((p, res))
        for r in res.standings:
            reg.observe(r.team_link, r.team_label)
        for m in res.matches:
            reg.observe(m.home_link, m.home_label)
            reg.observe(m.away_link, m.away_label)

    links = set()
    for _, res in parsed:
        links |= {r.team_link for r in res.standings} | {m.home_link for m in res.matches} | \
                 {m.away_link for m in res.matches}
    reg.prepare({l for l in links if l})

    seasons, standings, matches, issues = [], [], [], []
    order = 0
    for p, res in parsed:
        meta = season_meta(p["title"])
        sid, year = meta["season_id"], meta["year"]
        tours = set()
        is_cup = bool(CUP_PAGE.match(p["title"]))
        for r in ([] if is_cup else res.standings):
            d = r.__dict__.copy()
            tour = tournament_of(p["title"], r.section)
            tours.add(tour)
            d.update(meta, page=p["title"], tournament=tour, phase=classify_phase(r.section),
                     table_kind="aggregate" if AGGREGATE.search(r.section) else "regular",
                     team_id=reg.team_id(r.team_link, r.team_label, year))
            d["win_points"] = infer_win_points(d)
            standings.append(d)
        for m in res.matches:
            d = m.__dict__.copy()
            d["_goals"] = d.pop("goals") if is_cup and d.get("goals") else None
            if not is_cup:
                d.pop("goals", None)
            tour = cup_name(p["title"]) if is_cup else tournament_of(p["title"], m.section)
            tours.add(tour)
            order += 1
            d.update(meta, page=p["title"], tournament=tour, phase="cup" if is_cup else classify_phase(m.section),
                     _order=order,
                     home_id=reg.team_id(m.home_link, m.home_label, year),
                     away_id=reg.team_id(m.away_link, m.away_label, year))
            matches.append(d)
        issues += [{"page": p["title"], "issue": i} for i in res.issues]
        issues += [{"page": p["title"], "issue": f"unresolved transclusion: {t}"}
                   for t in res.transclusions if (t.lstrip(":") if t.startswith(":") else "Template:" + t) not in templates]
        if not res.standings and not is_cup:
            issues.append({"page": p["title"], "issue": "no standings table parsed"})
        if not res.matches:
            issues.append({"page": p["title"], "issue": "no matches parsed"})
        seasons.append({**meta, "title": p["title"], "tournaments": ";".join(sorted(tours)),
                        "revid": p["revid"], "rev_timestamp": p["timestamp"],
                        "wiki_url": f"https://en.wikipedia.org/w/index.php?title={p['title'].replace(' ', '_')}&oldid={p['revid']}"})

    matches = dedup(matches)
    for m in matches:
        m["season_key"] = m["season_label"]

    # ---- second source: Spanish Wikipedia (cross-check, enrich, fill gaps)
    es_pages, es_ms = es_src.load(raw)
    discrepancies, crosscheck = [], []
    if es_ms:
        clubs = es_src.EsClubs(reg, es_ms, raw, online=not a.offline)
        for m in matches:
            m["season_id_label"] = m["season_label"]
        en_view = [dict(m, season_id=m["season_label"]) for m in matches]
        add, discrepancies, crosscheck = es_src.crosscheck(en_view, es_ms, clubs, classify_phase)
        # crosscheck enriched the copies; copy the enrichment back
        for m, v in zip(matches, en_view):
            for k in ("home_id", "away_id", "home_goals", "away_goals", "home_label", "away_label", "venue_known",
                      "venue_from", "date", "stadium", "referee", "attendance", "round", "city", "var",
                      "ht_home", "ht_away", "_goals", "es_page", "_es_conflict", "_drop"):
                if k in v:
                    m[k] = v[k]
        league_secs = defaultdict(set)
        for r in standings:
            if r["phase"] in ("league", "group") and r["table_kind"] == "regular":
                league_secs[(r["season_label"], r["tournament"])].add(r["section"])
        for r in add:
            secs = league_secs.get((r["season_id"], r["tournament"]), set())
            r["section"] = next(iter(secs)) if len(secs) == 1 else "Fase regular (es.wikipedia)"
            order += 1
            r.update(_order=order, season_label=r["season_id"], season_key=r["season_id"])
            reg.register(r["home_id"], r["home_label"], r["year"])
            reg.register(r["away_id"], r["away_label"], r["year"])
        n0 = len(matches)
        matches = [m for m in matches if not m.get("_drop")] + add
        print(f"es: dropped {n0 + len(add) - len(matches)} mirrored duplicates from en")
        if clubs.unresolved:
            issues += [{"page": "es.wikipedia", "issue": f"unresolved club label: {k} ({n}x)"}
                       for k, n in clubs.unresolved.most_common()]
        print(f"es: {len(es_ms)} rows | added {len(add)} | score conflicts {len(discrepancies)} | "
              f"unresolved labels {len(clubs.unresolved)}")
    per_season = Counter(m["season_id"] for m in matches)
    for i, m in enumerate(matches):
        m["match_id"] = f"{m['season_id']}-{i:05d}"
    for s in seasons:
        s["n_matches"] = per_season[s["season_id"]]
        s["n_teams"] = len({r["team_id"] for r in standings if r["season_id"] == s["season_id"]})

    # ---- matches the source's own footnote says were awarded ("Game was awarded to X ... originally ended 14-1")
    for m in matches:
        nt = m.get("note") or ""
        if re.search(r"awarded|walkover", nt, re.I):
            m["awarded"] = 1
            mo = re.search(r"originally (?:ended|finished|was|ended up)\D{0,12}(\d+)\s*[-–]\s*(\d+)", nt, re.I)
            if mo:
                m["played_home"], m["played_away"] = int(mo.group(1)), int(mo.group(2))

    # ---- external checks (config/external_checks.yaml). Trust order: CFDB > RSSSF > es > en (the official table only breaks ties between es and en).
    ext_all = yaml.safe_load((ROOT / "config" / "external_checks.yaml").read_text()) or []
    key_of = lambda season, h, a, sc: (str(season), h, a, str(sc))
    external = {key_of(x["season"], x["home"], x["away"], x["en_score"]): x for x in ext_all if "supports" in x}
    fixes = {key_of(x["season"], x["home"], x["away"], x["en_score"]) + (x.get("tournament"),): x
             for x in ext_all if "score" in x}
    seen_keys = set()
    for m in matches:
        k = key_of(m["season_key"], m["home_id"], m["away_id"], f"{m['home_goals']}-{m['away_goals']}")
        x = fixes.get(k + (m["tournament"],)) or fixes.get(k + (None,))
        if x:
            seen_keys.add(k + (x.get("tournament"),))
            m["home_goals"], m["away_goals"] = (int(v) for v in str(x["score"]).split("-"))
            m["correction"] = f"{x['by']}: {x['evidence']}"

    # ---- arbitration: when en and es disagree, the official table decides which score it supports
    if discrepancies:
        tabs = defaultdict(list)
        for r in standings:
            if r["table_kind"] == "regular" and r["phase"] in ("league", "group"):
                tabs[(r["season_label"], r["tournament"], r["page"], r["section"], r["table_idx"])].append(r)
        by_t = defaultdict(list)
        for m in matches:
            if m["phase"] in ("league", "group"):
                by_t[(m["season_key"], m["tournament"])].append(m)
        by_order = {m["_order"]: m for m in matches}

        def misfit(ms, tables):
            return sum(validate("", "", rows, ms)["n_mismatched"] for rows in tables)

        for d in discrepancies:
            d["table_supports"] = ""
            if d["kind"] not in ("score", "opponent"):
                continue
            e = by_order.get(d["en_match_order"])
            tables = [rows for k, rows in tabs.items() if (k[0], k[1]) == (d["season_id"], d["tournament"])]
            if e is None or not tables:
                continue
            ms = by_t[(d["season_id"], d["tournament"])]
            hg, ag = (int(x) for x in d["es_score"].split("-"))
            seen_keys.add((str(d["season_id"]), e["home_id"], e["away_id"], f"{e['home_goals']}-{e['away_goals']}"))
            alt = dict(e, home_id=d["home_club_id"], away_id=d["away_club_id"], home_goals=hg, away_goals=ag)
            before = misfit(ms, tables)
            after = misfit([alt if x is e else x for x in ms], tables)
            d["table_supports"] = "es" if after < before else "en" if after > before else "neither"
            x = external.get(key_of(d["season_id"], e["home_id"], e["away_id"], f"{e['home_goals']}-{e['away_goals']}"))
            if x:
                d["external_supports"], d["external_evidence"] = x["supports"], f"{x['by']}: {x['evidence']}"
            winner = x["supports"] if x else "en" if d["table_supports"] == "en" else "es"
            d["published"] = winner
            if winner == "es":
                e.update(home_id=alt["home_id"], away_id=alt["away_id"], home_goals=hg, away_goals=ag,
                         _score_from="es")
            elif d["kind"] == "score" and (e["home_goals"], e["away_goals"]) in ((3, 0), (0, 3)) \
                    and d["table_supports"] == "en":
                # official 3-0/0-3 in en, a different score in es, and the table counts the 3-0:
                # a match awarded by the disciplinary tribunal; es reports the score played on the pitch
                d["kind"] = "awarded"
                e.update(awarded=1, played_home=hg, played_away=ag)
        print("arbitration:", Counter((d["kind"], d["table_supports"], d.get("external_supports", ""), d.get("published", ""))
                                      for d in discrepancies))
    for k in (set(external) | set(fixes)) - seen_keys - {k + (None,) for k in seen_keys}:
        print("WARNING: external_checks.yaml entry matches nothing:", k)

    # validation: each standings table vs the matches in the same page + section
    by_sec = defaultdict(list)
    for m in matches:
        by_sec[(m["page"], m["section"])].append(m)
    tables = defaultdict(list)
    for r in standings:
        tables[(r["page"], r["section"], r["table_idx"])].append(r)
    by_tour = defaultdict(list)
    for m in matches:
        if m["phase"] in ("league", "group"):
            by_tour[(m["season_key"], m["tournament"])].append(m)
    rank = {"ok": 0, "goals_only": 1, "mismatch": 2, "no_matches": 3}
    validation = []
    for (pg, sec, _), rows in tables.items():
        if rows[0]["table_kind"] != "regular":
            continue
        v = validate(pg, sec, rows, by_sec.get((pg, sec), []))
        v["scope"] = "section"
        key = (pg, sec, _)
        if v["status"] != "ok" and rows[0]["phase"] in ("league", "group"):
            # zone tables often include inter-zone games listed in another section
            w = validate(pg, sec, rows, by_tour.get((rows[0]["season_label"], rows[0]["tournament"]), []))
            better = (rank[w["status"]], w["n_mismatched"]) < (rank[v["status"]], v["n_mismatched"])
            if w["status"] == "ok" or (better and v["status"] != "no_matches"):
                v, v["scope"] = w, "tournament"
        v["_key"] = key
        validation.append(v)
    vstat = {}
    for v in validation:
        vstat.setdefault(v["page"], []).append(v["status"])
    for s in seasons:
        st = vstat.get(s["title"], [])
        checked = [x for x in st if x != "no_matches"]
        s["validation"] = ("unverified" if not checked else
                           "mismatch" if "mismatch" in checked else
                           "goals_only" if "goals_only" in checked else
                           "ok" if len(checked) == len(st) else "partial")

    meta_of = {(pg, sec, idx): rows[0] for (pg, sec, idx), rows in tables.items()}
    for v in validation:
        r = meta_of[v["_key"]]
        v.update(tournament=r["tournament"], phase=r["phase"], table_idx=r["table_idx"])
    pages_used = [p for p, _ in parsed]
    T = normalize(pages_used + es_pages, standings, matches, validation, reg, discrepancies, crosscheck)
    write(T, out, issues=issues)
    for m in matches:      # invariant: a club never plays itself
        if m["home_id"] == m["away_id"]:
            issues.append({"page": m["page"], "issue": f"{m['season_key']} {m['home_id']} plays itself ({m['home_goals']}-{m['away_goals']})"})
    write_csv(out / "issues.csv", issues, ["page", "issue"])

    from .gaps import find
    gaps = find(out / "primera.sqlite", out)
    c = Counter(v["status"] for v in validation)
    print(f"missing matches vs official tables: {sum(int(g['missing_matches']) for g in gaps)} in {len(gaps)} tables")
    print(f"{len(seasons)} pages | {len(matches)} matches | {len(standings)} standings rows | "
          f"{len(reg.labels)} teams | tables: {dict(c)} | issues: {len(issues)}")


if __name__ == "__main__":
    main()
