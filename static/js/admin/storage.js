/* Accès sûr à localStorage : un navigateur qui le refuse (mode privé, quota) ne doit jamais casser l'interface. */
export function read(key, fallback = null) {
  try { const v = localStorage.getItem(key); return v === null ? fallback : v; } catch (e) { return fallback; }
}
export function write(key, value) {
  try { localStorage.setItem(key, value); } catch (e) { /* ignoré */ }
}
export function readList(key) {
  try { const v = JSON.parse(read(key, '[]')); return Array.isArray(v) ? v.filter((x) => typeof x === 'string') : []; } catch (e) { return []; }
}
