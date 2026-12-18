"""Download the wikitext of every Chilean Primera División season page from English Wikipedia.

Writes raw/pages/<title>.wiki, raw/templates/<title>.wiki and raw/manifest.json
(title, pageid, revid, timestamp) so every build is reproducible from pinned revisions.

    python -m scraper.fetch               # latest revisions
    python -m scraper.fetch --pin         # re-download exactly the revids in raw/manifest.json
"""
from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path

import requests

API = "https://en.wikipedia.org/w/api.php"
API_ES = "https://es.wikipedia.org/w/api.php"
UA = ("chile-primera-historica/0.1 (open data project; "
      "https://github.com/chile-primera-historica)")
ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "raw"
MAIN_CATEGORY = "Category:Primera División de Chile seasons"
TITLE_RE = re.compile(
    r"^(\d{4})(?:[–-](\d{2,4}))? (?:Campeonato Nacional Primera División|Torneo (?:Apertura|Clausura) \(Chile\)"
    r"|Primera Divisi[oó]n (?:of|de) Chile|Chilean Primera División|Liga de Primera|Campeonato Nacional)$")

S = requests.Session()
S.headers["User-Agent"] = UA


def api(_url: str = API, **params) -> dict:
    params = {"format": "json", "formatversion": 2, "maxlag": 5, **params}
    for attempt in range(6):
        r = S.get(_url, params=params, timeout=60)
        if r.status_code == 200:
            j = r.json()
            if j.get("error", {}).get("code") == "maxlag":
                time.sleep(5 * (attempt + 1))
                continue
            if "error" in j:
                raise RuntimeError(j["error"])
            return j
        time.sleep(3 * (attempt + 1))
    r.raise_for_status()
    raise RuntimeError("API unreachable")


def category_members(cat: str, url: str = API) -> list[dict]:
    out, cont = [], {}
    while True:
        j = api(url, action="query", list="categorymembers", cmtitle=cat, cmlimit=500,
                cmprop="title|ns", **cont)
        out += j["query"]["categorymembers"]
        if "continue" not in j:
            return out
        cont = j["continue"]


def discover() -> list[str]:
    titles = set()
    for m in category_members(MAIN_CATEGORY):
        if m["ns"] == 0:
            titles.add(m["title"])
        elif m["ns"] == 14 and re.match(r"Category:\d{4}", m["title"]):
            titles |= {x["title"] for x in category_members(m["title"]) if x["ns"] == 0}
    keep = sorted(t for t in titles if TITLE_RE.match(t))
    return keep


def fetch_contents(titles=None, revids=None, url: str = API) -> list[dict]:
    items = titles or revids
    key = "titles" if titles else "revids"
    out = []
    for i in range(0, len(items), 50):
        chunk = items[i:i + 50]
        j = api(url, action="query", prop="revisions", rvprop="ids|timestamp|content", rvslots="main",
                redirects=1, **{key: "|".join(map(str, chunk))})
        for p in j["query"]["pages"]:
            if p.get("missing") or "revisions" not in p:
                print("  missing:", p.get("title"))
                continue
            rv = p["revisions"][0]
            out.append({"title": p["title"], "pageid": p["pageid"], "revid": rv["revid"],
                        "timestamp": rv["timestamp"], "content": rv["slots"]["main"]["content"]})
        time.sleep(1)
    return out


TRANS_RE = re.compile(r"\{\{\s*(:?\d{4}[^{}|]*?(?:table|results|standings))\s*(?:\|[^{}]*)?\}\}", re.I)


def safe(title: str) -> str:
    return re.sub(r"[^\w\-–.() ]", "_", title).replace(" ", "_")


ES_CATEGORY = "Categoría:Temporadas de la Primera División de Chile"
ES_TITLE_RE = re.compile(r"^(Primera División de Chile \d{4}|Torneo (Apertura|Clausura|de Transición) \d{4} \(Chile\)"
                         r"|Liga de Primera \d{4})$")
ES_ANEXO_RE = re.compile(r"\{\{\s*(?:AP|VT|Artículo principal)\s*\|\s*(Anexo:[^|}]*Resultados[^|}]*)", re.I)


def fetch_es(pin: bool):
    """Spanish Wikipedia season pages (+ 'Anexo: ... Resultados' sub-pages) into raw/es/."""
    base = RAW / "es"
    (base / "pages").mkdir(parents=True, exist_ok=True)
    man_path = base / "manifest.json"
    if pin:
        pages = fetch_contents(revids=[m["revid"] for m in json.loads(man_path.read_text())["pages"]], url=API_ES)
    else:
        titles = sorted(m["title"] for m in category_members(ES_CATEGORY, API_ES)
                        if m["ns"] == 0 and ES_TITLE_RE.match(m["title"]))
        print(f"es: {len(titles)} season pages")
        pages = fetch_contents(titles=titles, url=API_ES)
        anexos = sorted({m.group(1).strip() for p in pages for m in ES_ANEXO_RE.finditer(p["content"])})
        print(f"es: {len(anexos)} results annexes")
        for p in fetch_contents(titles=anexos, url=API_ES):
            p["annex"] = True
            pages.append(p)
    for p in pages:
        (base / "pages" / f"{safe(p['title'])}.wiki").write_text(p["content"])
    man_path.write_text(json.dumps({"source": "es.wikipedia.org", "license": "CC BY-SA 4.0",
                                    "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                    "pages": [{k: v for k, v in x.items() if k != "content"} for x in pages]},
                                   ensure_ascii=False, indent=1))
    print("es ok:", len(pages), "pages")


CUP_CATEGORY = "Category:Copa Chile seasons"
CUP_RE = re.compile(r"^\d{4}(?:[–-]\d{2})? Copa ")


def fetch_cups(pin: bool):
    """Copa Chile editions (en.wikipedia category). Added to raw/manifest.json without touching the league pages."""
    man_path = RAW / "manifest.json"
    man = json.loads(man_path.read_text())
    if pin:
        revs = [m["revid"] for m in man["pages"] if CUP_RE.match(m["title"])]
        pages = fetch_contents(revids=revs)
    else:
        titles = sorted(m["title"] for m in category_members(CUP_CATEGORY) if m["ns"] == 0 and CUP_RE.match(m["title"]))
        print(f"{len(titles)} Copa Chile pages")
        pages = fetch_contents(titles=titles)
    for p in pages:
        (RAW / "pages" / f"{safe(p['title'])}.wiki").write_text(p["content"])
    keep = [m for m in man["pages"] if not CUP_RE.match(m["title"])]
    man["pages"] = keep + [{k: v for k, v in x.items() if k != "content"} for x in pages]
    man_path.write_text(json.dumps(man, ensure_ascii=False, indent=1))
    print("cups ok:", len(pages), "pages")


def fetch_es_cups():
    """es.wikipedia 'Anexo' pages with per-match sheets for Copa Chile -> raw/es_cup/ (used only to cross-check referees)."""
    base = RAW / "es_cup"
    (base / "pages").mkdir(parents=True, exist_ok=True)
    cats = ["Categoría:Detalle de resultados de la Copa Chile"]
    cats += [m["title"] for m in category_members("Categoría:Temporadas de la Copa Chile", API_ES) if m["ns"] == 14]
    titles = set()
    for c in cats:
        titles |= {m["title"] for m in category_members(c, API_ES) if m["title"].startswith("Anexo:")
                   and re.search(r"Copa (Chile|Polla|Apertura)", m["title"]) and "Estad" not in m["title"] and "Participantes" not in m["title"]}
    print(f"es cups: {len(titles)} annex pages")
    pages = fetch_contents(titles=sorted(titles), url=API_ES)
    for p in pages:
        (base / "pages" / f"{safe(p['title'])}.wiki").write_text(p["content"])
    (base / "manifest.json").write_text(json.dumps({"source": "es.wikipedia.org", "license": "CC BY-SA 4.0",
        "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "pages": [{k: v for k, v in x.items() if k != "content"} for x in pages]}, ensure_ascii=False, indent=1))
    print("es cups ok:", len(pages))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--es-cups", action="store_true", help="fetch es.wikipedia Copa Chile annexes (referee cross-check)")
    ap.add_argument("--cups", action="store_true", help="only (re)fetch the Copa Chile pages")
    ap.add_argument("--wiki", choices=["en", "es", "all"], default="all")
    ap.add_argument("--pin", action="store_true", help="fetch the revids stored in raw/manifest.json")
    ap.add_argument("--only", nargs="*", help="restrict to these page titles (debugging)")
    a = ap.parse_args()
    if a.cups:
        fetch_cups(a.pin)
        return
    if a.es_cups:
        fetch_es_cups()
        return
    if a.wiki in ("es", "all"):
        fetch_es(a.pin)
    if a.wiki == "es":
        return

    (RAW / "pages").mkdir(parents=True, exist_ok=True)
    (RAW / "templates").mkdir(parents=True, exist_ok=True)
    man_path = RAW / "manifest.json"

    if a.pin:
        man = json.loads(man_path.read_text())
        pages = fetch_contents(revids=[m["revid"] for m in man["pages"]])
        tpls = fetch_contents(revids=[m["revid"] for m in man.get("templates", [])]) if man.get("templates") else []
    else:
        titles = a.only or discover()
        print(f"{len(titles)} season pages")
        pages = fetch_contents(titles=titles)
        wanted = set()
        for p in pages:
            for m in TRANS_RE.finditer(p["content"]):
                name = m.group(1).strip()
                wanted.add(name[1:] if name.startswith(":") else "Template:" + name)
        tpls = fetch_contents(titles=sorted(wanted)) if wanted else []
        print(f"{len(tpls)} transcluded templates")

    for p in pages:
        (RAW / "pages" / f"{safe(p['title'])}.wiki").write_text(p["content"])
    for t in tpls:
        (RAW / "templates" / f"{safe(t['title'])}.wiki").write_text(t["content"])
    strip = lambda L: [{k: v for k, v in x.items() if k != "content"} for x in L]
    man_path.write_text(json.dumps({"source": "en.wikipedia.org", "license": "CC BY-SA 4.0",
                                    "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                    "pages": strip(pages), "templates": strip(tpls)},
                                   ensure_ascii=False, indent=1))
    print("ok:", len(pages), "pages")


if __name__ == "__main__":
    main()
