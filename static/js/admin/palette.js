/* Recherche globale / palette de commandes (Ctrl+K ou Cmd+K) : pages, commandes, produits, clients.
   Résultats servis par GET /admin/api/search ; navigation au clavier ; rendu en DOM (textContent) : jamais de HTML injecté. */
import { getJSON } from './api.js';

export function initPalette(url) {
  const box = document.getElementById('adm-palette');
  const input = document.getElementById('adm-palette-input');
  const list = document.getElementById('adm-palette-list');
  const status = document.getElementById('adm-palette-status');
  if (!box || !input || !list || !url) { return; }
  const isMac = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);
  document.querySelectorAll('[data-kbd]').forEach((k) => { k.textContent = isMac ? 'Cmd K' : 'Ctrl K'; });

  let options = [], active = -1, controller = null, timer = null, lastFocus = null;

  function setActive(i) {
    if (options[active]) { options[active].setAttribute('aria-selected', 'false'); options[active].classList.remove('is-active'); }
    active = options.length ? (i + options.length) % options.length : -1;
    if (options[active]) {
      options[active].setAttribute('aria-selected', 'true');
      options[active].classList.add('is-active');
      input.setAttribute('aria-activedescendant', options[active].id);
      options[active].scrollIntoView({ block: 'nearest' });
    } else { input.removeAttribute('aria-activedescendant'); }
  }

  function message(text) {
    const p = document.createElement('p');
    p.className = 'adm-palette-empty';
    p.textContent = text;
    list.replaceChildren(p);
    options = [];
    setActive(-1);
    status.textContent = text;
  }

  function render(data, q) {
    list.replaceChildren();
    options = [];
    data.groups.forEach((g) => {
      const wrap = document.createElement('div');
      wrap.setAttribute('role', 'group');
      wrap.setAttribute('aria-label', g.label);
      const head = document.createElement('div');
      head.className = 'adm-palette-group';
      head.setAttribute('aria-hidden', 'true');
      head.textContent = g.label;
      wrap.appendChild(head);
      g.items.forEach((it) => {
        const a = document.createElement('a');
        a.className = 'adm-palette-item';
        a.href = it.url;
        a.id = 'adm-opt-' + options.length;
        a.setAttribute('role', 'option');
        a.setAttribute('aria-selected', 'false');
        const t = document.createElement('span');
        t.textContent = it.title;
        const s = document.createElement('small');
        s.textContent = it.subtitle || '';
        a.append(t, s);
        a.addEventListener('mousemove', () => { const i = options.indexOf(a); if (i !== active) { setActive(i); } });
        wrap.appendChild(a);
        options.push(a);
      });
      if (g.has_more) {
        const more = document.createElement('div');
        more.className = 'adm-palette-more';
        more.textContent = 'Affinez la recherche pour voir plus de résultats.';
        wrap.appendChild(more);
      }
      list.appendChild(wrap);
    });
    if (!options.length) { message(q ? 'Aucun résultat pour « ' + q + ' ».' : 'Tapez pour rechercher.'); return; }
    setActive(0);
    status.textContent = options.length + (options.length > 1 ? ' résultats' : ' résultat');
  }

  async function load(q) {
    if (controller) { controller.abort(); }
    controller = new AbortController();
    try { render(await getJSON(url + '?q=' + encodeURIComponent(q), { signal: controller.signal }), q); }
    catch (err) { if (err.name !== 'AbortError') { message('Recherche indisponible : ' + err.message); } }
  }

  function show() {
    lastFocus = document.activeElement;
    box.hidden = false;
    document.body.classList.add('adm-modal-open');
    input.value = '';
    load('');
    input.focus();
  }
  function hide() {
    if (box.hidden) { return; }
    if (controller) { controller.abort(); }
    box.hidden = true;
    document.body.classList.remove('adm-modal-open');
    if (lastFocus && lastFocus.focus) { lastFocus.focus(); }
  }

  document.addEventListener('click', (e) => { if (e.target.closest('[data-palette-open]')) { show(); } });
  document.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); if (box.hidden) { show(); } else { hide(); } }
  });
  box.addEventListener('mousedown', (e) => { if (e.target === box) { hide(); } });
  input.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(() => load(input.value.trim()), 150); });
  input.addEventListener('keydown', (e) => {
    if (e.key === 'ArrowDown') { e.preventDefault(); setActive(active + 1); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setActive(active - 1); }
    else if (e.key === 'Enter') { e.preventDefault(); if (options[active]) { window.location.href = options[active].href; } }
    else if (e.key === 'Escape') { e.preventDefault(); hide(); }
    else if (e.key === 'Tab') { e.preventDefault(); }       // le focus reste dans le champ (modale)
  });
}
