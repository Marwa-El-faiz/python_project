/* Bascule clair / sombre. Le thème initial est posé avant l'affichage par js/admin-theme.js (anti-éclair). */
import { read, write } from './storage.js';

const KEY = 'vistora-admin-theme';
const root = document.documentElement;
const current = () => (root.getAttribute('data-theme') === 'dark' ? 'dark' : 'light');

function apply(theme, remember) {
  root.setAttribute('data-theme', theme);
  if (remember) { write(KEY, theme); }
  document.querySelectorAll('[data-theme-toggle]').forEach((btn) => {
    btn.setAttribute('aria-pressed', theme === 'dark' ? 'true' : 'false');
    if (btn.classList.contains('adm-iconbtn')) { btn.setAttribute('title', theme === 'dark' ? 'Passer en thème clair' : 'Passer en thème sombre'); }
  });
}

export function initTheme() {
  document.querySelectorAll('[data-theme-toggle]').forEach((btn) => {
    btn.addEventListener('click', () => apply(current() === 'dark' ? 'light' : 'dark', true));
  });
  apply(current(), false);
  if (window.matchMedia) {                                   // sans préférence mémorisée : on suit le système en direct
    const mq = window.matchMedia('(prefers-color-scheme: dark)');
    if (mq.addEventListener) { mq.addEventListener('change', (e) => { if (!read(KEY)) { apply(e.matches ? 'dark' : 'light', false); } }); }
  }
}
