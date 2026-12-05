/* Tableau de bord : période et comparaison, actualisation sans rechargement (bouton + toutes les 60 s, en pause onglet masqué),
   cartes KPI, alertes, donut des statuts, listes. Les textes (valeurs, deltas) sont formatés par le serveur : on les affiche tels quels. */
import { getJSON } from './api.js';
import { Chart, theme, reducedMotion, onThemeChange, formatDate } from './charts.js';

const EVERY = 60000;
const el = (tag, text, cls) => { const n = document.createElement(tag); if (text !== undefined) { n.textContent = text; } if (cls) { n.className = cls; } return n; };
const initials = (name) => name.split(/\s+/).slice(0, 2).map((w) => w.charAt(0)).join('').toUpperCase();

export function initDashboard() {
  const root = document.querySelector('[data-dashboard]');
  if (!root) { return; }
  const q = (s) => root.querySelector(s);
  const state = { range: root.dataset.range, compare: root.dataset.compare };
  const errBox = q('[data-dash-error]');
  let chart = null, controller = null, lastLoad = Date.now(), current = null;

  /* --- rendu ------------------------------------------------------------------------------------------------ */
  function renderContext(d) {
    const span = (r) => formatDate(r.from, 'day') + ' au ' + formatDate(r.to, 'day');
    q('[data-dash-context]').textContent = 'Période : ' + span(d.range) + (d.compare ? ' · Comparaison : ' + span(d.compare) : ' · Comparaison : aucune');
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

  function renderAlerts(d) {
    const box = q('[data-alerts]');
    box.replaceChildren(...d.alerts.map((a) => {
      const link = el('a', undefined, 'adm-alert prio-' + a.priority);
      link.href = a.url;
      link.append(el('b', String(a.count)), el('span', a.text), el('em', a.priority === 'high' ? 'Priorité haute' : 'À traiter'));
      return link;
    }));
    box.hidden = d.alerts.length === 0;
  }

  function renderStatuses(d) {
    const total = d.statuses.reduce((n, s) => n + s.count, 0), colors = theme().series;
    q('[data-status-total]').textContent = String(total);
    q('[data-status-empty]').hidden = d.statuses.length > 0;
    q('[data-status-list]').replaceChildren(...d.statuses.map((s, i) => {
      const li = el('li'), a = el('a');
      a.href = s.url;
      a.append(el('i', undefined, 'sw sw-' + (i % 6 + 1)), el('span', s.status), el('b', String(s.count)));
      li.appendChild(a);
      return li;
    }));
    const canvas = q('[data-status-chart]');
    const dataset = { data: d.statuses.map((s) => s.count), backgroundColor: d.statuses.map((_, i) => colors[i % 6]), borderColor: theme().surface, borderWidth: 2, hoverOffset: 6 };
    const labels = d.statuses.map((s) => s.status);
    if (!chart) {
      chart = new Chart(canvas, { type: 'doughnut', data: { labels, datasets: [dataset] }, options: {
        responsive: true, maintainAspectRatio: false, cutout: '68%', animation: reducedMotion() ? false : { duration: 500 },
        plugins: { legend: { display: false }, tooltip: { backgroundColor: theme().surface, titleColor: theme().text, bodyColor: theme().text, borderColor: theme().border, borderWidth: 1,
          callbacks: { label: (item) => ' ' + item.label + ' : ' + item.raw + ' commande(s)' } } },
        onHover: (e, items) => { e.native.target.style.cursor = items.length ? 'pointer' : 'default'; },
        onClick: (e, items) => { if (items.length && current) { window.location.assign(current.statuses[items[0].index].url); } },   // clic = liste filtrée
      } });
    } else {
      chart.data.labels = labels; chart.data.datasets = [dataset]; chart.update();
    }
  }

  function renderLists(d) {
    q('[data-top-list]').replaceChildren(...d.top.map((p) => {
      const li = el('li'), a = el('a', p.name);
      a.href = p.url;
      li.append(a, el('span', p.qty + ' vendu(s)'), el('b', p.revenue));
      return li;
    }));
    q('[data-top-empty]').hidden = d.top.length > 0;
    q('[data-recent-list]').replaceChildren(...d.recent.map((o) => {
      const li = el('li'), a = el('a');
      a.href = o.url;
      a.append(el('b', o.ref), el('span', o.name));
      li.append(el('span', initials(o.name), 'adm-ini'), a, el('span', o.status, 'adm-pill'), el('b', o.total, 'adm-recent-total'), el('span', o.ago, 'muted'));
      li.firstChild.setAttribute('aria-hidden', 'true');
      return li;
    }));
    q('[data-recent-empty]').hidden = d.recent.length > 0;
  }

  function render(d) {
    current = d;
    renderContext(d); renderKpis(d); renderAlerts(d); renderStatuses(d); renderLists(d);
    q('[data-dash-updated]').textContent = 'Mis à jour à ' + new Date().toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' });
  }

  /* --- chargement ------------------------------------------------------------------------------------------- */
  function syncControls() {
    root.querySelectorAll('[data-dash-set]').forEach((b) => b.setAttribute('aria-pressed', state[b.dataset.dashSet] === b.dataset.value ? 'true' : 'false'));
  }

  function remember() {
    const url = new URL(window.location.href);
    url.searchParams.set('range', state.range); url.searchParams.set('compare', state.compare);
    window.history.replaceState(null, '', url);
  }

  async function load() {
    if (controller) { controller.abort(); }
    controller = new AbortController();
    errBox.hidden = true; root.classList.add('is-loading'); root.setAttribute('aria-busy', 'true');
    document.dispatchEvent(new CustomEvent('adm:period', { detail: { range: Number(state.range), compare: state.compare } }));   // la courbe suit
    try {
      render(await getJSON(root.dataset.api + '?' + new URLSearchParams(state), { signal: controller.signal }));
      lastLoad = Date.now();
    } catch (err) {
      if (err.name === 'AbortError') { return; }
      errBox.querySelector('p').textContent = 'Actualisation impossible (' + err.message + ').';
      errBox.hidden = false;
    } finally {
      root.classList.remove('is-loading'); root.removeAttribute('aria-busy');
    }
  }

  root.querySelectorAll('[data-dash-set]').forEach((b) => b.addEventListener('click', () => {
    if (state[b.dataset.dashSet] === b.dataset.value) { return; }
    state[b.dataset.dashSet] = b.dataset.value; syncControls(); remember(); load();
  }));
  q('[data-dash-refresh]').addEventListener('click', load);
  q('[data-dash-retry]').addEventListener('click', load);
  setInterval(() => { if (!document.hidden) { load(); } }, EVERY);
  document.addEventListener('visibilitychange', () => { if (!document.hidden && Date.now() - lastLoad > EVERY) { load(); } });
  onThemeChange(() => { if (current) { chart.destroy(); chart = null; renderStatuses(current); } });

  /* données initiales déjà dans la page (rendu serveur) : donut immédiat, sans appel réseau */
  try { render(JSON.parse(document.getElementById('dash-data').textContent)); } catch (e) { load(); }
}
