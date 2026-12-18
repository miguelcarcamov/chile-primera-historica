"""Missing fixtures: league tables whose official 'games played' exceed the matches we hold.

Reads primera.sqlite after the build and writes data/missing_matches.csv, one row per stage with missing matches:
how many, which clubs are short and, when the stage is a plain round robin, the probable fixtures (ordered pairs that never appear).
Nothing here is invented: the numbers come from the source's own tables, so a gap means the source gives the result in a table
but not as a match (e.g. an empty cell in a results matrix)."""
import csv
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

COLS = ["stage_id", "season_id", "tournament", "stage", "missing_matches", "clubs_short", "probable_fixtures", "rsssf_evidence"]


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
    _add_evidence(con, out, rows, meta)
    rows.sort(key=lambda r: (r["season_id"], r["stage_id"]))
    with (out / "missing_matches.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        w.writerows(rows)
    return rows


def _add_evidence(con, out: Path, rows: list[dict], meta: dict) -> None:
    """Attach RSSSF's own verdict: matches RSSSF lists that we lack, when they involve the clubs that are short in that stage.
    Uses only the committed crosscheck_rsssf*.csv (RSSSF pages themselves are never stored), so it works in CI.
    The score is shown as evidence with its author, the same way crosscheck_rsssf.csv shows scores that differ."""
    from .rsssf import Names
    cr, sm = out / "crosscheck_rsssf.csv", out / "crosscheck_rsssf_summary.csv"
    if not (cr.exists() and sm.exists()):
        for r in rows:
            r["rsssf_evidence"] = ""
        return
    years = {r["rsssf_page"]: [int(y) for y in r["years"].split("/") if y.isdigit()] for r in csv.DictReader(sm.open(encoding="utf-8"))}
    names = Names(con)
    only = [r for r in csv.DictReader(cr.open(encoding="utf-8")) if r["status"] == "only_rsssf"]
    resolved = []
    for r in only:
        for y in years.get(r["rsssf_page"], []):
            h, a = names.club(r["rsssf_home"], y), names.club(r["rsssf_away"], y)
            if h and a:
                resolved.append((y, h, a, r))
                break
    club_name = dict(con.execute("SELECT club_id, name FROM clubs"))
    # a score RSSSF "only" lists may already be in our data under another stage (e.g. a playoff): that is not a gap
    have = {(y, h, a, f"{hg}-{ag}") for y, h, a, hg, ag in con.execute(
        """SELECT s.year, m.home_club_id, m.away_club_id, m.home_goals, m.away_goals FROM matches m
           JOIN stages g USING (stage_id) JOIN tournaments t USING (tournament_id) JOIN seasons s USING (season_id)""")}
    def flip(sc: str) -> str:
        a, b = sc.split("-")
        return f"{b}-{a}"
    # same score in either orientation: RSSSF and Wikipedia sometimes disagree on who was the home side
    resolved = [x for x in resolved if (x[0], x[1], x[2], x[3]["rsssf_score"]) not in have and (x[0], x[2], x[1], flip(x[3]["rsssf_score"])) not in have]
    for row in rows:
        year = int(row["season_id"][:4])
        short = {c.rsplit(" (-", 1)[0] for c in row["clubs_short"].split("; ")}
        hits = []
        for y, h, a, r in resolved:
            if y != year or club_name[h] not in short or club_name[a] not in short:
                continue
            hits.append(f"{club_name[h]} {r['rsssf_score']} {club_name[a]}")
        by = {r["author"] for y, h, a, r in resolved if y == year}
        row["rsssf_evidence"] = ("RSSSF" + (f" ({'/'.join(sorted(by))})" if by else "") + " lists: " + "; ".join(hits)) if hits else ""
    with (out / "missing_matches.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        w.writerows(rows)
