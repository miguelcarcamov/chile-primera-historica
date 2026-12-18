/* Primera División de Chile · datos abiertos — static front-end, no build step. */
"use strict";

const S = { matches: [], standings: [], clubs: [], seasons: [], name: {}, eras: {}, raw: {}, base: "data/", current: {} };
const TABLES = ["matches", "stages", "tournaments", "seasons", "clubs", "standings", "sources", "standing_tables", "club_names", "club_eras",
  "crosschecks", "discrepancies", "crosscheck_rsssf_summary", "discrepancies_rsssf_vote", "crosscheck_referees_cup", "missing_matches"];
const LAZY = ["referees", "referee_names", "goals", "players", "stadiums"];   // only for the SQL tab
const $ = (s) => document.querySelector(s);
const NUM = new Set(["year", "home_goals", "away_goals", "leg", "pos", "pld", "w", "d", "l", "gf", "ga", "pts",
  "win_points", "adjust_points", "table_idx", "n_teams", "n_matches", "revid", "n_seasons", "n_tournaments",
  "ord", "pen_home", "pen_away", "attendance", "n_mismatched", "first_season", "last_season", "n_rows", "round",
  "ht_home", "ht_away", "n_en", "n_es", "agree", "score_conflict", "opponent_conflict", "venue_conflict",
  "en_duplicate_dropped", "es_internal_conflict", "only_en", "only_es", "only_es_no_en", "only_es_not_added",
  "unresolved_club", "minute_int", "n", "n_goals", "position", "n_rsssf", "n_db", "agree_other_venue", "score_differs", "only_rsssf",
  "only_db_league", "unresolved", "missing_matches"]);
const BOOL = new Set(["venue_known", "aet", "has_note", "penalty", "own_goal"]);
const fmt1 = (x) => (isFinite(x) ? x.toFixed(2) : "–");
const pct = (x) => (isFinite(x) ? (100 * x).toFixed(1) + "%" : "–");
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

async function loadCSV(name) {
  for (const base of [S.base, "../data/"]) {
    const r = await fetch(base + name).catch(() => null);
    if (r && r.ok) {
      S.base = base;
      const text = await r.text();
      S.raw[name] = text;
      return Papa.parse(text, { header: true, skipEmptyLines: true }).data.map((o) => {
        for (const k in o) {
          if (BOOL.has(k)) o[k] = o[k] === "1";
          else if (NUM.has(k) && o[k] !== "") o[k] = +o[k];
          else if (o[k] === "True") o[k] = true;
          else if (o[k] === "False") o[k] = false;
        }
        return o;
      });
    }
  }
  throw new Error("No se encontró " + name);
}

/* ------------------------------------------------------------------ filters */
function filters() {
  return {
    from: +$("#f-from").value, to: +$("#f-to").value,
    phases: new Set([...document.querySelectorAll("input[name=phase]:checked")].map((i) => i.value)),
    wp: +$("#f-pts").value, venue: $("#f-venue").checked,
  };
}
function filtered() {
  const f = filters();
  return S.matches.filter((m) => m.year >= f.from && m.year <= f.to && f.phases.has(m.phase) && (!f.venue || m.venue_known));
}
// per-tab competition selector: liga (the phases ticked above, without the cup) | copa (Copa Chile only) | ambas
function filteredComp(comp) {
  const f = filters();
  return S.matches.filter((m) => m.year >= f.from && m.year <= f.to && (!f.venue || m.venue_known) &&
    (comp === "copa" ? m.phase === "cup" : comp === "ambas" ? (f.phases.has(m.phase) || m.phase === "cup") : (f.phases.has(m.phase) && m.phase !== "cup")));
}
// club name in a given season (e.g. Badminton until 1949, Ferrobádminton from 1950); without a year, the short name
const tn = (id, year) => (year && (S.eras[id] || []).find((e) => year >= e.first_season && year <= e.last_season)?.name) || S.name[id] || id;

/* ------------------------------------------------------------------ aggregation */
function aggregate(ms, wp, keyFn = null) {
  const A = new Map();
  const get = (k) => {
    if (!A.has(k)) A.set(k, { key: k, pj: 0, g: 0, e: 0, p: 0, gf: 0, gc: 0, seasons: new Set() });
    return A.get(k);
  };
  for (const m of ms) {
    for (const [t, gf, gc] of [[m.home_id, m.home_goals, m.away_goals], [m.away_id, m.away_goals, m.home_goals]]) {
      const k = keyFn ? keyFn(m, t) : t;
      if (k == null) continue;
      const r = get(k);
      r.pj++; r.gf += gf; r.gc += gc; r.seasons.add(m.season_id);
      if (gf > gc) r.g++; else if (gf === gc) r.e++; else r.p++;
    }
  }
  return [...A.values()].map((r) => ({ ...r, dg: r.gf - r.gc, pts: wp * r.g + r.e, ppg: (wp * r.g + r.e) / r.pj, temp: r.seasons.size }));
}

/* ------------------------------------------------------------------ table renderer */
function table(el, cols, rows, opts = {}) {
  const state = el._sort || { k: opts.sort, dir: opts.dir || -1 };
  el._sort = state;
  const sorted = state.k ? [...rows].sort((a, b) => {
    const x = a[state.k], y = b[state.k];
    return (typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y), "es")) * state.dir;
  }) : rows;
  const lim = opts.limit || 2000;
  el.innerHTML = `<thead><tr>${opts.rank ? "<th>#</th>" : ""}${cols.map((c) =>
    `<th class="${c.cls || ""}" data-k="${c.k}">${c.label}${state.k === c.k ? (state.dir > 0 ? " ▲" : " ▼") : ""}</th>`).join("")}</tr></thead>
    <tbody>${sorted.slice(0, lim).map((r, i) => `<tr>${opts.rank ? `<td>${i + 1}</td>` : ""}${cols.map((c) =>
      `<td class="${c.cls || ""}">${c.html ? c.html(r) : esc(c.f ? c.f(r[c.k], r) : r[c.k])}</td>`).join("")}</tr>`).join("")}</tbody>`;
  el.querySelectorAll("th[data-k]").forEach((th) => th.onclick = () => {
    const k = th.dataset.k;
    state.dir = state.k === k ? -state.dir : (typeof rows[0]?.[k] === "number" ? -1 : 1);
    state.k = k;
    table(el, cols, rows, opts);
  });
  el._rows = sorted; el._cols = cols;
}

/* ------------------------------------------------------------------ line chart (one series) */
function lineChart(el, pts, { yFmt = fmt1, yMin = null, W = 1000, H = 260 } = {}) {
  if (!pts.length) { el.innerHTML = '<p class="muted">Sin datos para estos filtros.</p>'; return; }
  const m = { l: 44, r: 16, t: 12, b: 34 };
  const ys = pts.map((p) => p.y);
  let lo = yMin ?? Math.min(...ys), hi = Math.max(...ys);
  if (hi === lo) hi = lo + 1;
  const raw = (hi - lo) / 4, mag = 10 ** Math.floor(Math.log10(raw));
  const stepY = [1, 2, 2.5, 5, 10].map((k) => k * mag).find((k) => k >= raw);
  lo = Math.floor(lo / stepY) * stepY; hi = Math.ceil(hi / stepY) * stepY;
  const X = (i) => m.l + (pts.length === 1 ? (W - m.l - m.r) / 2 : (i * (W - m.l - m.r)) / (pts.length - 1));
  const Y = (v) => m.t + (H - m.t - m.b) * (1 - (v - lo) / (hi - lo));
  const grid = [];
  for (let v = lo; v <= hi + stepY / 2; v += stepY) {
    grid.push(`<line x1="${m.l}" x2="${W - m.r}" y1="${Y(v)}" y2="${Y(v)}"/><text x="${m.l - 6}" y="${Y(v) + 4}" text-anchor="end">${yFmt(v)}</text>`);
  }
  const step = Math.ceil(pts.length / (W < 700 ? 7 : 12));
  const xl = pts.map((p, i) => (i % step === 0 || i === pts.length - 1)
    ? `<text x="${X(i)}" y="${H - 10}" text-anchor="middle">${esc(p.x)}</text>` : "").join("");
  const path = pts.map((p, i) => `${i ? "L" : "M"}${X(i)},${Y(p.y)}`).join("");
  const dots = pts.length <= 40 ? pts.map((p, i) => `<circle class="dot" r="4" cx="${X(i)}" cy="${Y(p.y)}"/>`).join("") : "";
  const bw = (W - m.l - m.r) / Math.max(pts.length - 1, 1);
  const hits = pts.map((p, i) => `<rect class="hit" data-i="${i}" x="${X(i) - bw / 2}" y="${m.t}" width="${bw}" height="${H - m.t - m.b}"/>`).join("");
  el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Gráfico de líneas">
    <g class="grid axis">${grid.join("")}</g><g class="axis">${xl}</g>
    <path class="line" d="${path}"/>${dots}
    <line class="cross" x1="0" x2="0" y1="${m.t}" y2="${H - m.b}" stroke="var(--text-secondary)" stroke-dasharray="3 3" visibility="hidden"/>
    <circle class="dot cur" r="5" visibility="hidden"/>${hits}</svg><div class="tip" hidden></div>`;
  const svg = el.querySelector("svg"), tip = el.querySelector(".tip"), cross = svg.querySelector(".cross"), cur = svg.querySelector(".cur");
  svg.querySelectorAll(".hit").forEach((r) => {
    r.onmouseenter = () => {
      const i = +r.dataset.i, p = pts[i];
      cross.setAttribute("x1", X(i)); cross.setAttribute("x2", X(i)); cross.setAttribute("visibility", "visible");
      cur.setAttribute("cx", X(i)); cur.setAttribute("cy", Y(p.y)); cur.setAttribute("visibility", "visible");
      tip.hidden = false; tip.innerHTML = `<b>${esc(p.x)}</b><br>${p.tip || yFmt(p.y)}`;
      const box = svg.getBoundingClientRect(), sx = box.width / W;
      tip.style.left = Math.min(X(i) * sx + 10, box.width - tip.offsetWidth - 4) + "px";
      tip.style.top = Y(p.y) * sx - 10 + "px";
    };
  });
  svg.onmouseleave = () => { tip.hidden = true; cross.setAttribute("visibility", "hidden"); cur.setAttribute("visibility", "hidden"); };
}

/* ------------------------------------------------------------------ views */
const TABLE_COLS = [
  { k: "name", label: "Equipo", cls: "l" }, { k: "temp", label: "Temp." }, { k: "pj", label: "PJ" },
  { k: "g", label: "G" }, { k: "e", label: "E" }, { k: "p", label: "P" }, { k: "gf", label: "GF" },
  { k: "gc", label: "GC" }, { k: "dg", label: "DG" }, { k: "pts", label: "Pts" }, { k: "ppg", label: "Pts/PJ", f: fmt1 },
];

function viewTabla() {
  const f = filters();
  const rows = aggregate(filtered(), f.wp).map((r) => ({ ...r, name: tn(r.key) }));
  table($("#t-tabla"), TABLE_COLS, rows, { sort: "pts", rank: true });
}

function matchRowsFor(team, ms) {
  return ms.filter((m) => m.home_id === team || m.away_id === team);
}

function viewEquipo() {
  const team = $("#e-team").value, f = filters();
  const ms = matchRowsFor(team, filteredComp($("#e-comp").value));
  const tot = aggregate(ms, f.wp, (m, t) => (t === team ? "t" : null))[0];
  $("#e-tiles").innerHTML = tot ? [["Temporadas", tot.temp], ["Partidos", tot.pj], ["Ganados", pct(tot.g / tot.pj)],
    ["Pts/PJ", fmt1(tot.ppg)], ["Goles a favor", tot.gf], ["Goles en contra", tot.gc]]
    .map(([k, v]) => `<div class="tile"><div class="v">${v}</div><div class="k">${k}</div></div>`).join("") : "";
  const bySeason = aggregate(ms, f.wp, (m, t) => (t === team ? m.season_label : null))
    .sort((a, b) => String(a.key).localeCompare(String(b.key)));
  lineChart($("#e-chart"), bySeason.map((r) => ({ x: r.key, y: r.ppg,
    tip: `${fmt1(r.ppg)} pts/PJ · ${r.g}G ${r.e}E ${r.p}P · ${r.gf}:${r.gc}` })), { yMin: 0 });
  table($("#e-seasons"), [{ k: "key", label: "Temporada", cls: "l" }, ...TABLE_COLS.slice(2)], bySeason, { sort: "key", dir: 1 });
  const split = aggregate(ms.filter((m) => m.venue_known), f.wp, (m, t) => (t !== team ? null : m.home_id === team ? "Local" : "Visita"));
  table($("#e-split"), [{ k: "key", label: "Condición", cls: "l" }, ...TABLE_COLS.slice(2)], split, { sort: "key", dir: 1 });
  const big = ms.map((m) => ({ ...m, margin: (m.home_id === team ? 1 : -1) * (m.home_goals - m.away_goals) }))
    .sort((a, b) => b.margin - a.margin).slice(0, 10);
  table($("#e-big"), MATCH_COLS.filter((c) => c.k !== "phase"), big, {});
}

const MATCH_COLS = [
  { k: "season_label", label: "Temp.", cls: "l" }, { k: "tournament", label: "Torneo", cls: "l" },
  { k: "phase", label: "Fase", cls: "l" },
  { k: "home_id", label: "Local", cls: "l", f: (v, r) => tn(v, r.year) + (r.venue_known ? "" : " *") },
  { k: "score", label: "", html: (r) => `<b>${r.home_goals}–${r.away_goals}</b>${r.extra ? ` <span class="muted">${esc(r.extra)}</span>` : ""}` },
  { k: "away_id", label: "Visita", cls: "l", f: (v, r) => tn(v, r.year) },
  { k: "match_date", label: "Fecha", cls: "l", f: (v, r) => v || r.date_text || "" },
];

function viewH2H() {
  const a = $("#h-a").value, b = $("#h-b").value, f = filters();
  const ms = filteredComp($("#h-comp").value).filter((m) => (m.home_id === a && m.away_id === b) || (m.home_id === b && m.away_id === a));
  const ag = aggregate(ms, f.wp, (m, t) => (t === a ? "a" : null))[0] || { pj: 0, g: 0, e: 0, p: 0, gf: 0, gc: 0 };
  $("#h-tiles").innerHTML = [["Partidos", ag.pj], [`Gana ${tn(a)}`, ag.g], ["Empates", ag.e], [`Gana ${tn(b)}`, ag.p],
    ["Goles", `${ag.gf}–${ag.gc}`]].map(([k, v]) => `<div class="tile"><div class="v">${v}</div><div class="k">${esc(k)}</div></div>`).join("");
  table($("#h-list"), MATCH_COLS, ms, { sort: "season_label" });
}

function viewPartidos() {
  const t = $("#p-team").value, o = $("#p-opp").value, mg = +$("#p-margin").value || 0;
  const ms = filtered().filter((m) => (!t || m.home_id === t || m.away_id === t)
    && (!o || m.home_id === o || m.away_id === o) && Math.abs(m.home_goals - m.away_goals) >= mg);
  $("#p-count").textContent = `${ms.length.toLocaleString("es-CL")} partidos${ms.length > 2000 ? " (se muestran 2.000; el CSV trae todos)" : ""}. * = localía no indicada en la fuente.`;
  table($("#p-list"), MATCH_COLS, ms, { sort: "season_label" });
  $("#p-list")._all = ms;
}

function viewLocalia() {
  const ms = filtered().filter((m) => m.venue_known);
  const D = new Map();
  for (const m of ms) {
    const k = Math.floor(m.year / 10) * 10;
    const r = D.get(k) || { dec: k, n: 0, h: 0, d: 0, a: 0, hg: 0, ag: 0 };
    r.n++; r.hg += m.home_goals; r.ag += m.away_goals;
    if (m.home_goals > m.away_goals) r.h++; else if (m.home_goals === m.away_goals) r.d++; else r.a++;
    D.set(k, r);
  }
  const rows = [...D.values()].sort((a, b) => a.dec - b.dec).map((r) => ({
    ...r, label: `${r.dec}s`, ph: r.h / r.n, pd: r.d / r.n, pa: r.a / r.n, ghome: r.hg / r.n, gaway: r.ag / r.n }));
  lineChart($("#l-chart"), rows.map((r) => ({ x: r.label, y: r.ph,
    tip: `Gana local ${pct(r.ph)} · empate ${pct(r.pd)} · gana visita ${pct(r.pa)}<br>${r.n} partidos` })), { yFmt: pct, yMin: 0 });
  table($("#l-table"), [{ k: "label", label: "Década", cls: "l" }, { k: "n", label: "Partidos" },
    { k: "ph", label: "Gana local", f: pct }, { k: "pd", label: "Empate", f: pct }, { k: "pa", label: "Gana visita", f: pct },
    { k: "ghome", label: "Goles local/PJ", f: fmt1 }, { k: "gaway", label: "Goles visita/PJ", f: fmt1 }], rows, { sort: "label", dir: 1 });
}

function viewDatos() {
  table($("#d-cross"), [
    { k: "tournament_id", label: "Torneo", cls: "l" }, { k: "n_en", label: "en" }, { k: "n_es", label: "es" },
    { k: "agree", label: "Coinciden" }, { k: "conflicts", label: "Difieren" },
    { k: "added", label: "Agregados desde es" }, { k: "only_en", label: "Solo en" },
  ], S.cross, { sort: "tournament_id", dir: 1 });
  table($("#d-rsssf"), [
    { k: "years", label: "Temporada", cls: "l" }, { k: "n_rsssf", label: "RSSSF" }, { k: "n_db", label: "Base" },
    { k: "agree", label: "Coinciden" }, { k: "agree_other_venue", label: "Coinciden (localía invertida)" },
    { k: "score_differs", label: "Marcador distinto" }, { k: "only_rsssf", label: "Solo RSSSF" },
    { k: "author", label: "Autor RSSSF", cls: "l" },
  ], S.rsssf, { sort: "years", dir: 1 });
  table($("#d-corr"), [
    { k: "season_label", label: "Temp.", cls: "l" }, { k: "home_n", label: "Local", cls: "l" },
    { k: "score", label: "", html: (r) => `<b>${r.home_goals}–${r.away_goals}</b>` }, { k: "away_n", label: "Visita", cls: "l" },
    { k: "correction", label: "Fuente y evidencia", cls: "l" },
  ], S.matches.filter((m) => m.correction).map((m) => ({ ...m, home_n: tn(m.home_id, m.year), away_n: tn(m.away_id, m.year) })),
  { sort: "season_label", dir: 1 });
  table($("#d-eras"), [
    { k: "club", label: "Club", cls: "l" }, { k: "first_season", label: "Desde" }, { k: "last_season", label: "Hasta" },
    { k: "name", label: "Nombre", cls: "l" }, { k: "note", label: "Nota", cls: "l" },
  ], S.eraRows, { sort: "first_season", dir: 1 });
  { const c = S.refcup.filter((r) => r.referee_en && r.referee_es), ok = c.filter((r) => r.status === "coincide").length;
    $("#d-refcup-sum").textContent = `${c.length} partidos de Copa Chile con árbitro en en y en es (de ${S.refcup.length} emparejados por fecha y marcador): coinciden ${ok} (${pct(ok / c.length)}), difieren ${c.length - ok}. Se publica el de en; el de es queda aquí para revisión.`; }
  table($("#d-refcup"), [
    { k: "date", label: "Fecha", cls: "l" }, { k: "home", label: "Local", cls: "l" }, { k: "away", label: "Visita", cls: "l" },
    { k: "referee_en", label: "Árbitro (en)", cls: "l" }, { k: "referee_es", label: "Árbitro (es)", cls: "l" },
  ], S.refcup.filter((r) => r.status === "difiere"), { sort: "date", dir: 1 });
  table($("#d-disc"), [
    { k: "match_id", label: "Partido", cls: "l" }, { k: "season", label: "Temp.", cls: "l" },
    { k: "home", label: "Local (en)", cls: "l" }, { k: "en_score", label: "en" }, { k: "es_score", label: "es" },
    { k: "away", label: "Visita (en)", cls: "l" }, { k: "kind", label: "Tipo", cls: "l" },
    { k: "table_supports", label: "La tabla oficial apoya", cls: "l" }, { k: "rsssf", label: "RSSSF apoya", cls: "l" },
    { k: "external_evidence", label: "Verificación externa (CFDB/RSSSF)", cls: "l" },
    { k: "published", label: "Publicado", cls: "l" },
  ], S.disc, { sort: "match_id", dir: 1 });
  table($("#d-gaps"), [
    { k: "season_id", label: "Temporada", cls: "l" }, { k: "tournament", label: "Torneo", cls: "l" }, { k: "stage", label: "Etapa", cls: "l" },
    { k: "missing_matches", label: "Faltan" }, { k: "clubs_short", label: "Clubes con menos partidos que su tabla", cls: "l" },
    { k: "probable_fixtures", label: "Candidatos", cls: "l" },
    { k: "rsssf_evidence", label: "Evidencia RSSSF", cls: "l" },
  ], S.gaps, { sort: "season_id", dir: 1 });
  table($("#d-seasons"), [
    { k: "season_id", label: "Temporada", cls: "l" }, { k: "tournaments", label: "Torneos", cls: "l" },
    { k: "n_matches", label: "Partidos" },
    { k: "validation", label: "Validación", cls: "l", html: (r) => `<span class="tag ${r.validation}">${r.validation}</span>` },
    { k: "sources", label: "Fuente", cls: "l", html: (r) => r.sources.map((x) =>
      `<a href="${esc(x.url)}" target="_blank" rel="noopener">${esc(x.wiki)} rev. ${x.revid}</a>`).join(" · ") },
  ], S.seasons, { sort: "year", dir: 1 });
}

/* ------------------------------------------------------------------ SQL (DuckDB-WASM, lazy) */
const EXAMPLES = {
  "Partidos por temporada": "SELECT season_id, count(*) AS partidos, round(avg(home_goals + away_goals), 2) AS goles_pj\nFROM v_matches GROUP BY 1 ORDER BY 1;",
  "Clásico Colo-Colo vs U. de Chile": "SELECT season_id, tournament, home, home_goals, away_goals, away\nFROM v_matches\nWHERE (home_club_id = 'colo-colo' AND away_club_id = 'club-universidad-de-chile')\n   OR (home_club_id = 'club-universidad-de-chile' AND away_club_id = 'colo-colo')\nORDER BY year;",
  "Primero en cada tabla de liga": "SELECT season_id, tournament, stage, club, pts\nFROM v_standings WHERE pos = 1 AND phase = 'league' AND table_kind = 'regular'\nORDER BY year, tournament;",
  "Árbitros con más partidos": "SELECT name, n_matches AS partidos, first_year AS desde, last_year AS hasta\nFROM v_referees ORDER BY n_matches DESC LIMIT 30;",
  "Penales a favor por club (desde 2005)": "SELECT c.name AS club, count(*) AS penales, count(DISTINCT g.match_id) AS partidos_con_penal\nFROM goals g JOIN v_matches m USING (match_id) JOIN clubs c ON c.club_id = g.club_id\nWHERE g.penalty = 1 AND m.year >= 2005 GROUP BY 1 ORDER BY 2 DESC;",
  "Asistencia media por estadio": "SELECT stadium, city, count(*) AS partidos, round(avg(attendance)) AS asistencia_media, max(attendance) AS maxima\nFROM v_matches WHERE attendance > 0 AND stadium IS NOT NULL GROUP BY 1, 2 HAVING count(*) >= 30 ORDER BY 4 DESC LIMIT 25;",
  "Diferencias en vs es": "SELECT d.match_id, m.home, d.en_score, d.es_score, m.away, d.kind, d.table_supports, d.published\nFROM discrepancies d JOIN v_matches m USING (match_id) ORDER BY 1;",
  "Tablas que no cuadran": "SELECT stage_id, table_idx, validation_status, scope, n_mismatched, validation_detail\nFROM standing_tables WHERE validation_status IN ('mismatch', 'goals_only') ORDER BY stage_id;",
};
let DB = null;
async function duck() {
  if (DB) return DB;
  $("#q-status").textContent = "Cargando DuckDB…";
  const duckdb = await import("https://cdn.jsdelivr.net/npm/@duckdb/duckdb-wasm@1.29.0/+esm");
  const bundle = await duckdb.selectBundle(duckdb.getJsDelivrBundles());
  const url = URL.createObjectURL(new Blob([`importScripts("${bundle.mainWorker}");`], { type: "text/javascript" }));
  const db = new duckdb.AsyncDuckDB(new duckdb.VoidLogger(), new Worker(url));
  await db.instantiate(bundle.mainModule, bundle.pthreadWorker);
  const conn = await db.connect();
  for (const t of LAZY) if (!S.raw[`${t}.csv`]) await loadCSV(t + ".csv");
  for (const t of [...TABLES, ...LAZY]) {
    await db.registerFileText(`${t}.csv`, S.raw[`${t}.csv`]);
    await conn.query(`CREATE TABLE ${t} AS SELECT * FROM read_csv_auto('${t}.csv', header=true, all_varchar=false)`);
  }
  await conn.query(`CREATE VIEW v_matches AS SELECT m.match_id, s.season_id, s.year, t.name AS tournament, st.phase, st.name AS stage,
    m.home_club_id, COALESCE(he.name, hc.name) AS home, m.home_goals, m.away_goals, COALESCE(ae.name, ac.name) AS away, m.away_club_id,
    m.leg, m.round, m.venue_known, m.awarded, m.ht_home, m.ht_away, m.aet, m.pen_home, m.pen_away, m.match_date, m.date_text,
    sd.name AS stadium, sd.city, m.referee_id, r.name AS referee, m.attendance, m.crosscheck FROM matches m
    JOIN stages st USING (stage_id) JOIN tournaments t USING (tournament_id) JOIN seasons s USING (season_id)
    JOIN clubs hc ON hc.club_id = m.home_club_id JOIN clubs ac ON ac.club_id = m.away_club_id
    LEFT JOIN club_eras he ON he.club_id = m.home_club_id AND s.year BETWEEN he.first_season AND he.last_season
    LEFT JOIN club_eras ae ON ae.club_id = m.away_club_id AND s.year BETWEEN ae.first_season AND ae.last_season
    LEFT JOIN stadiums sd ON sd.stadium_id = m.stadium_id LEFT JOIN referees r ON r.referee_id = m.referee_id`);
  await conn.query(`CREATE VIEW v_standings AS SELECT s.season_id, s.year, t.name AS tournament, st.phase, st.name AS stage, x.table_idx,
    tb.table_kind, x.pos, x.club_id, COALESCE(ce.name, c.name) AS club, x.pld, x.w, x.d, x.l, x.gf, x.ga, x.pts, x.win_points, x.adjust_points,
    x.status, tb.validation_status FROM standings x JOIN standing_tables tb USING (stage_id, table_idx)
    JOIN stages st USING (stage_id) JOIN tournaments t USING (tournament_id) JOIN seasons s USING (season_id) JOIN clubs c USING (club_id)
    LEFT JOIN club_eras ce ON ce.club_id = x.club_id AND s.year BETWEEN ce.first_season AND ce.last_season`);
  await conn.query(`CREATE VIEW v_clubs AS SELECT c.club_id, c.name, min(s.year) AS first_season, max(s.year) AS last_season,
    count(DISTINCT s.year) AS n_seasons, count(*) AS n_matches FROM clubs c JOIN matches m ON c.club_id IN (m.home_club_id, m.away_club_id)
    JOIN stages st USING (stage_id) JOIN tournaments t USING (tournament_id) JOIN seasons s USING (season_id) GROUP BY c.club_id, c.name`);
  await conn.query(`CREATE VIEW v_referees AS SELECT r.referee_id, r.name, count(*) AS n_matches, min(s.year) AS first_year, max(s.year) AS last_year
    FROM referees r JOIN matches m USING (referee_id) JOIN stages st USING (stage_id) JOIN tournaments t USING (tournament_id)
    JOIN seasons s USING (season_id) GROUP BY r.referee_id, r.name`);
  await conn.query(`CREATE VIEW v_players AS SELECT p.player_id, p.name, count(*) FILTER (WHERE g.own_goal = 0) AS n_goals,
    count(*) FILTER (WHERE g.penalty = 1 AND g.own_goal = 0) AS n_penalties FROM players p JOIN goals g USING (player_id) GROUP BY p.player_id, p.name`);
  DB = conn;
  return DB;
}
async function runSQL() {
  try {
    const conn = await duck();
    $("#q-status").textContent = "Ejecutando…";
    const t0 = performance.now();
    const res = await conn.query($("#q-text").value);
    const rows = res.toArray().map((r) => {
      const o = r.toJSON();
      for (const k in o) if (typeof o[k] === "bigint") o[k] = Number(o[k]);
      return o;
    });
    const cols = res.schema.fields.map((f) => ({ k: f.name, label: f.name, cls: "l" }));
    $("#q-out")._sort = null;
    table($("#q-out"), cols, rows, {});
    $("#q-status").textContent = `${rows.length} filas · ${Math.round(performance.now() - t0)} ms`;
  } catch (e) {
    $("#q-status").textContent = "Error: " + e.message;
  }
}

/* ------------------------------------------------------------------ wiring */
const VIEWS = { tabla: viewTabla, equipo: viewEquipo, h2h: viewH2H, partidos: viewPartidos, localia: viewLocalia, datos: viewDatos, sql: () => {} };
let active = "inicio";
function render() { VIEWS[active](); }

function download(kind) {
  const el = kind === "tabla" ? $("#t-tabla") : $("#p-list");
  const rows = kind === "partidos" ? el._all : el._rows.map((r) => Object.fromEntries(el._cols.map((c) => [c.label, r[c.k]])));
  const blob = new Blob([Papa.unparse(rows)], { type: "text/csv" });
  const a = Object.assign(document.createElement("a"), { href: URL.createObjectURL(blob), download: `primera-chile-${kind}.csv` });
  a.click();
}

async function init() {
  const D = Object.fromEntries((await Promise.all(TABLES.map((t) => loadCSV(t + ".csv")))).map((rows, i) => [TABLES[i], rows]));
  const by = (rows, k) => Object.fromEntries(rows.map((r) => [r[k], r]));
  const stage = by(D.stages, "stage_id"), tour = by(D.tournaments, "tournament_id"), season = by(D.seasons, "season_id");
  const src = by(D.sources, "source_id");
  // denormalized view used by the in-browser stats (same as v_matches in the SQLite file)
  S.matches = D.matches.map((m) => {
    const st = stage[m.stage_id], t = tour[st.tournament_id], se = season[t.season_id];
    const extra = [m.aet ? "aet" : "", m.pen_home !== "" ? `pen. ${m.pen_home}–${m.pen_away}` : ""].filter(Boolean).join(", ");
    return { ...m, home_id: m.home_club_id, away_id: m.away_club_id, season_id: se.season_id, season_label: se.season_id,
      year: se.year, tournament: t.name, phase: st.phase, extra };
  });
  S.clubs = D.clubs; S.standings = D.standings;
  S.tableKind = Object.fromEntries(D.standing_tables.map((t) => [t.stage_id + "|" + t.table_idx, t.table_kind]));
  S.stageInfo = Object.fromEntries(D.stages.map((st) => { const t = tour[st.tournament_id]; return [st.stage_id, { tournament: t.name, season: season[t.season_id], phase: st.phase, name: st.name }]; }));
  // counts and validation are no longer columns of seasons: derived here exactly as the v_seasons view does
  const nBySeason = {}, tabBySeason = {};
  for (const m of S.matches) nBySeason[m.season_id] = (nBySeason[m.season_id] || 0) + 1;
  for (const tb of D.standing_tables) if (tb.validation_status) (tabBySeason[tour[stage[tb.stage_id].tournament_id].season_id] ||= []).push(tb.validation_status);
  const seasonValidation = (v = []) => (!v.filter((x) => x !== "no_matches").length ? "unverified" : v.includes("mismatch") ? "mismatch"
    : v.includes("goals_only") ? "goals_only" : v.every((x) => x === "ok") ? "ok" : "partial");
  S.seasons = D.seasons.map((se) => {
    const ts = D.tournaments.filter((t) => t.season_id === se.season_id);
    return { ...se, n_matches: nBySeason[se.season_id] || 0, validation: seasonValidation(tabBySeason[se.season_id]),
      tournaments: ts.map((t) => t.name).join(", "),
      sources: [...new Set(ts.map((t) => t.source_id))].map((id) => src[id]) };
  });
  S.clubs.forEach((t) => (S.name[t.club_id] = t.name));
  for (const e of D.club_eras) (S.eras[e.club_id] ||= []).push(e);
  S.eraRows = D.club_eras.map((e) => ({ ...e, club: S.name[e.club_id] || e.club_id }));
  S.cross = D.crosschecks.map((c) => ({ ...c, conflicts: (c.score_conflict || 0) + (c.opponent_conflict || 0) + (c.venue_conflict || 0),
    added: (c.only_es || 0) + (c.only_es_no_en || 0) }));
  const mById = by(S.matches, "match_id");
  S.rsssf = D.crosscheck_rsssf_summary;
  S.refcup = D.crosscheck_referees_cup; S.gaps = D.missing_matches;
  const vote = by(D.discrepancies_rsssf_vote, "match_id");
  S.disc = D.discrepancies.map((d) => { const m = mById[d.match_id] || {};
    return { ...d, season: m.season_id, home: tn(m.home_id, m.year), away: tn(m.away_id, m.year), rsssf: vote[d.match_id]?.rsssf_supports || "" }; });
  const years = [...new Set(S.matches.map((m) => m.year))].sort((a, b) => a - b);
  const opts = years.map((y) => `<option>${y}</option>`).join("");
  $("#f-from").innerHTML = opts; $("#f-to").innerHTML = opts;
  $("#f-from").value = years[0]; $("#f-to").value = years[years.length - 1];

  const counts = aggregate(S.matches, 3).sort((a, b) => b.pj - a.pj);
  const teamOpts = counts.map((r) => `<option value="${esc(r.key)}">${esc(tn(r.key))}</option>`).join("");
  ["#e-team", "#h-a", "#h-b", "#a-team"].forEach((s) => ($(s).innerHTML = teamOpts));
  $("#p-team").innerHTML += teamOpts; $("#p-opp").innerHTML += teamOpts;
  if (S.name["club-universidad-de-chile"]) $("#h-b").value = "club-universidad-de-chile";
  if (S.name["colo-colo"]) { $("#h-a").value = "colo-colo"; $("#e-team").value = "colo-colo"; $("#a-team").value = "colo-colo"; }

  $("#summary").textContent = `${S.matches.length.toLocaleString("es-CL")} partidos · ${S.seasons.length} temporadas (${years[0]}–${years[years.length - 1]}) · ${S.clubs.length} clubes · fuente: Wikipedia, revisiones fijadas`;

  document.querySelectorAll(".tabs button").forEach((b) => b.onclick = () => {
    document.querySelectorAll(".tabs button").forEach((x) => x.setAttribute("aria-selected", x === b));
    document.querySelectorAll(".tab").forEach((t) => (t.hidden = t.id !== "tab-" + b.dataset.tab));
    active = b.dataset.tab;
    history.replaceState(null, "", "#" + active);
    render();
  });
  document.querySelectorAll(".filters select, .filters input").forEach((i) => i.addEventListener("change", render));
  ["#e-team", "#h-a", "#h-b", "#a-team", "#e-comp", "#h-comp"].forEach((s) => $(s).addEventListener("change", render));
  $("#j-q").addEventListener("input", () => render());
  document.querySelectorAll(".dl").forEach((b) => b.onclick = () => download(b.dataset.dl));
  $("#q-examples").innerHTML = Object.keys(EXAMPLES).map((k) => `<option>${k}</option>`).join("");
  $("#q-examples").onchange = () => ($("#q-text").value = EXAMPLES[$("#q-examples").value]);
  $("#q-text").value = Object.values(EXAMPLES)[0];
  $("#q-run").onclick = runSQL;

  const h = location.hash.slice(1);
  (document.querySelector(`.tabs button[data-tab="${h}"]`) || document.querySelector(".tabs button")).click();
}
init().catch((e) => ($("#summary").textContent = "Error cargando datos: " + e.message));
