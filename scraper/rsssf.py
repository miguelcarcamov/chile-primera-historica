"""Third, independent source used ONLY for verification: RSSSF season pages.

RSSSF pages are compiled by named authors and say: "You are free to copy this document in whole or
part provided that proper acknowledgement is given to the author. All rights reserved." Because of
the "all rights reserved", this project does not redistribute RSSSF pages or merge RSSSF results into
the CC BY-SA tables. It downloads them to raw/rsssf/ (git-ignored), compares match by match, and
publishes only the comparison (data/crosscheck_rsssf.csv), with the RSSSF score shown for the
matches where sources differ, credited to the page's author.

    python -m scraper.rsssf            # download missing pages (2 s between requests) and compare
    python -m scraper.rsssf --offline  # compare with the pages already downloaded
"""
from __future__ import annotations

import argparse
import csv
import html
import re
import sqlite3
import time
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

import requests
import yaml

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "raw" / "rsssf"
DATA = ROOT / "data"
BASE = "https://rsssf.org/tablesc/"
UA = "chile-primera-historica/0.1 (open data project; verification against RSSSF)"
ALIASES = ROOT / "config" / "rsssf_aliases.yaml"


def pages() -> dict[str, list[int]]:
    """RSSSF file -> season years it covers (as linked from rsssf.org/tablesc/chilehist.html)."""
    out = {}
    for y in range(1933, 2000):
        if y in (1984, 1985, 1986):
            out[f"chilecup{y % 100:02d}"] = [y]
        else:
            out[f"chile{y % 100:02d}"] = [y]
    for y in range(2000, 2010):
        out[f"chile{y % 100:02d}"] = [y]
    for y in range(2010, 2026):
        out[f"chile{y}"] = [y, y - 1] if 2014 <= y <= 2017 else [y]   # Clausura Y belongs to season Y-1/Y
    out["chile2017a"] = [2017]
    return out


def fetch(names, offline: bool):
    RAW.mkdir(parents=True, exist_ok=True)
    s = requests.Session()
    s.headers["User-Agent"] = UA
    for n in names:
        p = RAW / f"{n}.html"
        if p.exists() or offline:
            continue
        r = s.get(BASE + n + ".html", timeout=60)
        if r.status_code == 200:
            p.write_bytes(r.content)
        else:
            print("  rsssf missing:", n, r.status_code)
        time.sleep(2)


# --------------------------------------------------------------------------- parsing

MATCH = re.compile(r"^\s*([A-Za-zÀ-ÿ'´`.\-/ ]+?)\s{1,}(\d{1,2})-(\d{1,2})\s+([A-Za-zÀ-ÿ'´`.\-/ ]+?)\s*(\[[^\]]*\])?\s*(?:\(.*\))?\s*$")
STOP = re.compile(r"^\s*(copa chile|primera b|second (division|level)|segunda|tercera|copa [a-z]|torneo de ascenso"
                  r"|about this document|cup\b|chilean cup|second phase of primera b)", re.I)
SKIP_NAMES = re.compile(r"^(round|leg|aggregate|first|second|final|semifinal|quarter|replay|playoff)\b", re.I)


def text_of(path: Path) -> str:
    raw = path.read_bytes()
    try:
        t = raw.decode("utf-8")
    except UnicodeDecodeError:
        t = raw.decode("latin-1")
    t = re.sub(r"<[^>]+>", "", t)
    return html.unescape(t).replace("\t", "    ")


CUP_START = re.compile(r"^\s*(?:first division\.\s*)?(campeonato de apertura|copa polla|polla gol|copa chile)\b", re.I)
LEAGUE_START = re.compile(r"^\s*(first division\.\s*)?(campeonato oficial|campeonato nacional|torneo oficial)\b", re.I)


def parse(path: Path, year: int = 2000) -> tuple[list[dict], str]:
    """Primera División match lines (league, liguillas, playoffs) and the author credit.
    Before 1997 a "Campeonato de Apertura" was a separate cup (Copa Chile / Polla Gol), not the league."""
    out, seen_match, skipping = [], False, False
    author = ""
    lines = text_of(path).split("\n")
    for ln in lines:
        a = re.search(r"(?:Author|Prepared and maintained by)[:\s]+([^\n(]+?)(?:\s+for the|\s*\(|$)", ln)
        if a and not author:
            author = a.group(1).strip(" _*")
    for ln in lines:
        if year < 1997 and CUP_START.match(ln):
            skipping = True
            continue
        if skipping and LEAGUE_START.match(ln):
            skipping = False
            continue
        if seen_match and (STOP.match(ln) or re.search(r"\bcopa chile\b|^\s*primera a:", ln, re.I)):
            break
        if seen_match and re.search(r"relegated[.,].*\bpromoted\.?\s*$", ln, re.I):
            break                       # the promotion/relegation outcome closes the Primera section
        if skipping:
            continue
        m = MATCH.match(ln)
        if not m:
            continue
        h, hg, ag, a = m.group(1).strip(), int(m.group(2)), int(m.group(3)), m.group(4).strip()
        if SKIP_NAMES.match(h) or SKIP_NAMES.match(a) or len(h) < 3 or len(a) < 3:
            continue
        seen_match = True
        out.append({"home": h, "away": a, "hg": hg, "ag": ag, "note": (m.group(5) or "").strip("[]")})
    return out, author


# --------------------------------------------------------------------------- names -> club ids

def fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\b(dep|deportes|club|cd|c\.d|f\.c|fc)\b\.?", " ", s)
    return " ".join(re.findall(r"[a-z]+", s))


class Names:
    def __init__(self, con):
        self.by = defaultdict(Counter)
        for cid, name, n in con.execute("SELECT club_id, name, n_rows FROM club_names"):
            self.by[fold(name)][cid] += n
        for cid, name in con.execute("SELECT club_id, name FROM clubs"):
            self.by[fold(name)][cid] += 1000
        self.manual = (yaml.safe_load(ALIASES.read_text()) or {}) if ALIASES.exists() else {}
        self.unresolved = Counter()

    def club(self, label: str, year: int) -> str | None:
        for key in (label, fold(label)):
            v = self.manual.get(key)
            if isinstance(v, str):
                return v
            if isinstance(v, dict):          # {"1933-1950": id, "1951-2030": id}
                for span, cid in v.items():
                    a, b = (int(x) for x in str(span).split("-"))
                    if a <= year <= b:
                        return cid
        f = fold(label)
        if self.by.get(f):
            return self.by[f].most_common(1)[0][0]
        w = f.split()
        if w:                                 # abbreviations: "U. San Felipe", "Stgo. Morning", "Univ. Catolica"
            hits = Counter()
            for k, c in self.by.items():
                kw = k.split()
                if len(kw) == len(w) and all(x == y or (len(x) <= 5 and y.startswith(x[:1]) and y.startswith(x.rstrip("."))) or
                                             (len(x) <= 4 and y.startswith(x)) for x, y in zip(w, kw)):
                    hits.update(c)
            if len(set(hits)) == 1:
                return next(iter(hits))
            hits = Counter()                  # last word(s) unique: "Wanderers", "Huachipato"
            for k, c in self.by.items():
                if k.endswith(f) and len(f) >= 5:
                    hits.update(c)
            if len(set(hits)) == 1:
                return next(iter(hits))
        self.unresolved[label] += 1
        return None


# --------------------------------------------------------------------------- comparison

def compare(con, offline: bool = False):
    P = pages()
    fetch(P, offline)
    names = Names(con)
    db = defaultdict(list)
    for r in con.execute("""SELECT m.match_id, s.year, s.season_id, m.home_club_id, m.away_club_id, m.home_goals,
                                   m.away_goals, m.venue_known, st.phase, m.played_home, m.played_away
                            FROM matches m JOIN stages st USING (stage_id) JOIN tournaments t USING (tournament_id)
                            JOIN seasons s USING (season_id)"""):
        db[r[1]].append(dict(zip(["match_id", "year", "season_id", "h", "a", "hg", "ag", "vk", "phase", "ph", "pa"], r)))

    rows_out, summary = [], []
    for page, years in P.items():
        path = RAW / f"{page}.html"
        if not path.exists():
            continue
        ms, author = parse(path, years[0])
        cand = [m for y in years for m in db.get(y, [])]
        used = set()
        idx = defaultdict(list)
        for i, m in enumerate(cand):
            idx[(m["h"], m["a"])].append(i)
            idx[frozenset((m["h"], m["a"]))].append(i)
        c = Counter()
        pend = []
        for r in ms:
            y = years[0]
            h, a = names.club(r["home"], y), names.club(r["away"], y)
            if not h or not a or h == a:
                c["unresolved"] += 1
                continue
            hit = None
            for i in idx.get((h, a), []):
                m = cand[i]
                if i not in used and ((m["hg"], m["ag"]) == (r["hg"], r["ag"])
                                      or (m["ph"] is not None and (m["ph"], m["pa"]) == (r["hg"], r["ag"]))):
                    hit = i               # RSSSF may carry the score played on the pitch of an awarded match
                    break
            if hit is None:
                for i in idx.get(frozenset((h, a)), []):
                    m = cand[i]
                    if i in used:
                        continue
                    if (m["h"], m["hg"], m["ag"]) == (a, r["ag"], r["hg"]) or \
                            (m["ph"] is not None and (m["h"], m["ph"], m["pa"]) == (a, r["ag"], r["hg"])):
                        hit = i                       # same result, other venue: agree on the score
                        c["agree_other_venue"] += 1
                        break
            if hit is not None:
                used.add(hit)
                c["agree"] += 1
                m = cand[hit]
                flip = m["h"] != h
                rows_out.append({"match_id": m["match_id"], "rsssf_page": page,
                                 "status": "agree_other_venue" if flip else "agree",
                                 "rsssf_score_db_orientation": f"{r['ag']}-{r['hg']}" if flip else f"{r['hg']}-{r['ag']}",
                                 "rsssf_home": r["home"], "rsssf_score": f"{r['hg']}-{r['ag']}",
                                 "rsssf_away": r["away"], "author": author})
            else:
                pend.append((r, h, a))
        for r, h, a in pend:
            cands = [i for i in idx.get((h, a), []) + idx.get(frozenset((h, a)), []) if i not in used]
            if cands:
                i = cands[0]
                used.add(i)
                c["score_differs"] += 1
                flip = cand[i]["h"] != h
                rows_out.append({"match_id": cand[i]["match_id"], "rsssf_page": page, "status": "score_differs",
                                 "rsssf_score_db_orientation": f"{r['ag']}-{r['hg']}" if flip else f"{r['hg']}-{r['ag']}",
                                 "rsssf_home": r["home"], "rsssf_score": f"{r['hg']}-{r['ag']}",
                                 "rsssf_away": r["away"], "author": author})
            else:
                c["only_rsssf"] += 1
                rows_out.append({"match_id": "", "rsssf_page": page, "status": "only_rsssf",
                                 "rsssf_home": r["home"], "rsssf_score": f"{r['hg']}-{r['ag']}",
                                 "rsssf_away": r["away"], "author": author, "_year": years[0]})
        league_unused = sum(1 for i, m in enumerate(cand) if i not in used and m["phase"] in ("league", "group"))
        summary.append({"rsssf_page": page, "years": "/".join(map(str, years)), "author": author,
                        "n_rsssf": len(ms), "n_db": len(cand), **c, "only_db_league": league_unused})
    return rows_out, summary, names


def third_vote(con, rows) -> list[dict]:
    """For each en/es discrepancy: which side does RSSSF take?"""
    by_match = {r["match_id"]: r for r in rows if r["match_id"]}
    out = []
    q = """SELECT d.match_id, d.kind, d.en_score, d.es_score, d.table_supports, d.published,
                  m.home_goals || '-' || m.away_goals AS db_score
           FROM discrepancies d JOIN matches m USING (match_id) WHERE d.kind IN ('score', 'opponent', 'awarded')"""
    for mid, kind, en, es, table, pub, db in con.execute(q):
        r = by_match.get(mid)
        if not r:
            vote, rs = "none", ""
        else:
            rs = r["rsssf_score_db_orientation"]
            if kind == "opponent":     # same score in en and es: what matters is whether RSSSF has the published pairing
                vote = pub if r["status"].startswith("agree") else "neither"
            else:
                vote = "en" if rs == en else "es" if rs == es else "neither"
        out.append({"match_id": mid, "kind": kind, "en_score": en, "es_score": es, "table_supports": table,
                    "published": pub, "rsssf_supports": vote, "rsssf_page": r["rsssf_page"] if r else "",
                    "author": r["author"] if r else ""})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true")
    a = ap.parse_args()
    con = sqlite3.connect(DATA / "primera.sqlite")
    rows, summary, names = compare(con, a.offline)
    # per-match verdicts: RSSSF's score is shown only where it differs (attributed to the page author)
    cols = ["match_id", "status", "rsssf_home", "rsssf_score", "rsssf_away", "rsssf_score_db_orientation", "rsssf_page", "author"]
    with (DATA / "crosscheck_rsssf.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in sorted(rows, key=lambda r: (r["match_id"] or "~", r["rsssf_page"])):
            if r["status"].startswith("agree"):
                r = {k: r[k] for k in ("match_id", "status", "rsssf_page", "author")}
            w.writerow(r)
    scols = ["rsssf_page", "years", "author", "n_rsssf", "n_db", "agree", "agree_other_venue", "score_differs",
             "only_rsssf", "only_db_league", "unresolved"]
    with (DATA / "crosscheck_rsssf_summary.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=scols, extrasaction="ignore")
        w.writeheader()
        for r in summary:
            w.writerow({k: r.get(k, 0) for k in scols})
    tv = third_vote(con, rows)
    with (DATA / "discrepancies_rsssf_vote.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(tv[0].keys()) if tv else ["match_id"])
        w.writeheader()
        w.writerows(tv)
    tot = Counter()
    for s_ in summary:
        for k in ("n_rsssf", "agree", "agree_other_venue", "score_differs", "only_rsssf", "unresolved"):
            tot[k] += s_.get(k, 0)
    print(dict(tot))
    print("third vote:", Counter((t["published"], t["rsssf_supports"]) for t in tv))
    print("unresolved names:", names.unresolved.most_common(40))


if __name__ == "__main__":
    main()
