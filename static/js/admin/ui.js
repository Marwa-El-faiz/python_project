/* Notifications (toasts) : région aria-live créée à la demande, fermeture au clic ou automatique, action facultative (« Réessayer »). */
let region = null;
const NS = 'http://www.w3.org/2000/svg';

function container() {
  if (!region) {
    region = document.createElement('div');
    region.className = 'adm-toasts';
    region.setAttribute('role', 'region');
    region.setAttribute('aria-label', 'Notifications');
    region.setAttribute('aria-live', 'polite');
    document.body.appendChild(region);
  }
  return region;
}

function closeIcon() {
  const svg = document.createElementNS(NS, 'svg'), path = document.createElementNS(NS, 'path');
  svg.setAttribute('viewBox', '0 0 24 24'); svg.setAttribute('width', '16'); svg.setAttribute('height', '16'); svg.setAttribute('fill', 'none');
  svg.setAttribute('stroke', 'currentColor'); svg.setAttribute('stroke-width', '1.75'); svg.setAttribute('stroke-linecap', 'round'); svg.setAttribute('aria-hidden', 'true');
  path.setAttribute('d', 'M6 6l12 12M18 6L6 18'); svg.appendChild(path);
  return svg;
}

/* toast('Export prêt — ventes.csv', { tone: 'success' | 'error' | 'info', action: { label, onClick }, timeout }) */
export function toast(message, { tone = 'info', action = null, timeout } = {}) {
  const box = document.createElement('div'), text = document.createElement('span'), close = document.createElement('button');
  box.className = 'adm-toast ' + tone;
  box.setAttribute('role', tone === 'error' ? 'alert' : 'status');
  text.textContent = message;
  close.type = 'button'; close.className = 'adm-toast-close'; close.setAttribute('aria-label', 'Fermer la notification'); close.appendChild(closeIcon());
  const dismiss = () => { box.remove(); };
  close.addEventListener('click', dismiss);
  box.appendChild(text);
  if (action) {
    const btn = document.createElement('button');
    btn.type = 'button'; btn.className = 'adm-toast-action'; btn.textContent = action.label;
    btn.addEventListener('click', () => { dismiss(); action.onClick(); });
    box.appendChild(btn);
  }
  box.appendChild(close);
  container().appendChild(box);
  setTimeout(dismiss, timeout || (tone === 'error' ? 12000 : 6000));
  return dismiss;
}
