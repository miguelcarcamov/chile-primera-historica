"""Spanish Wikipedia: a second, partly independent source.

* Parses match sheets ({{Partido}}/{{partidos}}: date, stadium, referee, attendance, goals with minute,
  penalty and own-goal marks) and round-by-round fixture tables (Local | Resultado | Visita).
* Maps Spanish club articles to our club ids through interlanguage links (es -> en).
* Cross-checks every match against the English data: agreements enrich the English row, conflicts are
  published in `discrepancies`, and matches English lacks are added (and then validated against the
  English standings tables like any other match).
"""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import mwparserfromhell as mwp

from .fetch import API_ES, api, safe
from .wikitext import clean, find_tables, first_link, parse_table, split_sections, strip_refs

ES_SCORE = re.compile(r"(?<![\d/])(\d{1,2})\s*[:–—-]\s*(\d{1,2})(?![\d/])")
EXT_LINK = re.compile(r"\[https?://\S+\s*([^\]]*)\]")
MINUTE = re.compile(r"^\d{1,3}(?:\s*\+\s*\d{1,2})?['’]?$")
MONTHS = {m: i for i, m in enumerate(["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
                                      "septiembre", "octubre", "noviembre", "diciembre"], 1)}
MONTHS["setiembre"] = 9


@dataclass
class Goal:
    side: str            # home | away (the side the goal counts for)
    player: str
    minute: str
    penalty: bool = False
    own_goal: bool = False
    link: str = ""       # article title of the scorer ("Johan Fuentes"), when the source links the player


@dataclass
class EsMatch:
    page: str
    section: str
    round: str
    home_link: str | None
    home_label: str
    away_link: str | None
    away_label: str
    home_goals: int
    away_goals: int
    ht_home: int | None = None
    ht_away: int | None = None
    date: str = ""            # ISO when it can be parsed, else the raw text
    stadium: str = ""
    city: str = ""
    referee: str = ""
    var: str = ""
    attendance: int | None = None
    has_note: bool = False
    block: str = "es_matchsheet"
    goals: list[Goal] = field(default_factory=list)


# --------------------------------------------------------------------------- page -> tournament

def target(title: str) -> tuple[str, int, str] | None:
    """(season_id, year, tournament) on the English side for a Spanish page or annex title."""
    t = title.replace("Anexo:", "")
    m = re.search(r"Torneo (Apertura|Clausura|de Transición|Transición) (\d{4})", t)
    if m:
        kind, y = m.group(1), int(m.group(2))
        if kind == "Apertura":
            return (f"{y}-{(y + 1) % 100:02d}", y, "Apertura") if 2013 <= y <= 2016 else (str(y), y, "Apertura")
        if kind == "Clausura":
            return (f"{y - 1}-{y % 100:02d}", y - 1, "Clausura") if 2014 <= y <= 2017 else (str(y), y, "Clausura")
        return (str(y), y, "Transición") if y == 2013 else (str(y), y, "Campeonato")
    m = re.search(r"(?:Primera División de Chile|Liga de Primera) (\d{4})", t)
    if m:
        y = int(m.group(1))
        return str(y), y, "Campeonato"
    return None


# --------------------------------------------------------------------------- small parsers

def _val(t, *names) -> str:
    for n in names:
        if t.has(n):
            return str(t.get(n).value).strip()
    return ""


def team(raw: str) -> tuple[str | None, str]:
    raw = re.sub(r"^\s*(?:bgcolor|style|align)\s*=?\s*\"?[^|\"]*\"?\s*\|", "", raw, flags=re.I)
    raw = re.sub(r"\[\[(?:Archivo|File|Imagen|Image):[^\]]*\]\]", "", raw, flags=re.I)
    return first_link(raw), clean(raw).split("\n")[0].strip(" '")


def score(raw: str):
    note = bool(re.search(r"<ref|\{\{\s*(?:refn|nota|efn)", raw, re.I))
    txt = clean(EXT_LINK.sub(r"\1", strip_refs(raw)))
    sc = ES_SCORE.findall(txt)
    if not sc:
        return None
    ht = sc[1] if len(sc) > 1 and "(" in txt else None
    return int(sc[0][0]), int(sc[0][1]), (int(ht[0]) if ht else None), (int(ht[1]) if ht else None), note


def iso_date(raw: str) -> str:
    code = mwp.parse(raw)
    for t in code.filter_templates():
        if str(t.name).strip().lower() == "fecha" and len(t.params) >= 3:
            d, m, y = (str(p.value).strip() for p in t.params[:3])
            if d.isdigit() and m.isdigit() and y.isdigit():
                return f"{int(y):04d}-{int(m):02d}-{int(d):02d}"
    txt = clean(raw).lower()
    m = re.search(r"(\d{1,2}) de (\w+)(?: de (\d{4}))?", txt)
    if m and m.group(2) in MONTHS and m.group(3):
        return f"{int(m.group(3)):04d}-{MONTHS[m.group(2)]:02d}-{int(m.group(1)):02d}"
    return clean(raw).split(",")[0].strip()


CLOSED_DOORS = re.compile(r"sin\s+(asistencia|p[uú]blico|espectadores|hinchas)|puertas\s+cerradas|closed\s+doors|behind\s+closed|no\s+spectators|empty\s+stadium", re.I)


def attendance(raw: str) -> int | None:
    """Attendance as an integer. 0 means the match was played without crowd; None means the source gives no figure."""
    txt = clean(raw)
    if CLOSED_DOORS.search(txt):
        return 0
    m = re.search(r"\d[\d.\s]*", txt)
    if not m:
        return None
    v = re.sub(r"\D", "", m.group(0))
    return int(v) if v else None


def player_link(text: str) -> str:
    """Article title of the first wikilink in a goal line (File:/Archivo: links skipped)."""
    for wl in mwp.parse(text).filter_wikilinks():
        t = str(wl.title).strip()
        if t and not re.match(r"^(archivo|file|imagen|image|categor)", t, re.I):
            return t
    return ""


def goals(raw: str, side: str) -> list[Goal]:
    out = []
    for chunk in re.split(r"<br\s*/?>|\n|;", raw):
        code = mwp.parse(chunk)
        gols = [t for t in code.filter_templates() if str(t.name).strip().lower() == "gol"]
        if not gols:
            continue
        # home goals are written "Player {{gol|min}}", away goals "{{gol|min}} Player": drop the templates, keep the rest
        rest = str(chunk)
        for g_ in gols:
            rest = rest.replace(str(g_), " ")
        player = clean(rest).strip(" ,-*")
        link = player_link(rest)
        for g in gols:
            vals = [str(p.value).strip() for p in g.params]
            mins = []
            for v in vals:
                if MINUTE.match(v):
                    mins.append([v.replace("'", "").replace(" ", ""), False, False])
                elif v and mins:
                    mins[-1][1] |= v.lower().startswith("pen")
                    mins[-1][2] |= v.lower() in ("a.g.", "p.p.", "ag", "e.c.")
                elif v:   # flag before any minute: goal without minute
                    mins.append(["", v.lower().startswith("pen"), v.lower() in ("a.g.", "p.p.")])
            if not mins:
                mins = [["", False, False]]
            for mi, pen, og in mins:
                out.append(Goal(side, player, mi, pen, og, link))
    return out


# --------------------------------------------------------------------------- page parser

SHEETS = {"partido", "partidos", "ficha partido de fútbol"}
H_LOCAL = {"local", "equipo local"}
H_AWAY = {"visita", "visitante", "equipo visitante"}
H_RES = {"resultado", "marcador"}


def parse_es_page(title: str, text: str) -> list[EsMatch]:
    out: list[EsMatch] = []
    for sec in split_sections(text):
        path = " > ".join(sec.path)
        if sec.prev and sec.path and re.fullmatch(r"partidos|resultados|encuentros", sec.path[-1], re.I) \
                and re.search(r"promoci|play-?offs?|liguilla|repechaje|descenso|final", sec.prev, re.I):
            path = f"{sec.prev} > {path}"      # "== Liguilla de Promoción ==" (no text) followed by "== Partidos =="
        code = mwp.parse(sec.text)
        for t in code.filter_templates(recursive=False):
            if str(t.name).strip().lower() not in SHEETS:
                continue
            sc = score(_val(t, "resultado"))
            hl, hlab = team(_val(t, "local"))
            al, alab = team(_val(t, "visita"))
            if not sc or not hlab or not alab:
                continue
            comp = clean(_val(t, "competición"))
            rnd = re.search(r"(\d+)\.?º?\s*fecha|fecha\s*(\d+)", comp, re.I)
            m = EsMatch(title, path, (rnd.group(1) or rnd.group(2)) if rnd else "", hl, hlab, al, alab,
                        sc[0], sc[1], sc[2], sc[3], iso_date(_val(t, "fecha")),
                        clean(_val(t, "estadio")), clean(_val(t, "ciudad")),
                        clean(_val(t, "refe", "árbitro")), clean(_val(t, "var")),
                        attendance(_val(t, "asistencia")), sc[4])
            m.goals = goals(_val(t, "goleslocal"), "home") + goals(_val(t, "golesvisita"), "away")
            # an own goal listed under a side counts for that side on es.wikipedia sheets
            out.append(m)
        for raw in find_tables(sec.text):
            out += fixture_table(title, path, parse_table(raw))
    # round from the nearest "Fecha N" heading when the sheet itself does not say it
    for m in out:
        if not m.round:
            r = re.search(r"fecha\s*(\d+)|(\d+)\.?ª?º?\s*fecha", m.section, re.I)
            if r:
                m.round = r.group(1) or r.group(2)
    return out


def fixture_table(title: str, path: str, tbl) -> list[EsMatch]:
    out, cols, rnd = [], None, ""
    for row in tbl.rows:
        if all(c.header for c in row):
            hdr = [clean(c.text).strip().lower() for c in row]
            if any(h in H_LOCAL for h in hdr) and any(h in H_RES for h in hdr):
                cols = {"h": next(j for j, h in enumerate(hdr) if h in H_LOCAL),
                        "r": next(j for j, h in enumerate(hdr) if h in H_RES),
                        "a": next((j for j, h in enumerate(hdr) if h in H_AWAY), None),
                        "s": next((j for j, h in enumerate(hdr) if h in ("estadio", "lugar")), None),
                        "d": next((j for j, h in enumerate(hdr) if h in ("fecha", "día")), None)}
            else:
                r = re.search(r"fecha\s*(\d+)", " ".join(hdr))
                if r:
                    rnd = r.group(1)
            continue
        if not cols or cols["a"] is None or len(row) <= max(v for v in cols.values() if v is not None):
            continue
        sc = score(row[cols["r"]].text)
        hl, hlab = team(row[cols["h"]].text)
        al, alab = team(row[cols["a"]].text)
        if not sc or not hlab or not alab or hlab == alab:
            continue
        d = row[cols["d"]].text if cols["d"] is not None else ""
        out.append(EsMatch(title, path, rnd, hl, hlab, al, alab, sc[0], sc[1], sc[2], sc[3],
                           iso_date(d) if d else "", clean(row[cols["s"]].text) if cols["s"] is not None else "",
                           has_note=sc[4], block="es_fixture_table"))
    return out


# --------------------------------------------------------------------------- club identity

def langlinks(titles: set[str], cache: Path, online: bool) -> dict[str, str | None]:
    """es article title -> en article title (None if the es article has no English counterpart)."""
    data = json.loads(cache.read_text()) if cache.exists() else {}
    todo = sorted(t for t in titles if t not in data)
    if todo and online:
        for i in range(0, len(todo), 50):
            chunk = todo[i:i + 50]
            j = api(API_ES, action="query", titles="|".join(chunk), redirects=1, prop="langlinks",
                    lllang="en", lllimit=500)
            q = j["query"]
            norm = {n["from"]: n["to"] for n in q.get("normalized", [])}
            red = {r["from"]: r["to"] for r in q.get("redirects", [])}
            ll = {p["title"]: (p.get("langlinks") or [{}])[0].get("title") for p in q.get("pages", [])}
            for t in chunk:
                x = norm.get(t, t)
                x = red.get(x, x)
                data[t] = ll.get(x)
        cache.write_text(json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True))
    return data


def fold(s: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


class EsClubs:
    """Resolve (es link, label) to a club_id: es link -> en article -> registry; else by label."""

    def __init__(self, reg, matches_es: list[EsMatch], raw: Path, online: bool):
        self.reg = reg
        links = {m.home_link for m in matches_es} | {m.away_link for m in matches_es}
        self.ll = langlinks({l for l in links if l}, raw / "es" / "langlinks.json", online)
        enlinks = {v for v in self.ll.values() if v}
        reg.prepare(set(reg.redirects) | enlinks)
        # label dictionaries: from es links that resolved, and from every English label
        self.by_label: dict[str, Counter] = defaultdict(Counter)
        for m in matches_es:
            for link, lab in ((m.home_link, m.home_label), (m.away_link, m.away_label)):
                cid = self._from_link(link, lab)
                if cid:
                    self.by_label[fold(lab)][cid] += 1
        for cid, c in reg.labels.items():
            for lab, n in c.items():
                if not lab.startswith("__title__"):
                    self.by_label[fold(lab)][cid] += n
        self.unresolved: Counter = Counter()

    def _from_link(self, link, label) -> str | None:
        en = self.ll.get(link) if link else None
        if not en:
            return None
        from .teams import slug
        return slug(self.reg.canonical(en, label).replace("unlinked:", ""))

    def by_label_only(self, label) -> str | None:
        c = self.by_label.get(fold(label))
        return c.most_common(1)[0][0] if c else None

    def pair(self, hl, hlab, al, alab) -> tuple[str | None, str | None]:
        """Both sides of a match. es.wikipedia sometimes links the wrong article (a copy-paste error);
        when both sides land on the same club, the labels decide."""
        h, a = self.club(hl, hlab), self.club(al, alab)
        if h and h == a:
            hb, ab = self.by_label_only(hlab), self.by_label_only(alab)
            if ab and ab != h:
                a = ab
            elif hb and hb != a:
                h = hb
        return h, a

    def club(self, link, label) -> str | None:
        cid = self._from_link(link, label)
        if cid:
            return cid
        c = self.by_label.get(fold(label))
        if c:
            return c.most_common(1)[0][0]
        # abbreviated first word: "A. Italiano" -> "Audax Italiano", "M. Iquique" -> "Municipal Iquique"
        m = re.match(r"^([A-Za-zÁÉÍÓÚÑ])\.\s*(.+)$", label.strip())
        if m:
            first, rest = m.group(1).lower(), fold(m.group(2))
            hits = Counter()
            for k, cnt in self.by_label.items():
                w = k.split(" ")
                if len(w) >= 2 and w[0].startswith(first) and " ".join(w[1:]) == rest:
                    hits.update(cnt)
            if len({cid for cid in hits}) == 1:
                cid = next(iter(hits))
                self.by_label[fold(label)][cid] += 1
                return cid
        self.unresolved[label] += 1
        return None


# --------------------------------------------------------------------------- load + cross-check

def load(raw: Path) -> tuple[list[dict], list[EsMatch]]:
    man_path = raw / "es" / "manifest.json"
    if not man_path.exists():
        return [], []
    man = json.loads(man_path.read_text())
    pages, ms = [], []
    for p in man["pages"]:
        if not target(p["title"]):
            continue
        text = (raw / "es" / "pages" / f"{safe(p['title'])}.wiki").read_text()
        pages.append({**p, "wiki": "es"})
        ms += parse_es_page(p["title"], text)
    # The same match can be listed on the season page (fixture table) and in its annex (match sheet).
    # Within one group of identical (tournament, teams, score) rows the true count is the largest count
    # inside any single page+block; keep that many, preferring match sheets (they carry referee/goals).
    groups = defaultdict(list)
    for m in ms:
        groups[(target(m.page), fold(m.home_label), fold(m.away_label), m.home_goals, m.away_goals)].append(m)
    out = []
    for rows in groups.values():
        n = max(Counter((m.page, m.block) for m in rows).values())
        rows.sort(key=lambda m: (m.block != "es_matchsheet", "Anexo:" not in m.page, not m.referee))
        out += rows[:n]
    return pages, out


def crosscheck(en: list[dict], es: list[EsMatch], clubs: EsClubs, classify_phase) -> tuple[list[dict], list[dict], list[dict]]:
    """Returns (es-only matches to add, discrepancies, per-tournament summary).
    Enriches matching English rows in place (date, stadium, referee, attendance, round, venue, goals)."""
    en_by_t = defaultdict(list)
    for m in en:
        if m["phase"] in ("league", "group"):
            en_by_t[(m["season_id"], m["tournament"])].append(m)
    es_by_t = defaultdict(list)
    for m in es:
        tg = target(m.page)
        ph = classify_phase(m.section + " " + m.page.replace("fase regular", ""))
        if ph not in ("league", "group"):
            continue
        h, a = clubs.pair(m.home_link, m.home_label, m.away_link, m.away_label)
        es_by_t[(tg[0], tg[2])].append((m, h, a, tg))
    es_internal = {}
    for key, rows in list(es_by_t.items()):        # same match under two spellings of a club name
        groups = defaultdict(list)
        for r in rows:
            groups[(r[1], r[2], r[0].home_goals, r[0].away_goals)].append(r)
        keep = []
        for g in groups.values():
            n = max(Counter((r[0].page, r[0].block) for r in g).values())
            g.sort(key=lambda r: (r[0].block != "es_matchsheet", not r[0].referee))
            keep += g[:n]
        # a pairing can only be played once per round: a fixture-table row and a match sheet for the same
        # (home, away, round) with different scores contradict each other inside es -> trust the sheet
        by_round = defaultdict(list)
        for r in keep:
            if r[0].round:
                by_round[(frozenset((r[1], r[2])), r[0].round)].append(r)
        drop = set()
        for g in by_round.values():
            if len(g) > 1 and any(r[0].block == "es_matchsheet" for r in g):
                drop |= {id(r) for r in g if r[0].block != "es_matchsheet"}
        es_internal[key] = len(drop)
        es_by_t[key] = [r for r in keep if id(r) not in drop]

    add, disc, summary = [], [], []
    for key, rows in sorted(es_by_t.items()):
        ens = en_by_t.get(key, [])
        used = set()
        idx = defaultdict(list)
        for i, m in enumerate(ens):
            idx[(m["home_id"], m["away_id"])].append(i)
            if not m["venue_known"]:
                idx[frozenset((m["home_id"], m["away_id"]))].append(i)
        c = Counter()
        pending = []
        for m, h, a, tg in rows:
            if not h or not a:
                c["unresolved_club"] += 1
                continue
            hit = None
            for i in idx.get((h, a), []):                       # same venue, same score
                e = ens[i]
                if i not in used and (e["home_goals"], e["away_goals"]) == (m.home_goals, m.away_goals):
                    hit = i
                    break
            if hit is None:                                     # venue unknown in English: orientation from es
                for i in idx.get(frozenset((h, a)), []):
                    e = ens[i]
                    if i in used:
                        continue
                    if e["home_id"] == h and (e["home_goals"], e["away_goals"]) == (m.home_goals, m.away_goals) or \
                       e["home_id"] == a and (e["away_goals"], e["home_goals"]) == (m.home_goals, m.away_goals):
                        hit = i
                        break
            if hit is not None:
                used.add(hit)
                enrich(ens[hit], m, h, a)
                c["agree"] += 1
            else:
                pending.append((m, h, a, tg))
        def conflict(e, m, h, a, kind):
            disc.append({"season_id": key[0], "tournament": key[1], "home_club_id": h, "away_club_id": a,
                         "en_score": f"{e['home_goals']}-{e['away_goals']}",
                         "es_score": f"{m.home_goals}-{m.away_goals}", "es_date": m.date,
                         "en_match_order": e["_order"], "es_page": m.page, "kind": kind})
            e["_es_conflict"] = True
            c[f"{kind}_conflict"] += 1

        # second pass: same pair, different score -> score conflict
        rest = []
        for m, h, a, tg in pending:
            cand = [i for i in idx.get((h, a), []) + idx.get(frozenset((h, a)), []) if i not in used]
            if cand:
                used.add(cand[0])
                conflict(ens[cand[0]], m, h, a, "score")
            else:
                rest.append((m, h, a, tg))
        # third pass: an unmatched en row with the same home team (or away team) and the same score is the
        # same match with a different opponent in one of the sources -> opponent conflict, do not add
        rest2 = []
        for m, h, a, tg in rest:
            cand = [i for i, e in enumerate(ens) if i not in used and
                    (e["home_goals"], e["away_goals"]) == (m.home_goals, m.away_goals) and
                    (e["home_id"] == h or e["away_id"] == a)]
            if cand:
                used.add(cand[0])
                conflict(ens[cand[0]], m, h, a, "opponent")
            else:
                rest2.append((m, h, a, tg))
        # only fill gaps: if en already lists at least as many matches as es, extra es rows are not added;
        # and a pairing is not added if en already has as many meetings of those two clubs as es does
        complete = len(ens) >= len(rows)
        pair_es = Counter(frozenset((h, a)) for _, h, a, _ in rows if h and a)
        pair_en = Counter(frozenset((e["home_id"], e["away_id"])) for e in ens)
        for m, h, a, tg in rest2:
            pk = frozenset((h, a))
            if ens and pair_en[pk] >= pair_es[pk]:
                e = next((ens[i] for i in range(len(ens)) if frozenset((ens[i]["home_id"], ens[i]["away_id"])) == pk
                          and not ens[i].get("_es_conflict") and i not in used), None) or \
                    next(e for e in ens if frozenset((e["home_id"], e["away_id"])) == pk)
                conflict(e, m, h, a, "venue")
                continue
            if not ens:
                c["only_es_no_en"] += 1
                add.append(es_row(m, h, a, tg, key))
            elif not complete:
                c["only_es"] += 1
                add.append(es_row(m, h, a, tg, key))
            else:
                c["only_es_not_added"] += 1
        c["es_internal_conflict"] = es_internal.get(key, 0)
        # en lists one match twice, mirrored (A 0-0 B and B 0-0 A) where es has a single meeting:
        # drop the unmatched copy and log it
        for i, e in enumerate(ens):
            if i in used:
                continue
            pk = frozenset((e["home_id"], e["away_id"]))
            twin = next((ens[j] for j in used if ens[j]["home_id"] == e["away_id"] and ens[j]["away_id"] == e["home_id"]
                         and (ens[j]["home_goals"], ens[j]["away_goals"]) == (e["away_goals"], e["home_goals"])), None)
            if twin is not None and pair_en[pk] > pair_es[pk]:
                e["_drop"] = True
                used.add(i)
                disc.append({"season_id": key[0], "tournament": key[1], "home_club_id": e["home_id"],
                             "away_club_id": e["away_id"], "en_score": f"{e['home_goals']}-{e['away_goals']}",
                             "es_score": "", "es_date": "", "en_match_order": twin["_order"], "es_page": rows[0][0].page,
                             "kind": "en_duplicate"})
                c["en_duplicate_dropped"] += 1
        c["only_en"] = len(ens) - len(used)
        summary.append({"season_id": key[0], "tournament": key[1], "n_en": len(ens), "n_es": len(rows), **c})
    # tournaments with English data but nothing comparable on es
    for key, ens in en_by_t.items():
        if key not in es_by_t:
            summary.append({"season_id": key[0], "tournament": key[1], "n_en": len(ens), "n_es": 0,
                            "only_en": len(ens)})
    return add, disc, summary


def enrich(e: dict, m: EsMatch, h: str, a: str):
    if not e["venue_known"] and e["home_id"] != h:     # flip to the es orientation (es states local/visita)
        e["home_id"], e["away_id"] = e["away_id"], e["home_id"]
        e["home_goals"], e["away_goals"] = e["away_goals"], e["home_goals"]
        e["home_label"], e["away_label"] = e["away_label"], e["home_label"]
    if not e["venue_known"]:
        e["venue_known"] = True
        e["venue_from"] = "es"
    for k, v in (("date", m.date), ("stadium", m.stadium), ("referee", m.referee)):
        if v and not e.get(k):
            e[k] = v
    if m.attendance is not None and e.get("attendance") in (None, ""):
        e["attendance"] = m.attendance
    e.update(round=m.round, city=m.city, var=m.var, ht_home=m.ht_home, ht_away=m.ht_away,
             _goals=m.goals, es_page=m.page)


def es_row(m: EsMatch, h: str, a: str, tg, key) -> dict:
    return {"page": m.page, "season_id": key[0], "year": tg[1], "tournament": key[1], "section": m.section,
            "phase": "league", "source": m.block, "block_idx": 0, "home_id": h, "away_id": a,
            "home_label": m.home_label, "away_label": m.away_label, "home_goals": m.home_goals,
            "away_goals": m.away_goals, "venue_known": True, "leg": 1, "has_note": m.has_note,
            "date": m.date, "stadium": m.stadium, "referee": m.referee, "attendance": "" if m.attendance is None else m.attendance,
            "extra": "", "round": m.round, "city": m.city, "var": m.var, "ht_home": m.ht_home,
            "ht_away": m.ht_away, "_goals": m.goals, "es_page": m.page, "wiki": "es"}
