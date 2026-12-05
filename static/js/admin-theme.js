/* Préférences de l'administration appliquées AVANT le premier affichage (script synchrone dans <head>) : thème, menu réduit,
   groupes repliés. Évite l'éclair de mise en page. Valeurs mémorisées dans localStorage ; à défaut, le thème du système.
   Aucun script en ligne : compatible CSP stricte. */
(function () {
  var root = document.documentElement, theme = null, sidebar = null, groups = [];
  try {
    theme = localStorage.getItem('vistora-admin-theme');
    sidebar = localStorage.getItem('vistora-admin-sidebar');
    groups = JSON.parse(localStorage.getItem('vistora-admin-groups') || '[]');
  } catch (e) { /* stockage indisponible : valeurs par défaut */ }
  if (theme !== 'dark' && theme !== 'light') {
    theme = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
  }
  root.setAttribute('data-theme', theme);
  if (sidebar === 'collapsed') { root.setAttribute('data-sidebar', 'collapsed'); }
  if (Array.isArray(groups)) {
    root.setAttribute('data-collapsed-groups', groups.filter(function (g) { return /^[a-z]+$/.test(g); }).join(' '));
  }
})();
