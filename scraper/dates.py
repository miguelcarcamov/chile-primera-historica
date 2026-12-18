"""Match dates -> ISO 8601.

Wikipedia gives dates as '12 April 1984', 'March 21, 1998', '6 de agosto' (no year), '1 de abril de 1976' or an
ISO string.  `parse_date` returns (iso, how):
    how = 'iso'       the source already had a full ISO date
          'parsed'    a full date written in words, converted
          'inferred'  the year was missing and was taken from the season (July-December belong to the first year of a
                      split season such as 2013-14, January-June to the second)
          ''          nothing usable (iso is None)
Whatever is not 'iso' keeps its original text in matches.date_text so no information is lost.
"""
from __future__ import annotations

import re
from datetime import date

MONTHS = {m: i for i, names in enumerate([
    ("january", "enero"), ("february", "febrero"), ("march", "marzo"), ("april", "abril"), ("may", "mayo"),
    ("june", "junio"), ("july", "julio"), ("august", "agosto"), ("september", "septiembre", "setiembre"),
    ("october", "octubre"), ("november", "noviembre"), ("december", "diciembre")], 1) for m in names}
_NAME = "|".join(sorted(MONTHS, key=len, reverse=True))


def _valid(y: int, m: int, d: int) -> str | None:
    try:
        return date(y, m, d).isoformat()
    except ValueError:
        return None


def parse_date(raw: str, season_id: str = "", season_year: int | None = None) -> tuple[str | None, str]:
    s = re.sub(r"[\[\]]", "", (raw or "")).strip()
    if not s:
        return None, ""
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return _valid(*map(int, s.split("-"))), "iso" if _valid(*map(int, s.split("-"))) else ""
    low = s.lower()
    m = re.fullmatch(rf"(\d{{1,2}})\s+(?:de\s+)?({_NAME})\s+(?:de(?:l)?\s+)?(\d{{4}})", low)           # 12 April 1984 / 1 de abril de 1976
    if m:
        return _valid(int(m.group(3)), MONTHS[m.group(2)], int(m.group(1))), "parsed"
    m = re.fullmatch(rf"({_NAME})\s+(\d{{1,2}}),?\s+(\d{{4}})", low)                             # March 21, 1998
    if m:
        return _valid(int(m.group(3)), MONTHS[m.group(1)], int(m.group(2))), "parsed"
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", low)                                        # 21/03/1998 (day first, as in es)
    if m:
        return _valid(int(m.group(3)), int(m.group(2)), int(m.group(1))), "parsed"
    m = re.fullmatch(rf"(\d{{1,2}})\s+(?:de\s+)?({_NAME})", low)                              # 6 de agosto  (no year)
    m2 = re.fullmatch(rf"({_NAME})\s+(\d{{1,2}})", low)                                         # June 26  (no year)
    if (m or m2) and season_year:
        mo, d = (MONTHS[m.group(2)], int(m.group(1))) if m else (MONTHS[m2.group(1)], int(m2.group(2)))
        split = bool(re.search(r"\d{4}-\d{2}$", season_id))                                      # 2013-14
        return _valid(season_year + (1 if split and mo < 7 else 0), mo, d), "inferred"
    return None, ""


def clean_iso(raw: str, season_id: str = "", season_year: int | None = None) -> tuple[str | None, str]:
    """(iso date or None, text to keep in date_text): the original text whenever it is not already ISO."""
    iso, how = parse_date(raw, season_id, season_year)
    return iso, ("" if how == "iso" or not (raw or "").strip() else raw.strip())
