/* Menu « Exporter » (templates/admin/_ui.html) : menu accessible (flèches, Échap), téléchargement par fetch avec état de chargement,
   toast de réussite ou d'erreur avec « Réessayer ». Aucun nouvel onglet. */
import { toast } from './ui.js';

const RANGE_LABELS = { 0: 'depuis le début', 1: 'aujourd’hui', 7: '7 derniers jours', 30: '30 derniers jours', 90: '90 derniers jours', 365: '12 derniers mois' };

function fileNameOf(res, fallback) {
  const m = /filename="?([^";]+)"?/i.exec(res.headers.get('Content-Disposition') || '');
  return m ? m[1] : fallback;
}

async function download(url) {
  const res = await fetch(url, { credentials: 'same-origin', headers: { 'X-Requested-With': 'fetch' } });
  if (res.status === 401) { window.location.reload(); throw new Error('Session expirée'); }
  if (!res.ok) {
    let message = 'Erreur ' + res.status;
    try { const body = await res.json(); if (body && body.error) { message = body.error; } } catch (e) { /* corps non JSON */ }
    throw new Error(message);
  }
  const blob = await res.blob(), name = fileNameOf(res, 'export.csv'), link = document.createElement('a'), href = URL.createObjectURL(blob);
  link.href = href; link.download = name; link.hidden = true;
  document.body.appendChild(link); link.click(); link.remove();
  setTimeout(() => URL.revokeObjectURL(href), 2000);
  return name;
}

function mount(root) {
  const toggle = root.querySelector('[data-export-toggle]'), pop = root.querySelector('[data-export-toggle] ~ .adm-export-pop');
  const items = () => Array.from(pop.querySelectorAll('[role="menuitem"]'));
  const follow = root.hasAttribute('data-export-follow-range');

  function currentRange() {                                  // tableau de bord : la période choisie est dans l'URL (?range=)
    const r = new URLSearchParams(window.location.search).get('range');
    return r !== null && Object.prototype.hasOwnProperty.call(RANGE_LABELS, r) ? r : null;
  }
  function refreshContext() {
    const r = currentRange();
    if (!follow || r === null) { return; }
    pop.querySelectorAll('[data-dataset]').forEach((b) => { const u = new URL(b.dataset.exportUrl, window.location.origin); u.searchParams.set('range', r); b.dataset.exportUrl = u.pathname + u.search; });
    pop.querySelector('[data-export-context]').textContent = 'Période : ' + RANGE_LABELS[r] + ' · Comparaison : non incluse';
  }
  function open() { refreshContext(); pop.hidden = false; toggle.setAttribute('aria-expanded', 'true'); }
  function close(refocus) { pop.hidden = true; toggle.setAttribute('aria-expanded', 'false'); if (refocus) { toggle.focus(); } }
  function move(step) {
    const list = items(), at = list.indexOf(document.activeElement);
    list[(at + step + list.length) % list.length].focus();
  }

  async function run(button) {
    const url = button.dataset.exportUrl;
    close(false);
    toggle.disabled = true; toggle.setAttribute('aria-busy', 'true'); toggle.classList.add('is-busy');
    try {
      const name = await download(url);
      toast('Export prêt — ' + name, { tone: 'success' });
    } catch (err) {
      toast('Export impossible : ' + err.message, { tone: 'error', action: { label: 'Réessayer', onClick: () => run(button) } });
    } finally {
      toggle.disabled = false; toggle.removeAttribute('aria-busy'); toggle.classList.remove('is-busy');
    }
  }

  toggle.addEventListener('click', () => { if (pop.hidden) { open(); } else { close(false); } });
  toggle.addEventListener('keydown', (e) => { if (e.key === 'ArrowDown') { e.preventDefault(); open(); items()[0].focus(); } });
  pop.addEventListener('keydown', (e) => {
    if (e.key === 'ArrowDown') { e.preventDefault(); move(1); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); move(-1); }
    else if (e.key === 'Home') { e.preventDefault(); items()[0].focus(); }
    else if (e.key === 'End') { e.preventDefault(); items()[items().length - 1].focus(); }
    else if (e.key === 'Escape') { e.preventDefault(); close(true); }
    else if (e.key === 'Tab') { close(false); }
  });
  pop.addEventListener('click', (e) => {
    const button = e.target.closest('[role="menuitem"]');
    if (!button) { return; }
    if (button.hasAttribute('data-export-print')) { close(false); window.print(); } else { run(button); }
  });
  document.addEventListener('click', (e) => { if (!pop.hidden && !root.contains(e.target)) { close(false); } });
}

export function initExports() {
  document.querySelectorAll('[data-export]').forEach(mount);
}
