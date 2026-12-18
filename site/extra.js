/* Jugadores, árbitros y Copa Chile. Se carga después de app.js y trae sus tablas la primera vez que se abre cada pestaña. */
"use strict";

const X = { ready: null };
function loadExtra() {
  X.ready ||= Promise.all([loadCSV("goals.csv"), loadCSV("players.csv"), loadCSV("referees.csv"), loadCSV("stages.csv")]).then(([g, p, r, st]) => {
    X.mById = Object.fromEntries(S.matches.map((m) => [m.match_id, m]));
    X.players = Object.fromEntries(p.map((x) => [x.player_id, x]));
    X.refs = Object.fromEntries(r.map((x) => [x.referee_id, x]));
    X.stage = Object.fromEntries(st.map((x) => [x.stage_id, x]));
    X.goals = g.filter((x) => X.mById[x.match_id]);
  });
  return X.ready;
}

/* ------------------------------------------------------------------ horizontal bars (one series, value at the tip) */
function barChart(el, rows, { fmt = (v) => v.toLocaleString("es-CL"), unit = "" } = {}) {
  if (!rows.length) { el.innerHTML = '<p class="muted">Sin datos para estos filtros.</p>'; return; }
  const W = 1000, rowH = 30, bar = 18, m = { l: 190, r: 70, t: 4, b: 4 }, H = m.t + m.b + rows.length * rowH;
  const max = Math.max(...rows.map((r) => r.v)) || 1;
  const sx = (v) => ((W - m.l - m.r) * v) / max;
  el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Gráfico de barras"><g>${rows.map((r, i) => {
    const y = m.t + i * rowH, w = Math.max(sx(r.v), 2);
    return `<g class="bar" data-i="${i}" tabindex="0"><rect class="hit" x="0" y="${y}" width="${W}" height="${rowH}"/>
      <text x="${m.l - 10}" y="${y + rowH / 2 + 4}" text-anchor="end" class="lbl">${esc(r.label)}</text>
      <path class="fill" d="M${m.l},${y + (rowH - bar) / 2}h${w - 4}a4,4 0 0 1 4,4v${bar - 8}a4,4 0 0 1 -4,4h${-(w - 4)}z"/>
      <text x="${m.l + w + 8}" y="${y + rowH / 2 + 4}" class="val">${fmt(r.v)}${unit}</text></g>`;
  }).join("")}</g></svg><div class="tip" hidden></div>`;
  const tip = el.querySelector(".tip"), box = () => el.querySelector("svg").getBoundingClientRect();
  el.querySelectorAll(".bar").forEach((g) => {
    const show = (ev) => {
      const r = rows[+g.dataset.i];
      tip.hidden = false; tip.innerHTML = `<b>${fmt(r.v)}${unit}</b> · ${esc(r.label)}${r.tip ? "<br>" + r.tip : ""}`;
      const b = box(), x = ev.clientX ? ev.clientX - b.left : 40;
      tip.style.left = Math.min(x + 12, b.width - tip.offsetWidth - 4) + "px";
      tip.style.top = ((+g.dataset.i + 1) * rowH * b.width) / W + "px";
    };
    g.onpointermove = show; g.onfocus = show;
    g.onpointerleave = g.onblur = () => (tip.hidden = true);
  });
}

const sumBy = (xs, f) => xs.reduce((a, x) => a + f(x), 0);
const tiles = (el, items) => (el.innerHTML = items.map(([k, v]) => `<div class="tile"><div class="v">${v}</div><div class="k">${esc(k)}</div></div>`).join(""));

/* ------------------------------------------------------------------ Jugadores */
async function viewJugadores() {
  await loadExtra();
  const f = filters(), q = $("#j-q").value.trim().toLowerCase();
  const inRange = X.goals.filter((g) => { const m = X.mById[g.match_id]; return m.year >= f.from && m.year <= f.to && f.phases.has(m.phase); });
  const A = new Map();
  for (const g of inRange) {
    if (!g.player_id || g.own_goal) continue;
    const m = X.mById[g.match_id];
    const r = A.get(g.player_id) || { id: g.player_id, name: X.players[g.player_id]?.name || g.player, n: 0, pen: 0, clubs: new Map(), y0: 9999, y1: 0 };
    r.n++; r.pen += g.penalty ? 1 : 0; r.y0 = Math.min(r.y0, m.year); r.y1 = Math.max(r.y1, m.year);
    r.clubs.set(g.club_id, (r.clubs.get(g.club_id) || 0) + 1);
    A.set(g.player_id, r);
  }
  const rows = [...A.values()].map((r) => ({ ...r, club: [...r.clubs].sort((a, b) => b[1] - a[1]).map(([c]) => tn(c, r.y1)).slice(0, 2).join(" / "),
    span: r.y0 === r.y1 ? `${r.y0}` : `${r.y0}–${r.y1}` })).filter((r) => !q || r.name.toLowerCase().includes(q));
  const withId = inRange.filter((g) => g.player_id).length;
  tiles($("#j-tiles"), [["Goles con jugador identificado", withId.toLocaleString("es-CL")], ["Goleadores distintos", A.size.toLocaleString("es-CL")],
    ["Penales", pct(sumBy(inRange.filter((g) => g.penalty && !g.own_goal), () => 1) / Math.max(1, inRange.filter((g) => !g.own_goal).length))],
    ["Autogoles", inRange.filter((g) => g.own_goal).length]]);
  const top = [...rows].sort((a, b) => b.n - a.n).slice(0, 15);
  barChart($("#j-chart"), top.map((r) => ({ label: r.name, v: r.n, tip: `${esc(r.club)} · ${r.span} · ${r.pen} de penal` })));
  table($("#j-table"), [{ k: "name", label: "Jugador", cls: "l", html: (r) => `<a href="#jugadores" data-p="${esc(r.id)}">${esc(r.name)}</a>` },
    { k: "club", label: "Clubes", cls: "l" }, { k: "span", label: "Años", cls: "l" }, { k: "n", label: "Goles" }, { k: "pen", label: "De penal" }],
  rows, { sort: "n", rank: true, limit: 300 });
  $("#j-table").querySelectorAll("a[data-p]").forEach((a) => (a.onclick = (e) => { e.preventDefault(); $("#j-q").value = a.textContent; render(); }));
  // single-player view
  const one = rows.length && rows.length <= 3 && q ? rows[0] : null;
  $("#j-one").hidden = !one;
  if (one) {
    const by = new Map();
    for (const g of inRange) if (g.player_id === one.id && !g.own_goal) { const y = X.mById[g.match_id].season_label; by.set(y, (by.get(y) || 0) + 1); }
    $("#j-one-title").textContent = `${one.name}: goles por temporada`;
    lineChart($("#j-one-chart"), [...by].sort((a, b) => String(a[0]).localeCompare(String(b[0]))).map(([x, y]) => ({ x, y, tip: `${y} goles` })), { yFmt: (v) => Math.round(v), yMin: 0 });
  }
}

/* ------------------------------------------------------------------ Árbitros */
const erf = (x) => { const t = 1 / (1 + 0.3275911 * Math.abs(x)); const y = 1 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * Math.exp(-x * x); return x >= 0 ? y : -y; };
const pTwo = (z) => 1 - erf(Math.abs(z) / Math.SQRT2);       // two-sided normal p-value
function welch(a, b) {                                        // a, b: arrays of per-match points
  const mean = (x) => sumBy(x, (v) => v) / x.length, vr = (x, m) => sumBy(x, (v) => (v - m) ** 2) / (x.length - 1);
  const ma = mean(a), mb = mean(b), se = Math.sqrt(vr(a, ma) / a.length + vr(b, mb) / b.length);
  return { d: ma - mb, z: se ? (ma - mb) / se : 0 };
}

async function viewArbitros() {
  await loadExtra();
  const f = filters(), wp = f.wp;
  const ms = filtered().filter((m) => m.referee_id);
  const pens = new Map();                                     // match_id -> {home, away} converted penalties
  for (const g of X.goals) if (g.penalty && !g.own_goal) {
    const m = X.mById[g.match_id]; if (!m) continue;
    const r = pens.get(m.match_id) || { h: 0, a: 0 }; r[g.club_id === m.home_id ? "h" : "a"]++; pens.set(m.match_id, r);
  }
  const R = new Map();
  for (const m of ms) {
    const r = R.get(m.referee_id) || { id: m.referee_id, n: 0, h: 0, d: 0, a: 0, goals: 0, pen: 0, y0: 9999, y1: 0 };
    r.n++; r.goals += m.home_goals + m.away_goals; r.y0 = Math.min(r.y0, m.year); r.y1 = Math.max(r.y1, m.year);
    if (m.home_goals > m.away_goals) r.h++; else if (m.home_goals === m.away_goals) r.d++; else r.a++;
    const p = pens.get(m.match_id); if (p) r.pen += p.h + p.a;
    R.set(m.referee_id, r);
  }
  const rows = [...R.values()].map((r) => ({ ...r, name: X.refs[r.id]?.name || r.id, ph: r.h / r.n, gpm: r.goals / r.n, ppm: r.pen / r.n, span: `${r.y0}–${r.y1}` }));
  tiles($("#a-tiles"), [["Partidos con árbitro", ms.length.toLocaleString("es-CL")], ["Árbitros", rows.length], ["Gana local", pct(sumBy(rows, (r) => r.h) / Math.max(1, ms.length))],
    ["Goles por partido", fmt1(sumBy(rows, (r) => r.goals) / Math.max(1, ms.length))]]);
  barChart($("#a-chart"), [...rows].sort((a, b) => b.n - a.n).slice(0, 15).map((r) => ({ label: r.name, v: r.n, tip: `${r.span} · local ${pct(r.ph)} · ${fmt1(r.gpm)} goles/partido` })));
  const minN = 30;
  table($("#a-table"), [{ k: "name", label: "Árbitro", cls: "l" }, { k: "span", label: "Años", cls: "l" }, { k: "n", label: "Partidos" },
    { k: "ph", label: "Gana local", f: pct }, { k: "gpm", label: "Goles/PJ", f: fmt1 }, { k: "ppm", label: "Penales conv./PJ", f: (v) => v.toFixed(3) }],
  rows.filter((r) => r.n >= minN), { sort: "n", rank: true, limit: 200 });

  /* ---- ¿favorece a un equipo? (comparación contra el propio equipo con otros árbitros) */
  const team = $("#a-team").value;
  const tm = ms.filter((m) => m.home_id === team || m.away_id === team);
  const pts = (m) => { const gf = m.home_id === team ? m.home_goals : m.away_goals, gc = m.home_id === team ? m.away_goals : m.home_goals; return gf > gc ? wp : gf === gc ? 1 : 0; };
  const home = (m) => m.home_id === team;
  const adj = (m) => pts(m) - 0;                              // points; home/away mix is balanced below by pairing venue
  const byRef = new Map();
  for (const m of tm) (byRef.get(m.referee_id) || byRef.set(m.referee_id, []).get(m.referee_id)).push(m);
  const cells = [];
  for (const [id, list] of byRef) {
    if (list.length < 10) continue;
    const rest = tm.filter((m) => m.referee_id !== id);
    // compare within venue so that a referee who mostly whistled home games is not credited with the home advantage
    let dSum = 0, wSum = 0, v = 0;
    for (const side of [true, false]) {
      const a = list.filter((m) => home(m) === side).map(adj), b = rest.filter((m) => home(m) === side).map(adj);
      if (a.length < 3 || b.length < 3) continue;
      const w = a.length, r = welch(a, b), se = r.z ? Math.abs(r.d / r.z) : 0;
      dSum += w * r.d; wSum += w; v += (w * se) ** 2;
    }
    if (!wSum) continue;
    const d = dSum / wSum, se = Math.sqrt(v) / wSum, z = se ? d / se : 0;
    cells.push({ id, name: X.refs[id]?.name || id, n: list.length, d, z, p: pTwo(z), ppg: sumBy(list, pts) / list.length });
  }
  // Benjamini–Hochberg
  const sorted = [...cells].sort((a, b) => a.p - b.p);
  let kmax = -1; sorted.forEach((c, i) => { if (c.p <= ((i + 1) / sorted.length) * 0.05) kmax = i; });
  sorted.forEach((c, i) => (c.sig = i <= kmax));
  const nominal = cells.filter((c) => c.p < 0.05).length, real = sorted.filter((c) => c.sig);
  const teamPpg = tm.length ? sumBy(tm, pts) / tm.length : NaN, nm = esc(tn(team));
  const dir = (c) => (c.d > 0 ? "favorece" : "perjudica");
  let head, body;
  if (!cells.length) {
    head = "Sin datos suficientes"; body = `Ningún árbitro dirigió a ${nm} al menos 10 veces en el rango elegido, así que no se puede comparar.`;
  } else if (!real.length) {
    head = `No hay evidencia de que algún árbitro favorezca o perjudique a ${nm}`;
    body = `Se compararon ${cells.length} árbitros que dirigieron a ${nm} al menos 10 veces. ` + (nominal
      ? `${nominal} salieron con una diferencia llamativa (${(() => { const n = cells.filter((c) => c.p < 0.05); const w = n.filter((c) => c.d > 0).length; return w === n.length ? "todos a favor del equipo" : w === 0 ? "todos en contra del equipo" : `${w} a favor y ${n.length - w} en contra`; })()}), pero con tantos árbitros comparados es normal que algunos lo parezcan por pura suerte (el azar produce ≈${(cells.length * 0.05).toFixed(1)} casos así). Ninguno resiste esa corrección.`
      : "Ninguno muestra una diferencia que el azar no explique.");
  } else {
    head = `Hay ${real.length} árbitro${real.length > 1 ? "s" : ""} con resultados de ${nm} distintos a los esperables por azar`;
    body = real.map((c) => `<b>${esc(c.name)}</b> (${c.n} partidos): ${nm} saca ${Math.abs(c.d).toFixed(2)} puntos por partido ${c.d > 0 ? "más" : "menos"} que con otros árbitros`).join("; ") +
      `. Es una señal estadística, no una prueba de mala fe: no se midió qué cobró cada árbitro.`;
  }
  $("#a-verdict").innerHTML = `<b class="vhead">${head}</b><br>${body}<br><span class="muted">${nm}: ${tm.length} partidos con árbitro conocido, ${fmt1(teamPpg)} puntos por partido en promedio (3 por victoria, 1 por empate).</span>`;
  const label = (c) => (c.sig ? `Sí: ${dir(c)}` : c.p < 0.05 ? "No (probable azar)" : "No");
  table($("#a-team-table"), [{ k: "name", label: "Árbitro", cls: "l" }, { k: "n", label: "Partidos de este equipo" }, { k: "ppg", label: "Puntos por partido con él", f: fmt1 },
    { k: "d", label: "Diferencia respecto a otros árbitros (puntos por partido)", f: (v) => (v > 0 ? "+" : "") + v.toFixed(2) },
    { k: "p", label: "Probabilidad de ver esto solo por azar", f: (v) => (v < 0.001 ? "<0,1 %" : (v * 100).toFixed(1).replace(".", ",") + " %") },
    { k: "sig", label: "¿Evidencia de favoritismo?", f: (v, r) => label(r) }], cells, { sort: "p", dir: 1, limit: 60 });
}

/* ------------------------------------------------------------------ Copa Chile */
function copaFinal(list) {
  const fin = list.filter((m) => /(^|> )Finals?$/i.test(X.stage[m.stage_id]?.name || ""));
  if (!fin.length) return null;
  const T = new Map();
  for (const m of fin) {
    for (const [c, gf] of [[m.home_id, m.home_goals], [m.away_id, m.away_goals]]) T.set(c, (T.get(c) || 0) + gf);
  }
  const [a, b] = [...T.keys()];
  if (!b) return null;
  let w = T.get(a) > T.get(b) ? a : T.get(b) > T.get(a) ? b : null;
  const last = fin[fin.length - 1];
  if (!w && last.pen_home !== "" && last.pen_home != null) w = last.pen_home > last.pen_away ? last.home_id : last.away_id;
  if (!w) return null;
  const l = w === a ? b : a;
  return { w, l, agg: `${T.get(w)}–${T.get(l)}`, pens: last.pen_home !== "" && last.pen_home != null && T.get(a) === T.get(b) };
}

async function viewCopa() {
  await loadExtra();
  const cups = S.matches.filter((m) => m.phase === "cup");
  const ed = new Map();
  for (const m of cups) (ed.get(m.season_id + "|" + m.tournament) || ed.set(m.season_id + "|" + m.tournament, []).get(m.season_id + "|" + m.tournament)).push(m);
  const rows = [], titles = new Map();
  for (const [k, list] of ed) {
    const [season, name] = k.split("|"), r = copaFinal(list);
    rows.push({ season, name, n: list.length, champ: r ? tn(r.w, list[0].year) : "—", runner: r ? tn(r.l, list[0].year) : "—",
      score: r ? r.agg + (r.pens ? " (pen.)" : "") : "", year: list[0].year });
    if (r) titles.set(r.w, (titles.get(r.w) || 0) + 1);
  }
  tiles($("#c-tiles"), [["Partidos de copa", cups.length.toLocaleString("es-CL")], ["Ediciones", ed.size], ["Goles por partido", fmt1(sumBy(cups, (m) => m.home_goals + m.away_goals) / Math.max(1, cups.length))],
    ["Con penales", cups.filter((m) => m.pen_home !== "" && m.pen_home != null).length]]);
  barChart($("#c-chart"), [...titles].sort((a, b) => b[1] - a[1]).slice(0, 12).map(([c, v]) => ({ label: tn(c), v })));
  table($("#c-table"), [{ k: "season", label: "Edición", cls: "l" }, { k: "name", label: "Torneo", cls: "l" }, { k: "champ", label: "Campeón", cls: "l" },
    { k: "score", label: "Final" }, { k: "runner", label: "Finalista", cls: "l" }, { k: "n", label: "Partidos" }], rows, { sort: "season", dir: -1 });
}

Object.assign(VIEWS, { jugadores: viewJugadores, arbitros: viewArbitros, copa: viewCopa });
