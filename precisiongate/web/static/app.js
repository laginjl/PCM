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
  document.addEventListener('keydown', e => { if (e.key === 'Escape') hide(); });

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
  document.addEventListener('submit', () => { dirty = false; });
  addEventListener('beforeunload', e => { if (dirty) e.preventDefault(); });
})();
