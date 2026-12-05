/* Menu latéral : réduction (256 px <-> 72 px), groupes repliables, tiroir mobile avec piège de focus, menu du compte.
   Les préférences sont mémorisées (localStorage) et appliquées avant l'affichage par js/admin-theme.js. */
import { read, readList, write } from './storage.js';

const KEY_SIDEBAR = 'vistora-admin-sidebar';
const KEY_GROUPS = 'vistora-admin-groups';
const root = document.documentElement;
const side = document.getElementById('adm-side');

/* ---- réduction ---------------------------------------------------------- */
function syncCollapsed() {
  const collapsed = root.getAttribute('data-sidebar') === 'collapsed';
  document.querySelectorAll('[data-sidebar-collapse]').forEach((btn) => {
    btn.setAttribute('aria-pressed', collapsed ? 'true' : 'false');
    btn.setAttribute('aria-label', collapsed ? 'Développer le menu' : 'Réduire le menu');
    btn.setAttribute('title', collapsed ? 'Développer le menu' : 'Réduire le menu');
  });
  if (!side) { return; }
  side.querySelectorAll('a[data-label]').forEach((a) => {   // menu réduit : le libellé n'est plus affiché, on le donne en infobulle
    if (collapsed) { a.setAttribute('title', a.dataset.label); } else { a.removeAttribute('title'); }
  });
}
function initCollapse() {
  document.querySelectorAll('[data-sidebar-collapse]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const collapsed = root.getAttribute('data-sidebar') !== 'collapsed';
      if (collapsed) { root.setAttribute('data-sidebar', 'collapsed'); } else { root.removeAttribute('data-sidebar'); }
      write(KEY_SIDEBAR, collapsed ? 'collapsed' : 'expanded');
      syncCollapsed();
    });
  });
  syncCollapsed();
}

/* ---- groupes repliables --------------------------------------------------- */
function initGroups() {
  let folded = readList(KEY_GROUPS);
  const apply = () => {
    root.setAttribute('data-collapsed-groups', folded.join(' '));
    document.querySelectorAll('[data-group]').forEach((section) => {
      const open = section.classList.contains('has-active') || !folded.includes(section.dataset.group);   // le groupe actif reste toujours ouvert
      section.querySelector('[data-group-toggle]').setAttribute('aria-expanded', open ? 'true' : 'false');
    });
  };
  document.querySelectorAll('[data-group-toggle]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const section = btn.closest('[data-group]');
      if (section.classList.contains('has-active')) { return; }
      const key = section.dataset.group;
      folded = folded.includes(key) ? folded.filter((k) => k !== key) : folded.concat(key);
      write(KEY_GROUPS, JSON.stringify(folded));
      apply();
    });
  });
  apply();
}

/* ---- tiroir mobile --------------------------------------------------------- */
function initDrawer() {
  const scrim = document.querySelector('.adm-scrim');
  const burger = document.querySelector('[data-sidebar-toggle]');
  if (!side || !burger) { return; }
  const focusable = () => Array.from(side.querySelectorAll('a[href], button:not([disabled])')).filter((el) => el.offsetParent !== null);
  function set(open) {
    side.classList.toggle('open', open);
    if (scrim) { scrim.classList.toggle('open', open); }
    burger.setAttribute('aria-expanded', open ? 'true' : 'false');
    if (open) { const f = focusable(); if (f.length) { f[0].focus(); } } else if (side.contains(document.activeElement)) { burger.focus(); }
  }
  burger.addEventListener('click', () => set(!side.classList.contains('open')));
  if (scrim) { scrim.addEventListener('click', () => set(false)); }
  document.addEventListener('keydown', (e) => {
    if (!side.classList.contains('open')) { return; }
    if (e.key === 'Escape') { set(false); return; }
    if (e.key === 'Tab') {                                   // piège de focus : on reste dans le tiroir tant qu'il est ouvert
      const f = focusable();
      if (!f.length) { return; }
      const first = f[0], last = f[f.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    }
  });
  side.addEventListener('click', (e) => { if (e.target.closest('a[href]') && window.innerWidth <= 900) { set(false); } });
}

/* ---- menu du compte ----------------------------------------------------------- */
function initUserMenu() {
  const btn = document.querySelector('[data-user-menu]');
  const pop = document.getElementById('adm-user-pop');
  if (!btn || !pop) { return; }
  const items = () => Array.from(pop.querySelectorAll('[role="menuitem"]'));
  function close(focusBack) {
    if (pop.hidden) { return; }
    pop.hidden = true;
    btn.setAttribute('aria-expanded', 'false');
    if (focusBack) { btn.focus(); }
  }
  function open() {
    const r = btn.getBoundingClientRect();
    const collapsed = root.getAttribute('data-sidebar') === 'collapsed' && window.innerWidth > 900;
    pop.hidden = false;
    pop.style.left = (collapsed ? r.right + 8 : r.left) + 'px';
    pop.style.bottom = (window.innerHeight - (collapsed ? r.bottom : r.top) + (collapsed ? 0 : 6)) + 'px';
    btn.setAttribute('aria-expanded', 'true');
    const first = items()[0];
    if (first) { first.focus(); }
  }
  btn.addEventListener('click', () => (pop.hidden ? open() : close(true)));
  pop.addEventListener('keydown', (e) => {
    const list = items(), i = list.indexOf(document.activeElement);
    if (e.key === 'ArrowDown') { e.preventDefault(); list[(i + 1) % list.length].focus(); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); list[(i - 1 + list.length) % list.length].focus(); }
    else if (e.key === 'Home') { e.preventDefault(); list[0].focus(); }
    else if (e.key === 'End') { e.preventDefault(); list[list.length - 1].focus(); }
    else if (e.key === 'Escape') { e.preventDefault(); close(true); }
    else if (e.key === 'Tab') { close(false); }
  });
  document.addEventListener('click', (e) => { if (!pop.hidden && !pop.contains(e.target) && !btn.contains(e.target)) { close(false); } });
  pop.addEventListener('click', (e) => { if (e.target.closest('[data-theme-toggle]')) { close(false); } });
  window.addEventListener('resize', () => close(false));
}

export function initSidebar() {
  initCollapse();
  initGroups();
  initDrawer();
  initUserMenu();
}
