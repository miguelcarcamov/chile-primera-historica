"""Cross-check of cup referees: English Wikipedia (Football box) vs Spanish Wikipedia annex match sheets.

Matches are paired by date + score (+ team names when several matches share both). Only agreement is measured:
no es value is merged into the database.  Output: data/crosscheck_referees_cup.csv and a summary printed.
"""
from __future__ import annotations

import csv
import sys
from collections import Counter
from pathlib import Path

from . import referees as refs
from .es import parse_es_page

ROOT = Path(__file__).resolve().parent.parent


def run() -> None:
    clubs = {r["club_id"]: r["name"] for r in csv.DictReader((ROOT / "data/clubs.csv").open(encoding="utf-8"))}
    stages = {r["stage_id"]: r for r in csv.DictReader((ROOT / "data/stages.csv").open(encoding="utf-8"))}
    db = [m for m in csv.DictReader((ROOT / "data/matches.csv").open(encoding="utf-8"))
          if stages[m["stage_id"]]["phase"] == "cup" and m["match_date"]]
    by = {}
    for m in db:
        by.setdefault((m["match_date"], m["home_goals"], m["away_goals"]), []).append(m)
    rows, seen = [], set()
    for f in sorted((ROOT / "raw/es_cup/pages").glob("*.wiki")):
        for e in parse_es_page(f.stem, f.read_text(encoding="utf-8")):
            cands = by.get((e.date, str(e.home_goals), str(e.away_goals)), [])
            if len(cands) > 1:
                key = lambda n: refs.fold(n).split()[0] if refs.fold(n) else ""
                cands = [m for m in cands if key(clubs.get(m["home_club_id"], "")) in refs.fold(e.home_label)
                         or key(e.home_label) in refs.fold(clubs.get(m["home_club_id"], ""))]
            if len(cands) != 1 or cands[0]["match_id"] in seen:
                continue
            m = cands[0]; seen.add(m["match_id"])
            a, b = m["referee_raw"], e.referee
            if not a or not b:
                st = "solo_en" if a else "solo_es" if b else "ninguno"
            else:
                fa, fb = refs.fold(a), refs.fold(b)
                ta, tb = set(fa.split()), set(fb.split())
                same = fa == fb or ta <= tb or tb <= ta or (fa.split()[-1:] == fb.split()[-1:] and fa[:1] == fb[:1]) or refs.lev(fa, fb) <= 2
                st = "coincide" if same else "difiere"
            rows.append({"match_id": m["match_id"], "date": m["match_date"], "home": clubs.get(m["home_club_id"]),
                         "away": clubs.get(m["away_club_id"]), "referee_en": a, "referee_es": b, "status": st,
                         "es_page": f.stem})
    out = ROOT / "data/crosscheck_referees_cup.csv"
    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader(); w.writerows(rows)
    c = Counter(r["status"] for r in rows)
    print(f"cup referees: {len(rows)} paired matches |", dict(c))


if __name__ == "__main__":
    run()
