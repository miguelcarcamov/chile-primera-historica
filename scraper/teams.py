"""Team identity: wikilink target -> redirect-resolved article -> manual overrides -> team_id."""
from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "raw" / "redirects.json"
OVERRIDES = ROOT / "config" / "teams.yaml"


def slug(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    s = re.sub(r"\([^)]*\)", "", s)
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def resolve_redirects(titles: set[str], online: bool = True, path: Path = CACHE) -> dict[str, str]:
    cache = json.loads(path.read_text()) if path.exists() else {}
    todo = sorted(t for t in titles if t not in cache and not t.startswith(":"))
    if todo and online:
        from .fetch import api
        for i in range(0, len(todo), 50):
            chunk = todo[i:i + 50]
            j = api(action="query", titles="|".join(chunk), redirects=1)
            q = j["query"]
            norm = {n["from"]: n["to"] for n in q.get("normalized", [])}
            red = {r["from"]: r["to"] for r in q.get("redirects", [])}
            for t in chunk:
                x = norm.get(t, t)
                cache[t] = red.get(x, x)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(cache, ensure_ascii=False, indent=1, sort_keys=True))
    return cache


class TeamRegistry:
    def __init__(self, online: bool = True, cache: Path = CACHE):
        self.cache = cache
        cfg = yaml.safe_load(OVERRIDES.read_text()) if OVERRIDES.exists() else {}
        self.merge: dict[str, str] = cfg.get("merge") or {}
        self.names: dict[str, str] = cfg.get("short_names") or {}
        self.label_map: dict[str, str] = cfg.get("unlinked_labels") or {}
        self.online = online
        self.redirects: dict[str, str] = {}
        self.labels: dict[str, Counter] = defaultdict(Counter)
        self.label_to_title: dict[str, Counter] = defaultdict(Counter)
        self.years: dict[str, set] = defaultdict(set)

    def observe(self, link, label):
        if link:
            self.label_to_title[label][link] += 1

    def prepare(self, links: set[str]):
        self.redirects = resolve_redirects({l for l in links if l}, self.online, self.cache)

    def canonical(self, link: str | None, label: str) -> str:
        if not link:
            link = self.label_map.get(label)
            if not link and self.label_to_title.get(label):
                link = self.label_to_title[label].most_common(1)[0][0]
        if not link:
            return "unlinked:" + label
        if link.startswith(":"):                    # interwiki such as :es:Morning Star Sport Club
            t = link.lstrip(":")
            t = t.split(":", 1)[1] if re.match(r"^[a-z]{2}:", t) else t
        else:
            t = self.redirects.get(link, link)
        for _ in range(5):
            if t in self.merge:
                t = self.merge[t]
        return t

    def register(self, tid: str, label: str, year=None):
        """Count a label/year for a club id resolved elsewhere (e.g. from Spanish Wikipedia)."""
        self.labels[tid][label] += 1
        if year:
            self.years[tid].add(year)

    def team_id(self, link, label, year=None) -> str:
        t = self.canonical(link, label)
        tid = slug(t.replace("unlinked:", ""))
        self.labels[tid][label] += 1
        self.labels[tid]["__title__" + t] += 0
        if year:
            self.years[tid].add(year)
        return tid

    def table(self) -> list[dict]:
        out = []
        for tid, c in sorted(self.labels.items()):
            titles = [k[9:] for k in c if k.startswith("__title__")]
            labels = [k for k, _ in c.most_common() if not k.startswith("__title__")]
            title = titles[0] if titles else ""
            yrs = sorted(self.years[tid])
            out.append({
                "team_id": tid,
                "name": self.names.get(title) or self.names.get(tid) or (labels[0] if labels else tid),
                "wiki_title": "" if title.startswith("unlinked:") else title,
                "aliases": " | ".join(sorted(set(labels))),
                "first_season": yrs[0] if yrs else "",
                "last_season": yrs[-1] if yrs else "",
                "n_seasons": len(yrs),
            })
        return out
