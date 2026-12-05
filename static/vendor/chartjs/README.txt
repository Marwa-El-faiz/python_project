Chart.js 4.4.7 (licence MIT, voir LICENSE.md) + @kurkle/color (MIT, voir LICENSE-kurkle-color.md)
Bundle ES allégé, versionné dans le dépôt (aucun CDN) : chart-4.4.7.esm.js
Contenu enregistré : Line, Bar, Doughnut, Scatter ; échelles Category, Linear, Logarithmic, Time ; Tooltip, Legend, Filler, Title.
Régénération : npm i chart.js@4.4.7 esbuild ; npx esbuild entry.js --bundle --minify --format=esm --target=es2020 --legal-comments=none
(entry.js : import { Chart, ...contrôleurs } from 'chart.js'; Chart.register(...); export { Chart };)
