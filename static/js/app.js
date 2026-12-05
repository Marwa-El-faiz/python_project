/* Vistora — comportement côté navigateur (aperçu d'image, favoris, panier, filtres...). */
(function () {
  'use strict';
  const MAX_BYTES = 5 * 1024 * 1024;
  const OK_TYPES = ['image/jpeg', 'image/png', 'image/webp'];
  const csrf = (document.querySelector('meta[name="csrf-token"]') || {}).content || '';
  const $ = (s, r) => (r || document).querySelector(s);
  const $$ = (s, r) => Array.from((r || document).querySelectorAll(s));

  /* ---------- messages ---------- */
  function toast(message, error) {
    const box = $('#toasts');
    if (!box) return;
    const t = document.createElement('div');
    t.className = 'toast' + (error ? ' error' : '');
    t.textContent = message;
    box.appendChild(t);
    setTimeout(() => t.remove(), 3200);
  }
  $$('#toasts .toast').forEach(t => setTimeout(() => t.remove(), 4200));

  /* ---------- requêtes POST (favoris, panier) ---------- */
  function post(url) {
    return fetch(url, { method: 'POST', headers: { 'X-CSRF-Token': csrf, 'X-Requested-With': 'fetch' } })
      .then(r => r.json().then(data => ({ status: r.status, data })));
  }
  function needLogin(res) {
    if (res.status === 401) { window.location = res.data.login; return true; }
    return false;
  }

  document.addEventListener('click', function (e) {
    const fav = e.target.closest('[data-fav]');
    if (fav) {
      post('/favorite/' + fav.dataset.fav).then(res => {
        if (needLogin(res)) return;
        $$('[data-fav="' + fav.dataset.fav + '"]').forEach(b => {
          b.classList.toggle('liked', res.data.liked);
          const svg = b.querySelector('svg');
          if (svg) svg.setAttribute('fill', res.data.liked ? 'currentColor' : 'none');
        });
        toast(res.data.liked ? 'Ajouté aux favoris' : 'Retiré des favoris');
      });
      return;
    }
    const add = e.target.closest('[data-add]');
    if (add) {
      post('/cart/add/' + add.dataset.add).then(res => {
        if (needLogin(res)) return;
        if (res.status !== 200) { toast(res.data.error || 'Impossible d’ajouter ce produit.', true); return; }
        const c = $('#cart-count'); if (c) c.textContent = res.data.count;
        toast('Ajouté au panier');
      });
    }
  });

  /* ---------- menu mobile ---------- */
  const menu = $('#menu-toggle');
  if (menu) menu.addEventListener('click', () => $('#category-bar').classList.toggle('open'));

  /* ---------- recherche par image : choix, validation, aperçu, annulation, remplacement ---------- */
  const input = $('#image-input'), modal = $('#preview-modal'), overlay = $('#analysis-overlay');
  if (input) {
    let previewURL = null;
    const form = $('#image-form');

    /* --- recadrage : le cadre est mémorisé en fractions de l'image (0 à 1), donc indépendant de la taille de l'écran --- */
    const area = $('#crop-area'), frame = $('#crop-frame'), pimg = $('#preview-img'), resetBtn = $('#reset-crop');
    const FULL = () => ({ l: 0, t: 0, r: 1, b: 1 }), MIN = 0.08;
    let crop = FULL();
    const isFull = () => crop.l < .005 && crop.t < .005 && crop.r > .995 && crop.b > .995;
    function shown() {                           // rectangle réellement occupé par l'image (object-fit: contain)
      const aw = area.clientWidth, ah = area.clientHeight, nw = pimg.naturalWidth || 1, nh = pimg.naturalHeight || 1;
      const k = Math.min(aw / nw, ah / nh), w = nw * k, h = nh * k;
      return { x: (aw - w) / 2, y: (ah - h) / 2, w, h };
    }
    function paint() {
      if (!pimg.naturalWidth || !area.clientWidth) return;
      const s = shown();
      frame.style.left = (s.x + crop.l * s.w) + 'px'; frame.style.top = (s.y + crop.t * s.h) + 'px';
      frame.style.width = ((crop.r - crop.l) * s.w) + 'px'; frame.style.height = ((crop.b - crop.t) * s.h) + 'px';
      frame.hidden = false; resetBtn.hidden = isFull();
    }
    const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
    let drag = null;
    frame.addEventListener('pointerdown', e => {
      e.preventDefault();
      drag = { mode: e.target.dataset.handle || 'move', x: e.clientX, y: e.clientY, start: { ...crop }, s: shown() };
      frame.setPointerCapture(e.pointerId);
    });
    frame.addEventListener('pointermove', e => {
      if (!drag) return;
      const dx = (e.clientX - drag.x) / drag.s.w, dy = (e.clientY - drag.y) / drag.s.h, o = drag.start;
      if (drag.mode === 'move') {
        const w = o.r - o.l, h = o.b - o.t, l = clamp(o.l + dx, 0, 1 - w), t = clamp(o.t + dy, 0, 1 - h);
        crop = { l, t, r: l + w, b: t + h };
      } else {
        const c = { ...o };
        if (drag.mode.includes('w')) c.l = clamp(o.l + dx, 0, o.r - MIN);
        if (drag.mode.includes('e')) c.r = clamp(o.r + dx, o.l + MIN, 1);
        if (drag.mode.includes('n')) c.t = clamp(o.t + dy, 0, o.b - MIN);
        if (drag.mode.includes('s')) c.b = clamp(o.b + dy, o.t + MIN, 1);
        crop = c;
      }
      paint();
    });
    ['pointerup', 'pointercancel'].forEach(ev => frame.addEventListener(ev, () => { drag = null; }));
    pimg.addEventListener('load', () => { crop = FULL(); paint(); });
    window.addEventListener('resize', paint);
    function croppedCanvas(maxSide) {            // zone cadrée de l'image d'origine, réduite à maxSide au plus
      const sw = Math.max(1, Math.round((crop.r - crop.l) * pimg.naturalWidth)), sh = Math.max(1, Math.round((crop.b - crop.t) * pimg.naturalHeight));
      const k = Math.min(1, maxSide / Math.max(sw, sh)), c = document.createElement('canvas');
      c.width = Math.max(1, Math.round(sw * k)); c.height = Math.max(1, Math.round(sh * k));
      c.getContext('2d').drawImage(pimg, crop.l * pimg.naturalWidth, crop.t * pimg.naturalHeight, sw, sh, 0, 0, c.width, c.height);
      return c;
    }

    function reset() {
      crop = FULL(); frame.hidden = true;
      input.value = '';
      if (previewURL) { URL.revokeObjectURL(previewURL); previewURL = null; }
      modal.hidden = true;
    }
    function check(file) {                       // contrôle rapide côté navigateur (le serveur revérifie)
      if (!OK_TYPES.includes(file.type)) return 'Format non pris en charge. Utilisez une image JPG, PNG ou WEBP.';
      if (file.size > MAX_BYTES) return 'Image trop lourde : 5 Mo maximum.';
      return null;
    }
    function show(file) {
      const err = check(file);
      if (err) { reset(); toast(err, true); return; }
      previewURL = URL.createObjectURL(file);
      $('#preview-img').src = previewURL;
      modal.hidden = false;
      if (pimg.complete && pimg.naturalWidth) { crop = FULL(); paint(); }     // sinon l'événement « load » s'en charge
    }

    $$('[data-upload-trigger]').forEach(b => b.addEventListener('click', () => input.click()));
    input.addEventListener('change', () => { if (input.files[0]) show(input.files[0]); });

    const zone = $('.upload-zone');               // glisser-déposer
    if (zone) {
      ['dragenter', 'dragover'].forEach(ev => zone.addEventListener(ev, e => { e.preventDefault(); zone.classList.add('dragging'); }));
      ['dragleave', 'drop'].forEach(ev => zone.addEventListener(ev, e => { e.preventDefault(); zone.classList.remove('dragging'); }));
      zone.addEventListener('drop', e => {
        const file = e.dataTransfer.files[0];
        if (!file) return;
        const dt = new DataTransfer(); dt.items.add(file); input.files = dt.files;
        show(file);
      });
    }

    $$('[data-preview]').forEach(btn => btn.addEventListener('click', () => {
      const action = btn.dataset.preview;
      if (action === 'cancel') reset();
      if (action === 'replace') { reset(); input.click(); }
      if (action === 'resetcrop') { crop = FULL(); paint(); }
      if (action === 'search') {
        const q = $('.search-box input[name="q"]');
        $('#image-q').value = q ? q.value : '';
        $('#scan-img').src = previewURL;
        try {                                    // B12 : petite miniature (de la zone cadrée) gardée dans le NAVIGATEUR seulement
          sessionStorage.setItem('vistora-thumb', croppedCanvas(184).toDataURL('image/jpeg', .8));
        } catch (err) { /* stockage indisponible : la page de résultats s'affichera sans miniature */ }
        const send = () => { modal.hidden = true; overlay.hidden = false; form.submit(); };
        if (isFull()) { send(); return; }        // pas de recadrage : on envoie le fichier d'origine
        try {                                    // recadrage : seul le morceau choisi part au serveur (JPEG, 1600 px au plus)
          croppedCanvas(1600).toBlob(blob => {
            if (!blob) { toast('Impossible de recadrer cette image.', true); return; }
            const dt = new DataTransfer(); dt.items.add(new File([blob], 'recadree.jpg', { type: 'image/jpeg' })); input.files = dt.files;
            send();
          }, 'image/jpeg', .92);
        } catch (err) { toast('Impossible de recadrer cette image.', true); }
      }
    }));
    window.addEventListener('pageshow', () => { overlay.hidden = true; });   // retour arrière du navigateur
  }

  /* ---------- résultats d'une recherche par image : miniature de la photo (si le navigateur l'a gardée) ---------- */
  const thumbImg = $('#visual-thumb');
  if (thumbImg) {
    try {
      const saved = sessionStorage.getItem('vistora-thumb');
      if (saved) { thumbImg.src = saved; thumbImg.hidden = false; thumbImg.parentElement.classList.remove('no-thumb'); }
    } catch (err) { /* sans miniature */ }
  }

  /* ---------- fiche produit : quantité et onglets ---------- */
  const qtyBox = $('.quantity[data-max]');
  if (qtyBox) {
    const max = Math.max(1, parseInt(qtyBox.dataset.max, 10) || 1);
    let qty = 1;
    $$('[data-qty]', qtyBox).forEach(b => b.addEventListener('click', () => {
      qty = Math.min(max, Math.max(1, qty + parseInt(b.dataset.qty, 10)));
      $('#qty-label').textContent = qty; $('#qty-input').value = qty;
    }));
  }
  $$('[data-tab]').forEach(btn => btn.addEventListener('click', () => {
    $$('[data-tab]').forEach(b => b.classList.toggle('active', b === btn));
    $$('[data-panel]').forEach(p => { p.hidden = p.dataset.panel !== btn.dataset.tab; });
  }));
  if (location.hash === '#reviews' && $('[data-tab="avis"]')) $('[data-tab="avis"]').click();

  /* ---------- compte à rebours des ventes flash (jusqu'à la vraie fin d'offre, data-end) ---------- */
  const cd = $('#countdown');
  if (cd) {
    const parts = $$('b', cd);
    const tick = () => {
      const end = new Date(cd.dataset.end);
      let s = Math.max(0, Math.floor((end - new Date()) / 1000));
      [Math.floor(s / 3600), Math.floor(s % 3600 / 60), s % 60].forEach((v, i) => { parts[i].textContent = String(v).padStart(2, '0'); });
    };
    tick(); setInterval(tick, 1000);
  }

  /* ---------- résultats : filtres, tri et « affiner avec un mot » (côté navigateur) ---------- */
  const grid = $('#results-grid');
  if (grid) {
    const cards = $$('.product-card', grid);
    const refine = $('#refine'), sort = $('#sort'), price = $('#price-max'), stock = $('#in-stock');
    const clear = $('#clear-filters'), none = $('#no-match');
    const checked = name => $$('[data-filter="' + name + '"]:checked').map(c => c.value);
    const maxPrice = price ? parseInt(price.max, 10) : 0;

    function apply() {
      const cats = checked('category'), brands = checked('brand');
      const word = refine ? refine.value.trim().toLowerCase() : '';
      let shown = 0, active = false;
      cards.forEach(c => {
        let ok = true;
        if (cats.length && !cats.includes(c.dataset.category)) ok = false;
        if (brands.length && !brands.includes(c.dataset.brand)) ok = false;
        if (price && parseInt(c.dataset.price, 10) > parseInt(price.value, 10)) ok = false;
        if (stock && stock.checked && parseInt(c.dataset.stock, 10) <= 0) ok = false;
        if (word && !c.textContent.toLowerCase().includes(word)) ok = false;
        c.hidden = !ok; if (ok) shown++;
      });
      active = cats.length || brands.length || (price && parseInt(price.value, 10) < maxPrice) || (stock && stock.checked) || word;
      if (clear) clear.hidden = !active;
      if (none) none.hidden = shown > 0;
      const label = $('#price-label'); if (label && price) label.textContent = price.value + ' MAD';
    }
    function order() {
      const by = sort ? sort.value : 'default';
      const num = (c, k) => parseFloat(c.dataset[k]) || 0;
      const list = cards.slice();
      if (by === 'score') list.sort((a, b) => num(b, 'score') - num(a, 'score'));
      if (by === 'price_asc') list.sort((a, b) => num(a, 'price') - num(b, 'price'));
      if (by === 'price_desc') list.sort((a, b) => num(b, 'price') - num(a, 'price'));
      if (by === 'new') list.sort((a, b) => num(b, 'id') - num(a, 'id'));
      if (by === 'default') list.sort((a, b) => cards.indexOf(a) - cards.indexOf(b));
      list.forEach(c => grid.appendChild(c));
    }
    $$('[data-filter]').forEach(c => c.addEventListener('change', apply));
    [refine, price, stock].forEach(el => el && el.addEventListener('input', apply));
    if (sort) sort.addEventListener('change', order);
    if (clear) clear.addEventListener('click', () => {
      $$('[data-filter]').forEach(c => { c.checked = false; });
      if (refine) refine.value = ''; if (price) price.value = maxPrice; if (stock) stock.checked = false;
      apply();
    });
  }
})();
