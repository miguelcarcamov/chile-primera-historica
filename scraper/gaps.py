"""Missing fixtures: league tables whose official 'games played' exceed the matches we hold.

Reads primera.sqlite after the build and writes data/missing_matches.csv, one row per stage with missing matches:
how many, which clubs are short and, when the stage is a plain round robin, the probable fixtures (ordered pairs that never appear).
Nothing here is invented: the numbers come from the source's own tables, so a gap means the source gives the result in a table
but not as a match (e.g. an empty cell in a results matrix)."""
import csv
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

COLS = ["stage_id", "season_id", "tournament", "stage", "missing_matches", "clubs_short", "probable_fixtures"]


def find(db: Path, out: Path) -> list[dict]:
    con = sqlite3.connect(db)
    played = defaultdict(Counter)
    pair = defaultdict(Counter)
    for stage, h, a in con.execute("SELECT stage_id, home_club_id, away_club_id FROM matches"):
        played[stage][h] += 1
        played[stage][a] += 1
        pair[stage][(h, a)] += 1
    name = dict(con.execute("SELECT club_id, name FROM clubs"))
    rows = []
    q = """SELECT st.stage_id, se.season_id, t.name, g.name, x.club_id, x.pld FROM standings x
           JOIN standing_tables st USING (stage_id, table_idx) JOIN stages g USING (stage_id)
           JOIN tournaments t USING (tournament_id) JOIN seasons se USING (season_id)
           WHERE g.phase = 'league' AND st.table_kind = 'regular'"""
    short = defaultdict(list)
    meta = {}
    for stage, season, tour, sname, club, pld in con.execute(q):
        meta[stage] = (season, tour, sname)
        n = played[stage][club]
        if n and pld and pld > n:
            short[stage].append((club, pld - n))
    for stage, lst in short.items():
        season, tour, sname = meta[stage]
        pc = pair[stage]
        clubs = sorted(c for c in played[stage] if played[stage][c])
        once = sum(1 for k in pc.values() if k == 1)
        probable = []
        if pc and once / len(pc) > 0.95 and max(pc.values()) == 1:        # a plain round robin: absent ordered pairs are the candidates
            need = Counter(dict(lst))
            for h in clubs:
                for a in clubs:
                    if h != a and (h, a) not in pc and need[h] and need[a]:
                        probable.append(f"{name[h]} vs {name[a]}")
        rows.append({"stage_id": stage, "season_id": season, "tournament": tour, "stage": sname,
                     "missing_matches": sum(m for _, m in lst) // 2 or 1,
                     "clubs_short": "; ".join(f"{name[c]} (-{m})" for c, m in sorted(lst, key=lambda x: name[x[0]])),
                     "probable_fixtures": "; ".join(probable)})
    rows.sort(key=lambda r: (r["season_id"], r["stage_id"]))
    with (out / "missing_matches.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        w.writerows(rows)
    return rows
