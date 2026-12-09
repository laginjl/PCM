// PrecisionCare OS command view: chain -> hospital -> department -> KPI.
// Reads one JSON feed (data-feed on #pcm) and renders everything client-side.
// Works served by the app (links to full records) or as a static demo (data-static).
(function () {
  'use strict';
  const host = document.getElementById('pcm');
  if (!host) return;
  const STATIC = host.dataset.static === '1';
  const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
  let D = null, byId = {}, parentOf = {}, rootId = null, lastGrade = 0, shown = null;
  const ui = { q: '', region: 'All', sort: 'attention', view: 'tiles' };
  try { Object.assign(ui, JSON.parse(localStorage.getItem('pcm-cv') || '{}'), { q: '' }); } catch (e) { /* no storage */ }
  const save = () => { try { localStorage.setItem('pcm-cv', JSON.stringify({ sort: ui.sort, view: ui.view })); } catch (e) { /* ignore */ } };

  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const f0 = v => v == null ? '–' : Math.round(v).toString();
  const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  const mon = p => { const [y, m] = p.split('-'); return MONTHS[+m - 1] + ' ' + y; };
  const monShort = p => MONTHS[+p.split('-')[1] - 1];

  const ICON = {
    strong: '<svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="9" fill="currentColor" opacity=".18"/><path d="M5.8 10.4l2.7 2.7 5.7-6" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    watch: '<svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="9" fill="currentColor" opacity=".22"/><path d="M10 5.5v5.2" stroke="currentColor" stroke-width="2.3" stroke-linecap="round"/><circle cx="10" cy="14.2" r="1.35" fill="currentColor"/></svg>',
    act: '<svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="9" fill="currentColor" opacity=".18"/><path d="M10 5.5v7.2M6.6 9.6l3.4 3.4 3.4-3.4" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    breach: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2.8l9.5 16.6a1.2 1.2 0 0 1-1 1.8h-17a1.2 1.2 0 0 1-1-1.8z" fill="currentColor"/><path d="M12 9v5" stroke="#fff" stroke-width="2.2" stroke-linecap="round"/><circle cx="12" cy="17.3" r="1.3" fill="#fff"/></svg>',
    open: '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9.5" fill="none" stroke="currentColor" stroke-width="2.2"/><path d="M12 7v5l3.2 2" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/></svg>',
    clear: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2.5l8 3v6.2c0 4.9-3.4 8.6-8 9.8-4.6-1.2-8-4.9-8-9.8V5.5z" fill="currentColor" opacity=".2"/><path d="M8 12.2l2.8 2.8 5.2-5.6" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    due: '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9.5" fill="none" stroke="currentColor" stroke-width="2.2"/><path d="M12 7v5l3.2 2" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/></svg>',
    drop: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 7l6.5 6.5 4-4L21 17" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/><path d="M21 11.5V17h-5.5" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    data: '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9.5" fill="none" stroke="currentColor" stroke-width="2" stroke-dasharray="3 3"/><path d="M12 7.5v5" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/><circle cx="12" cy="16" r="1.2" fill="currentColor"/></svg>'
  };
  const TIER = { strong: 'On track', watch: 'Watch', act: 'Act now' };
  const css = n => getComputedStyle(host).getPropertyValue(n).trim();
  const tierColor = t => css(t === 'strong' ? '--good' : t === 'watch' ? '--warn' : t === 'act' ? '--crit' : '--muted');
  const tierPill = t => t ? `<span class="cv-tier ${t}">${ICON[t]}${TIER[t]}</span>` : '<span class="cv-tier none">No grade yet</span>';
  const delta = tr => {
    const a = tr && tr[tr.length - 2], b = tr && tr[tr.length - 1];
    if (a == null || b == null) return null;
    return b - a;
  };
  const deltaHtml = (tr, prevLabel) => {
    const d = delta(tr);
    if (d == null) return '';
    const cls = Math.abs(d) < 0.5 ? 'flat' : d > 0 ? 'up' : 'down';
    const arrow = cls === 'flat' ? '→' : d > 0 ? '▲' : '▼';
    return `<span class="cv-delta ${cls}">${arrow} ${Math.abs(d).toFixed(1)} vs ${prevLabel}</span>`;
  };
  const LEVEL = { group: 'hospital', hospital: 'department', department: 'KPI' };
  const plural = (n, w) => `${n} ${n === 1 ? w : w.endsWith('y') ? w.slice(0, -1) + 'ies' : w + 's'}`;

  function index(n, parent) {
    byId[n.id] = n; parentOf[n.id] = parent;
    (n.children || []).forEach(c => index(c, n.id));
  }
  function load(period) {
    host.innerHTML = '<div class="cv-loading">Loading scores…</div>';
    const url = host.dataset.feed + (period && !STATIC ? (host.dataset.feed.includes('?') ? '&' : '?') + 'period=' + encodeURIComponent(period) : '');
    fetch(url, { credentials: 'same-origin' }).then(r => { if (!r.ok) throw new Error(r.status); return r.json(); }).then(j => {
      D = j; byId = {}; parentOf = {}; shown = null; index(D.root, null); rootId = D.root.id;
      route();
    }).catch(() => { host.innerHTML = '<div class="cv-loading">Scores could not load. Please reload the page.</div>'; });
  }

  // ------------------------------------------------------------------ helpers
  function inSubtree(id, top) { while (id != null) { if (id === top) return true; id = parentOf[id]; } return false; }
  function crumbs(n) {
    const path = []; let c = n;
    while (c) { path.unshift(c); c = parentOf[c.id] != null ? byId[parentOf[c.id]] : null; }
    return path.map((p, i) => i === path.length - 1 ? `<span aria-current="page">${esc(p.name)}</span>`
      : `<a href="#u-${p.id}">${esc(p.name)}</a><span class="sep">›</span>`).join('');
  }
  function spark(tr, w, h, color) {
    const pts = (tr || []).map((v, i) => [i, v]).filter(p => p[1] != null);
    if (pts.length < 2) return '';
    const vs = pts.map(p => p[1]), lo = Math.min(...vs) - 2, hi = Math.max(...vs) + 2, n = tr.length - 1;
    const xy = pts.map(([i, v]) => [i / n * w, h - (v - lo) / (hi - lo) * h]);
    const last = xy[xy.length - 1];
    return `<svg class="spark" viewBox="0 0 ${w} ${h}" aria-hidden="true"><polyline points="${xy.map(p => p.map(q => q.toFixed(1)).join(',')).join(' ')}" fill="none" stroke="${color}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/><circle cx="${last[0].toFixed(1)}" cy="${last[1].toFixed(1)}" r="3" fill="${color}"/></svg>`;
  }
  function countUp(el, to) {
    if (to == null) { el.textContent = '–'; return; }
    const from = lastGrade || 0; lastGrade = to;
    if (reduce) { el.firstChild.nodeValue = Math.round(to); return; }
    const t0 = performance.now(), dur = 750;
    const step = t => { const k = Math.min(1, (t - t0) / dur), e = 1 - Math.pow(1 - k, 3);
      el.firstChild.nodeValue = Math.round(from + (to - from) * e); if (k < 1) requestAnimationFrame(step); };
    requestAnimationFrame(step);
  }
  const grow = root => requestAnimationFrame(() => requestAnimationFrame(() => {
    root.querySelectorAll('[data-w]').forEach(el => { el.style.width = el.dataset.w; });
    root.querySelectorAll('[data-l]').forEach(el => { el.style.left = el.dataset.l; });
    root.querySelectorAll('[data-h]').forEach(el => { el.style.height = el.dataset.h; });
  }));

  // ------------------------------------------------------------------ sections
  function hero(n) {
    const prev = D.periods.length > 1 ? monShort(D.periods[D.periods.length - 2]) : '';
    const kids = n.children || [];
    let sub;
    if (n.level === 'group') {
      const regions = new Set(kids.map(k => k.region).filter(Boolean));
      const beds = kids.reduce((a, k) => a + (k.beds || 0), 0), depts = kids.reduce((a, k) => a + (k.children || []).length, 0);
      sub = [plural(kids.length, 'hospital'), beds ? beds.toLocaleString('en-IN') + ' beds' : '', depts ? depts.toLocaleString('en-IN') + ' departments' : '',
        regions.size ? plural(regions.size, 'region') : '', mon(D.period)].filter(Boolean).join(' · ');
    } else if (n.level === 'hospital') {
      const sib = parentOf[n.id] != null ? byId[parentOf[n.id]].children.filter(c => c.grade != null).sort((a, b) => b.grade - a.grade) : [];
      const rank = sib.findIndex(s => s.id === n.id) + 1;
      const reg = sib.filter(s => s.region && s.region === n.region);
      const rrank = reg.findIndex(s => s.id === n.id) + 1;
      sub = [n.kind && (D.kinds || {})[n.kind], n.beds && n.beds + ' beds', n.city, rank ? `ranked ${rank} of ${sib.length} in the group` : '',
        rrank && reg.length > 1 ? `${rrank} of ${reg.length} in ${n.region}` : '', mon(D.period)].filter(Boolean).join(' · ');
    } else {
      const nabh = (n.kpis || []).filter(k => k.cls === 'NABH' || k.cls === 'NABH-S').length;
      sub = [(D.templates || {})[n.template], plural((n.kpis || []).length, 'KPI'), nabh ? nabh + ' set by NABH' : '', mon(D.period)].filter(Boolean).join(' · ');
    }
    const b = n.band, g = n.grade;
    const zones = D.tiers.slice().reverse().map((t, i, a) => {
      const hi = i < a.length - 1 ? a[i + 1].min : 100;
      return `<i style="width:${hi - t.min}%;background:color-mix(in srgb,${tierColor(t.key)} 16%,transparent)"></i>`;
    }).join('');
    const comp = n.completeness == null ? null : Math.round(n.completeness * 100);
    const gate = n.gate;
    const gIcon = gate.status === 'breach' ? ICON.breach : gate.status === 'open' ? ICON.open : ICON.clear;
    const gHead = gate.status === 'breach' ? `${plural(gate.breach, 'critical event')} overdue`
      : gate.status === 'open' ? `${plural(gate.open, 'critical event')} open` : 'No overdue critical events';
    const gSub = gate.status === 'breach' ? 'Containment within 24 h or review within 7 days was missed.'
      : gate.status === 'open' ? 'All still within their deadlines.' : 'Every critical event was contained and reviewed on time.';
    const trendSvg = (() => {
      const tr = n.trend || [];
      const pts = tr.map((v, i) => [i, v]).filter(p => p[1] != null);
      if (pts.length < 2) return '';
      const W = 300, H = 52, vs = pts.map(p => p[1]), lo = Math.floor(Math.min(...vs) - 3), hi = Math.ceil(Math.max(...vs) + 3);
      const X = i => 14 + i / (tr.length - 1) * (W - 28), Y = v => 6 + (1 - (v - lo) / (hi - lo)) * (H - 14);
      return `<svg viewBox="0 0 ${W} ${H + 14}" preserveAspectRatio="none" role="img" aria-label="Grade over the last ${tr.length} months: ${tr.map((v, i) => monShort(D.periods[i]) + ' ' + f0(v)).join(', ')}">
        <polyline points="${pts.map(([i, v]) => X(i) + ',' + Y(v)).join(' ')}" fill="none" stroke="${css('--blue')}" stroke-width="2.5" stroke-linejoin="round" vector-effect="non-scaling-stroke"/>
        ${pts.map(([i, v]) => `<circle cx="${X(i)}" cy="${Y(v)}" r="3.5" fill="${css('--blue')}"/><text x="${X(i)}" y="${H + 12}" text-anchor="middle" font-size="11" fill="${css('--muted')}">${monShort(D.periods[i])} ${f0(v)}</text>`).join('')}
      </svg>`;
    })();
    return `<section class="cv-card cv-hero" aria-label="Overall score">
      <div class="cv-hero-main">
        <h1>${esc(n.name)}</h1><p class="cv-sub">${esc(sub)}</p>
        <div class="cv-score"><div class="cv-num" id="cv-num">${g == null ? '–' : '0'}<small>/100</small></div>
          <div style="display:flex;flex-direction:column;gap:.35rem;align-items:flex-start;padding-bottom:.4rem">${tierPill(n.tier)}${deltaHtml(n.trend, prev)}</div></div>
        ${g == null ? '<p class="cv-note">Not enough data this month to grade.</p>' : `
        <div class="cv-meter" role="img" aria-label="Grade ${f0(g)}, likely between ${f0(b[0])} and ${f0(b[1])}">
          <div class="zones">${zones}</div>
          <div class="range" style="left:${b[0]}%;width:0" data-w="${b[1] - b[0]}%"></div>
          <div class="tick" style="left:0" data-l="${g}%"></div>
        </div>
        <div class="cv-meter-axis">${[0, D.tiers[1].min, D.tiers[0].min, 100].map(v => `<span style="left:${v}%">${v}</span>`).join('')}</div>
        <p class="cv-note">Likely between <b>${f0(b[0])} and ${f0(b[1])}</b> · data <b>${comp}%</b> complete${n.reliable ? '' : ' · <b>not yet reliable</b>'}</p>`}
      </div>
      <aside class="cv-gate ${gate.status}" aria-label="Safety gate">
        <h2>Safety gate</h2>
        <div class="cv-gate-big">${gIcon}<div><b>${gHead}</b><span>${gSub}</span></div></div>
        <div class="cv-gate-rows">
          <div><span>Overdue</span><b>${gate.breach}</b></div>
          <div><span>Open, within deadline</span><b>${gate.open}</b></div>
          <div><span>Critical events this month</span><b>${gate.events}</b></div>
        </div>
        <div class="cv-trend">${trendSvg}</div>
      </aside>
    </section>`;
  }
  function pillars(n) {
    const rows = D.pillars.map(p => {
      const v = n.pillars[p.key], w = n.weights[p.key];
      if (v == null) return `<div class="cv-pillar na"><div class="lab">${esc(p.label)}<small>${n.na.includes(p.key) ? 'Not applicable here' : 'No data'}</small></div><div class="cv-bar"></div><div class="val">–</div></div>`;
      return `<div class="cv-pillar"><div class="lab">${esc(p.label)}<small>${w != null ? Math.round(w * 100) + '% of the grade' : ''}</small></div>
        <div class="cv-bar" role="img" aria-label="${esc(p.label)} ${Math.round(v * 100)} out of 100"><i data-w="${Math.max(1, v * 100)}%"></i></div><div class="val">${Math.round(v * 100)}</div></div>`;
    }).join('');
    return `<section class="cv-card cv-sec"><h2>Five pillars <small>out of 100</small></h2>${rows}</section>`;
  }
  function attention(n) {
    const items = D.attention.filter(a => a.unit == null ? n.id === rootId : inSubtree(a.unit, n.id));
    const body = items.length ? `<ol class="cv-att">${items.map(a => {
      const go = a.unit != null && a.unit !== n.id ? ` data-go="${a.unit}" tabindex="0" role="link"` : '';
      return `<li${go}><span class="${a.kind}">${ICON[a.kind] || ''}</span><span>${esc(a.text)}</span></li>`;
    }).join('')}</ol>` : '<p class="cv-empty">Nothing needs your attention here today.</p>';
    return `<section class="cv-card cv-sec"><h2>Needs attention today</h2>${body}</section>`;
  }

  // ---- children of a group: strip + controls + tiles/list
  function sorted(list) {
    const s = list.slice(), gr = x => x.grade == null ? 999 : x.grade;
    const gateRank = x => x.gate.status === 'breach' ? 0 : x.gate.status === 'open' ? 1 : 2;
    if (ui.sort === 'attention') s.sort((a, b) => gateRank(a) - gateRank(b) || gr(a) - gr(b));
    else if (ui.sort === 'low') s.sort((a, b) => gr(a) - gr(b));
    else if (ui.sort === 'high') s.sort((a, b) => gr(b) - gr(a));
    else if (ui.sort === 'fall') s.sort((a, b) => (delta(a.trend) ?? 0) - (delta(b.trend) ?? 0));
    else s.sort((a, b) => a.name.localeCompare(b.name));
    return s;
  }
  const facet = k => k.level === 'hospital' ? k.region : ((D.templates || {})[k.template] || k.template);
  function filtered(kids) {
    const q = ui.q.trim().toLowerCase();
    return kids.filter(k => (ui.region === 'All' || facet(k) === ui.region) &&
      (!q || (k.name + ' ' + (k.city || '') + ' ' + (facet(k) || '')).toLowerCase().includes(q)));
  }
  function tile(k, i, big) {
    const t = k.tier || '';
    const prev = D.periods.length > 1 ? monShort(D.periods[D.periods.length - 2]) : '';
    const d = delta(k.trend);
    const flag = k.gate.status === 'breach' ? `<span class="cv-flag breach" title="${plural(k.gate.breach, 'critical event')} overdue">${ICON.breach}</span>`
      : k.gate.status === 'open' ? `<span class="cv-flag open" title="${plural(k.gate.open, 'critical event')} open">${ICON.open}</span>` : '';
    const loc = k.level === 'hospital' ? [k.city, k.beds ? k.beds + ' beds' : k.region].filter(Boolean).join(' · ')
      : [facet(k), k.kpis ? plural(k.kpis.length, 'KPI') : ''].filter(Boolean).join(' · ');
    const mini = big ? `<div class="cv-mini">${D.pillars.map(p => {
      const v = k.pillars[p.key];
      return `<div><span>${esc(p.label.split(' ')[0])}</span><div class="cv-bar">${v == null ? '' : `<i data-w="${Math.max(1, v * 100)}%"></i>`}</div><b>${v == null ? '–' : Math.round(v * 100)}</b></div>`;
    }).join('')}</div>` : '';
    const label = `${k.name}, grade ${f0(k.grade)}, ${TIER[t] || 'no grade'}${k.gate.status === 'breach' ? ', critical event overdue' : ''}`;
    return `<button class="cv-tile ${t}${big ? ' big' : ''}" data-go="${k.id}" style="--d:${Math.min(i * 14, 420)}ms" aria-label="${esc(label)}">
      ${flag}<span class="nm">${esc(k.name)}</span><span class="loc">${esc(loc)}</span>
      <span class="row"><span><span class="g">${f0(k.grade)}</span><span class="tl">${t ? ICON[t] + TIER[t] : 'No grade'}</span></span>
      <span style="text-align:right">${spark(k.trend, 64, 26, tierColor(t))}${d == null ? '' : `<span class="dl" style="display:block;color:${d >= 0.5 ? css('--good-ink') : d <= -0.5 ? css('--crit-ink') : css('--muted')}">${d >= 0 ? '+' : '−'}${Math.abs(d).toFixed(1)} vs ${prev}</span>`}</span></span>
      ${mini}</button>`;
  }
  function lrow(k, i) {
    const t = k.tier || '', b = k.band;
    const flag = k.gate.status === 'breach' ? `<span class="cv-flag-i" style="color:${css('--crit')}" title="Critical event overdue">${ICON.breach.replace('<svg', '<svg class="f"')}</span>`
      : k.gate.status === 'open' ? `<span style="color:${css('--warn')}" title="Critical event open">${ICON.open.replace('<svg', '<svg class="f"')}</span>` : '<span></span>';
    return `<button class="cv-lrow ${t}" data-go="${k.id}" style="--d:${Math.min(i * 8, 400)}ms">
      <span class="nm">${esc(k.name)}<small>${esc(facet(k) || '')}</small></span>
      <span class="cv-rb">${b ? `<span class="b" style="left:${b[0]}%;width:${b[1] - b[0]}%;background:${tierColor(t)}"></span>` : ''}${k.grade != null ? `<span class="m" style="left:${k.grade}%;background:${tierColor(t)}"></span>` : ''}</span>
      <span class="g">${f0(k.grade)}</span><span class="tl">${t ? ICON[t] + TIER[t] : ''}</span>${flag}</button>`;
  }
  function strip(list) {
    return `<div class="cv-strip" id="cv-strip" role="img" aria-label="Each dot is one hospital, placed by its grade"><svg id="cv-strip-svg"></svg></div>`;
  }
  function drawStrip(list) {
    const svg = document.getElementById('cv-strip-svg');
    if (!svg) return;
    const W = svg.clientWidth, pad = 16;
    const gs = list.filter(k => k.grade != null).map(k => k.grade);
    const lo = Math.max(0, Math.floor((Math.min(...gs, 60) - 5) / 10) * 10), hi = 100;
    const X = v => pad + (v - lo) / (hi - lo) * (W - 2 * pad);
    // simple beeswarm: stack dots that would overlap
    const r = W < 520 ? 4.5 : 5.5, placed = [];
    let top = 0;
    const dots = list.filter(k => k.grade != null).sort((a, b) => a.grade - b.grade).map(k => {
      const x = X(k.grade); let lvl = 0;
      while (placed.some(p => Math.abs(p.x - x) < 2 * r + 1 && p.lvl === lvl)) lvl++;
      placed.push({ x, lvl }); top = Math.max(top, lvl); return { k, x, lvl };
    });
    const base = (top + 1) * (2 * r + 1) + 6;
    svg.parentNode.style.height = (base + 34) + 'px';
    dots.forEach(d => { d.y = base - d.lvl * (2 * r + 1); });
    const zones = D.tiers.map((t, i) => {
      const a = Math.max(lo, t.min), b = i ? D.tiers[i - 1].min : 100;
      if (b <= lo) return '';
      return `<rect x="${X(a)}" y="${base + r + 4}" width="${X(b) - X(a)}" height="4" rx="2" fill="${tierColor(t.key)}" opacity=".55"/>
        <text x="${(X(a) + X(b)) / 2}" y="${base + r + 22}" text-anchor="middle" font-size="11" fill="${css('--muted')}">${TIER[t.key]}${W < 520 ? '' : ` (${t.min}${i ? '–' + b : '+'})`}</text>`;
    }).join('');
    svg.innerHTML = zones + dots.map(({ k, x, y }) => `<circle data-go="${k.id}" data-tip="${esc(k.name)}: ${f0(k.grade)} · ${TIER[k.tier] || ''}${k.gate.status === 'breach' ? ' · critical event overdue' : ''}"
      cx="${reduce ? x : X((lo + hi) / 2)}" cy="${reduce ? y : base}" data-x="${x}" data-y="${y}" r="${r}" fill="${tierColor(k.tier)}"
      stroke="${k.gate.status === 'breach' ? css('--crit-ink') : css('--card')}" stroke-width="${k.gate.status === 'breach' ? 2.5 : 1.5}"/>`).join('');
    if (!reduce) requestAnimationFrame(() => requestAnimationFrame(() => svg.querySelectorAll('circle').forEach(c => { c.setAttribute('cx', c.dataset.x); c.setAttribute('cy', c.dataset.y); c.style.cx = c.dataset.x + 'px'; c.style.cy = c.dataset.y + 'px'; })));
  }
  function kidsSection(n) {
    const kids = n.children || [];
    const lvl = LEVEL[n.level];
    if (n.level === 'hospital' && kids.length <= 8) {
      return `<section class="cv-kids"><div class="cv-kids-head"><h2>${plural(kids.length, 'department')}</h2>${legend()}</div>
        <div class="cv-tiles" style="grid-template-columns:repeat(auto-fill,minmax(260px,1fr));margin-top:.8rem">${sorted(kids).map((k, i) => tile(k, i, true)).join('')}</div></section>`;
    }
    const regions = ['All', ...Array.from(new Set(kids.map(facet).filter(Boolean))).sort()];
    if (!regions.includes(ui.region)) ui.region = 'All';
    return `<section class="cv-kids cv-card cv-sec"><div class="cv-kids-head"><h2>${plural(kids.length, lvl)}, at a glance</h2>${legend()}</div>
      ${strip(kids)}
      <div class="cv-controls">
        <input type="search" id="cv-q" placeholder="Search ${lvl}s${n.level === 'group' ? ' or cities' : ''}" value="${esc(ui.q)}" aria-label="Search">
        ${regions.length > 2 ? regions.map(r => `<button class="cv-chip" data-region="${esc(r)}" aria-pressed="${ui.region === r}">${esc(r)}</button>`).join('') : ''}
        <select id="cv-sort" aria-label="Sort">${[['attention', 'Needs attention first'], ['low', 'Lowest grade first'], ['high', 'Highest grade first'], ['fall', 'Biggest fall first'], ['name', 'Name A–Z']]
          .map(([v, l]) => `<option value="${v}"${ui.sort === v ? ' selected' : ''}>${l}</option>`).join('')}</select>
        <select id="cv-view" aria-label="View"><option value="tiles"${ui.view === 'tiles' ? ' selected' : ''}>Tiles</option><option value="list"${ui.view === 'list' ? ' selected' : ''}>Ranked list</option></select>
        <span class="cv-count" id="cv-count"></span>
      </div>
      <div id="cv-kidlist"></div></section>`;
  }
  function legend() {
    return `<div class="cv-legend">${D.tiers.map(t => `<span><i style="background:${tierColor(t.key)}"></i>${TIER[t.key]} ${t.min ? t.min + '+' : 'under ' + D.tiers[D.tiers.indexOf(t) - 1].min}</span>`).join('')}
      <span style="color:${css('--crit-ink')}">${ICON.breach.replace('<svg', '<svg width="13" height="13"')} critical event overdue</span></div>`;
  }
  function renderKids(n) {
    const box = document.getElementById('cv-kidlist');
    if (!box) return;
    const list = sorted(filtered(n.children || []));
    document.getElementById('cv-count').textContent = `${list.length} shown`;
    box.className = ui.view === 'list' ? 'cv-list' : 'cv-tiles';
    box.innerHTML = list.length ? list.map((k, i) => ui.view === 'list' ? lrow(k, i) : tile(k, i, false)).join('') : '<p class="cv-empty">No match.</p>';
    drawStrip(filtered(n.children || []));
  }

  // ---- department: KPI bullet graphs
  function kpiSection(n) {
    const groups = D.pillars.map(p => ({ p, ks: (n.kpis || []).filter(k => k.pillar === p.key) })).filter(g => g.ks.length);
    return `<section class="cv-card cv-sec cv-kids"><div class="cv-kids-head"><h2>KPIs <small>each bar runs from the safe limit (left) to the target (right)</small></h2></div>
      ${groups.map(g => `<div class="cv-kgroup"><h3>${esc(g.p.label)}</h3>${g.ks.map(kpiRow).join('')}</div>`).join('')}</section>`;
  }
  const fmtV = (v, u) => v == null ? '–' : (Math.abs(v) >= 100 ? Math.round(v) : +v.toFixed(1)) + (u === '%' ? '%' : u ? ' ' + u : '');
  const CLS = { 'NABH': 'NABH', 'NABH-S': 'NABH speciality', 'Core': 'Guideline', 'Hosp': 'Hospital' };
  const CLS_NOTE = { 'NABH': 'One of the 32 KPIs every NABH-accredited hospital must monitor.',
    'NABH-S': 'One of the 18 NABH speciality indicators.', 'Core': 'Widely used clinical or regulatory indicator.',
    'Hosp': 'Set by the hospital for its own priorities.' };
  const clsBadge = k => k.cls ? `<span class="cv-cls ${k.cls === 'NABH' || k.cls === 'NABH-S' ? 'nabh' : k.cls.toLowerCase()}">${CLS[k.cls] || esc(k.cls)}</span>` : '';
  const STATE = { insufficient: 'Too few cases', overdue: 'No entries yet', not_applicable: 'Not applicable', not_due: 'Not due' };
  function kpiRow(k) {
    const s = k.score, at = s === 0;
    const bar = s == null ? `<span class="cv-state">${STATE[k.state] || k.state}${k.value != null ? ' · ' + fmtV(k.value, k.unit) : ''}</span>`
      : `<div class="fill" data-w="${Math.max(1, s * 100)}%"></div><div class="mk" style="left:0" data-l="${s * 100}%"></div>`;
    return `<button class="cv-krow${at ? ' floor' : ''}" data-kpi="${k.id}">
      <span class="nm">${esc(k.name)}<small>${clsBadge(k)}${esc(k.code)}</small></span>
      <span class="cv-bullet">${s == null ? '' : '<span class="tr"></span>'}${bar}<span class="ends"><span>limit ${fmtV(k.floor, k.unit)}</span><span>target ${fmtV(k.target, k.unit)}</span></span></span>
      <span class="v">${s == null ? '–' : fmtV(k.value, k.unit)}<small>${s == null ? '' : at ? 'at the safe limit' : Math.round(s * 100) + ' / 100'}</small></span></button>`;
  }

  // ---- KPI drawer (details on demand)
  let drawer, scrim;
  function openKpi(id) {
    let k = null, dept = null;
    for (const n of Object.values(byId)) { const f = (n.kpis || []).find(x => x.id === id); if (f) { k = f; dept = n; break; } }
    if (!k) return;
    const vs = k.trend.filter(v => v != null), mx = Math.max(...vs, k.target, k.floor) || 1;
    drawer.innerHTML = `<button class="x" aria-label="Close">×</button>
      <p class="cv-sub" style="margin:0">${esc(k.code)} · ${esc(dept.name)}</p><h2>${esc(k.name)}</h2>
      ${tierPillKpi(k)}
      <h3 style="font-size:.9rem;margin:1.2rem 0 0;color:${css('--muted')}">Last ${k.trend.length} months</h3>
      <div class="cv-months">${k.trend.map((v, i) => `<div><b>${fmtV(v, k.unit)}</b><i style="height:0" data-h="${v == null ? 0 : Math.max(4, v / mx * 80)}px"></i><span>${monShort(D.periods[i])}</span></div>`).join('')}</div>
      <dl><dt>Target</dt><dd>${fmtV(k.target, k.unit)} (${k.lower_is_better ? 'lower is better' : 'higher is better'})</dd>
      <dt>Safe limit</dt><dd>${fmtV(k.floor, k.unit)}. At or beyond it the KPI scores zero.</dd>
      <dt>This month</dt><dd>${fmtV(k.value, k.unit)} from ${plural(k.volume, 'entry')} (needs ${k.min_volume})</dd>
      <dt>Source</dt><dd>${clsBadge(k)}${esc(k.ref || '–')}${CLS_NOTE[k.cls] ? '<br><span class="cv-note" style="margin:0">' + CLS_NOTE[k.cls] + '</span>' : ''}</dd>
      <dt>Owner</dt><dd>${esc(k.owner || '–')}</dd>
      <dt>Status</dt><dd>${k.illustrative ? 'Illustrative target, awaiting sign-off by the HOD and quality head' : 'Ratified'}</dd></dl>
      ${STATIC ? '<p class="cv-note">In the live system this opens every entry, who made it, and every correction.</p>' : `<a class="btn" href="/kpi/${k.id}">Open full record</a>`}`;
    drawer.classList.add('on'); scrim.classList.add('on'); drawer.querySelector('.x').focus(); grow(drawer);
  }
  function tierPillKpi(k) {
    if (k.score == null) return `<span class="cv-tier none">${STATE[k.state] || k.state}</span>`;
    const t = k.score >= .85 ? 'strong' : k.score >= .5 ? 'watch' : 'act';
    return `<span class="cv-tier ${t}">${ICON[t]}${Math.round(k.score * 100)} / 100</span>`;
  }
  function closeKpi() { drawer.classList.remove('on'); scrim.classList.remove('on'); if (location.hash.startsWith('#k-')) history.back(); }

  // ------------------------------------------------------------------ views
  function view(n) {
    const periodSel = STATIC || D.periods.length < 2 ? `<span>${mon(D.period)}</span>` :
      `<label>Month <select id="cv-period">${D.periods.slice().reverse().map(p => `<option value="${p}"${p === D.period ? ' selected' : ''}>${mon(p)}</option>`).join('')}</select></label>`;
    const body = n.level === 'department' ? kpiSection(n) : kidsSection(n);
    host.innerHTML = `<div class="cv-top"><nav class="cv-crumbs" aria-label="Breadcrumb">${crumbs(n)}</nav><div class="cv-period">${periodSel}</div></div>
      ${hero(n)}<div class="cv-grid2">${pillars(n)}${attention(n)}</div>${body}`;
    countUp(document.getElementById('cv-num'), n.grade);
    renderKids(n); grow(host);
    document.title = n.name + ' · PrecisionCare OS';
  }
  function route() {
    if (!D) return;
    const h = location.hash;
    if (h.startsWith('#k-')) {
      const kid = +h.slice(3);
      if (shown == null) { const d = Object.values(byId).find(n => (n.kpis || []).some(x => x.id === kid)); view(d || byId[rootId]); shown = (d || byId[rootId]).id; }
      openKpi(kid); return;
    }
    if (drawer && drawer.classList.contains('on')) { drawer.classList.remove('on'); scrim.classList.remove('on'); }
    const id = h.startsWith('#u-') ? +h.slice(3) : rootId;
    const n = byId[id] || byId[rootId];
    if (shown === n.id && host.querySelector('.cv-hero')) return;
    shown = n.id;
    const go = () => { view(n); window.scrollTo(0, 0); };
    if (document.startViewTransition && !reduce && host.childElementCount) document.startViewTransition(go); else go();
  }

  // ------------------------------------------------------------------ events
  drawer = document.createElement('aside'); drawer.className = 'cv cv-drawer'; drawer.setAttribute('aria-label', 'KPI details');
  scrim = document.createElement('div'); scrim.className = 'cv-scrim';
  const tip = document.createElement('div'); tip.className = 'cv-tip'; tip.setAttribute('role', 'status');
  document.body.append(scrim, drawer, tip);
  scrim.addEventListener('click', closeKpi);
  drawer.addEventListener('click', e => { if (e.target.closest('.x')) closeKpi(); });
  addEventListener('keydown', e => { if (e.key === 'Escape' && drawer.classList.contains('on')) closeKpi(); });

  host.addEventListener('click', e => {
    const k = e.target.closest('[data-kpi]');
    if (k) { location.hash = 'k-' + k.dataset.kpi; return; }
    const g = e.target.closest('[data-go]');
    if (g) { location.hash = 'u-' + g.dataset.go; return; }
    const r = e.target.closest('[data-region]');
    if (r) { ui.region = r.dataset.region; host.querySelectorAll('[data-region]').forEach(b => b.setAttribute('aria-pressed', b === r)); renderKids(cur()); }
  });
  host.addEventListener('keydown', e => { const g = e.target.closest('li[data-go]'); if (g && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); location.hash = 'u-' + g.dataset.go; } });
  host.addEventListener('input', e => { if (e.target.id === 'cv-q') { ui.q = e.target.value; renderKids(cur()); } });
  host.addEventListener('change', e => {
    if (e.target.id === 'cv-sort') { ui.sort = e.target.value; save(); renderKids(cur()); }
    if (e.target.id === 'cv-view') { ui.view = e.target.value; save(); renderKids(cur()); }
    if (e.target.id === 'cv-period') load(e.target.value);
  });
  host.addEventListener('pointermove', e => {
    const c = e.target.closest('circle[data-tip]');
    if (!c) { tip.classList.remove('on'); return; }
    tip.textContent = c.dataset.tip; tip.classList.add('on');
    const x = Math.min(e.clientX + 14, innerWidth - tip.offsetWidth - 8);
    tip.style.left = x + 'px'; tip.style.top = (e.clientY - tip.offsetHeight - 12) + 'px';
  });
  host.addEventListener('pointerleave', () => tip.classList.remove('on'));
  function cur() { const h = location.hash; return byId[h.startsWith('#u-') ? +h.slice(3) : rootId] || byId[rootId]; }
  const ro = new ResizeObserver(() => { if (D && document.getElementById('cv-strip-svg')) drawStrip(filtered(cur().children || [])); });
  ro.observe(host);
  addEventListener('hashchange', route);
  load();
})();
