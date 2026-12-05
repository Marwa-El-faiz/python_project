/* Socle des graphiques : Chart.js local (aucun CDN), couleurs lues dans les jetons CSS --viz-*, formats français, thème suivi en direct. */
import { Chart } from '../../vendor/chartjs/chart-4.4.7.esm.js';

export { Chart };

const css = (name, fallback) => getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback;

/* Couleurs du thème courant : un seul endroit pour les changer (admin.css, section 1 et 2). */
export function theme() {
  return {
    series: [css('--viz-1', '#14213d'), css('--viz-2', '#fca311'), css('--viz-3', '#3a6ea5'), css('--viz-4', '#2a9d8f'), css('--viz-5', '#e76f51'), css('--viz-6', '#6d597a')],
    grid: css('--viz-grid', 'rgba(20,33,61,.1)'), axis: css('--viz-axis', 'rgba(28,35,51,.62)'),
    surface: css('--surface', '#ffffff'), text: css('--text', '#1c2333'), border: css('--border-strong', '#cfd3dc'),
  };
}

export const reducedMotion = () => !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);

/* '#rrggbb' ou 'rgb(...)' -> 'rgba(..., a)' (dégradé sous les courbes : de la couleur à 0 % d'opacité). */
export function withAlpha(color, alpha) {
  const hex = /^#([0-9a-f]{6})$/i.exec(color);
  if (hex) {
    const n = parseInt(hex[1], 16);
    return 'rgba(' + (n >> 16) + ',' + ((n >> 8) & 255) + ',' + (n & 255) + ',' + alpha + ')';
  }
  const rgb = /^rgba?\(([^)]+)\)$/i.exec(color);
  return rgb ? 'rgba(' + rgb[1].split(',').slice(0, 3).join(',') + ',' + alpha + ')' : color;
}

/* Formats localisés (espaces insécables, « MAD »). */
const NF = new Intl.NumberFormat('fr-FR', { maximumFractionDigits: 0 });
const NF2 = new Intl.NumberFormat('fr-FR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const COMPACT = new Intl.NumberFormat('fr-FR', { notation: 'compact', maximumFractionDigits: 1 });
export const compact = (v) => COMPACT.format(v);
export function formatValue(v, unit) {
  if (v === null || v === undefined) { return 'Aucune donnée'; }
  const txt = Number.isInteger(v) ? NF.format(v) : NF2.format(v);
  return unit === 'MAD' ? txt + '\u00a0MAD' : txt;
}
export function formatPct(p) {
  if (p === null || p === undefined) { return 'n/d'; }
  return (p > 0 ? '+' : p < 0 ? '\u2212' : '') + Math.abs(p).toLocaleString('fr-FR', { maximumFractionDigits: 1 }) + '\u00a0%';
}

/* Dates ISO ('AAAA-MM-JJ') affichées en UTC pour éviter tout décalage de fuseau. */
const DATE = (opts) => new Intl.DateTimeFormat('fr-FR', Object.assign({ timeZone: 'UTC' }, opts));
const D_SHORT = DATE({ day: 'numeric', month: 'short' });
const D_LONG = DATE({ weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' });
const D_MONTH = DATE({ month: 'short', year: 'numeric' });
const D_MONTH_LONG = DATE({ month: 'long', year: 'numeric' });
const asDate = (iso) => new Date(iso + 'T00:00:00Z');
export function formatDate(iso, granularity, long) {
  if (!iso) { return ''; }
  const d = asDate(iso);
  if (granularity === 'month') { return (long ? D_MONTH_LONG : D_MONTH).format(d); }
  if (granularity === 'week') { return (long ? 'Semaine du ' : 'Sem. ') + D_SHORT.format(d); }
  return (long ? D_LONG : D_SHORT).format(d);
}

/* Appelle `cb` quand le thème clair/sombre change (attribut data-theme posé par theme.js). */
export function onThemeChange(cb) {
  new MutationObserver(cb).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
}

/* Tableau de données alternatif d'un graphique (DOM, sans HTML injecté) : headers = en-têtes, rows = lignes de textes. */
export function makeTable(headers, rows, caption) {
  const table = document.createElement('table'), thead = document.createElement('thead'), head = document.createElement('tr'), body = document.createElement('tbody');
  table.className = 'admin-table';
  const cap = document.createElement('caption'); cap.className = 'sr-only'; cap.textContent = caption; table.appendChild(cap);
  headers.forEach((h) => { const th = document.createElement('th'); th.scope = 'col'; th.textContent = h; head.appendChild(th); });
  thead.appendChild(head); table.appendChild(thead);
  rows.forEach((r) => { const tr = document.createElement('tr'); r.forEach((c) => { const td = document.createElement('td'); td.textContent = c; tr.appendChild(td); }); body.appendChild(tr); });
  table.appendChild(body);
  return table;
}

/* Options communes (axes, grille, légende, infobulle) ; une série peut porter `fmt(valeur)` pour formater l'infobulle et `aux: true` pour être masquée. */
export function baseOptions(t, { legend = true, yTitle = '', yMax, indexAxis } = {}) {
  const font = { family: "'DM Sans', system-ui, sans-serif", size: 12 };
  const valueAxis = { beginAtZero: true, grid: { color: t.grid }, border: { display: false }, ticks: { color: t.axis, font, maxTicksLimit: 6, callback: (v) => compact(v) },
                      title: { display: !!yTitle, text: yTitle, color: t.axis, font }, max: yMax };
  const catAxis = { grid: { display: false }, border: { color: t.grid }, ticks: { color: t.axis, font, maxRotation: 0, autoSkip: true, maxTicksLimit: indexAxis === 'y' ? 12 : 8 } };
  return {
    responsive: true, maintainAspectRatio: false, indexAxis,
    animation: reducedMotion() ? false : { duration: 500, easing: 'easeOutCubic' },
    interaction: { mode: indexAxis === 'y' ? 'nearest' : 'index', intersect: false },
    plugins: {
      legend: { display: legend, position: 'bottom', labels: { color: t.axis, usePointStyle: true, pointStyle: 'line', boxWidth: 28, font, filter: (item, data) => !data.datasets[item.datasetIndex].aux } },
      tooltip: { backgroundColor: t.surface, titleColor: t.text, bodyColor: t.text, borderColor: t.border, borderWidth: 1, padding: 10, titleFont: Object.assign({}, font, { weight: '700' }), bodyFont: font,
                 filter: (item) => !item.dataset.aux,
                 callbacks: { label: (item) => ' ' + (item.dataset.label || '') + ' : ' + (item.dataset.fmt ? item.dataset.fmt(item.raw) : item.formattedValue) } },
    },
    scales: indexAxis === 'y' ? { x: valueAxis, y: catAxis } : { x: catAxis, y: valueAxis },
  };
}
