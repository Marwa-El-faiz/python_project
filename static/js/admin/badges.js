/* Badges du menu : rafraîchis toutes les 60 s via GET /admin/api/badges ; en pause quand l'onglet est masqué. */
import { getJSON } from './api.js';

export function initBadges(url, interval = 60000) {
  if (!url || !document.querySelector('[data-badge]')) { return; }
  let last = Date.now(), busy = false;
  const apply = (data) => {
    document.querySelectorAll('[data-badge]').forEach((el) => {
      const n = Number(data[el.dataset.badge]) || 0;
      const label = el.querySelector('.n');
      if (label) { label.textContent = n > 99 ? '99+' : String(n); }
      el.hidden = n === 0;
    });
  };
  async function refresh() {
    if (busy || document.hidden) { return; }                 // onglet masqué : on ne sollicite pas le serveur
    busy = true;
    try { apply(await getJSON(url)); last = Date.now(); } catch (e) { /* silencieux : prochaine tentative dans 60 s */ } finally { busy = false; }
  }
  setInterval(refresh, interval);
  document.addEventListener('visibilitychange', () => { if (!document.hidden && Date.now() - last >= interval) { refresh(); } });
}
