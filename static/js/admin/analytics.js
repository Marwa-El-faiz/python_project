/* Page Analytique : 5 onglets chargés à la demande (GET /admin/api/analytics/<section>), filtres dans l'URL, graphiques Chart.js,
   zoom par glissement, annotations de pics et creux, tableau alternatif de chaque graphique. Aucun HTML injecté (DOM uniquement). */
import { getJSON } from './api.js';
import { Chart, theme, withAlpha, formatValue, formatPct, formatDate, onThemeChange, makeTable, baseOptions } from './charts.js';

const TABS = ['sales-detail', 'products', 'clients', 'geo', 'ops'];
const el = (tag, text, cls) => { const n = document.createElement(tag); if (text !== undefined) { n.textContent = text; } if (cls) { n.className = cls; } return n; };
const mad = (v) => formatValue(v, 'MAD');
const int = (v) => formatValue(v);
const pct = (v) => (v === null || v === undefined ? '—' : v.toLocaleString('fr-FR', { maximumFractionDigits: 1 }) + '\u00a0%');
const dec = (v, d = 1) => (v === null || v === undefined ? '—' : v.toLocaleString('fr-FR', { minimumFractionDigits: d, maximumFractionDigits: d }));
const short = (s, n = 28) => (s.length > n ? s.slice(0, n - 1) + '…' : s);
const level = (v, max) => (!max || !v ? 0 : Math.min(5, Math.ceil((v / max) * 5)));

export function initAnalytics() {
  const root = document.querySelector('[data-analytics]');
  if (!root) { return; }
  const q = (s) => root.querySelector(s);
  const state = { tab: TABS.includes(root.dataset.tab) ? root.dataset.tab : 'sales-detail', range: root.dataset.range, compare: root.dataset.compare, granularity: root.dataset.granularity, category: root.dataset.category || '' };
  const charts = {}, cache = new Map(), tables = {};
  let controller = null;

  /* --- panneaux ---------------------------------------------------------------------------------------------- */
  const panel = (key) => q('[data-an-panel="' + key + '"]');

  function drawChart(key, config, table, { empty = false, emptyText, note } = {}) {
    const p = panel(key), canvas = p.querySelector('canvas');
    p.querySelector('[data-an-empty]').hidden = !empty;
    p.querySelector('[data-an-empty]').textContent = emptyText || 'Aucune donnée sur cette période.';
    p.querySelector('[data-an-stage]').classList.toggle('is-empty', empty);
    if (charts[key]) { charts[key].destroy(); delete charts[key]; }
    if (!empty) { charts[key] = new Chart(canvas, config); }
    tables[key] = table;
    p.querySelector('[data-an-tablebox]').replaceChildren(makeTable(table.headers, table.rows, 'Données : ' + p.querySelector('h2').textContent));
    p.querySelector('[data-an-note]').textContent = note || '';
    return charts[key];
  }

  function body(key, ...nodes) {
    const p = panel(key);
    p.querySelector('[data-an-body]').replaceChildren(...nodes);
    p.querySelector('[data-an-note]').textContent = '';
    return p;
  }
  const note = (key, text) => { panel(key).querySelector('[data-an-note]').textContent = text; };
  const plain = (text) => el('p', text, 'admin-empty');
  const table = (headers, rows, caption, cls) => { const t = makeTable(headers, rows, caption); if (cls) { t.classList.add(cls); } return t; };

  function kpiCards(host, cards) {
    q('[data-an-kpis="' + host + '"]').replaceChildren(...cards.map((k) => {
      const card = el('article', undefined, 'adm-kpi'), label = el('span', k.label, 'adm-kpi-label'), foot = el('div', undefined, 'adm-kpi-foot');
      label.title = k.help; foot.appendChild(el('span', k.note || '', 'adm-kpi-cmp muted'));
      card.append(label, el('b', k.display), foot, el('p', k.help, 'sr-only'));
      return card;
    }));
  }

  const donut = (t, labels, values) => ({ type: 'doughnut', data: { labels, datasets: [{ data: values, backgroundColor: labels.map((_, i) => t.series[i % t.series.length]), borderColor: t.surface, borderWidth: 2 }] },
    options: { responsive: true, maintainAspectRatio: false, cutout: '62%', plugins: { legend: { position: 'right', labels: { color: t.axis, font: { size: 12 }, boxWidth: 12 } }, tooltip: { backgroundColor: t.surface, titleColor: t.text, bodyColor: t.text, borderColor: t.border, borderWidth: 1 } } } });

  /* --- zoom par glissement + annotations de pics et creux (onglet Ventes) ------------------------------------- */
  function dragZoom(chart, resetButton) {
    const canvas = chart.canvas, drag = { from: null, to: null };
    chart.$drag = drag;
    canvas.addEventListener('pointerdown', (e) => { drag.from = e.offsetX; drag.to = e.offsetX; });
    canvas.addEventListener('pointermove', (e) => { if (drag.from !== null) { drag.to = e.offsetX; chart.draw(); } });
    window.addEventListener('pointerup', () => {
      if (drag.from === null) { return; }
      const x = chart.scales.x, a = Math.round(x.getValueForPixel(Math.min(drag.from, drag.to))), b = Math.round(x.getValueForPixel(Math.max(drag.from, drag.to)));
      drag.from = null; drag.to = null;
      if (b - a >= 2) { chart.options.scales.x.min = Math.max(0, a); chart.options.scales.x.max = Math.min(chart.data.labels.length - 1, b); chart.update('none'); resetButton.hidden = false; } else { chart.draw(); }
    });
    resetButton.addEventListener('click', () => { chart.options.scales.x.min = undefined; chart.options.scales.x.max = undefined; chart.update('none'); resetButton.hidden = true; });
  }

  const selectionPlugin = { id: 'selection', afterDraw(chart) {
    const d = chart.$drag;
    if (!d || d.from === null || d.from === d.to) { return; }
    const { ctx, chartArea: a } = chart;
    ctx.save(); ctx.fillStyle = 'rgba(58,110,165,.18)'; ctx.strokeStyle = 'rgba(58,110,165,.7)';
    ctx.fillRect(Math.min(d.from, d.to), a.top, Math.abs(d.to - d.from), a.bottom - a.top); ctx.strokeRect(Math.min(d.from, d.to), a.top, Math.abs(d.to - d.from), a.bottom - a.top); ctx.restore();
  } };

  const peaksPlugin = (peaks, t) => ({ id: 'peaks', afterDatasetsDraw(chart) {
    const meta = chart.getDatasetMeta(0), { ctx, chartArea: a } = chart;
    peaks.forEach((p) => {
      const pt = meta.data[p.index];
      if (!pt || pt.x < a.left || pt.x > a.right) { return; }
      const up = p.kind === 'peak', dir = up ? -1 : 1, y = pt.y + dir * 9;
      ctx.save(); ctx.fillStyle = up ? t.series[3] : t.series[4];
      ctx.beginPath(); ctx.moveTo(pt.x, y + dir * 6); ctx.lineTo(pt.x - 5, y - dir * 2); ctx.lineTo(pt.x + 5, y - dir * 2); ctx.closePath(); ctx.fill();   // triangle haut = pic, bas = creux
      ctx.font = "700 11px 'DM Sans', sans-serif"; ctx.textAlign = 'center'; ctx.fillStyle = t.text;
      ctx.fillText((up ? '+' : '\u2212') + Math.abs(Math.round(p.pct)) + '\u00a0%', pt.x, y + dir * 18); ctx.restore();
    });
  } });

  /* --- onglets : rendu de chaque section --------------------------------------------------------------------- */
  function renderSales(d, t) {
    const tr = d.trend, labels = tr.labels, g = tr.granularity, full = labels.map((l) => formatDate(l, g, true)), shortL = labels.map((l) => formatDate(l, g));
    const rev = tr.series[0].values, ord = tr.series[1].values, cmp = tr.compare_series && tr.compare_series[0];
    const line = (label, data, color, extra) => Object.assign({ label, data, borderColor: color, backgroundColor: color, borderWidth: 2.2, tension: 0.3, pointRadius: 0, pointHoverRadius: 4, spanGaps: false }, extra);
    const area = (ctx) => { const a = ctx.chart.chartArea; if (!a) { return withAlpha(t.series[0], 0.15); } const gr = ctx.chart.ctx.createLinearGradient(0, a.top, 0, a.bottom); gr.addColorStop(0, withAlpha(t.series[0], 0.3)); gr.addColorStop(1, withAlpha(t.series[0], 0)); return gr; };
    const sets = [line('Chiffre d’affaires', rev, t.series[0], { fill: true, backgroundColor: area, yAxisID: 'y', fmt: mad }),
                  line('Commandes', ord, t.series[2], { yAxisID: 'y1', fmt: int, borderWidth: 1.8 }),
                  line('Moyenne mobile 7', d.moving_average, t.axis, { yAxisID: 'y', fmt: mad, borderWidth: 1.5, borderDash: [2, 3] })];
    if (cmp) { sets.push(line('CA (comparaison)', cmp.values, t.series[1], { yAxisID: 'y', fmt: mad, borderDash: [6, 5], borderWidth: 2 })); }
    const o = baseOptions(t, { yTitle: 'MAD' });
    o.scales.y1 = { position: 'right', beginAtZero: true, grid: { display: false }, border: { display: false }, ticks: { color: t.axis, precision: 0 }, title: { display: true, text: 'Commandes', color: t.axis } };
    o.scales.x.ticks.callback = function (v) { return shortL[v]; };
    o.plugins.tooltip.callbacks.title = (items) => full[items[0].dataIndex];
    o.plugins.tooltip.callbacks.afterBody = (items) => d.peaks.filter((p) => p.index === items[0].dataIndex).map((p) => (p.kind === 'peak' ? 'Pic : ' : 'Creux : ') + p.text);
    const empty = tr.totals.orders === 0;
    const chart = drawChart('sales-main', { type: 'line', data: { labels, datasets: sets }, options: o, plugins: [peaksPlugin(d.peaks, t), selectionPlugin] },
      { headers: ['Période', 'CA (MAD)', 'Commandes', 'Moyenne mobile 7'].concat(cmp ? ['CA comparé (MAD)'] : []), rows: labels.map((l, i) => [formatDate(l, g, true), mad(rev[i]), int(ord[i]), mad(d.moving_average[i])].concat(cmp ? [mad(cmp.values[i])] : [])) },
      { empty, note: d.peaks.length ? 'Pics et creux : ' + d.peaks.map((p) => formatDate(p.label, g) + ' (' + p.text + ')').join(' ; ') + '.' : 'Aucun pic ni creux marqué (seuil 40 %).' });
    if (chart) {
      let reset = panel('sales-main').querySelector('[data-an-resetzoom]');
      if (!reset) { reset = el('button', 'Réinitialiser le zoom', 'adm-tool'); reset.type = 'button'; reset.hidden = true; reset.setAttribute('data-an-resetzoom', ''); panel('sales-main').querySelector('.adm-sp-tools').prepend(reset); }
      reset.hidden = true; dragZoom(chart, reset);
    }
    const tot = tr.totals;
    q('[data-an-summary]').textContent = mad(tot.revenue) + ' · ' + int(tot.orders) + ' commande(s) · panier moyen ' + mad(tot.basket) + (tr.compare ? ' — ' + formatPct(tot.delta_revenue_pct) + ' de CA face à la comparaison' : '');

    const w = d.waterfall.steps, G = w[0].value, D = -w[1].value, S = w[2].value, N = w[3].value;
    const wo = baseOptions(t, { legend: false, yTitle: 'MAD' });
    wo.plugins.tooltip.callbacks.label = (item) => ' ' + w[item.dataIndex].label + ' : ' + (w[item.dataIndex].kind === 'delta' ? (w[item.dataIndex].value >= 0 ? '+' : '\u2212') + mad(Math.abs(w[item.dataIndex].value)) : mad(w[item.dataIndex].value));
    drawChart('sales-waterfall', { type: 'bar', data: { labels: w.map((s) => s.label), datasets: [{ label: 'MAD', data: [[0, G], [G - D, G], [G - D, N], [0, N]], backgroundColor: [t.series[0], t.series[4], t.series[3], t.series[2]], borderRadius: 3 }] }, options: wo },
      { headers: ['Étape', 'Montant (MAD)'], rows: w.map((s) => [s.label, (s.kind === 'delta' && s.value > 0 ? '+' : '') + mad(s.value)]) },
      { empty: G === 0 && N === 0, note: d.waterfall.discount_rate === null ? '' : 'Remises : ' + pct(d.waterfall.discount_rate) + ' du brut.' });

    const f = d.forecast;
    if (!f.available) {
      drawChart('sales-forecast', {}, { headers: ['Prévision'], rows: [[f.reason]] }, { empty: true, emptyText: f.reason });
    } else {
      const hl = f.history.labels, all = hl.concat(f.labels), pad = (n) => new Array(n).fill(null), h = hl.length;
      const fo = baseOptions(t, { yTitle: 'MAD' });
      fo.scales.x.ticks.callback = function (v) { return formatDate(all[v], 'day'); };
      fo.plugins.tooltip.callbacks.title = (items) => formatDate(all[items[0].dataIndex], 'day', true);
      drawChart('sales-forecast', { type: 'line', data: { labels: all, datasets: [
        line('Borne basse', pad(h).concat(f.low), t.series[2], { aux: true, borderWidth: 0 }),
        line('Intervalle ±1,96 σ', pad(h).concat(f.high), t.series[2], { borderWidth: 0, fill: 0, backgroundColor: withAlpha(t.series[2], 0.18), fmt: mad }),
        line('Prévision', pad(h - 1).concat([f.history.values[h - 1]], f.values), t.series[2], { borderDash: [6, 4], fmt: mad }),
        line('Réel', f.history.values.concat(pad(f.labels.length)), t.series[0], { fmt: mad })] }, options: fo },
      { headers: ['Jour', 'Prévision (MAD)', 'Bas (MAD)', 'Haut (MAD)'], rows: f.labels.map((l, i) => [formatDate(l, 'day', true), mad(f.values[i]), mad(f.low[i]), mad(f.high[i])]) },
      { note: 'Estimation : ' + mad(f.total) + ' sur 30 jours (tendance ' + (f.trend_per_day >= 0 ? '+' : '\u2212') + mad(Math.abs(f.trend_per_day)) + ' par jour). ' + f.method });
    }

    const hm = d.heatmap, head = el('tr'), tb = el('tbody');
    head.appendChild(el('th', 'Jour')); for (let h = 0; h < 24; h += 1) { const th = el('th', String(h)); th.scope = 'col'; head.appendChild(th); }
    hm.weekdays.forEach((name, wd) => {
      const tr2 = el('tr'), th = el('th', name); th.scope = 'row'; tr2.appendChild(th);
      hm.grid[wd].forEach((v, h) => { const td = el('td', v ? String(v) : '', 'hm hm-' + level(v, hm.max)); td.title = name + ' ' + h + ' h : ' + v + ' commande(s)'; tr2.appendChild(td); });
      tb.appendChild(tr2);
    });
    const hmt = el('table', undefined, 'admin-table adm-heat'), cap = el('caption', 'Commandes par jour de semaine et par heure (UTC)', 'sr-only'), th0 = el('thead');
    th0.appendChild(head); hmt.append(cap, th0, tb);
    body('sales-heatmap', hmt); note('sales-heatmap', 'Heures en UTC, comme les dates en base. Plus la cellule est foncée, plus il y a de commandes.');
    drawChart('sales-weekday', { type: 'bar', data: { labels: hm.weekdays, datasets: [{ label: 'Commandes', data: hm.weekday_orders, backgroundColor: withAlpha(t.series[0], 0.85), borderRadius: 4, fmt: int }] }, options: baseOptions(t, { legend: false }) },
      { headers: ['Jour', 'Commandes', 'CA (MAD)'], rows: hm.weekdays.map((n, i) => [n, int(hm.weekday_orders[i]), mad(hm.weekday_revenue[i])]) }, { empty: hm.max === 0 });
  }

  function renderProducts(d, t) {
    const top = d.top, hOpt = (x) => baseOptions(t, { legend: false, indexAxis: 'y', yTitle: x });
    const to = hOpt('');
    drawChart('prod-top', { type: 'bar', data: { labels: top.map((p) => short(p.name)), datasets: [{ label: 'CA', data: top.map((p) => p.revenue), backgroundColor: withAlpha(t.series[0], 0.85), borderRadius: 4, fmt: mad }] }, options: to },
      { headers: ['Produit', 'Catégorie', 'Quantité', 'CA (MAD)'], rows: top.map((p) => [p.name, p.category, int(p.qty), mad(p.revenue)]) }, { empty: !top.length, note: d.category ? 'Catégorie : ' + d.category + ' · ' + int(d.sold_products) + ' produit(s) vendu(s).' : int(d.sold_products) + ' produit(s) vendu(s).' });
    const pa = d.pareto;
    const po = baseOptions(t, { yTitle: 'Part du CA (%)' });
    po.scales.y1 = { position: 'right', min: 0, max: 100, grid: { display: false }, border: { display: false }, ticks: { color: t.axis, callback: (v) => v + ' %' } };
    po.plugins.tooltip.callbacks.title = (items) => '#' + pa.points[items[0].dataIndex].rank + ' · ' + pa.points[items[0].dataIndex].name + ' (classe ' + pa.points[items[0].dataIndex].klass + ')';
    drawChart('prod-pareto', { type: 'bar', data: { labels: pa.points.map((p) => p.rank), datasets: [
      { type: 'bar', label: 'Part du CA', data: pa.points.map((p) => p.share), backgroundColor: pa.points.map((p) => (p.klass === 'A' ? t.series[0] : p.klass === 'B' ? t.series[2] : t.axis)), yAxisID: 'y', fmt: pct },
      { type: 'line', label: 'Part cumulée', data: pa.points.map((p) => p.cumulative), borderColor: t.series[1], backgroundColor: t.series[1], borderWidth: 2.4, pointRadius: 0, tension: 0.2, yAxisID: 'y1', fmt: pct },
      { type: 'line', label: 'Seuil 80 %', data: pa.points.map(() => 80), borderColor: t.series[4], borderDash: [6, 4], borderWidth: 1.5, pointRadius: 0, yAxisID: 'y1', fmt: pct }] }, options: po },
      { headers: ['Rang', 'Produit', 'Classe', 'Part du CA', 'Part cumulée'], rows: pa.points.map((p) => [String(p.rank), p.name, p.klass, pct(p.share), pct(p.cumulative)]) },
      { empty: !pa.available, note: pa.available ? 'Classe A : ' + pa.classes[0].products + ' produit(s) = ' + pct(pa.classes[0].share) + ' du CA · B : ' + pa.classes[1].products + ' = ' + pct(pa.classes[1].share) + ' · C : ' + pa.classes[2].products + ' = ' + pct(pa.classes[2].share) + '.' : '' });
    const cats = d.categories;
    drawChart('prod-cats', donut(t, cats.map((c) => c.label), cats.map((c) => c.revenue)), { headers: ['Catégorie', 'CA (MAD)', 'Part'], rows: cats.map((c) => [c.label, mad(c.revenue), pct(c.share)]) }, { empty: !cats.length });
    body('prod-cattable', cats.length ? table(['Catégorie', 'CA (MAD)', 'Part', 'Quantité', 'Évolution'], cats.map((c) => [c.label, mad(c.revenue), pct(c.share), int(c.qty), formatPct(c.evolution)]), 'Catégories') : plain('Aucune vente sur la période.'));
    body('prod-flop', d.flop.length ? table(['Produit', 'Catégorie', 'Quantité', 'CA (MAD)'], d.flop.map((p) => [p.name, p.category, int(p.qty), mad(p.revenue)]), 'Produits les moins vendus') : plain('Aucune vente sur la période.'));
    const mv = [];
    if (d.risers.length) { mv.push(el('h3', 'En hausse'), table(['Produit', 'CA (MAD)', 'Avant (MAD)', 'Écart (MAD)'], d.risers.map((p) => [p.name, mad(p.revenue), mad(p.previous), '+' + mad(p.delta)]), 'Produits en hausse')); }
    if (d.fallers.length) { mv.push(el('h3', 'En baisse'), table(['Produit', 'CA (MAD)', 'Avant (MAD)', 'Écart (MAD)'], d.fallers.map((p) => [p.name, mad(p.revenue), mad(p.previous), '\u2212' + mad(Math.abs(p.delta))]), 'Produits en baisse')); }
    body('prod-movers', ...(mv.length ? mv : [plain('Aucune variation sur la période.')]));
    body('prod-unsold', d.unsold.count ? table(['Produit', 'Catégorie', 'Stock'], d.unsold.items.map((p) => [p.name, p.category, int(p.stock)]), 'Produits sans vente') : plain('Tous les produits actifs ont au moins une vente sur la période.'));
    if (d.unsold.count > d.unsold.items.length) { note('prod-unsold', d.unsold.count + ' produit(s) au total, les ' + d.unsold.items.length + ' premiers (plus gros stock d’abord) sont listés.'); }
    body('prod-promos', d.promos.length ? table(['Code', 'Utilisations', 'CA (MAD)', 'Remise accordée (MAD)'], d.promos.map((p) => [p.code, int(p.uses), mad(p.revenue), mad(p.discount)]), 'Codes promo') : plain('Aucun code promo utilisé sur la période.'));
    note('prod-promos', d.notes.join(' '));
  }

  function renderClients(d, t) {
    kpiCards('clients', d.kpis);
    const nr = d.new_vs_returning, g = d.granularity, no = baseOptions(t, { yTitle: 'Clients' });
    no.scales.x.stacked = true; no.scales.y.stacked = true; no.scales.x.ticks.callback = function (v) { return formatDate(nr.labels[v], g); };
    no.plugins.tooltip.callbacks.title = (items) => formatDate(nr.labels[items[0].dataIndex], g, true);
    drawChart('cli-newret', { type: 'bar', data: { labels: nr.labels, datasets: [{ label: 'Nouveaux', data: nr.new, backgroundColor: t.series[3], fmt: int }, { label: 'Récurrents', data: nr.returning, backgroundColor: t.series[0], fmt: int }] }, options: no },
      { headers: ['Période', 'Nouveaux', 'Récurrents'], rows: nr.labels.map((l, i) => [formatDate(l, g, true), int(nr.new[i]), int(nr.returning[i])]) }, { empty: nr.new.concat(nr.returning).every((v) => v === 0) });
    const m = d.rfm.matrix, max = Math.max(...m.flat(), 0), head = el('tr');
    head.appendChild(el('th', 'Récence (lignes) / Fréquence (colonnes)'));
    for (let f = 1; f <= 5; f += 1) { const th = el('th', 'F' + f); th.scope = 'col'; head.appendChild(th); }
    const tb = el('tbody');
    for (let r = 5; r >= 1; r -= 1) { const tr = el('tr'), th = el('th', 'R' + r); th.scope = 'row'; tr.appendChild(th); m[r - 1].forEach((v) => tr.appendChild(el('td', v ? int(v) : '', 'hm hm-' + level(v, max)))); tb.appendChild(tr); }
    const mt = el('table', undefined, 'admin-table adm-heat'), th0 = el('thead'); th0.appendChild(head); mt.append(el('caption', 'Matrice récence × fréquence', 'sr-only'), th0, tb);
    body('cli-rfm', mt, table(['Segment', 'Clients', 'CA cumulé (MAD)', 'Part du CA'], d.rfm.segments.map((s) => [s.label, int(s.customers), mad(s.revenue), pct(s.share)]), 'Segments RFM'));
    note('cli-rfm', d.rfm.method);
    body('cli-top', d.top_customers.length ? table(['Client', 'Commandes', 'CA (MAD)'], d.top_customers.map((c) => [c.name, int(c.orders), mad(c.revenue)]), 'Meilleurs clients') : plain('Aucune commande sur la période.'));
    const ch = el('tr'); ch.append(el('th', 'Cohorte'), el('th', 'Inscrits')); d.cohorts.columns.forEach((c) => { const th = el('th', c); th.scope = 'col'; ch.appendChild(th); });
    const cb = el('tbody');
    d.cohorts.rows.forEach((r) => { const tr = el('tr'), th = el('th', r.cohort); th.scope = 'row'; tr.append(th, el('td', int(r.size))); r.cells.forEach((v) => tr.appendChild(el('td', v === null ? '—' : pct(v), v === null ? 'hm hm-na' : 'hm hm-' + level(v, 100)))); cb.appendChild(tr); });
    const ct = el('table', undefined, 'admin-table adm-heat'), cth = el('thead'); cth.appendChild(ch); ct.append(el('caption', 'Rétention par cohorte d’inscription', 'sr-only'), cth, cb);
    body('cli-cohorts', ct); note('cli-cohorts', 'Les mois pas encore écoulés sont marqués « — ». Une cohorte est l’ensemble des clients inscrits le même mois.');
  }

  function renderGeo(d, t) {
    const c = d.cities;
    drawChart('geo-cities', { type: 'bar', data: { labels: c.map((x) => x.label), datasets: [{ label: 'CA', data: c.map((x) => x.revenue), backgroundColor: withAlpha(t.series[0], 0.85), borderRadius: 4, fmt: mad }] }, options: baseOptions(t, { legend: false, indexAxis: 'y' }) },
      { headers: ['Ville', 'Commandes', 'CA (MAD)', 'Part du CA'], rows: c.map((x) => [x.label, int(x.orders), mad(x.revenue), pct(x.share)]) }, { empty: !c.length, note: (d.notes || []).join(' ') });
    const p = d.payments;
    drawChart('geo-payments', donut(t, p.map((x) => x.label), p.map((x) => x.orders)), { headers: ['Mode', 'Commandes', 'Part', 'CA (MAD)'], rows: p.map((x) => [x.label, int(x.orders), pct(x.share), mad(x.revenue)]) }, { empty: !p.length });
    body('geo-delivery', d.delivery.length ? table(['Livraison', 'Commandes', 'Part', 'CA (MAD)', 'Délai moyen (jours)', 'Livrées'], d.delivery.map((x) => [x.label, int(x.orders), pct(x.share), mad(x.revenue), dec(x.avg_delay_days), int(x.delivered)]), 'Livraison standard et express') : plain('Aucune commande sur la période.'));
  }

  function renderOps(d, t) {
    const ot = d.on_time, dt = d.delivery_time, c = d.cancellations;
    kpiCards('ops', [
      { label: 'Livrées dans les temps', display: pct(ot.rate), note: int(ot.delivered) + ' livrées', help: ot.note },
      { label: 'Délai moyen de livraison', display: dt.avg_days === null ? '—' : dec(dt.avg_days) + ' j', note: int(dt.n) + ' commandes livrées', help: 'Moyenne du délai entre la commande et la livraison.' },
      { label: 'Annulations et retours', display: pct(c.total ? ((c.cancelled + c.returned) / c.total) * 100 : null), note: int(c.cancelled) + ' annulée(s) · ' + int(c.returned) + ' retour(s)', help: '(Annulées + retours) ÷ commandes depuis le début de la période.' },
      { label: 'Commandes bloquées', display: int(d.blocked.count), note: 'au-delà des délais admis', help: 'Commandes restées trop longtemps dans un statut (règles sous le tableau).' }]);
    const steps = d.lifecycle.steps;
    drawChart('ops-lifecycle', { type: 'bar', data: { labels: steps.map((s) => s.label), datasets: [{ label: 'Durée moyenne', data: steps.map((s) => s.hours), backgroundColor: withAlpha(t.series[2], 0.85), borderRadius: 4, fmt: (v) => dec(v) + ' h' }] }, options: baseOptions(t, { legend: false, indexAxis: 'y', yTitle: 'heures' }) },
      { headers: ['Étape', 'Durée moyenne (h)', 'Commandes'], rows: steps.map((s) => [s.label, dec(s.hours), int(s.n)]) }, { empty: steps.every((s) => s.hours === null), note: 'Mesuré sur l’historique des changements de statut.' });
    drawChart('ops-delivery', { type: 'bar', data: { labels: dt.labels, datasets: [{ label: 'Commandes livrées', data: dt.counts, backgroundColor: withAlpha(t.series[0], 0.85), borderRadius: 4, fmt: int }] }, options: baseOptions(t, { legend: false }) },
      { headers: ['Délai', 'Commandes'], rows: dt.labels.map((l, i) => [l, int(dt.counts[i])]) }, { empty: dt.n === 0, note: ot.note });
    const co = baseOptions(t, { legend: false, yTitle: '%' });
    co.scales.x.ticks.callback = function (v) { return formatDate(c.labels[v], d.granularity); };
    co.plugins.tooltip.callbacks.title = (items) => formatDate(c.labels[items[0].dataIndex], d.granularity, true);
    drawChart('ops-cancel', { type: 'line', data: { labels: c.labels, datasets: [{ label: 'Annulations et retours', data: c.rate, borderColor: t.series[4], backgroundColor: withAlpha(t.series[4], 0.12), fill: true, borderWidth: 2.2, tension: 0.3, pointRadius: 0, pointHoverRadius: 4, fmt: pct }] }, options: co },
      { headers: ['Période', 'Commandes', 'Taux'], rows: c.labels.map((l, i) => [formatDate(l, d.granularity, true), int(c.orders[i]), pct(c.rate[i])]) }, { empty: c.orders.every((v) => v === 0) });
    body('ops-reasons', c.reasons.length ? table(['Motif', 'Occurrences'], c.reasons.map((r) => [r.reason, int(r.n)]), 'Motifs') : plain('Aucun motif saisi.'));
    body('ops-blocked', d.blocked.count ? table(['Commande', 'Client', 'Statut', 'Ancienneté (jours)'], d.blocked.items.map((b) => [b.ref, b.name, b.status, int(b.age_days)]), 'Commandes bloquées') : plain('Aucune commande bloquée.'));
    note('ops-blocked', 'Règles : ' + Object.keys(d.blocked.rules).map((k) => k + ' depuis plus de ' + d.blocked.rules[k] + ' j').join(', ') + (d.blocked.count > d.blocked.items.length ? ' · ' + d.blocked.count + ' au total, les plus anciennes sont listées.' : '.'));
  }

  const RENDER = { 'sales-detail': renderSales, products: renderProducts, clients: renderClients, geo: renderGeo, ops: renderOps };

  /* --- chargement, onglets, filtres ---------------------------------------------------------------------------- */
  const params = () => new URLSearchParams({ range: state.range, compare: state.compare, granularity: state.granularity }).toString() + (state.tab === 'products' && state.category ? '&category=' + encodeURIComponent(state.category) : '');
  const keyOf = () => state.tab + '?' + params();

  function applyVisibility() {
    root.querySelectorAll('[data-an-for]').forEach((n) => { n.hidden = !n.dataset.anFor.split(' ').includes(state.tab); });
    root.querySelectorAll('[data-an-tab]').forEach((b) => { const on = b.dataset.anTab === state.tab; b.setAttribute('aria-selected', on ? 'true' : 'false'); b.tabIndex = on ? 0 : -1; });
    root.querySelectorAll('[data-an-pane]').forEach((p) => { p.hidden = p.dataset.anPane !== state.tab; });
    root.querySelectorAll('[data-an-set]').forEach((b) => b.setAttribute('aria-pressed', state[b.dataset.anSet] === b.dataset.value ? 'true' : 'false'));
  }

  function remember() {
    const url = new URL(window.location.href);
    ['tab', 'range', 'compare', 'granularity'].forEach((k) => url.searchParams.set(k, state[k]));
    if (state.category) { url.searchParams.set('category', state.category); } else { url.searchParams.delete('category'); }
    window.history.replaceState(null, '', url);
    const ctx = { 7: '7 derniers jours', 30: '30 derniers jours', 90: '90 derniers jours', 365: '12 derniers mois' }[state.range];
    q('[data-an-context]').textContent = 'Période : ' + ctx;
  }

  async function load(force) {
    applyVisibility(); remember();
    const key = keyOf(), pane = q('[data-an-pane="' + state.tab + '"]');
    q('[data-an-error]').hidden = true;
    if (force) { cache.delete(key); }
    if (!cache.has(key)) {
      if (controller) { controller.abort(); }
      controller = new AbortController();
      pane.setAttribute('aria-busy', 'true'); pane.classList.add('is-loading');
      try {
        const url = root.dataset.api.replace(/\/[^/]+$/, '/' + state.tab) + '?' + params();
        cache.set(key, await getJSON(url, { signal: controller.signal }));
      } catch (err) {
        pane.removeAttribute('aria-busy'); pane.classList.remove('is-loading');
        if (err.name === 'AbortError') { return; }
        q('[data-an-error] p').textContent = 'Chargement impossible (' + err.message + ').'; q('[data-an-error]').hidden = false;
        return;
      }
      pane.removeAttribute('aria-busy'); pane.classList.remove('is-loading');
    }
    RENDER[state.tab](cache.get(key), theme());
    q('[data-an-updated]').textContent = 'Mis à jour à ' + new Date().toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' });
  }

  root.querySelectorAll('[data-an-tab]').forEach((b, i, all) => {
    b.addEventListener('click', () => { state.tab = b.dataset.anTab; load(false); });
    b.addEventListener('keydown', (e) => {
      const step = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0;
      if (!step) { return; }
      e.preventDefault(); const next = all[(i + step + all.length) % all.length]; next.focus(); state.tab = next.dataset.anTab; load(false);
    });
  });
  root.querySelectorAll('[data-an-set]').forEach((b) => b.addEventListener('click', () => {
    if (state[b.dataset.anSet] === b.dataset.value) { return; }
    state[b.dataset.anSet] = b.dataset.value; load(false);
  }));
  q('[data-an-category]').addEventListener('change', (e) => { state.category = e.target.value; load(false); });
  q('[data-an-refresh]').addEventListener('click', () => load(true));
  q('[data-an-retry]').addEventListener('click', () => load(true));
  root.addEventListener('click', (e) => {
    const tbl = e.target.closest('[data-an-table]'), full = e.target.closest('[data-an-full]');
    if (tbl) {
      const p = tbl.closest('[data-an-panel]'), open = tbl.getAttribute('aria-pressed') !== 'true';
      tbl.setAttribute('aria-pressed', open ? 'true' : 'false'); tbl.querySelector('[data-label]').textContent = open ? 'Voir le graphique' : 'Voir en tableau';
      p.querySelector('[data-an-tablebox]').hidden = !open; p.querySelector('[data-an-stage]').hidden = open;
      const c = charts[p.dataset.anPanel]; if (!open && c) { c.resize(); }
    }
    if (full) {
      const p = full.closest('[data-an-panel]');
      if (document.fullscreenElement) { document.exitFullscreen(); } else if (p.requestFullscreen) { p.requestFullscreen(); }
    }
  });
  document.addEventListener('fullscreenchange', () => Object.values(charts).forEach((c) => c.resize()));
  onThemeChange(() => { const key = keyOf(); if (cache.has(key)) { RENDER[state.tab](cache.get(key), theme()); } });
  load(false);
}
