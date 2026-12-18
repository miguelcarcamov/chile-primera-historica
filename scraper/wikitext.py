"""Low-level helpers for MediaWiki wikitext: cleaning, links, scores, tables, sections."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

DASHES = "–—−\\-"
SCORE_RE = re.compile(r"(?<![\d/])(\d{1,2})\s*[" + DASHES + r"]\s*(\d{1,2})(?![\d/])")
LINK_RE = re.compile(r"\[\[([^\[\]|]+)(?:\|([^\[\]]*))?\]\]")
REF_RE = re.compile(r"<ref[^>/]*/>|<ref[^>]*>.*?</ref>", re.S | re.I)
COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
NOTE_TPL_RE = re.compile(r"\{\{\s*(efn|ref|refn|note|sfn|cn|citation needed|abbr)[^{}]*\}\}", re.I)
HEADING_RE = re.compile(r"^(={2,6})\s*(.+?)\s*\1\s*$", re.M)
NON_ARTICLE = ("file:", "image:", "category:", "archivo:")
SEASON_ARTICLE = re.compile(r"^\d{4}(?:[–-]\d{2,4})?\s.*\bseason$", re.I)


def strip_refs(s: str) -> str:
    s = COMMENT_RE.sub("", s)
    s = REF_RE.sub("", s)
    return s


def has_note(s: str) -> bool:
    return bool(REF_RE.search(s) or NOTE_TPL_RE.search(s) or "<sup" in s.lower())


def clean(s: str) -> str:
    """Wikitext -> plain display text (good enough for names and numbers)."""
    s = strip_refs(s)
    s = NOTE_TPL_RE.sub("", s)
    s = LINK_RE.sub(lambda m: m.group(2) if m.group(2) is not None else m.group(1), s)
    for _ in range(4):  # unwrap simple formatting templates, innermost first
        s2 = re.sub(r"\{\{\s*(?:nowrap|small|nobold|big|sort|nts|ntsh|hs|center)\s*\|(?:[^{}|]*\|)*([^{}|]*)\}\}", r"\1", s, flags=re.I)
        s2 = re.sub(r"\{\{\s*(?:flagicon|flag|fb|fbicon|flagdeco)[^{}]*\}\}", "", s2, flags=re.I)
        if s2 == s:
            break
        s = s2
    s = LINK_RE.sub(lambda m: m.group(2) if m.group(2) is not None else m.group(1), s)
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    s = s.replace("'''", "").replace("''", "").replace("&nbsp;", " ")
    s = re.sub(r"&[nm]dash;", "–", s)
    s = re.sub(r"\{\{[^{}]*\}\}", "", s)
    return re.sub(r"[ \t]+", " ", s).strip()


def first_link(s: str) -> str | None:
    """Target of the first article wikilink in s, without anchors."""
    for m in LINK_RE.finditer(strip_refs(s)):
        t = m.group(1).strip()
        if t.lower().startswith(NON_ARTICLE):
            continue
        t = t.split("#")[0].strip()
        if SEASON_ARTICLE.search(t):        # e.g. "2013–14 Colo-Colo season": use the label instead
            continue
        if t:
            return t[0].upper() + t[1:] if not t.startswith(":") else t
    return None


@dataclass
class Score:
    home: int
    away: int
    note: bool = False
    raw: str = ""


def parse_scores(cell: str) -> list[Score]:
    """All scorelines in a cell (a cell may hold several legs separated by <br>)."""
    note = has_note(cell)
    txt = clean(cell)
    if not txt:
        return []
    out = []
    for part in re.split(r"\n|;", txt):
        for m in SCORE_RE.finditer(part):
            out.append(Score(int(m.group(1)), int(m.group(2)), note, cell.strip()))
    return out


def team_ref(cell: str) -> tuple[str | None, str]:
    """(link target or None, display label) for a team cell."""
    label = clean(cell)
    label = re.sub(r"\s*\((?:[A-Z]|[A-Z],\s*[A-Z])\)\s*$", "", label)  # (C), (R), (Q)
    label = label.split("\n")[0].strip()
    return first_link(cell), label


# --------------------------------------------------------------------------- sections

@dataclass
class Section:
    path: tuple[str, ...]
    text: str
    prev: str = ""      # title of the heading right before this one (even if that section has no text)


def split_sections(wikitext: str) -> list[Section]:
    """Split a page into (heading path, body) chunks; the lead has path ()."""
    out: list[Section] = []
    stack: list[tuple[int, str]] = []
    pos = 0
    cur_path: tuple[str, ...] = ()
    prev, last = "", ""
    for m in HEADING_RE.finditer(wikitext):
        out.append(Section(cur_path, wikitext[pos:m.start()], prev))
        level = len(m.group(1))
        title = clean(m.group(2))
        while stack and stack[-1][0] >= level:
            stack.pop()
        stack.append((level, title))
        cur_path = tuple(t for _, t in stack)
        pos = m.end()
        prev, last = last, title
    out.append(Section(cur_path, wikitext[pos:], prev))
    return [s for s in out if s.text.strip()]


# --------------------------------------------------------------------------- wikitables

@dataclass
class Cell:
    text: str
    header: bool
    rowspan: int = 1
    colspan: int = 1


@dataclass
class Table:
    rows: list[list[Cell]] = field(default_factory=list)
    raw: str = ""


def _split_top(s: str, seps: tuple[str, ...]) -> list[str]:
    """Split on separators that are not inside [[...]], {{...}} or <...>."""
    parts, buf, depth_l, depth_t, i = [], [], 0, 0, 0
    while i < len(s):
        two = s[i:i + 2]
        if two == "[[":
            depth_l += 1; buf.append(two); i += 2; continue
        if two == "]]" and depth_l:
            depth_l -= 1; buf.append(two); i += 2; continue
        if two == "{{":
            depth_t += 1; buf.append(two); i += 2; continue
        if two == "}}" and depth_t:
            depth_t -= 1; buf.append(two); i += 2; continue
        if depth_l == 0 and depth_t == 0:
            hit = next((sep for sep in seps if s.startswith(sep, i)), None)
            if hit:
                parts.append("".join(buf)); buf = []; i += len(hit); continue
        buf.append(s[i]); i += 1
    parts.append("".join(buf))
    return parts


ATTR_RE = re.compile(r"^\s*(?:[a-zA-Z-]+\s*=\s*(?:\"[^\"]*\"|'[^']*'|[^\s|]+)\s*)+$")


def _cell(raw: str, header: bool) -> Cell:
    parts = _split_top(raw, ("|",))
    attrs, content = "", raw
    if len(parts) > 1 and ATTR_RE.match(parts[0]):
        attrs, content = parts[0], "|".join(parts[1:])
    rs = re.search(r"rowspan\s*=\s*\"?(\d+)", attrs)
    cs = re.search(r"colspan\s*=\s*\"?(\d+)", attrs)
    return Cell(content.strip(), header, int(rs.group(1)) if rs else 1, int(cs.group(1)) if cs else 1)


def find_tables(text: str) -> list[str]:
    """Top-level {| ... |} blocks."""
    out, depth, start = [], 0, None
    lines = text.split("\n")
    for i, line in enumerate(lines):
        st = line.strip()
        if st.startswith("{|"):
            if depth == 0:
                start = i
            depth += 1
        elif st.startswith("|}") and depth:
            depth -= 1
            if depth == 0 and start is not None:
                out.append("\n".join(lines[start:i + 1]))
    return out


def parse_table(raw: str) -> Table:
    rows: list[list[Cell]] = []
    cur: list[Cell] | None = None
    for line in raw.split("\n")[1:-1]:
        st = line.strip()
        if not st or st.startswith("|+"):
            continue
        if st.startswith("|-"):
            cur = []
            rows.append(cur)
            continue
        if cur is None:
            cur = []
            rows.append(cur)
        if st.startswith("!"):
            for c in _split_top(st[1:], ("!!", "||")):
                cur.append(_cell(c, True))
        elif st.startswith("|"):
            for c in _split_top(st[1:], ("||",)):
                cur.append(_cell(c, False))
        elif cur:
            cur[-1].text += "\n" + line
    rows = [r for r in rows if r]
    # expand rowspan/colspan into a rectangular grid
    grid: list[list[Cell]] = []
    carry: dict[int, tuple[Cell, int]] = {}
    for r in rows:
        out: list[Cell] = []
        col = 0
        queue = list(r)
        while queue or col in carry:
            if col in carry:
                c, left = carry.pop(col)
                out.append(c)
                if left > 1:
                    carry[col] = (c, left - 1)
                col += 1
                continue
            c = queue.pop(0)
            for _ in range(c.colspan):
                out.append(c)
                if c.rowspan > 1:
                    carry[col] = (c, c.rowspan - 1)
                col += 1
        grid.append(out)
    return Table(grid, raw)
