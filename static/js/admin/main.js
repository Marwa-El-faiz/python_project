/* Point d'entrée de l'administration (module ES natif, chargé en différé). Aucune variable globale. */
import { initTheme } from './theme.js';
import { initSidebar } from './sidebar.js';
import { initBadges } from './badges.js';
import { initPalette } from './palette.js';
import { initExports } from './export.js';

initTheme();
initSidebar();
initBadges(document.body.dataset.apiBadges);
initPalette(document.body.dataset.apiSearch);
initExports();

/* Les graphiques (Chart.js, ~190 Ko) ne sont chargés que sur les pages qui en contiennent. */
if (document.querySelector('[data-trend]')) {
  import('./trend.js').then((m) => m.initTrends());
}

/* Tableau de bord : actualisation sans rechargement ; la courbe du CA (trend.js) suit la période choisie. */
if (document.querySelector('[data-dashboard]')) {
  import('./dashboard.js').then((m) => m.initDashboard());
}

/* Recherche par image : même mécanique que le tableau de bord (graphiques Chart.js chargés à la demande). */
if (document.querySelector('[data-imgsearch]')) {
  import('./imagesearch.js').then((m) => m.initImageSearch());
}

/* Analytique : 5 onglets chargés à la demande, filtres dans l'URL. */
if (document.querySelector('[data-analytics]')) {
  import('./analytics.js').then((m) => m.initAnalytics());
}
