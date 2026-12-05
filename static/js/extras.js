/* Vistora v2 : suggestions de recherche, comparateur, retour pertinent / pas pertinent, bandeau cookies. */
(function () {
  var csrf = (document.querySelector('meta[name="csrf-token"]') || {}).content || '';
  // --- bandeau cookies (localStorage peut être indisponible : on enveloppe)
  var banner = document.getElementById('cookie-banner');
  function seen() { try { return localStorage.getItem('cookie-ok') === '1'; } catch (e) { return false; } }
  if (banner && !seen()) { banner.hidden = false; }
  var ok = document.getElementById('cookie-ok');
  if (ok) ok.addEventListener('click', function () { banner.hidden = true; try { localStorage.setItem('cookie-ok', '1'); } catch (e) {} });
  // --- suggestions pendant la frappe
  var input = document.querySelector('.search-box input[name="q"]');
  if (input) {
    var box = document.createElement('ul'); box.className = 'suggest-box'; box.hidden = true;
    input.parentNode.style.position = 'relative'; input.parentNode.appendChild(box);
    var timer;
    function render(data) {
      box.innerHTML = '';
      var rows = (data.items || []).map(function (i) { return {t: i.type, l: i.label, u: i.url}; });
      if (!input.value && data.recent) rows = data.recent.map(function (q) { return {t: 'Récent', l: q, u: '/search?q=' + encodeURIComponent(q)}; });
      if (!rows.length && data.did_you_mean) rows = [{t: 'Vouliez-vous dire', l: data.did_you_mean, u: '/search?q=' + encodeURIComponent(data.did_you_mean)}];
      rows.forEach(function (r) { var li = document.createElement('li'), a = document.createElement('a'); a.href = r.u; a.textContent = r.l; var s = document.createElement('small'); s.textContent = ' ' + r.t; li.appendChild(a); li.appendChild(s); box.appendChild(li); });
      box.hidden = !rows.length;
    }
    function ask() { fetch('/suggest?q=' + encodeURIComponent(input.value.trim()), {headers: {'X-Requested-With': 'fetch'}}).then(function (r) { return r.json(); }).then(render).catch(function () {}); }
    input.addEventListener('input', function () { clearTimeout(timer); timer = setTimeout(ask, 180); });
    input.addEventListener('focus', ask);
    document.addEventListener('click', function (e) { if (!box.contains(e.target) && e.target !== input) box.hidden = true; });
  }
  // --- retour utilisateur sur les résultats visuels
  document.querySelectorAll('form[data-feedback]').forEach(function (form) {
    form.addEventListener('click', function (e) {
      var b = e.target.closest('button[name="vote"]'); if (!b) return; e.preventDefault();
      var body = new URLSearchParams({csrf_token: csrf, product_id: form.product_id.value, vote: b.value});
      fetch(form.action, {method: 'POST', body: body, headers: {'X-Requested-With': 'fetch'}}).then(function (r) { return r.json(); }).then(function (d) {
        if (d.ok) form.querySelectorAll('button').forEach(function (x) { x.classList.toggle('on', x === b); });
      });
    });
  });
})();
