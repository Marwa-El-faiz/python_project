/* Appels à l'API JSON /admin/api/* : une seule façon de gérer les erreurs réseau, de session et de format. */
export class ApiError extends Error {
  constructor(message, status) { super(message); this.name = 'ApiError'; this.status = status; }
}

export async function getJSON(url, { signal } = {}) {
  let res;
  try {
    res = await fetch(url, { signal, credentials: 'same-origin', headers: { Accept: 'application/json', 'X-Requested-With': 'fetch' } });
  } catch (err) {
    if (err.name === 'AbortError') { throw err; }
    throw new ApiError('Réseau indisponible', 0);
  }
  if (res.status === 401) { window.location.reload(); throw new ApiError('Session expirée', 401); }   // retour à la page de connexion
  let body = null;
  try { body = await res.json(); } catch (e) { /* corps non JSON */ }
  if (!res.ok || !body || body.ok !== true) { throw new ApiError((body && body.error) || 'Erreur ' + res.status, res.status); }
  return body.data;
}
