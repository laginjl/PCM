// Small helpers only. No score is ever worked out here.
(() => {
  let tip;
  const show = (g, x, y) => {
    if (!tip) { tip = document.createElement('div'); tip.id = 'tip'; document.body.append(tip); }
    tip.textContent = g.dataset.tip; tip.hidden = false;
    tip.style.left = Math.min(x + 14, innerWidth - tip.offsetWidth - 8) + 'px'; tip.style.top = (y - 38) + 'px';
  };
  const hide = () => { if (tip) tip.hidden = true; };
  document.addEventListener('pointerover', e => { const g = e.target.closest?.('[data-tip]'); g ? show(g, e.clientX, e.clientY) : hide(); });
  document.addEventListener('focusin', e => { const g = e.target.closest?.('[data-tip]'); if (g) { const r = g.getBoundingClientRect(); show(g, r.right, r.top); } else hide(); });
  document.addEventListener('keydown', e => { 
    if (e.key === 'Escape') { hide(); const m = document.querySelector('details.me[open]'); if (m) { m.open = false; m.firstElementChild.focus(); } }
    if (e.key === '/' && !e.ctrlKey && !e.metaKey && !e.altKey && !/^(INPUT|SELECT|TEXTAREA)$/.test(e.target.tagName)) {
      const f = document.querySelector('[data-find]'); if (f) { e.preventDefault(); f.focus(); }
    }
  });
  document.addEventListener('click', e => { const m = document.querySelector('details.me[open]'); if (m && !m.contains(e.target)) m.open = false; });

  let dirty = false;
  document.addEventListener('input', e => {
    const f = e.target.closest?.('form'); if (!f) return;
    if (f.method === 'post') dirty = true;
    const total = f.querySelector('[data-total]');
    if (total) {
      const sum = [...f.querySelectorAll('[data-weight]')].reduce((a, i) => a + (parseFloat(i.value) || 0), 0);
      total.textContent = 'Total ' + (Math.round(sum * 100) / 100) + '%' + (Math.abs(sum - 100) < 0.001 ? '' : ', must be 100%');
    }
  });
  document.addEventListener('change', e => { if (e.target.dataset?.go !== undefined) e.target.form.requestSubmit(); });
  // A second click on the same button must not send the same report twice.
  let sent = new WeakSet(); const free = () => { sent = new WeakSet(); };
  addEventListener('pageshow', free); document.addEventListener('pg:again', free);
  document.addEventListener('submit', e => {
    if (e.target.method !== 'post') return;
    if (sent.has(e.target)) { e.preventDefault(); e.stopImmediatePropagation(); return; }
    dirty = false; const f = e.target; sent.add(f); setTimeout(() => sent.delete(f), 15000);
  });

  // A long form shows only the fields that belong to the chosen kind of figure. Without this script all of them stay visible.
  const fitted = () => {
    document.querySelectorAll('[data-kind]').forEach(s => {
      const fit = () => s.form.querySelectorAll('[data-for]').forEach(g => {
        const on = g.dataset.for.split(' ').includes(s.value);
        g.hidden = !on; g.querySelectorAll('input').forEach(i => { i.disabled = !on; i.required = on; });
      });
      s.addEventListener('change', fit); fit();
    });
  };
  // Numbers count up to the figure the server sent. The figure itself is always in the page first.
  const count = () => {
    if (matchMedia('(prefers-reduced-motion: reduce)').matches || document.hidden) return;
    document.querySelectorAll('[data-count]').forEach(n => {
      const end = parseInt(n.textContent, 10), t0 = performance.now(); if (!(end > 0)) return;
      n.setAttribute('aria-label', end); n.setAttribute('role', 'text');
      const done = () => { n.textContent = end; n.removeAttribute('role'); n.removeAttribute('aria-label'); }, stop = setTimeout(done, 1200);
      const step = t => { const k = Math.min(1, Math.max(0, (t - t0) / 700)); if (k === 1) { clearTimeout(stop); done(); } else { n.textContent = Math.round(end * (1 - (1 - k) ** 3)); requestAnimationFrame(step); } };
      requestAnimationFrame(step);
    });
  };
  // A refused form comes back with everything that was typed in it. Nothing is kept in the browser.
  const refill = () => {
    const box = document.querySelector('[data-refused]'); if (!box) return;
    const r = JSON.parse(box.dataset.refused), named = (f, k) => [...f.elements].filter(i => i.name === k);
    if (!document.documentElement.dataset.demo) history.replaceState(history.state, '', r.from);
    const f = [...document.forms].filter(f => f.method === 'post' && (f.getAttribute('action') || r.from).split('?')[0] === r.action)
      .find(f => [...f.elements].every(i => i.type !== 'hidden' || !(i.name in r.values) || i.name === 'opened' || i.value === r.values[i.name])
        && Object.keys(r.values).every(k => k === 'read_warning' || named(f, k).some(i => i.type !== 'submit' || i.value === r.values[k])));
    if (!f) { box.focus(); return; }
    for (let d = f.closest('details'); d; d = d.parentElement.closest('details')) d.open = true;
    for (const i of f.elements) {
      if (!i.name || i.type === 'submit' || i.type === 'file') continue;
      if (i.type === 'checkbox' || i.type === 'radio') i.checked = r.values[i.name] === i.value; else if (i.name in r.values) i.value = r.values[i.name];
    }
    if (r.values.read_warning) { const h = document.createElement('input'); h.type = 'hidden'; h.name = 'read_warning'; h.value = 'yes'; f.append(h); }
    f.querySelectorAll('[data-kind]').forEach(s => s.dispatchEvent(new Event('change')));
    f.prepend(box); dirty = true; box.focus();
  };
  // Printing is offered only where the browser allows it.
  const printing = () => document.querySelectorAll('[data-print]').forEach(b => { b.hidden = self !== top || !!document.documentElement.dataset.demo; b.onclick = () => print(); if (b.nextElementSibling) b.nextElementSibling.hidden = !b.hidden; });
  const arrive = () => { dirty = false; fitted(); count(); printing(); refill(); };
  arrive(); document.addEventListener('pg:page', arrive);
  addEventListener('beforeunload', e => { if (dirty) e.preventDefault(); });
})();
