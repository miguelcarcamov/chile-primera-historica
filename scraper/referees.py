"""Referee identity: one id per person across spelling variants.

Rules (conservative: when in doubt, keep apart):
  * names are compared accent- and case-folded;
  * full names with the same first and last word are the same person (middle names vary);
  * full names within edit distance 2 of each other, with the same last-word initial, are typos
    of one another (Caudio/Claudio, Christian/Cristhian);
  * an initial ("E. Gamboa") is attached to a full name only when exactly one full name fits;
  * a value without letters (an attendance figure in the wrong field) is not a referee.
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict

from .teams import slug


def fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return " ".join(re.findall(r"[a-z]+", s))


def lev(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def build(names: Counter) -> tuple[dict[str, str], list[dict]]:
    """raw name -> referee_id, and the referees table."""
    names = Counter({n: c for n, c in names.items() if re.search(r"[A-Za-zÁÉÍÓÚáéíóúÑñ]", n)})
    full = [n for n in names if not re.match(r"^\w\.", n.strip())]
    initials = [n for n in names if re.match(r"^\w\.", n.strip())]
    # union-find over full names
    parent = {n: n for n in full}
    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    def union(a, b):
        parent[find(a)] = find(b)
    f = {n: fold(n).split() for n in full}
    for i, a in enumerate(full):
        for b in full[i + 1:]:
            wa, wb = f[a], f[b]
            if not wa or not wb:
                continue
            same_ends = wa[0] == wb[0] and wa[-1] == wb[-1]
            typo = wa[-1][0] == wb[-1][0] and lev(" ".join(wa), " ".join(wb)) <= 2 and len(" ".join(wa)) > 8
            if same_ends or typo:
                union(a, b)
    groups = defaultdict(list)
    for n in full:
        groups[find(n)].append(n)
    rid, table = {}, []
    for members in groups.values():
        canon = max(members, key=lambda n: (names[n], n))
        for n in members:
            rid[n] = slug(canon)
    # initials
    for n in initials:
        w = fold(n).split()
        cands = {rid[m] for m in full if f[m] and f[m][0][0] == w[0][0] and f[m][-1] == w[-1]}
        rid[n] = cands.pop() if len(cands) == 1 else slug(n)
    count = Counter()
    canon_name = {}
    for n, c in names.items():
        count[rid[n]] += c
    for n in sorted(names, key=lambda n: -names[n]):
        canon_name.setdefault(rid[n], n)
    for r, c in count.items():
        variants = sorted({n for n in names if rid[n] == r})
        table.append({"referee_id": r, "name": canon_name[r], "variants": " | ".join(variants), "n_matches": c})
    table.sort(key=lambda r: -r["n_matches"])
    return rid, table
