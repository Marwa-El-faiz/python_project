/* Page « Recherche par image » : période et comparaison, actualisation sans rechargement (bouton + toutes les 60 s, en pause onglet masqué),
   cartes KPI, courbe des recherches, histogramme des scores avec le seuil actuel, durées, listes. Les textes (valeurs, deltas) sont formatés
   par le serveur : on les affiche tels quels. Aucun HTML injecté (DOM uniquement). Données : GET /admin/api/image-search. */
import { getJSON } from './api.js';
import { Chart, theme, reducedMotion, withAlpha, compact, formatDate, onThemeChange } from './charts.js';

const EVERY = 60000;
const FONT = { family: "'DM Sans', system-ui, sans-serif", size: 12 };
const el = (tag, text, cls) => { const n = document.createElement(tag); if (text !== undefined) { n.textContent = text; } if (cls) { n.className = cls; } return n; };
const int = (v) => new Intl.NumberFormat('fr-FR').format(v);
const pct = (v) => v.toLocaleString('fr-FR', { maximumFractionDigits: 1 }) + ' %';
const plural = (n, one, many) => int(n) + ' ' + (n > 1 ? many : one);

export function initImageSearch() {
  const root = document.querySelector('[data-imgsearch]');
  if (!root) { return; }
  const q = (s) => root.querySelector(s);
  const state = { range: root.dataset.range, compare: root.dataset.compare };
  const errBox = q('[data-imgs-error]');
  const charts = {};
  let controller = null, lastLoad = Date.now(), current = null;

  /* --- éléments simples ------------------------------------------------------------------------------------- */
  function renderContext(d) {
    const span = (r) => formatDate(r.from, 'day') + ' au ' + formatDate(r.to, 'day');
    q('[data-imgs-context]').textContent = 'Période : ' + span(d.range) + (d.compare ? ' · Comparaison : ' + span(d.compare) : ' · Comparaison : aucune');
    q('[data-imgs-empty]').hidden = d.has_data;
  }

  function renderKpis(d) {
    d.kpis.forEach((k) => {
      const card = q('[data-kpi="' + k.key + '"]');
      if (!card) { return; }
      card.querySelector('[data-kpi-value]').textContent = k.display;
      const delta = card.querySelector('[data-kpi-delta]');
      delta.textContent = k.delta_text; delta.className = 'adm-delta ' + k.tone;
      card.querySelector('[data-kpi-cmp]').textContent = k.has_compare ? 'avant : ' + k.compare_display : '';
      card.querySelector('.adm-spark path').setAttribute('d', k.spark);
    });
  }

  function fillTable(name, rows) {
    const body = q('[data-imgs-table="' + name + '"] tbody');
    body.replaceChildren(...rows.map((cells) => { const tr = el('tr'); cells.forEach((c) => tr.appendChild(el('td', String(c)))); return tr; }));
  }

  function renderBars(name, items, build) {
    q('[data-imgs-list="' + name + '"]').replaceChildren(...items.map(build));
    q('[data-imgs-none="' + name + '"]').hidden = items.length > 0;
  }

  function bar(label, value, shown, thin, extra) {
    const li = el('li', undefined, thin ? 'is-thin' : ''), track = el('i'), fill = el('b'), val = el('em', shown);
    fill.style.width = Math.max(0, Math.min(100, value)) + '%';
    track.appendChild(fill);
    if (extra) { val.append(' ', el('small', extra)); }
    li.append(el('span', label), track, val);
    return li;
  }

  function vote(kind, n) {
    const span = el('span', undefined, 'vote ' + kind), tpl = root.querySelector('[data-imgs-icon="' + kind + '"]');
    span.append(tpl.content.cloneNode(true), ' ' + n);
    return span;
  }

  function renderLists(d) {
    renderBars('sources', d.sources, (s) => bar(s.label, s.share, s.display));
    renderBars('categories', d.categories, (s) => bar(s.label, s.share, s.display));
    renderBars('precision', d.precision, (r) => bar('Position ' + r.rank, r.value, r.display, r.thin, '(' + plural(r.votes, 'vote', 'votes') + ')'));
    q('[data-imgs-engines]').textContent = d.engines.length ? 'Moteur : ' + d.engines.map((e) => e.label).join(', ') + '.' : '';
    renderBars('bad', d.bad, (p) => {
      const li = el('li'), a = el('a', p.name);
      a.href = p.url;
      li.append(a, vote('up', p.up), vote('down', p.down));
      return li;
    });
    renderBars('found', d.found, (p) => {
      const li = el('li'), a = el('a', p.name), v = el('span', p.satisfaction + ' ', 'vote');
      a.href = p.url;
      v.appendChild(el('small', '(' + plural(p.up + p.down, 'vote', 'votes') + ')'));
      li.append(a, el('span', int(p.count) + ' fois dans les 5 premiers'), v);
      return li;
    });
  }

  /* --- graphiques ------------------------------------------------------------------------------------------- */
  const baseOptions = (t) => ({
    responsive: true, maintainAspectRatio: false, animation: reducedMotion() ? false : { duration: 500, easing: 'easeOutCubic' },
    plugins: { legend: { display: false }, tooltip: { backgroundColor: t.surface, titleColor: t.text, bodyColor: t.text, borderColor: t.border, borderWidth: 1, padding: 10, boxPadding: 4,
      titleFont: Object.assign({}, FONT, { weight: '700' }), bodyFont: FONT } },
    scales: { x: { grid: { display: false }, border: { color: t.grid }, ticks: { color: t.axis, font: FONT, maxRotation: 0, autoSkip: true } },
              y: { beginAtZero: true, grid: { color: t.grid }, border: { display: false }, ticks: { color: t.axis, font: FONT, maxTicksLimit: 5, precision: 0, callback: (v) => compact(v) } } },
  });

  function put(name, canvas, config) {                         // crée le graphique, ou met à jour celui qui existe
    if (!charts[name]) { charts[name] = new Chart(canvas, config); return; }
    const c = charts[name];
    c.data = config.data; c.options = config.options; c.update();
  }

  function drawTrend(d, t) {
    const tr = d.trend, [searches, empty] = tr.series;
    const line = (label, values, color, dash) => ({ label, data: values, borderColor: color, borderWidth: dash ? 2 : 2.4, borderDash: dash || [], tension: 0.3, pointRadius: 0, pointHoverRadius: 5,
      pointHoverBackgroundColor: color, pointHoverBorderColor: t.surface, pointHoverBorderWidth: 2, fill: false });
    const sets = [Object.assign(line('Recherches', searches.values, t.series[0]), { fill: true, backgroundColor: (ctx) => {
      const a = ctx.chart.chartArea;
      if (!a) { return withAlpha(t.series[0], 0.12); }
      const g = ctx.chart.ctx.createLinearGradient(0, a.top, 0, a.bottom);
      g.addColorStop(0, withAlpha(t.series[0], 0.26)); g.addColorStop(1, withAlpha(t.series[0], 0));
      return g;
    } }), line('Sans résultat', empty.values, t.series[4])];
    if (tr.compare) { sets.push(Object.assign(line('Recherches (comparaison)', tr.compare.values, t.series[1], [6, 5]), { compareLabels: tr.compare.labels })); }
    const o = baseOptions(t);
    o.interaction = { mode: 'index', intersect: false };
    o.plugins.legend = { position: 'bottom', labels: { color: t.axis, usePointStyle: true, pointStyle: 'line', boxWidth: 28, font: FONT } };
    o.plugins.tooltip.callbacks = {
      title: (items) => formatDate(tr.labels[items[0].dataIndex], tr.granularity, true),
      label: (item) => {
        const cmp = item.dataset.compareLabels, when = cmp && cmp[item.dataIndex] ? ' (' + formatDate(cmp[item.dataIndex], tr.granularity) + ')' : '';
        return ' ' + item.dataset.label.replace(' (comparaison)', '') + when + ' : ' + (item.raw === null ? 'aucune donnée' : int(item.raw));
      },
    };
    o.scales.x.ticks.maxTicksLimit = 8;
    o.scales.x.ticks.callback = function (v) { return formatDate(tr.labels[v], tr.granularity); };
    put('trend', q('[data-imgs-stage="trend"] canvas'), { type: 'line', data: { labels: tr.labels, datasets: sets }, options: o });
    const total = searches.values.reduce((a, b) => a + b, 0), none = empty.values.reduce((a, b) => a + b, 0);
    q('[data-imgs-trend-summary]').textContent = plural(total, 'recherche', 'recherches') + ', dont ' + plural(none, 'sans résultat', 'sans résultat') + (total ? ' (' + pct(none / total * 100) + ')' : '') + '.';
    fillTable('trend', tr.labels.map((l, i) => [formatDate(l, tr.granularity, true), searches.values[i], empty.values[i]]));
    q('[data-imgs-stage="trend"]').classList.toggle('is-empty', total === 0);
  }

  /* trait vertical du seuil de similarité sur l'histogramme (le seuil est un réglage : il n'existe pas dans les données du graphique) */
  const thresholdLine = { id: 'imgsThreshold', afterDatasetsDraw(chart, args, opts) {
    if (opts.value === null || opts.value === undefined) { return; }
    const x = chart.scales.x, a = chart.chartArea, step = x.getPixelForValue(1) - x.getPixelForValue(0);
    const px = x.getPixelForValue(0) - step / 2 + opts.value * 10 * step, c = chart.ctx;
    c.save(); c.strokeStyle = opts.color; c.lineWidth = 2; c.setLineDash([5, 4]);
    c.beginPath(); c.moveTo(px, a.top); c.lineTo(px, a.bottom); c.stroke();
    c.setLineDash([]); c.fillStyle = opts.color; c.font = '600 12px ' + FONT.family; c.textAlign = px > a.right - 70 ? 'right' : 'left';
    c.fillText('Seuil ' + Math.round(opts.value * 100) + ' %', px + (c.textAlign === 'left' ? 6 : -6), a.top + 12);
    c.restore();
  } };

  function drawScores(d, t) {
    const s = d.scores, th = s.threshold, limit = th && th.value !== null ? th.value : null;
    const colors = s.bins.map((b) => (limit !== null && b.to <= limit + 1e-9 ? t.series[4] : t.series[0]));
    const o = baseOptions(t);
    o.plugins.tooltip.callbacks = { title: (items) => 'Meilleur résultat : ' + s.bins[items[0].dataIndex].label, label: (item) => ' ' + plural(item.raw, 'recherche', 'recherches') };
    o.plugins.imgsThreshold = { value: limit, color: t.series[1] === '#fca311' ? '#b97a00' : t.series[1] };
    o.scales.x.ticks.maxTicksLimit = 10;
    put('scores', q('[data-imgs-stage="scores"] canvas'), { type: 'bar', plugins: [thresholdLine],
      data: { labels: s.bins.map((b) => b.label.replace(' %', '')), datasets: [{ label: 'Recherches', data: s.bins.map((b) => b.count), backgroundColor: colors, borderRadius: 4, maxBarThickness: 40 }] }, options: o });
    const total = s.bins.reduce((n, b) => n + b.count, 0);
    let text;
    if (!total) { text = 'Aucune recherche à analyser.'; }
    else if (limit !== null) {
      text = 'Seuil actuel : ' + Math.round(limit * 100) + ' % de similarité. ' + plural(s.below_threshold, 'recherche', 'recherches') + ' (' + pct(s.below_threshold / total * 100) + ') ont un meilleur résultat sous le seuil et n’affichent aucun produit (barres en orange).';
    } else if (th && th.mode === 'relative') {
      text = 'Seuil relatif : seuls les résultats à au moins ' + Math.round((th.ratio || 0) * 100) + ' % du meilleur score sont affichés ; il dépend de chaque recherche et ne se trace pas ici.';
    } else { text = ''; }
    q('[data-imgs-scores-summary]').textContent = text;
    fillTable('scores', s.bins.map((b) => [b.label, b.count]));
  }

  function drawLatency(d, t) {
    const l = d.latency, o = baseOptions(t);
    o.plugins.tooltip.callbacks = { title: (items) => l.buckets[items[0].dataIndex].label, label: (item) => ' ' + plural(item.raw, 'recherche', 'recherches') };
    put('latency', q('[data-imgs-stage="latency"] canvas'), { type: 'bar',
      data: { labels: l.buckets.map((b) => b.label), datasets: [{ label: 'Recherches', data: l.buckets.map((b) => b.count), backgroundColor: t.series[2], borderRadius: 4, maxBarThickness: 40 }] }, options: o });
    q('[data-imgs-p50]').textContent = l.p50_display; q('[data-imgs-p95]').textContent = l.p95_display;
    fillTable('latency', l.buckets.map((b) => [b.label, b.count]));
  }

  function render(d) {
    current = d;
    const t = theme();
    renderContext(d); renderKpis(d); renderLists(d);
    drawTrend(d, t); drawScores(d, t); drawLatency(d, t);
    q('[data-imgs-updated]').textContent = 'Mis à jour à ' + new Date().toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' });
    root.querySelectorAll('[data-imgs-stage]').forEach((s) => s.classList.remove('is-loading'));
  }

  /* --- chargement ------------------------------------------------------------------------------------------- */
  function syncControls() {
    root.querySelectorAll('[data-imgs-set]').forEach((b) => b.setAttribute('aria-pressed', state[b.dataset.imgsSet] === b.dataset.value ? 'true' : 'false'));
  }

  function remember() {
    const url = new URL(window.location.href);
    url.searchParams.set('range', state.range); url.searchParams.set('compare', state.compare);
    window.history.replaceState(null, '', url);                  // le menu « Exporter » lit ?range= à l'ouverture : il suit la période
  }

  async function load() {
    if (controller) { controller.abort(); }
    controller = new AbortController();
    errBox.hidden = true; root.classList.add('is-loading'); root.setAttribute('aria-busy', 'true');
    try {
      render(await getJSON(root.dataset.api + '?' + new URLSearchParams(state), { signal: controller.signal }));
      lastLoad = Date.now();
    } catch (err) {
      if (err.name === 'AbortError') { return; }
      errBox.querySelector('p').textContent = 'Actualisation impossible (' + err.message + ').';
      errBox.hidden = false;
      root.querySelectorAll('[data-imgs-stage]').forEach((s) => s.classList.remove('is-loading'));
    } finally {
      root.classList.remove('is-loading'); root.removeAttribute('aria-busy');
    }
  }

  root.querySelectorAll('[data-imgs-set]').forEach((b) => b.addEventListener('click', () => {
    if (state[b.dataset.imgsSet] === b.dataset.value) { return; }
    state[b.dataset.imgsSet] = b.dataset.value; syncControls(); remember(); load();
  }));
  q('[data-imgs-refresh]').addEventListener('click', load);
  q('[data-imgs-retry]').addEventListener('click', load);
  setInterval(() => { if (!document.hidden) { load(); } }, EVERY);
  document.addEventListener('visibilitychange', () => { if (!document.hidden && Date.now() - lastLoad > EVERY) { load(); } });
  onThemeChange(() => { if (current) { const t = theme(); drawTrend(current, t); drawScores(current, t); drawLatency(current, t); } });

  /* données initiales déjà dans la page (rendu serveur) : graphiques immédiats, sans appel réseau */
  try { render(JSON.parse(document.getElementById('imgs-data').textContent)); } catch (e) { load(); }
}
