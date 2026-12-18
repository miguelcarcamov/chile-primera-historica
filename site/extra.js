/* Jugadores, árbitros y Copa Chile. Se carga después de app.js y trae sus tablas la primera vez que se abre cada pestaña. */
"use strict";

const X = { ready: null };
function loadExtra() {
  X.ready ||= Promise.all([loadCSV("goals.csv"), loadCSV("players.csv"), loadCSV("referees.csv"), loadCSV("stages.csv"), loadCSV("stadiums.csv")]).then(([g, p, r, st, sd]) => {
    X.stadium = Object.fromEntries(sd.map((x) => [x.stadium_id, x]));
    X.mById = Object.fromEntries(S.matches.map((m) => [m.match_id, m]));
    X.players = Object.fromEntries(p.map((x) => [x.player_id, x]));
    X.refs = Object.fromEntries(r.map((x) => [x.referee_id, x]));
    X.stage = Object.fromEntries(st.map((x) => [x.stage_id, x]));
    X.goals = g.filter((x) => X.mById[x.match_id]);
  });
  return X.ready;
}

/* ------------------------------------------------------------------ horizontal bars (one series, value at the tip) */
function barChart(el, rows, { fmt = (v) => v.toLocaleString("es-CL"), unit = "", W = 1000 } = {}) {
  if (!rows.length) { el.innerHTML = '<p class="muted">Sin datos para estos filtros.</p>'; return; }
  const rowH = 30, bar = 18, m = { l: W < 700 ? 175 : 190, r: 60, t: 4, b: 4 }, H = m.t + m.b + rows.length * rowH;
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
    const r = A.get(g.player_id) || { id: g.player_id, name: X.players[g.player_id]?.name || g.player_name, n: 0, pen: 0, clubs: new Map(), y0: 9999, y1: 0 };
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
  const compare = (rows, metric) => {
    const byRef = new Map();
    for (const m of rows) (byRef.get(m.referee_id) || byRef.set(m.referee_id, []).get(m.referee_id)).push(m);
    const out = [];
    for (const [id, list] of byRef) {
      if (list.length < 10) continue;
      const rest = rows.filter((m) => m.referee_id !== id);
      // compare within venue so that a referee who mostly whistled home games is not credited with the home advantage
      let dSum = 0, wSum = 0, v = 0;
      for (const side of [true, false]) {
        const a = list.filter((m) => home(m) === side).map(metric), b = rest.filter((m) => home(m) === side).map(metric);
        if (a.length < 3 || b.length < 3) continue;
        const w = a.length, r = welch(a, b), se = r.z ? Math.abs(r.d / r.z) : 0;
        dSum += w * r.d; wSum += w; v += (w * se) ** 2;
      }
      if (!wSum) continue;
      const d = dSum / wSum, se = Math.sqrt(v) / wSum, z = se ? d / se : 0;
      out.push({ id, name: X.refs[id]?.name || id, n: list.length, d, z, p: pTwo(z), avg: sumBy(list, metric) / list.length, ppg: sumBy(list, metric) / list.length });
    }
    const srt = [...out].sort((a, b) => a.p - b.p);                // Benjamini–Hochberg
    let kmax = -1; srt.forEach((c, i) => { if (c.p <= ((i + 1) / srt.length) * 0.05) kmax = i; });
    srt.forEach((c, i) => (c.sig = i <= kmax));
    return { cells: out, sorted: srt };
  };
  const { cells, sorted } = compare(tm, adj);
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

  /* ---- penales convertidos a favor menos en contra (solo partidos con goleadores en la base) */
  const covered = new Set(X.goals.map((g) => X.mById[g.match_id].season_id + "|" + X.mById[g.match_id].tournament));
  const hasGoals = new Set(X.goals.map((g) => g.match_id));
  const cov = tm.filter((m) => hasGoals.has(m.match_id) || (m.home_goals + m.away_goals === 0 && covered.has(m.season_id + "|" + m.tournament)));
  const net = (m) => { const p = pens.get(m.match_id) || { h: 0, a: 0 }; return home(m) ? p.h - p.a : p.a - p.h; };
  const pf = (m) => { const p = pens.get(m.match_id) || { h: 0, a: 0 }; return home(m) ? p.h : p.a; };
  const pc = compare(cov, net), pAll = sumBy(cov, pf), pAg = sumBy(cov, (m) => pf(m) - net(m));
  const preal = pc.sorted.filter((c) => c.sig), pnom = pc.cells.filter((c) => c.p < 0.05).length;
  $("#a-pen-verdict").innerHTML = pc.cells.length
    ? `<b class="vhead">${preal.length ? `Hay ${preal.length} árbitro${preal.length > 1 ? "s" : ""} con un saldo de penales de ${nm} fuera de lo esperable` : `No hay evidencia de que algún árbitro le dé más o menos penales a ${nm}`}</b><br>` +
      `En ${cov.length} partidos con goles detallados, ${nm} convirtió <b>${pAll}</b> penales a favor y recibió <b>${pAg}</b> en contra (${(pAll / cov.length).toFixed(2)} y ${(pAg / cov.length).toFixed(2)} por partido). ` +
      `De ${pc.cells.length} árbitros comparados, ${pnom} salen con p&lt;0,05 (el azar daría ≈${(pc.cells.length * 0.05).toFixed(1)}); tras la corrección quedan ${preal.length}. ` +
      `<span class="muted">Un saldo favorable en total no prueba favoritismo: un equipo que ataca más provoca más penales. Por eso el test compara a cada árbitro con los demás árbitros <i>del mismo equipo</i>. Ojo: son penales <b>convertidos</b>, no cobrados. Un penal fallado o atajado no queda registrado, así que esto subestima los cobrados y supone que el equipo convierte más o menos igual con todos los árbitros.</span>`
    : `Con goles detallados no hay árbitros con ≥10 partidos de ${nm} en el rango elegido.`;
  table($("#a-pen-table"), [{ k: "name", label: "Árbitro", cls: "l" }, { k: "n", label: "Partidos de este equipo" },
    { k: "avg", label: "Saldo de penales conv. por partido con él (a favor − en contra)", f: (v) => (v > 0 ? "+" : "") + v.toFixed(2) },
    { k: "d", label: "Diferencia respecto a otros árbitros", f: (v) => (v > 0 ? "+" : "") + v.toFixed(2) },
    { k: "p", label: "Probabilidad de ver esto solo por azar", f: (v) => (v < 0.001 ? "<0,1 %" : (v * 100).toFixed(1).replace(".", ",") + " %") },
    { k: "sig", label: "¿Evidencia?", f: (v, r) => (r.sig ? `Sí: ${r.d > 0 ? "más a favor" : "más en contra"}` : r.p < 0.05 ? "No (probable azar)" : "No") }], pc.cells, { sort: "p", dir: 1, limit: 60 });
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

/* ------------------------------------------------------------------ Inicio */
function stackedColumns(el, cols, colors, names, W = 1000) {
  const H = 300, m = { l: 40, r: 10, t: 8, b: 26 }, n = cols.length, band = (W - m.l - m.r) / n, bw = Math.min(band - 6, 64);
  const Y = (v) => m.t + (H - m.t - m.b) * (1 - v);
  const grid = [0, .25, .5, .75, 1].map((v) => `<line x1="${m.l}" x2="${W - m.r}" y1="${Y(v)}" y2="${Y(v)}"/><text x="${m.l - 6}" y="${Y(v) + 4}" text-anchor="end">${Math.round(v * 100)}%</text>`).join("");
  const bars = cols.map((c, i) => {
    let acc = 0; const x = m.l + i * band + (band - bw) / 2;
    const segs = c.parts.map((v, k) => {
      const y1 = Y(acc + v), h = Y(acc) - y1; acc += v;
      const lab = k !== 1 && v > 0.12 ? `<text x="${x + bw / 2}" y="${y1 + h / 2 + 4}" text-anchor="middle" class="seglab">${Math.round(v * 100)}</text>` : "";
      return `<rect class="seg" x="${x}" y="${y1 + 1}" width="${bw}" height="${Math.max(h - 2, 0)}" rx="${k === 2 ? 4 : 0}" fill="${colors[k]}"/>${lab}`;
    }).join("");
    return `<g class="col" data-i="${i}">${segs}<rect class="hit" x="${m.l + i * band}" y="${m.t}" width="${band}" height="${H - m.t - m.b}"/><text x="${x + bw / 2}" y="${H - 8}" text-anchor="middle" class="xl">${esc(c.label)}</text></g>`;
  }).join("");
  el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Barras apiladas al 100 %"><g class="grid axis">${grid}</g><g class="axis">${bars}</g></svg><div class="tip" hidden></div>`;
  const tip = el.querySelector(".tip");
  el.querySelectorAll(".col").forEach((g) => {
    const show = (ev) => { const c = cols[+g.dataset.i], b = el.querySelector("svg").getBoundingClientRect();
      tip.hidden = false; tip.innerHTML = `<b>${esc(c.label)}</b> · ${c.n} partidos<br>` + c.parts.map((v, k) => `<span style="color:${colors[k]}">●</span> ${names[k]} <b>${(v * 100).toFixed(1)}%</b>`).join("<br>");
      tip.style.left = Math.min((ev.clientX - b.left) + 12, b.width - tip.offsetWidth - 4) + "px"; tip.style.top = "20px"; };
    g.onpointermove = show; g.onpointerleave = () => (tip.hidden = true);
  });
}

function heatmap(el, rowLabels, colLabels, M, { fmt = (v) => v.toFixed(2), lo = 0, hi = 2.5 } = {}) {
  const W = 1000, m = { l: 150, t: 26, r: 6 }, cw = (W - m.l - m.r) / colLabels.length, ch = 26, H = m.t + rowLabels.length * ch + 4;
  const ramp = ["#cce3fd", "#84b9f3", "#338ced", "#1b64be", "#0e3d7e"], hex = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
  const col = (v) => { const t = Math.min(1, Math.max(0, (v - lo) / (hi - lo))) * (ramp.length - 1), i = Math.min(Math.floor(t), ramp.length - 2), f = t - i;
    const a = hex(ramp[i]), b = hex(ramp[i + 1]); return `rgb(${a.map((x, k) => Math.round(x + (b[k] - x) * f)).join(",")})`; };
  const cells = M.map((row, r) => row.map((v, c) => v == null
    ? `<rect x="${m.l + c * cw + 1}" y="${m.t + r * ch + 1}" width="${cw - 2}" height="${ch - 2}" rx="3" fill="var(--grid)"/>`
    : `<g class="cell" data-r="${r}" data-c="${c}" tabindex="0"><rect x="${m.l + c * cw + 1}" y="${m.t + r * ch + 1}" width="${cw - 2}" height="${ch - 2}" rx="3" fill="${col(v.v)}"/>
       <text x="${m.l + c * cw + cw / 2}" y="${m.t + r * ch + ch / 2 + 4}" text-anchor="middle" font-size="11.5" fill="${(v.v - lo) / (hi - lo) > .45 ? "#fff" : "#191919"}">${fmt(v.v)}</text></g>`).join("")).join("");
  const heads = colLabels.map((c, i) => `<text x="${m.l + i * cw + cw / 2}" y="${m.t - 9}" text-anchor="middle" class="xl">${esc(c)}</text>`).join("");
  const rows = rowLabels.map((r, i) => `<text x="${m.l - 8}" y="${m.t + i * ch + ch / 2 + 4}" text-anchor="end" class="lbl">${esc(r)}</text>`).join("");
  el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Mapa de calor"><g class="axis">${heads}</g>${rows}${cells}</svg><div class="tip" hidden></div>`;
  const tip = el.querySelector(".tip");
  el.querySelectorAll(".cell").forEach((g) => { const show = (ev) => { const v = M[+g.dataset.r][+g.dataset.c], b = el.querySelector("svg").getBoundingClientRect();
    tip.hidden = false; tip.innerHTML = `<b>${esc(rowLabels[+g.dataset.r])}</b> · ${esc(colLabels[+g.dataset.c])}<br>${fmt(v.v)} pts/PJ · ${v.n} partidos`;
    tip.style.left = Math.min((ev.clientX || b.left + 60) - b.left + 12, b.width - tip.offsetWidth - 4) + "px"; tip.style.top = ((+g.dataset.r + 1) * ch * b.width) / W + "px"; };
    g.onpointermove = show; g.onfocus = show; g.onpointerleave = g.onblur = () => (tip.hidden = true); });
}

async function viewInicio() {
  await loadExtra();
  const lg = S.matches.filter((m) => m.phase === "league");
  const decade = (y) => Math.floor(y / 10) * 10;
  // hero
  const seasons = new Set(lg.map((m) => m.season_id)).size, goals = sumBy(lg, (m) => m.home_goals + m.away_goals);
  const named = X.goals.filter((g) => g.player_id).length;
  $("#i-hero").innerHTML = [[S.matches.length.toLocaleString("es-CL"), "partidos en la base"], [seasons, "temporadas desde 1933"], [goals.toLocaleString("es-CL"), "goles en liga"],
    [(S.clubs.length).toString(), "clubes (liga y copa)"], [named.toLocaleString("es-CL"), "goles con autor"]].map(([v, k]) => `<div class="tile"><div class="v">${v}</div><div class="k">${k}</div></div>`).join("");
  // results by decade
  const D = new Map();
  for (const m of lg.filter((m) => m.venue_known)) { const d = decade(m.year), r = D.get(d) || { n: 0, h: 0, e: 0, a: 0 }; r.n++;
    if (m.home_goals > m.away_goals) r.h++; else if (m.home_goals === m.away_goals) r.e++; else r.a++; D.set(d, r); }
  const dec = [...D].sort((a, b) => a[0] - b[0]).filter(([, r]) => r.n >= 100);
  stackedColumns($("#i-results"), dec.map(([d, r]) => ({ label: `${d}s`, n: r.n, parts: [r.h / r.n, r.e / r.n, r.a / r.n] })),
    ["var(--series-1)", "var(--draw)", "var(--series-2)"], ["Gana local", "Empate", "Gana visita"], 560);
  // goals per match by season
  const G = new Map();
  for (const m of lg) { const r = G.get(m.season_label) || { y: m.year, n: 0, g: 0 }; r.n++; r.g += m.home_goals + m.away_goals; G.set(m.season_label, r); }
  const gs = [...G].sort((a, b) => a[1].y - b[1].y || String(a[0]).localeCompare(String(b[0])));
  lineChart($("#i-goals"), gs.map(([k, r]) => ({ x: k, y: r.g / r.n, tip: `${(r.g / r.n).toFixed(2)} goles por partido · ${r.n} partidos` })), { yMin: 0, W: 560, H: 300 });
  // heatmap: ppg by decade for the clubs with most league matches
  const cnt = new Map(); for (const m of lg) for (const c of [m.home_id, m.away_id]) cnt.set(c, (cnt.get(c) || 0) + 1);
  const top = [...cnt].sort((a, b) => b[1] - a[1]).slice(0, 14).map(([c]) => c), decs = [...new Set(lg.map((m) => decade(m.year)))].sort();
  const P = {};
  for (const m of lg) for (const [c, gf, gc] of [[m.home_id, m.home_goals, m.away_goals], [m.away_id, m.away_goals, m.home_goals]]) {
    if (!top.includes(c)) continue; const k = c + "|" + decade(m.year), r = P[k] || (P[k] = { pts: 0, n: 0 }); r.n++; r.pts += gf > gc ? 3 : gf === gc ? 1 : 0; }
  heatmap($("#i-heat"), top.map((c) => tn(c)), decs.map((d) => `${d}s`), top.map((c) => decs.map((d) => { const r = P[c + "|" + d]; return r && r.n >= 30 ? { v: r.pts / r.n, n: r.n } : null; })), { lo: 0.6, hi: 2.4 });
  // facts
  const by = (f) => lg.reduce((b, m) => (f(m) > f(b) ? m : b), lg[0]);
  const desc = (m) => `${tn(m.home_id, m.year)} ${m.home_goals}–${m.away_goals} ${tn(m.away_id, m.year)} <span class="muted">(${m.season_label})</span>`;
  const bigW = by((m) => Math.abs(m.home_goals - m.away_goals)), rec = lg.filter((m) => m.year >= 1990);
  const bigG = rec.reduce((b, m) => (Math.abs(m.home_goals - m.away_goals) > Math.abs(b.home_goals - b.away_goals) ? m : b), rec[0]);
  const gsr = gs.filter(([, r]) => r.n > 100), hi = gsr.reduce((a, b) => (b[1].g / b[1].n > a[1].g / a[1].n ? b : a)), lo = gsr.reduce((a, b) => (b[1].g / b[1].n < a[1].g / a[1].n ? b : a));
  const draws = lg.filter((m) => m.home_goals === 0 && m.away_goals === 0).length;
  const hv = lg.filter((m) => m.venue_known), hw = hv.filter((m) => m.home_goals > m.away_goals).length / hv.length;
  $("#i-facts").innerHTML = [["Mayor goleada", desc(bigW)], ["Mayor goleada desde 1990", desc(bigG)], ["Temporada más goleadora", `${hi[0]}: ${(hi[1].g / hi[1].n).toFixed(2)} goles por partido`],
    ["Temporada menos goleadora", `${lo[0]}: ${(lo[1].g / lo[1].n).toFixed(2)} goles por partido`], ["Empates sin goles", `${draws.toLocaleString("es-CL")} (${pct(draws / lg.length)} de los partidos)`],
    ["Ventaja de local", `El local gana ${pct(hw)} de los partidos con localía conocida`]].map(([k, v]) => `<div class="fact"><span class="muted">${k}</span><b>${v}</b></div>`).join("");
  // attendance
  const la = lg.filter(hasAtt), pa = seasonAvg(la).filter((p) => +p.tip.match(/(\d+) partidos/)[1] >= 50);
  lineChart($("#i-att"), pa, { yMin: 0, yFmt: nf, W: 560, H: 300 });
  $("#i-attmax").innerHTML = [...la].sort((a, b) => b.attendance - a.attendance).slice(0, 6).map((m) =>
    `<div class="fact"><span class="muted">${nf(m.attendance)} personas · ${m.season_label}</span><b>${matchLine(m)}</b></div>`).join("");
  // scorers + clubs
  const sc = new Map();
  for (const g of X.goals) if (g.player_id && !g.own_goal && X.mById[g.match_id].phase === "league") sc.set(g.player_id, (sc.get(g.player_id) || 0) + 1);
  barChart($("#i-scorers"), [...sc].sort((a, b) => b[1] - a[1]).slice(0, 10).map(([id, v]) => ({ label: X.players[id]?.name || id, v })), { W: 560 });
  barChart($("#i-clubs"), [...cnt].sort((a, b) => b[1] - a[1]).slice(0, 10).map(([c, v]) => ({ label: tn(c), v })), { W: 560 });
}


/* ------------------------------------------------------------------ Asistencia */
const hasAtt = (m) => typeof m.attendance === "number" && m.attendance > 0;
const nf = (v) => Math.round(v).toLocaleString("es-CL");
const mean = (xs) => (xs.length ? sumBy(xs, (x) => x) / xs.length : NaN);
function seasonAvg(ms, total = false) {
  const G = new Map();
  for (const m of ms) { const r = G.get(m.season_label) || { y: m.year, v: [] }; r.v.push(m.attendance); G.set(m.season_label, r); }
  return [...G].filter(([, r]) => r.v.length >= 5).sort((a, b) => a[1].y - b[1].y || String(a[0]).localeCompare(String(b[0])))
    .map(([k, r]) => ({ x: k, y: total ? sumBy(r.v, (x) => x) : mean(r.v), tip: `${nf(mean(r.v))} por partido · ${nf(sumBy(r.v, (x) => x))} acumulado · ${r.v.length} partidos con cifra` }));
}
const matchLine = (m) => `${tn(m.home_id, m.year)} ${m.home_goals}–${m.away_goals} ${tn(m.away_id, m.year)}`;

async function viewAsistencia() {
  await loadExtra();
  const sel = $("#as-team"), ss = $("#as-season");
  if (!sel.options.length) {
    sel.innerHTML = '<option value="">Todos los clubes</option>' + $("#e-team").innerHTML;
    sel.onchange = ss.onchange = $("#as-comp").onchange = $("#as-metric").onchange = render;
  }
  const team = sel.value, all = filteredComp($("#as-comp").value), withAtt = all.filter(hasAtt);
  // season selector: seasons that have figures, newest first; default = the latest season with a decent sample
  const cnt = new Map(); for (const m of withAtt) cnt.set(m.season_label, (cnt.get(m.season_label) || 0) + 1);
  const seasons = [...new Set(withAtt.map((m) => m.season_label))].sort((a, b) => String(b).localeCompare(String(a)));
  const prev = ss.value;
  ss.innerHTML = '<option value="">Todas las temporadas</option>' + seasons.map((x) => `<option value="${esc(x)}">Temporada ${esc(x)}</option>`).join("");
  ss.value = prev === "__init" || !ss.dataset.init ? (seasons.find((x) => cnt.get(x) >= 50) || "") : (seasons.includes(prev) ? prev : "");
  ss.dataset.init = "1";
  const season = ss.value, inSeason = (m) => !season || m.season_label === season;
  const closed = all.filter((m) => m.attendance === 0 && inSeason(m)).length;
  const involved = (m) => !team || m.home_id === team || m.away_id === team;
  const scope = withAtt.filter((m) => involved(m) && inSeason(m));
  const home = team ? scope.filter((m) => m.home_id === team) : scope, away = team ? scope.filter((m) => m.away_id === team) : [];
  const covered = all.filter((m) => involved(m) && inSeason(m));
  const when = season ? `temporada ${season}` : "todas las temporadas";
  const total = $("#as-metric").value === "total";
  tiles($("#as-tiles"), [["Partidos con cifra", scope.length.toLocaleString("es-CL")], ["Cobertura", pct(scope.length / Math.max(1, covered.length))],
    ["Público acumulado" + (team ? " (local y visita)" : ""), nf(sumBy(scope, (m) => m.attendance))],
    [team ? "Promedio como local" : "Promedio por partido", home.length ? nf(mean(home.map((m) => m.attendance))) : "–"],
    team ? ["Promedio de visita", away.length ? nf(mean(away.map((m) => m.attendance))) : "–"] : ["Mayor público", scope.length ? nf(Math.max(...scope.map((m) => m.attendance))) : "–"],
    ["A puertas cerradas", closed]]);

  // per-club table + bars. No team: every club as host (the "who fills their stadium" view). One team: crowd by opponent.
  const byClub = new Map();
  const key = team ? (m) => (m.home_id === team ? m.away_id : m.home_id) : (m) => m.home_id;
  for (const m of scope) { const k = key(m), r = byClub.get(k) || { v: [], hosts: 0 }; r.v.push(m.attendance); byClub.set(k, r); }
  const minN = season ? 1 : team ? 3 : 10;
  const rows = [...byClub].filter(([, r]) => r.v.length >= minN).map(([c, r]) => ({ c, club: tn(c), n: r.v.length, avg: mean(r.v), max: Math.max(...r.v), total: sumBy(r.v, (x) => x) }));
  $("#as-h1").textContent = (total ? "Público acumulado" : "Público promedio") + (team ? ` de ${tn(team)} según el rival` : " como local");
  $("#as-s1").textContent = `${when} · «Con cifra» = partidos con público registrado${team ? " · local o visita" : ""}${minN > 1 ? ` · clubes con al menos ${minN} partidos con cifra` : ""}`;
  $("#as-h2").textContent = team ? "Detalle por rival" : "Detalle por club (como local)";
  const mk = total ? "total" : "avg";
  barChart($("#as-bars"), [...rows].sort((a, b) => b[mk] - a[mk]).slice(0, 20).map((r) => ({ label: r.club, v: r[mk],
    tip: `${r.n} partidos · promedio ${nf(r.avg)} · acumulado ${nf(r.total)} · máximo ${nf(r.max)}` })), { fmt: nf, W: 560 });
  table($("#as-clubs"), [{ k: "club", label: team ? "Rival" : "Club", cls: "l" }, { k: "n", label: "Con cifra" }, { k: "avg", label: "Promedio", html: (r) => nf(r.avg) },
    { k: "max", label: "Máximo", html: (r) => nf(r.max) }, { k: "total", label: "Total", html: (r) => nf(r.total) }], rows, { sort: mk, dir: -1 });

  const lineMs = withAtt.filter((m) => !team || m.home_id === team);
  const pts = seasonAvg(lineMs, total);
  $("#as-h3").textContent = total ? "Público acumulado por temporada (con cifra)" : "Público promedio por temporada";
  $("#as-s2").textContent = team ? `Partidos de ${tn(team)} como local, temporadas con al menos 5 con cifra.` : "Todos los partidos con cifra, temporadas con al menos 5.";
  if (pts.length) lineChart($("#as-line"), pts, { yMin: 0, yFmt: nf }); else $("#as-line").innerHTML = '<p class="muted">Sin temporadas con cifras suficientes.</p>';

  table($("#as-top"), [{ k: "season_id", label: "Temporada", cls: "l" }, { k: "line", label: "Partido", cls: "l", html: (r) => `<span title="${esc(r.tip)}">${esc(r.line)}</span>` }, { k: "attendance", label: "Público", html: (r) => nf(r.attendance) }],
    [...scope].sort((a, b) => b.attendance - a.attendance).slice(0, 15).map((m) => ({ season_id: m.season_label, line: matchLine(m), attendance: m.attendance, tip: X.stadium[m.stadium_id]?.name || "" })), { sort: "attendance", dir: -1 });
  const st = new Map();
  for (const m of scope) if (m.stadium_id) { const r = st.get(m.stadium_id) || []; r.push(m.attendance); st.set(m.stadium_id, r); }
  table($("#as-stad"), [{ k: "name", label: "Estadio", cls: "l" }, { k: "n", label: "Con cifra" }, { k: "avg", label: "Promedio", html: (r) => nf(r.avg) }, { k: "max", label: "Máximo", html: (r) => nf(r.max) }],
    [...st].filter(([, v]) => v.length >= (season || team ? 1 : 20)).map(([id, v]) => ({ name: (X.stadium[id]?.name || id).replace(/^Estadio /, ""), n: v.length, avg: mean(v), max: Math.max(...v) })), { sort: "avg", dir: -1 });
  const D = new Map();
  for (const m of all.filter(involved)) { const d = Math.floor(m.year / 10) * 10, r = D.get(d) || { n: 0, c: 0 }; r.n++; if (hasAtt(m) || m.attendance === 0) r.c++; D.set(d, r); }
  table($("#as-cov"), [{ k: "d", label: "Década", cls: "l" }, { k: "n", label: "Partidos" }, { k: "c", label: "Con cifra" }, { k: "p", label: "Cobertura", html: (r) => pct(r.p) }],
    [...D].sort((a, b) => a[0] - b[0]).map(([d, r]) => ({ d: `${d}s`, n: r.n, c: r.c, p: r.c / r.n })), { sort: "d", dir: 1 });
}


/* ------------------------------------------------------------------ Partidos: árbitros en un duelo (Equipo vs Rival) */
function rng(seed) { let x = seed >>> 0 || 1; return () => ((x = (Math.imul(x, 1664525) + 1013904223) >>> 0) / 4294967296); }   // deterministic: same page, same p-values
async function matchupReferees() {
  const box = $("#p-ref"), A = $("#p-team").value, B = $("#p-opp").value;
  if (!A || !B || A === B) { box.hidden = true; $("#p-ref-hint").hidden = false; return; }
  await loadExtra();
  box.hidden = false; $("#p-ref-hint").hidden = true;
  const wp = filters().wp, all = filtered().filter((m) => (m.home_id === A && m.away_id === B) || (m.home_id === B && m.away_id === A));
  const ms = all.filter((m) => m.referee_id);
  const ptsA = (m) => { const gf = m.home_id === A ? m.home_goals : m.away_goals, gc = m.home_id === A ? m.away_goals : m.home_goals; return gf > gc ? wp : gf === gc ? 1 : 0; };
  const nA = esc(tn(A)), nB = esc(tn(B));
  $("#p-ref-h").textContent = `Árbitros en ${tn(A)} vs ${tn(B)}`;
  $("#p-ref-s").textContent = `${ms.length} de ${all.length} partidos del duelo tienen árbitro registrado.`;
  const pen = new Map();                                      // match_id -> converted penalties for A / for B
  for (const g of X.goals) if (g.penalty && !g.own_goal && X.mById[g.match_id]) { const r = pen.get(g.match_id) || { a: 0, b: 0 }; r[g.club_id === A ? "a" : "b"]++; pen.set(g.match_id, r); }
  const penNet = (m) => { const r = pen.get(m.match_id); return r ? r.a - r.b : 0; };
  const rand = rng(12345), draw = (pool, k) => { let s = 0; const idx = pool.slice(); for (let i = 0; i < k; i++) { const j = i + Math.floor(rand() * (idx.length - i)); [idx[i], idx[j]] = [idx[j], idx[i]]; s += idx[i]; } return s; };
  // permutation test of "this referee's matches vs. random matches of the duel with the same home/away mix" for any per-match metric
  const permTest = (list, metric, pool) => {
    const hp = pool.filter((m) => m.home_id === A).map(metric), ap = pool.filter((m) => m.home_id !== A).map(metric);
    const kh = list.filter((m) => m.home_id === A).length, ka = list.length - kh, obs = sumBy(list, metric);
    const expected = (kh ? (kh * sumBy(hp, (v) => v)) / hp.length : 0) + (ka ? (ka * sumBy(ap, (v) => v)) / ap.length : 0);
    let ge = 0; const N = 10000;
    for (let i = 0; i < N; i++) { const t = draw(hp, kh) + draw(ap, ka); if (Math.abs(t - expected) >= Math.abs(obs - expected) - 1e-9) ge++; }
    return { obs, diff: (obs - expected) / list.length, p: (ge + 1) / (N + 1) };
  };
  const bh = (rs, key, flag) => { const o = [...rs].sort((a, b) => a[key] - b[key]); let k = -1; o.forEach((c, i) => { if (c[key] <= ((i + 1) / o.length) * 0.05) k = i; }); o.forEach((c, i) => (c[flag] = i <= k)); };
  const by = new Map(); for (const m of ms) (by.get(m.referee_id) || by.set(m.referee_id, []).get(m.referee_id)).push(m);
  const rows = [];
  for (const [id, list] of by) {
    if (list.length < 3) continue;
    const T = permTest(list, ptsA, ms), P = permTest(list, penNet, ms);
    const w = list.filter((m) => ptsA(m) === wp).length, d = list.filter((m) => m.home_goals === m.away_goals).length;
    rows.push({ id, name: X.refs[id]?.name || id, n: list.length, w, d, l: list.length - w - d, ppgA: T.obs / list.length, diff: T.diff, p: T.p,
      penA: sumBy(list, (m) => pen.get(m.match_id)?.a || 0), penB: sumBy(list, (m) => pen.get(m.match_id)?.b || 0), pdiff: P.diff, pp: P.p, last: Math.max(...list.map((m) => m.year)) });
  }
  bh(rows, "p", "sig"); bh(rows, "pp", "psig");
  const srt = [...rows].sort((a, b) => a.p - b.p);
  const sig = srt.filter((c) => c.sig), nom = rows.filter((c) => c.p < 0.05);
  const v = $("#p-ref-verdict");
  if (!rows.length) v.innerHTML = `<b>Sin datos suficientes.</b> Ningún árbitro dirigió este duelo al menos 3 veces en el rango elegido (${ms.length} partidos con árbitro).`;
  else if (!sig.length) v.innerHTML = `<b>No hay evidencia de que algún árbitro favorezca a ${nA} o a ${nB} en este duelo.</b> Se miraron ${rows.length} árbitros con 3 o más partidos. ` +
    (nom.length ? `${nom.length} muestran una diferencia llamativa por sí sola (${nom.map((c) => esc(c.name)).join(", ")}), pero con tantos árbitros probados algunos así salen por puro azar y ninguno resiste la corrección.` : "Ninguno se aparta de lo que daría el azar.");
  else v.innerHTML = `<b>Hay ${sig.length} árbitro${sig.length > 1 ? "s" : ""} cuya diferencia resiste la corrección por comparaciones múltiples:</b> ` + sig.map((c) => `${esc(c.name)} (${c.diff > 0 ? "a favor de " + nA : "a favor de " + nB}, ${c.n} partidos)`).join("; ") + ". Sigue siendo una muestra pequeña: es una pista, no una prueba de mala fe.";
  const psig = rows.filter((c) => c.psig), pnom = rows.filter((c) => c.pp < 0.05), totPen = sumBy(rows, (r) => r.penA + r.penB);
  v.innerHTML += `<br><b>Penales convertidos:</b> ` + (!totPen ? "no hay penales convertidos registrados en estos partidos."
    : psig.length ? `${psig.map((c) => esc(c.name)).join(", ")} ${psig.length > 1 ? "se apartan" : "se aparta"} del azar incluso tras la corrección.`
    : `no hay evidencia de sesgo${pnom.length ? ` (${pnom.map((c) => esc(c.name)).join(", ")} llamaron la atención solos, pero no resisten la corrección)` : ""}. Solo se registran los penales convertidos, no los fallados ni los no cobrados, y suelen ser 0 o 1 por partido, así que el poder es aún menor que con los puntos.`);
  const sign = (r) => (r.diff > 0 ? `+${r.diff.toFixed(2)}` : r.diff.toFixed(2));
  table($("#p-ref-t"), [{ k: "name", label: "Árbitro", cls: "l" }, { k: "n", label: "Partidos" },
    { k: "w", label: `Gana ${tn(A)}` }, { k: "d", label: "Empates" }, { k: "l", label: `Gana ${tn(B)}` },
    { k: "ppgA", label: `Pts/PJ ${tn(A)}`, f: fmt1 }, { k: "diff", label: "Diferencia vs. azar", html: (r) => `<span class="${r.diff > 0 ? "pos" : r.diff < 0 ? "neg" : ""}">${sign(r)}</span>` },
    { k: "p", label: "p", f: (x) => (x < 0.001 ? "<0,001" : x.toFixed(3).replace(".", ",")) },
    { k: "sig", label: "Resiste corrección", cls: "l", html: (r) => (r.sig ? "sí" : "no") },
    { k: "penA", label: `Penales conv. ${tn(A)}` }, { k: "penB", label: `Penales conv. ${tn(B)}` },
    { k: "pp", label: "p penales", f: (x) => (x < 0.001 ? "<0,001" : x.toFixed(3).replace(".", ",")) },
    { k: "psig", label: "Resiste (penales)", cls: "l", html: (r) => (r.psig ? "sí" : "no") }], rows, { sort: "p", dir: 1 });
}
const basePartidos = VIEWS.partidos;
VIEWS.partidos = () => { basePartidos(); matchupReferees(); };


/* ------------------------------------------------------------------ Localía y público, goles por minuto, competitividad */
function wilson(k, n, z = 1.96) {
  if (!n) return { p: NaN, lo: NaN, hi: NaN };
  const p = k / n, d = 1 + (z * z) / n, c = (p + (z * z) / (2 * n)) / d, h = (z * Math.sqrt((p * (1 - p)) / n + (z * z) / (4 * n * n))) / d;
  return { p, lo: c - h, hi: c + h };
}
const zProp = (k1, n1, k2, n2) => { const p = (k1 + k2) / (n1 + n2), se = Math.sqrt(p * (1 - p) * (1 / n1 + 1 / n2)); return se ? (k1 / n1 - k2 / n2) / se : 0; };

// points with 95% interval, one per category (vertical)
function dotCI(el, rows, { W = 560, H = 280, fmt = pct } = {}) {
  rows = rows.filter((r) => r.n > 0);
  if (!rows.length) { el.innerHTML = '<p class="muted">Sin datos para estos filtros.</p>'; return; }
  const m = { l: 46, r: 12, t: 12, b: 46 };
  let lo = Math.min(...rows.map((r) => r.lo)), hi = Math.max(...rows.map((r) => r.hi));
  lo = Math.max(0, Math.floor(lo * 20) / 20 - 0.05); hi = Math.min(1, Math.ceil(hi * 20) / 20 + 0.02);
  const sy = (v) => m.t + (H - m.t - m.b) * (1 - (v - lo) / (hi - lo)), band = (W - m.l - m.r) / rows.length;
  const ticks = []; for (let v = Math.ceil(lo * 10) / 10; v <= hi + 1e-9; v += 0.1) ticks.push(v);
  el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Proporciones con intervalo de confianza"><g class="axis">${ticks.map((v) =>
    `<line x1="${m.l}" x2="${W - m.r}" y1="${sy(v)}" y2="${sy(v)}" class="grid"/><text x="${m.l - 6}" y="${sy(v) + 4}" text-anchor="end">${fmt(v)}</text>`).join("")}</g>${rows.map((r, i) => {
    const x = m.l + band * (i + 0.5);
    return `<g tabindex="0"><title>${esc(r.label)}: ${fmt(r.p)} (IC 95%: ${fmt(r.lo)}–${fmt(r.hi)}) · ${r.n} partidos</title>
      <line x1="${x}" x2="${x}" y1="${sy(r.lo)}" y2="${sy(r.hi)}" stroke="var(--series-1)" stroke-width="2"/>
      <line x1="${x - 6}" x2="${x + 6}" y1="${sy(r.lo)}" y2="${sy(r.lo)}" stroke="var(--series-1)" stroke-width="2"/><line x1="${x - 6}" x2="${x + 6}" y1="${sy(r.hi)}" y2="${sy(r.hi)}" stroke="var(--series-1)" stroke-width="2"/>
      <circle cx="${x}" cy="${sy(r.p)}" r="6" fill="var(--series-1)" stroke="var(--surface, #fff)" stroke-width="2"/>
      <text x="${x + 11}" y="${sy(r.p) + 4}" class="val">${fmt(r.p)}</text>
      <text x="${x}" y="${H - 26}" text-anchor="middle" class="lbl">${esc(r.label)}</text><text x="${x}" y="${H - 11}" text-anchor="middle" class="muted" font-size="11">n = ${r.n}</text></g>`;
  }).join("")}</svg>`;
}

// vertical columns (share per bin) with an optional baseline dot per column
function columnChart(el, cols, { W = 1000, H = 300, base = true } = {}) {
  const m = { l: 44, r: 10, t: 14, b: 40 }, band = (W - m.l - m.r) / cols.length, bw = Math.min(band - 8, 70);
  const max = Math.max(...cols.map((c) => Math.max(c.v, c.base || 0))) * 1.12 || 1, sy = (v) => m.t + (H - m.t - m.b) * (1 - v / max);
  const step = max > 0.2 ? 0.05 : 0.02, ticks = []; for (let v = 0; v <= max; v += step) ticks.push(v);
  el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Distribución de goles por tramo del partido"><g class="axis">${ticks.map((v) =>
    `<line x1="${m.l}" x2="${W - m.r}" y1="${sy(v)}" y2="${sy(v)}" class="grid"/><text x="${m.l - 6}" y="${sy(v) + 4}" text-anchor="end">${pct(v).replace(".0", "")}</text>`).join("")}</g>${cols.map((c, i) => {
    const x = m.l + band * (i + 0.5);
    return `<g tabindex="0"><title>${esc(c.label)}: ${pct(c.v)} (${c.k} goles)${base && c.base != null ? ` · liga: ${pct(c.base)}` : ""}</title>
      <rect x="${x - bw / 2}" y="${sy(c.v)}" width="${bw}" height="${sy(0) - sy(c.v)}" rx="4" fill="var(--series-1)"/>
      <text x="${x}" y="${sy(c.v) - 5}" text-anchor="middle" class="val">${pct(c.v)}</text>
      ${base && c.base != null ? `<circle cx="${x}" cy="${sy(c.base)}" r="5" fill="var(--draw, #8a8f98)" stroke="var(--surface, #fff)" stroke-width="2"/>` : ""}
      <text x="${x}" y="${H - 20}" text-anchor="middle" class="lbl">${esc(c.label)}</text></g>`;
  }).join("")}</svg>`;
}

const AGE_BINS = [["1–15", 0, 15], ["16–30", 15, 30], ["31–45", 30, 45], ["45+", 45, 45.5], ["46–60", 45.5, 60], ["61–75", 60, 75], ["76–90", 75, 90], ["90+", 90, 91]];
function goalBin(g) {                                     // -> bin index, or -1 (extra time / no minute)
  const txt = String(g.minute ?? ""), mi = g.minute_int;
  if (mi == null || mi === "") return -1;
  if (txt.includes("+")) return mi <= 45 ? 3 : mi <= 90 ? 7 : -1;
  if (mi < 1 || mi > 90) return -1;
  return mi <= 15 ? 0 : mi <= 30 ? 1 : mi <= 45 ? 2 : mi <= 60 ? 4 : mi <= 75 ? 5 : 6;
}

async function viewLocaliaExtra() {
  await loadExtra();
  const lg = S.matches.filter((m) => m.phase === "league" && m.venue_known);
  const f = filters(), grp = (list, label) => { const k = list.filter((m) => m.home_goals > m.away_goals).length; return { label, n: list.length, k, ...wilson(k, list.length) }; };
  // 1. closed doors vs neighbouring seasons
  const closed = lg.filter((m) => m.attendance === 0), open = (ys) => lg.filter((m) => ys.includes(m.year) && hasAtt(m));
  const before = open([2018, 2019]), after = open([2022, 2023]), g1 = grp(before, "Con público 2018–19"), g2 = grp(closed, "A puertas cerradas"), g3 = grp(after, "Con público 2022–23");
  dotCI($("#l-closed"), [g1, g2, g3]);
  const z = zProp(g2.k, g2.n, g1.k + g3.k, g1.n + g3.n), pz = pTwo(z), ref = grp([...before, ...after], "");
  $("#l-closed-note").innerHTML = g2.n ? `Local gana ${pct(g2.p)} sin público contra ${pct(ref.p)} con público en las temporadas vecinas (diferencia de ${((g2.p - ref.p) * 100).toFixed(1).replace(".", ",")} puntos, p = ${pz.toFixed(2).replace(".", ",")}). ` +
    (pz < 0.05 ? "Es una diferencia poco compatible con el azar." : "Es una diferencia que el azar explica fácilmente: con estos datos no se puede decir que el público cambie quién gana.") : "No hay partidos a puertas cerradas en la base para estos filtros.";
  // 2. home win by attendance band (+ without the big three)
  const bigs = new Set(["colo-colo", "club-universidad-de-chile", "club-deportivo-universidad-catolica"]);
  const noBig = $("#l-nobig").checked, base = lg.filter((m) => hasAtt(m) && m.year >= f.from && m.year <= f.to && (!noBig || (!bigs.has(m.home_id) && !bigs.has(m.away_id))));
  const bands = [["< 2.000", 0, 2000], ["2.000–5.000", 2000, 5000], ["5.000–10.000", 5000, 10000], ["10.000–20.000", 10000, 20000], ["> 20.000", 20000, 1e9]];
  dotCI($("#l-att"), bands.map(([l, a, b]) => grp(base.filter((m) => m.attendance >= a && m.attendance < b), l)).filter((g) => g.n >= 20));
  const big = base.filter((m) => m.attendance >= 20000), small = base.filter((m) => m.attendance < 5000);
  $("#l-att-note").textContent = `${base.length.toLocaleString("es-CL")} partidos con cifra (${f.from}–${f.to}). ` + (big.length >= 20 && small.length >= 20
    ? `Con más de 20.000 personas el local gana ${pct(big.filter((m) => m.home_goals > m.away_goals).length / big.length)}; con menos de 5.000, ${pct(small.filter((m) => m.home_goals > m.away_goals).length / small.length)}. No prueba que el público cause la diferencia.` : "Pocos partidos en los tramos extremos con estos filtros.");

  // 3. goals by minute
  const sel = $("#g-team");
  if (!sel.options.length) { sel.innerHTML = '<option value="">Todos los clubes</option>' + $("#e-team").innerHTML; sel.onchange = $("#g-mode").onchange = $("#l-nobig").onchange = render; }
  const team = sel.value, mode = $("#g-mode").value, inRange = new Set(S.matches.filter((m) => m.year >= f.from && m.year <= f.to && f.phases.has(m.phase)).map((m) => m.match_id));
  const gs = X.goals.filter((g) => inRange.has(g.match_id) && !g.own_goal && goalBin(g) >= 0);
  const count = (list) => { const c = Array(AGE_BINS.length).fill(0); for (const g of list) c[goalBin(g)]++; return c; };
  const leagueC = count(gs), tot = (c) => sumBy(c, (x) => x) || 1;
  const mine = gs.filter((g) => !team || (mode === "both" ? (X.mById[g.match_id].home_id === team || X.mById[g.match_id].away_id === team)
    : mode === "for" ? g.club_id === team : (g.club_id !== team && (X.mById[g.match_id].home_id === team || X.mById[g.match_id].away_id === team))));
  const c = count(mine);
  columnChart($("#g-chart"), AGE_BINS.map(([l], i) => ({ label: l, v: c[i] / tot(c), k: c[i], base: team ? leagueC[i] / tot(leagueC) : null })), { W: 720, H: 300, base: !!team });
  const late = (cc) => (cc[6] + cc[7]) / tot(cc), first = (cc) => (cc[0] + cc[1] + cc[2] + cc[3]) / tot(cc);
  $("#g-note").textContent = `${tot(c) === 1 && !c.some(Boolean) ? 0 : sumBy(c, (x) => x).toLocaleString("es-CL")} goles con minuto. ` + (c.some(Boolean) ? `${pct(late(c))} se marca de los 76′ en adelante y ${pct(first(c))} en el primer tiempo` +
    (team ? ` (liga: ${pct(late(leagueC))} y ${pct(first(leagueC))}).` : ".") : "No hay goles con minuto para estos filtros.");
}
const baseLocalia = VIEWS.localia;
VIEWS.localia = () => { baseLocalia(); viewLocaliaExtra(); };

function viewCompetitividad() {
  const f = filters();
  // one row per season: the single-table Campeonato (no sub-stage, regular table)
  const T = new Map();
  for (const r of S.standings) {
    const si = S.stageInfo[r.stage_id];
    if (!si || si.phase !== "league" || si.tournament !== "Campeonato" || si.name || S.tableKind[r.stage_id + "|" + r.table_idx] !== "regular") continue;
    if (!(r.pld > 0) || !(r.win_points > 0)) continue;
    const y = si.season.year; if (y < f.from || y > f.to) continue;
    const k = si.season.season_id, t = T.get(k) || { season: k, year: y, rows: [] };
    t.rows.push({ ...r, share: r.pts / (r.pld * r.win_points) }); T.set(k, t);
  }
  const seasons = [...T.values()].filter((t) => t.rows.length >= 6).sort((a, b) => a.year - b.year || String(a.season).localeCompare(String(b.season)));
  for (const t of seasons) {
    t.rows.sort((a, b) => a.pos - b.pos); t.lead = t.rows[0]; t.second = t.rows[1];
    const xs = t.rows.map((r) => r.share), mu = mean(xs); t.sd = Math.sqrt(sumBy(xs, (v) => (v - mu) ** 2) / xs.length);
  }
  const mk = (key) => seasons.map((t) => ({ x: t.season, y: key(t) }));
  const lead = mk((t) => t.lead.share), sec = mk((t) => t.second.share);
  const tip = (t) => `${tn(t.lead.club_id, t.year)} ${pct(t.lead.share)} (${t.lead.pts} pts en ${t.lead.pld} PJ) · segundo ${tn(t.second.club_id, t.year)} ${pct(t.second.share)}`;
  lineChart($("#c-lead"), seasons.map((t) => ({ x: t.season, y: t.lead.share, tip: tip(t) })), { yFmt: pct, yMin: 0.4, W: 560, H: 300 });
  lineChart($("#c-bal"), seasons.map((t) => ({ x: t.season, y: t.sd, tip: `Desviación ${t.sd.toFixed(3).replace(".", ",")} · ${t.rows.length} clubes` })), { yFmt: (v) => v.toFixed(2).replace(".", ","), yMin: 0, W: 560, H: 300 });
  const D = new Map();
  for (const t of seasons) { const d = Math.floor(t.year / 10) * 10, r = D.get(d) || { d, n: 0, leads: [], sd: [], gap: [], share: [] }; r.n++; r.leads.push(t.lead.club_id); r.sd.push(t.sd); r.gap.push(t.lead.share - t.second.share); r.share.push(t.lead.share); D.set(d, r); }
  const rows = [...D.values()].map((r) => { const c = new Map(); r.leads.forEach((x) => c.set(x, (c.get(x) || 0) + 1)); const [top, k] = [...c].sort((a, b) => b[1] - a[1])[0];
    return { dec: `${r.d}s`, n: r.n, distinct: c.size, top: `${tn(top)} (${k} de ${r.n})`, share: mean(r.share), gap: mean(r.gap), sd: mean(r.sd) }; });
  table($("#c-dec"), [{ k: "dec", label: "Década", cls: "l" }, { k: "n", label: "Temporadas" }, { k: "distinct", label: "Líderes distintos" }, { k: "top", label: "Más veces líder", cls: "l" },
    { k: "share", label: "% de puntos del líder", f: pct }, { k: "gap", label: "Ventaja sobre el 2.º (pts. %)", f: (v) => (v * 100).toFixed(1).replace(".", ",") }, { k: "sd", label: "Desigualdad", f: (v) => v.toFixed(3).replace(".", ",") }], rows, { sort: "dec", dir: 1 });
}
const baseTabla = VIEWS.tabla;
VIEWS.tabla = () => { baseTabla(); viewCompetitividad(); };

/* theme toggle (remembers the choice) */
(() => {
  const root = document.documentElement, btn = $("#theme"), saved = localStorage.getItem("theme");
  if (saved) root.dataset.theme = saved;
  const cur = () => root.dataset.theme || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  const label = () => (btn.textContent = cur() === "dark" ? "☀ Claro" : "☾ Oscuro");
  label();
  btn.onclick = () => { root.dataset.theme = cur() === "dark" ? "light" : "dark"; localStorage.setItem("theme", root.dataset.theme); label(); };
})();

Object.assign(VIEWS, { inicio: viewInicio, jugadores: viewJugadores, arbitros: viewArbitros, copa: viewCopa, asistencia: viewAsistencia });
