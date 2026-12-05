// Chart.js 4.4.7 allégé : seulement ce que l'admin Vistora utilise (courbes, barres, donuts, tooltip, légende, aire).
import {
  Chart, LineController, BarController, DoughnutController, ScatterController,
  LineElement, PointElement, BarElement, ArcElement,
  CategoryScale, LinearScale, LogarithmicScale, TimeScale,
  Tooltip, Legend, Filler, Title
} from 'chart.js';
Chart.register(
  LineController, BarController, DoughnutController, ScatterController,
  LineElement, PointElement, BarElement, ArcElement,
  CategoryScale, LinearScale, LogarithmicScale, TimeScale,
  Tooltip, Legend, Filler, Title
);
export { Chart };
