/* Courbe « Chiffre d'affaires dans le temps » : données de GET /admin/api/analytics/sales, période, granularité, comparaison,
   indicateur, tableau de données alternatif. Gabarit : templates/admin/analytics.html ([data-trend]). Aucun HTML injecté (DOM). */
import { getJSON } from './api.js';
import { Chart, theme, reducedMotion, withAlpha, compact, formatValue, formatPct, formatDate, onThemeChange } from './charts.js';

const METRICS = { revenue: 'Chiffre d’affaires', orders: 'Commandes' };
const ALLOWED = { range: ['7', '30', '90', '365'], granularity: ['day', 'week', 'month'], compare: ['none', 'prev', 'year'], metric: ['revenue', 'orders'] };
const FONT = { family: "'DM Sans', system-ui, sans-serif", size: 12 };

const el = (tag, text, cls) => { const n = document.createElement(tag); if (text !== undefined) { n.textContent = text; } if (cls) { n.className = cls; } return n; };

export function initTrends() {
  document.querySelectorAll('[data-trend]').forEach(mount);
}

function mount(root) {
  const q = (s) => root.querySelector(s);
  const stage = q('[data-trend-stage]'), canvas = q('canvas'), summary = q('[data-trend-summary]');
  const tableBox = q('[data-trend-tablebox]'), tableBtn = q('[data-trend-table]'), errBox = q('[data-trend-error]');
  const external = root.hasAttribute('data-trend-external');     // piloté par la barre de période du tableau de bord (événement adm:period)
  const params = new URLSearchParams(window.location.search);
  const pick = (name, fallback) => (!external && ALLOWED[name].includes(params.get(name)) ? params.get(name) : fallback);
  const asRange = (r) => String(Math.max(7, Number(r) || 30));     // l'API des courbes commence à 7 jours
  const range = pick('range', ALLOWED.range.includes(asRange(root.dataset.range)) ? asRange(root.dataset.range) : '30');
  const state = { range, granularity: pick('granularity', range === '365' ? 'week' : 'day'), compare: pick('compare', root.dataset.compare || 'none'), metric: pick('metric', 'revenue') };
  let chart = null, data = null, controller = null;

  function syncControls() {
    root.querySelectorAll('[data-set]').forEach((btn) => btn.setAttribute('aria-pressed', state[btn.dataset.set] === btn.dataset.value ? 'true' : 'false'));
  }

  function remember() {                                      // filtres dans l'URL : la vue est partageable
    if (external) { return; }
    const url = new URL(window.location.href);
    Object.keys(state).forEach((k) => url.searchParams.set(k, state[k]));
    window.history.replaceState(null, '', url);
  }

  function datasets(t) {
    const cur = data.series.find((s) => s.key === state.metric), unit = cur.unit;
    const sets = [{
      label: METRICS[state.metric], unit, data: cur.values, borderColor: t.series[0], borderWidth: 2.4, tension: 0.35, pointRadius: 0, pointHoverRadius: 5,
      pointHoverBackgroundColor: t.series[0], pointHoverBorderColor: t.surface, pointHoverBorderWidth: 2, fill: true,
      backgroundColor: (ctx) => {                              // dégradé : couleur de la série -> 0 % d'opacité
        const a = ctx.chart.chartArea;
        if (!a) { return withAlpha(t.series[0], 0.12); }
        const g = ctx.chart.ctx.createLinearGradient(0, a.top, 0, a.bottom);
        g.addColorStop(0, withAlpha(t.series[0], 0.28)); g.addColorStop(1, withAlpha(t.series[0], 0));
        return g;
      },
    }];
    if (data.compare_series) {
      const c = data.compare_series.find((s) => s.key === state.metric);
      sets.push({ label: METRICS[state.metric] + ' (comparaison)', unit, data: c.values, compareLabels: c.labels, borderColor: t.series[1], borderWidth: 2, borderDash: [6, 5],
                  tension: 0.35, pointRadius: 0, pointHoverRadius: 4, pointHoverBackgroundColor: t.series[1], pointHoverBorderColor: t.surface, fill: false });
    }
    return sets;
  }

  function options(t) {
    return {
      responsive: true, maintainAspectRatio: false, spanGaps: false,
      animation: reducedMotion() ? false : { duration: 500, easing: 'easeOutCubic' },
      interaction: { mode: 'index', intersect: false },
      plugins: {
        legend: { position: 'bottom', labels: { color: t.axis, usePointStyle: true, pointStyle: 'line', boxWidth: 28, font: FONT } },
        tooltip: {
          backgroundColor: t.surface, titleColor: t.text, bodyColor: t.text, borderColor: t.border, borderWidth: 1, padding: 10, boxPadding: 4,
          titleFont: Object.assign({}, FONT, { weight: '700' }), bodyFont: FONT,
          callbacks: {
            title: (items) => formatDate(data.labels[items[0].dataIndex], data.granularity, true),
            label: (item) => {
              const cmp = item.dataset.compareLabels, when = cmp && cmp[item.dataIndex] ? ' (' + formatDate(cmp[item.dataIndex], data.granularity) + ')' : '';
              return ' ' + item.dataset.label.replace(' (comparaison)', '') + when + ' : ' + formatValue(item.raw, item.dataset.unit);
            },
          },
        },
      },
      scales: {
        x: { grid: { display: false }, border: { color: t.grid }, ticks: { color: t.axis, font: FONT, maxRotation: 0, autoSkip: true, maxTicksLimit: 8, callback(v) { return formatDate(data.labels[v], data.granularity); } } },
        y: { beginAtZero: true, grid: { color: t.grid }, border: { display: false }, ticks: { color: t.axis, font: FONT, maxTicksLimit: 6, callback: (v) => compact(v) } },
      },
    };
  }

  function describe() {
    const tot = data.totals, parts = [formatValue(tot.revenue, 'MAD') + ' · ' + formatValue(tot.orders) + ' commande(s) · panier moyen ' + formatValue(tot.basket, 'MAD')];
    if (data.compare) { parts.push(formatPct(tot.delta_revenue_pct) + ' de chiffre d’affaires et ' + formatPct(tot.delta_orders_pct) + ' de commandes face à la comparaison'); }
    summary.textContent = parts.join(' — ');
    canvas.setAttribute('aria-label', METRICS[state.metric] + ' du ' + formatDate(data.range.from, 'day', true) + ' au ' + formatDate(data.range.to, 'day', true) + '. ' + summary.textContent + '. Détail : bouton « Voir en tableau ».');
  }

  function renderTable() {
    const table = el('table', undefined, 'admin-table'), head = el('tr');
    const cols = ['Période', 'Chiffre d’affaires (MAD)', 'Commandes'].concat(data.compare ? ['Période comparée', 'CA comparé (MAD)', 'Commandes comparées'] : []);
    cols.forEach((c) => { const th = el('th', c); th.scope = 'col'; head.appendChild(th); });
    const thead = el('thead'); thead.appendChild(head); table.appendChild(thead);
    const body = el('tbody');
    data.labels.forEach((label, i) => {
      const tr = el('tr');
      tr.appendChild(el('td', formatDate(label, data.granularity, true)));
      tr.appendChild(el('td', formatValue(data.series[0].values[i])));
      tr.appendChild(el('td', formatValue(data.series[1].values[i])));
      if (data.compare_series) {
        const [cr, co] = data.compare_series;
        tr.appendChild(el('td', cr.labels[i] ? formatDate(cr.labels[i], data.granularity, true) : '—'));
        tr.appendChild(el('td', formatValue(cr.values[i])));
        tr.appendChild(el('td', formatValue(co.values[i])));
      }
      body.appendChild(tr);
    });
    table.appendChild(body);
    const caption = el('caption', 'Données du graphique : chiffre d’affaires et commandes par période', 'sr-only');
    table.insertBefore(caption, thead);
    tableBox.replaceChildren(table);
  }

  function draw() {
    const empty = data.totals.orders === 0;
    stage.classList.toggle('is-empty', empty);
    q('[data-trend-empty]').hidden = !empty;
    describe(); renderTable();
    const t = theme();
    if (!chart) {
      chart = new Chart(canvas, { type: 'line', data: { labels: data.labels, datasets: datasets(t) }, options: options(t) });
    } else {
      chart.data.labels = data.labels; chart.data.datasets = datasets(t); chart.options = options(t); chart.update();
    }
  }

  async function load() {
    if (controller) { controller.abort(); }
    controller = new AbortController();
    errBox.hidden = true; stage.classList.add('is-loading'); root.setAttribute('aria-busy', 'true');
    const qs = new URLSearchParams({ range: state.range, compare: state.compare, granularity: state.granularity });
    try {
      data = (await getJSON(root.dataset.trend + '?' + qs, { signal: controller.signal })).trend;
      draw();
    } catch (err) {
      if (err.name === 'AbortError') { return; }
      errBox.querySelector('p').textContent = 'Impossible de charger la courbe (' + err.message + ').';
      errBox.hidden = false;
    } finally {
      stage.classList.remove('is-loading'); root.removeAttribute('aria-busy');
    }
  }

  root.querySelectorAll('[data-set]').forEach((btn) => btn.addEventListener('click', () => {
    const key = btn.dataset.set;
    if (state[key] === btn.dataset.value) { return; }
    state[key] = btn.dataset.value; syncControls(); remember();
    if (key === 'metric' && data) { draw(); } else { load(); }                  // l'indicateur ne demande pas de nouvel appel
  }));
  tableBtn.addEventListener('click', () => {
    const open = tableBtn.getAttribute('aria-pressed') !== 'true';
    tableBtn.setAttribute('aria-pressed', open ? 'true' : 'false');
    tableBtn.querySelector('[data-label]').textContent = open ? 'Voir le graphique' : 'Voir en tableau';
    tableBox.hidden = !open; stage.hidden = open;
    if (!open && chart) { chart.resize(); }
  });
  q('[data-trend-retry]').addEventListener('click', load);
  document.addEventListener('adm:period', (e) => {
    if (!external) { return; }
    state.range = asRange(e.detail.range); state.compare = e.detail.compare; syncControls(); load();
  });
  onThemeChange(() => { if (chart && data) { const t = theme(); chart.data.datasets = datasets(t); chart.options = options(t); chart.update('none'); } });

  syncControls();
  load();
}
