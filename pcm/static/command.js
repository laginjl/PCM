// PrecisionGate command view: group -> hospital -> department -> KPI evidence.
// Reads one JSON feed (data-feed on #pcm) and renders everything client-side.
// KPI trend charts load weekly series on demand (/api/series/<dept>, or
// series/h<hospital>.json in the static demo).
// Colour grammar: blue = ordinary data; green / amber / deep amber = performance
// tier; solid red = safety breach only. Every status also has an icon and a word.
(function () {
  'use strict';
  const host = document.getElementById('pcm');
  if (!host) return;
  const STATIC = host.dataset.static === '1';
  const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
  let D = null, byId = {}, parentOf = {}, rootId = null, lastGrade = 0, shown = null;
  const ui = { q: '', region: 'All', sort: 'attention', view: 'ranked', theme: 'auto' };
  try { Object.assign(ui, JSON.parse(localStorage.getItem('pcm-cv2') || '{}'), { q: '' }); } catch (e) { /* no storage */ }
  const save = () => { try { localStorage.setItem('pcm-cv2', JSON.stringify({ sort: ui.sort, view: ui.view, theme: ui.theme })); } catch (e) { /* ignore */ } };

  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const f0 = v => v == null ? '–' : Math.round(v).toString();
  const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  const mon = p => { const [y, m] = p.split('-'); return MONTHS[+m - 1] + ' ' + y; };
  const monShort = p => MONTHS[+p.split('-')[1] - 1];
  const dayMon = iso => { const [, m, d] = iso.split('-'); return `${+d} ${MONTHS[+m - 1]}`; };
  const avg = a => a.reduce((x, y) => x + y, 0) / a.length;

  const ICON = {
    strong: '<svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="9" fill="currentColor" opacity=".18"/><path d="M5.8 10.4l2.7 2.7 5.7-6" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    watch: '<svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="9" fill="currentColor" opacity=".22"/><path d="M10 5.5v5.2" stroke="currentColor" stroke-width="2.3" stroke-linecap="round"/><circle cx="10" cy="14.2" r="1.35" fill="currentColor"/></svg>',
    act: '<svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="9" fill="currentColor" opacity=".18"/><path d="M10 5.5v7.2M6.6 9.6l3.4 3.4 3.4-3.4" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    breach: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2.5l8 3v6.2c0 4.9-3.4 8.6-8 9.8-4.6-1.2-8-4.9-8-9.8V5.5z" fill="currentColor"/><path d="M12 7.6v5.2" stroke="#fff" stroke-width="2.3" stroke-linecap="round"/><circle cx="12" cy="16.2" r="1.35" fill="#fff"/></svg>',
    breachW: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2.5l8 3v6.2c0 4.9-3.4 8.6-8 9.8-4.6-1.2-8-4.9-8-9.8V5.5z" fill="#fff"/><path d="M12 7.6v5.2" stroke="#C0393F" stroke-width="2.3" stroke-linecap="round"/><circle cx="12" cy="16.2" r="1.35" fill="#C0393F"/></svg>',
    open: '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9.5" fill="none" stroke="currentColor" stroke-width="2.2"/><path d="M12 7v5l3.2 2" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/></svg>',
    clear: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2.5l8 3v6.2c0 4.9-3.4 8.6-8 9.8-4.6-1.2-8-4.9-8-9.8V5.5z" fill="currentColor" opacity=".2"/><path d="M8 12.2l2.8 2.8 5.2-5.6" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    due: '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9.5" fill="none" stroke="currentColor" stroke-width="2.2"/><path d="M12 7v5l3.2 2" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/></svg>',
    drop: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 7l6.5 6.5 4-4L21 17" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/><path d="M21 11.5V17h-5.5" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    data: '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9.5" fill="none" stroke="currentColor" stroke-width="2" stroke-dasharray="3 3"/><path d="M12 7.5v5" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/><circle cx="12" cy="16" r="1.2" fill="currentColor"/></svg>',
    improving: '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="10" fill="currentColor" opacity=".16"/><path d="M7 15l4-4 3 3 4-5" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    deteriorating: '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="10" fill="currentColor" opacity=".18"/><path d="M7 9l4 4 3-3 4 5" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    stable: '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="10" fill="currentColor" opacity=".16"/><path d="M6 12.5c2-3 4 3 6 0s4 3 6 0" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/></svg>',
    insufficient: '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9.5" fill="none" stroke="currentColor" stroke-width="2" stroke-dasharray="3 3"/></svg>',
    moon: '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M16.5 12.4A7 7 0 0 1 7.6 3.5a7 7 0 1 0 8.9 8.9z" fill="currentColor"/></svg>'
  };
  const TIER = { strong: 'On track', watch: 'Watch', act: 'Act now' };
  const css = n => getComputedStyle(host).getPropertyValue(n).trim();
  const tierColor = t => css(t === 'strong' ? '--good' : t === 'watch' ? '--warn' : t === 'act' ? '--act' : '--faint');
  const tierPill = t => t ? `<span class="cv-tier ${t}">${ICON[t]}${TIER[t]}</span>` : '<span class="cv-tier none">No grade yet</span>';
  const gateBadge = (g, quiet) => g.status === 'breach' ? `<span class="cv-gb breach">${ICON.breachW}Safety breach${g.breach > 1 ? ' ×' + g.breach : ''}</span>`
    : g.status === 'open' ? `<span class="cv-gb open">${ICON.open}Event open</span>`
    : quiet ? '' : `<span class="cv-gb clear">${ICON.clear}Gate clear</span>`;
  const delta = tr => {
    const a = tr && tr[tr.length - 2], b = tr && tr[tr.length - 1];
    return a == null || b == null ? null : b - a;
  };
  const chg = (d, suffix) => {
    if (d == null) return '<span class="chg flat">–</span>';
    const cls = Math.abs(d) < 0.5 ? 'flat' : d > 0 ? 'up' : 'down';
    const arrow = cls === 'flat' ? '→' : d > 0 ? '▲' : '▼';
    return `<span class="chg ${cls}">${arrow} ${Math.abs(d).toFixed(1)}${suffix || ''}</span>`;
  };
  const LEVEL = { group: 'hospital', hospital: 'department', department: 'KPI' };
  const EYEBROW = { group: 'Group command centre', hospital: 'Hospital', department: 'Department' };
  const plural = (n, w) => `${n} ${n === 1 ? w : w.endsWith('y') ? w.slice(0, -1) + 'ies' : w + 's'}`;
  const prevLabel = () => D.periods.length > 1 ? monShort(D.periods[D.periods.length - 2]) : '';

  function index(n, parent) {
    byId[n.id] = n; parentOf[n.id] = parent;
    (n.children || []).forEach(c => index(c, n.id));
  }
  function load(period) {
    host.innerHTML = '<div class="cv-loading">Loading scores…</div>';
    const url = host.dataset.feed + (period && !STATIC ? (host.dataset.feed.includes('?') ? '&' : '?') + 'period=' + encodeURIComponent(period) : '');
    fetch(url, { credentials: 'same-origin' }).then(r => { if (!r.ok) throw new Error(r.status); return r.json(); }).then(j => {
      if (j.empty) { host.innerHTML = '<div class="cv-loading">You have no dashboard access yet. Your hospital director or the group CEO can give it.</div>'; return; }
      D = j; byId = {}; parentOf = {}; shown = null; index(D.root, null); rootId = D.root.id;
      route();
    }).catch(() => { host.innerHTML = '<div class="cv-loading">Scores could not load. Please reload the page.</div>'; });
  }

  // ------------------------------------------------------------------ helpers
  function inSubtree(id, top) { while (id != null) { if (id === top) return true; id = parentOf[id]; } return false; }
  function path(n) { const p = []; let c = n; while (c) { p.unshift(c); c = parentOf[c.id] != null ? byId[parentOf[c.id]] : null; } return p; }
  function crumbs(n) {
    return path(n).map((p, i, a) => i === a.length - 1 ? `<span aria-current="page">${esc(p.name)}</span>`
      : `<a href="#u-${p.id}">${esc(p.name)}</a><span class="sep">›</span>`).join('');
  }
  function backLink(n) {
    const p = parentOf[n.id] != null ? byId[parentOf[n.id]] : null;
    return p ? `<a class="cv-back" href="#u-${p.id}">‹ ${esc(p.name)}</a>` : `<span class="cv-back" style="font-weight:600">${esc(n.name)}</span>`;
  }
  function hospitalOf(id) { let c = id; while (c != null && byId[c] && byId[c].level !== 'hospital') c = parentOf[c]; return c; }
  function spark(tr, w, h, color) {
    const pts = (tr || []).map((v, i) => [i, v]).filter(p => p[1] != null);
    if (pts.length < 2) return '';
    const vs = pts.map(p => p[1]), lo = Math.min(...vs) - 2, hi = Math.max(...vs) + 2, n = tr.length - 1;
    const xy = pts.map(([i, v]) => [i / n * w, h - (v - lo) / (hi - lo) * h]);
    const last = xy[xy.length - 1];
    return `<svg class="spark" viewBox="0 0 ${w} ${h}" aria-hidden="true"><polyline points="${xy.map(p => p.map(q => q.toFixed(1)).join(',')).join(' ')}" fill="none" stroke="${color}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/><circle cx="${last[0].toFixed(1)}" cy="${last[1].toFixed(1)}" r="3" fill="${color}"/></svg>`;
  }
  function countUp(el, to) {
    if (to == null) { el.firstChild.nodeValue = '–'; return; }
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
  }));
  const isDark = n => ui.theme === 'dark' || (ui.theme === 'auto' && n.level === 'group');
  const THEME_LABEL = { auto: 'Theme: auto', dark: 'Theme: dark', light: 'Theme: light' };

  // ------------------------------------------------------------------ hero
  function hero(n) {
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
      const h = byId[hospitalOf(n.id)];
      sub = [h && h.name, (D.templates || {})[n.template], plural((n.kpis || []).length, 'KPI'), nabh ? nabh + ' set by NABH' : '', mon(D.period)].filter(Boolean).join(' · ');
    }
    const b = n.band, g = n.grade;
    const comp = n.completeness == null ? null : Math.round(n.completeness * 100);
    const gate = n.gate;
    const gIcon = gate.status === 'breach' ? ICON.breach : gate.status === 'open' ? ICON.open : ICON.clear;
    const gHead = gate.status === 'breach' ? `Safety breach: ${plural(gate.breach, 'critical event')} overdue`
      : gate.status === 'open' ? `${plural(gate.open, 'critical event')} open` : 'No overdue critical events';
    const gSub = gate.status === 'breach' ? 'Containment within 24 h or review within 7 days was missed. This is separate from the grade.'
      : gate.status === 'open' ? 'All still within their deadlines.' : 'Every critical event was contained and reviewed on time.';
    const thr = D.tiers.filter(t => t.min > 0).map(t => t.min);
    return `<section class="cv-card cv-hero" aria-label="Overall score">
      <div class="cv-hero-main">
        <p class="cv-eyebrow">${EYEBROW[n.level] || ''}</p>
        <h1>${esc(n.name)}</h1><p class="cv-sub">${esc(sub)}</p>${n.access_note ? `<p class="cv-sub" style="font-weight:600">🔒 ${esc(n.access_note)}</p>` : ''}
        <div class="cv-score"><div class="cv-num" id="cv-num">${g == null ? '–' : '0'}<small>/100</small></div>
          <div style="display:flex;flex-direction:column;gap:.4rem;align-items:flex-start;padding-bottom:.35rem">${tierPill(n.tier)}${delta(n.trend) == null ? '' : `<span class="cv-delta">${chg(delta(n.trend), ' vs ' + prevLabel())}</span>`}</div></div>
        ${g == null ? '<p class="cv-note">Not enough data this month to grade.</p>' : `
        <div class="cv-meter" role="img" aria-label="Grade ${f0(g)}, likely between ${f0(b[0])} and ${f0(b[1])}. Watch from ${thr[1]}, on track from ${thr[0]}.">
          <div class="rail"></div>${thr.map(t => `<div class="thr" style="left:${t}%"></div>`).join('')}
          <div class="range" style="left:${b[0]}%;width:0" data-w="${b[1] - b[0]}%"></div>
          <div class="tick" style="left:0" data-l="${g}%"></div>
        </div>
        <div class="cv-meter-axis"><span style="left:0">0</span>${thr.slice().reverse().map(t => `<span style="left:${t}%">${t}</span>`).join('')}<span style="left:100%">100</span></div>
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
        <div class="cv-trend">${heroTrend(n)}</div>
      </aside>
    </section>`;
  }
  function heroTrend(n) {
    const tr = n.trend || [];
    const pts = tr.map((v, i) => [i, v]).filter(p => p[1] != null);
    if (pts.length < 2) return '';
    const W = 320, H = 50, vs = pts.map(p => p[1]), lo = Math.floor(Math.min(...vs) - 2), hi = Math.ceil(Math.max(...vs) + 2);
    const X = i => 12 + i / (tr.length - 1) * (W - 24), Y = v => 8 + (1 - (v - lo) / (hi - lo)) * (H - 12);
    return `<h3>Grade, last ${tr.length} months</h3><svg viewBox="0 0 ${W} ${H + 16}" role="img" aria-label="Grade by month: ${tr.map((v, i) => monShort(D.periods[i]) + ' ' + f0(v)).join(', ')}">
      <polyline points="${pts.map(([i, v]) => X(i) + ',' + Y(v)).join(' ')}" fill="none" stroke="${css('--blue')}" stroke-width="2" stroke-linejoin="round"/>
      ${pts.map(([i, v], j) => `<circle cx="${X(i)}" cy="${Y(v)}" r="${j === pts.length - 1 ? 4.5 : 3}" fill="${css('--blue')}" stroke="${css('--card')}" stroke-width="1.5"/>
        <text x="${X(i)}" y="${H + 14}" text-anchor="middle" font-size="10.5" fill="${css('--muted')}">${monShort(D.periods[i])}${j === 0 || j === pts.length - 1 ? ' ' + f0(v) : ''}</text>`).join('')}
    </svg>`;
  }

  // ------------------------------------------------------------------ pillars
  function pillars(n) {
    const target = D.tiers[0].min, prev = n.pillars_prev || {};
    const rows = D.pillars.map(p => {
      const v = n.pillars[p.key], w = n.weights[p.key], pv = prev[p.key];
      if (v == null) return `<div class="cv-pillar na"><div class="lab">${esc(p.label)}<small>${n.na.includes(p.key) ? 'Not applicable here' : 'No data'}</small></div><div class="cv-pbar"><span class="tr"></span></div><div class="val">–</div><div class="chg"></div></div>`;
      const d = pv == null ? null : (v - pv) * 100;
      return `<div class="cv-pillar"><div class="lab">${esc(p.label)}<small>${w != null ? Math.round(w * 100) + '% of the grade' : ''}</small></div>
        <div class="cv-pbar" role="img" aria-label="${esc(p.label)} ${Math.round(v * 100)} out of 100${pv != null ? ', last month ' + Math.round(pv * 100) : ''}, target ${target}">
          <span class="tr"></span><span class="fill" data-w="${Math.max(1, v * 100)}%"></span>
          ${pv != null ? `<span class="prev" style="left:${pv * 100}%"></span>` : ''}<span class="tgt" style="left:${target}%"></span></div>
        <div class="val">${Math.round(v * 100)}</div><div class="chg">${chg(d)}</div></div>`;
    }).join('');
    return `<section class="cv-card cv-sec"><h2>Five pillars <small>out of 100</small></h2>
      <div class="cv-key"><span><i class="k-bar"></i>${mon(D.period)}</span>${prevLabel() ? `<span><i class="k-prev"></i>${prevLabel()}</span>` : ''}<span><i class="k-tgt"></i>Target ${target}</span></div>${rows}</section>`;
  }
  function attention(n) {
    const items = D.attention.filter(a => a.unit == null ? n.id === rootId : inSubtree(a.unit, n.id));
    const body = items.length ? `<ol class="cv-att">${items.map(a => {
      const go = a.unit != null && a.unit !== n.id ? ` data-go="${a.unit}" tabindex="0" role="link"` : '';
      return `<li${go}><span class="${a.kind}">${ICON[a.kind] || ''}</span><span>${esc(a.text)}</span></li>`;
    }).join('')}</ol>` : '<p class="cv-empty">Nothing needs your attention here today.</p>';
    return `<section class="cv-card cv-sec"><h2>Needs attention today</h2>${body}</section>`;
  }

  // ------------------------------------------------------------------ children: ranked dot plot (default), tiles, distribution
  const SORTS = [['attention', 'Needs attention first'], ['low', 'Lowest grade first'], ['high', 'Highest grade first'],
    ['fall', 'Biggest fall first'], ['rise', 'Biggest rise first'], ['data', 'Least complete data first'], ['name', 'Name A–Z']];
  function sorted(list) {
    const s = list.slice(), gr = x => x.grade == null ? 999 : x.grade;
    const gateRank = x => x.gate.status === 'breach' ? 0 : x.gate.status === 'open' ? 1 : 2;
    const dd = x => delta(x.trend) ?? 0, cp = x => x.completeness ?? 0;
    const by = {
      attention: (a, b) => gateRank(a) - gateRank(b) || gr(a) - gr(b), low: (a, b) => gr(a) - gr(b), high: (a, b) => gr(b) - gr(a),
      fall: (a, b) => dd(a) - dd(b), rise: (a, b) => dd(b) - dd(a), data: (a, b) => cp(a) - cp(b), name: (a, b) => a.name.localeCompare(b.name)
    };
    return s.sort(by[ui.sort] || by.attention);
  }
  const facet = k => k.level === 'hospital' ? k.region : ((D.templates || {})[k.template] || k.template);
  function filtered(kids) {
    const q = ui.q.trim().toLowerCase();
    return kids.filter(k => (ui.region === 'All' || facet(k) === ui.region) &&
      (!q || (k.name + ' ' + (k.city || '') + ' ' + (facet(k) || '')).toLowerCase().includes(q)));
  }
  function scaleFor(kids) {
    const gs = kids.map(k => k.grade).filter(v => v != null);
    const lo = Math.min(60, Math.floor((Math.min(...gs, 100) - 4) / 10) * 10);
    return { lo: Math.max(0, lo), hi: 100 };
  }
  const pct = (v, S) => ((v - S.lo) / (S.hi - S.lo) * 100).toFixed(2) + '%';
  function rankRow(k, i, S, ranks) {
    const t = k.tier || '', b = k.band, pv = k.trend && k.trend[k.trend.length - 2];
    const thr = D.tiers.filter(x => x.min > S.lo).map(x => x.min);
    const comp = k.completeness == null ? null : Math.round(k.completeness * 100);
    const rel = `<span class="rel m-rel c-rel${k.reliable ? '' : ' low'}" title="${k.reliable ? 'Enough data to trust the grade' : 'Too little data: treat the grade with caution'}"><b>${comp == null ? '–' : comp + '%'}</b> ${k.reliable ? 'reliable' : 'low data'}</span>`;
    const d = delta(k.trend);
    const where = k.level === 'hospital' ? [k.city, k.beds ? k.beds + ' beds' : ''].filter(Boolean).join(' · ') : facet(k);
    const dp = k.grade == null ? '<span class="cv-dp"></span>' : `<span class="cv-dp" aria-hidden="true">${thr.map(x => `<span class="gl" style="left:${pct(x, S)}"></span>`).join('')}
      ${b ? `<span class="bd" style="left:${pct(Math.max(S.lo, b[0]), S)};width:calc(${pct(Math.min(100, b[1]), S)} - ${pct(Math.max(S.lo, b[0]), S)})"></span>` : ''}
      ${pv != null ? `<span class="ln" style="left:${pct(Math.min(pv, k.grade), S)};width:calc(${pct(Math.max(pv, k.grade), S)} - ${pct(Math.min(pv, k.grade), S)})"></span><span class="pv" style="left:${pct(Math.max(S.lo, pv), S)}"></span>` : ''}
      <span class="dt" style="left:${pct(Math.max(S.lo, k.grade), S)};background:${tierColor(t)}"></span></span>`;
    const label = `${k.name}, rank ${ranks[k.id] || '–'}, grade ${f0(k.grade)}, ${TIER[t] || 'no grade'}${d != null ? ', change ' + d.toFixed(1) : ''}${k.gate.status === 'breach' ? ', safety breach' : ''}`;
    return `<button class="cv-rank cv-rrow" data-go="${k.id}" style="--d:${Math.min(i * 10, 360)}ms" aria-label="${esc(label)}">
      <span class="no">${ranks[k.id] || '–'}</span>
      <span class="nm">${esc(k.name)}<small>${esc(where || '')}</small></span>
      ${dp}<span class="g">${f0(k.grade)}</span>
      <span class="m-chg r" style="text-align:right">${chg(d)}</span>
      <span class="m-gate">${gateBadge(k.gate)}</span>${rel}
      <span class="meta">${tierPill(t)}${chg(d, ' vs ' + prevLabel())}${gateBadge(k.gate, true)}${k.reliable ? '' : rel.replace('m-rel c-rel', '')}</span></button>`;
  }
  function rankHead(S) {
    const thr = [S.lo, ...D.tiers.filter(x => x.min > S.lo).map(x => x.min).reverse(), 100];
    const sb = (key, alt, label, cls) => {
      const on = ui.sort === key ? 'descending' : ui.sort === alt ? 'ascending' : null;
      return `<span class="${cls || ''}"><button data-sort="${key}" data-alt="${alt || key}"${on ? ` aria-sort="${on}"` : ''}>${label}</button></span>`;
    };
    return `<div class="cv-rank cv-rhead" role="presentation"><span>#</span>${sb('name', 'name', 'Name')}
      <span class="cv-axis">${thr.map(v => `<span style="left:${pct(v, S)}">${v}</span>`).join('')}</span>
      ${sb('high', 'low', 'Score', 'r')}${sb('rise', 'fall', 'Change', 'r')}${sb('attention', 'attention', 'Safety gate')}${sb('data', 'data', 'Data', 'r c-rel')}</div>`;
  }
  function tile(k, i, big) {
    const t = k.tier || '';
    const d = delta(k.trend);
    const loc = k.level === 'hospital' ? [k.city, k.beds ? k.beds + ' beds' : k.region].filter(Boolean).join(' · ')
      : [facet(k), k.kpis ? plural(k.kpis.length, 'KPI') : ''].filter(Boolean).join(' · ');
    const mini = big ? `<div class="cv-mini">${D.pillars.map(p => {
      const v = k.pillars[p.key];
      return `<div><span>${esc(p.label.split(' ')[0])}</span><div class="bar">${v == null ? '' : `<i data-w="${Math.max(1, v * 100)}%"></i>`}</div><b>${v == null ? '–' : Math.round(v * 100)}</b></div>`;
    }).join('')}</div>` : '';
    const label = `${k.name}, grade ${f0(k.grade)}, ${TIER[t] || 'no grade'}${k.gate.status === 'breach' ? ', safety breach' : ''}`;
    return `<button class="cv-tile ${t}${big ? ' big' : ''}${k.gate.status === 'breach' ? ' breach' : ''}" data-go="${k.id}" style="--d:${Math.min(i * 14, 420)}ms" aria-label="${esc(label)}">
      <span class="nm">${esc(k.name)}</span><span class="loc">${esc(loc)}</span>
      <span class="row"><span><span class="g">${f0(k.grade)}</span>${chg(d)}</span>${spark(k.trend, 64, 26, css('--blue'))}</span>
      <span class="badges">${tierPill(t)}${gateBadge(k.gate, true)}</span>${mini}</button>`;
  }
  function distribution() {
    return `<div class="cv-dist"><h3>Distribution · every dot is one ${'hospital'}</h3><div class="cv-strip" id="cv-strip" role="img" aria-label="Each dot is one unit, placed by its grade"><svg id="cv-strip-svg"></svg></div></div>`;
  }
  function drawStrip(list) {
    const svg = document.getElementById('cv-strip-svg');
    if (!svg) return;
    const W = svg.clientWidth, pad = 14;
    const S = scaleFor(list);
    const X = v => pad + (v - S.lo) / (S.hi - S.lo) * (W - 2 * pad);
    const r = W < 520 ? 4.5 : 5.5, placed = [];
    let top = 0;
    const dots = list.filter(k => k.grade != null).sort((a, b) => a.grade - b.grade).map(k => {
      const x = X(k.grade); let lvl = 0;
      while (placed.some(p => Math.abs(p.x - x) < 2 * r + 1 && p.lvl === lvl)) lvl++;
      placed.push({ x, lvl }); top = Math.max(top, lvl); return { k, x, lvl };
    });
    const base = (top + 1) * (2 * r + 1) + 4;
    svg.parentNode.style.height = (base + 30) + 'px';
    dots.forEach(d => { d.y = base - d.lvl * (2 * r + 1); });
    const ticks = [S.lo, ...D.tiers.filter(t => t.min > S.lo).map(t => t.min).reverse(), 100];
    const axis = `<line x1="${X(S.lo)}" x2="${X(100)}" y1="${base + r + 5}" y2="${base + r + 5}" stroke="${css('--faint')}" stroke-width="1"/>` +
      ticks.map(v => `<line x1="${X(v)}" x2="${X(v)}" y1="${base + r + 2}" y2="${base + r + 8}" stroke="${css('--faint')}"/><text x="${X(v)}" y="${base + r + 21}" text-anchor="middle" font-size="10.5" fill="${css('--muted')}">${v}</text>`).join('');
    svg.innerHTML = axis + dots.map(({ k, x, y }) => `<circle data-go="${k.id}" data-tip="${esc(k.name)}: ${f0(k.grade)} · ${TIER[k.tier] || ''}${k.gate.status === 'breach' ? ' · safety breach' : ''}"
      cx="${reduce ? x : X((S.lo + 100) / 2)}" cy="${reduce ? y : base}" data-x="${x}" data-y="${y}" r="${r}" fill="${tierColor(k.tier)}"
      stroke="${k.gate.status === 'breach' ? css('--crit') : css('--card')}" stroke-width="${k.gate.status === 'breach' ? 2.5 : 1.5}"/>`).join('');
    if (!reduce) requestAnimationFrame(() => requestAnimationFrame(() => svg.querySelectorAll('circle').forEach(c => { c.style.cx = c.dataset.x + 'px'; c.style.cy = c.dataset.y + 'px'; })));
  }
  function legend() {
    const t = D.tiers;
    return `<div class="cv-key" style="margin:0">${t.map((x, i) => `<span><i class="k-dot" style="background:${tierColor(x.key)}"></i>${TIER[x.key]} ${x.min ? x.min + (i ? '–' + (t[i - 1].min - 1) : '+') : 'under ' + t[i - 1].min}</span>`).join('')}
      <span><i class="k-prev"></i>${prevLabel()}</span><span class="cv-gb breach" style="font-size:.7rem">${ICON.breachW}Safety breach</span></div>`;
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
    return `<section class="cv-kids cv-card cv-sec"><div class="cv-kids-head"><h2>${plural(kids.length, lvl)}</h2>${legend()}</div>
      ${distribution().replace('one hospital', 'one ' + lvl)}
      <div class="cv-controls">
        <input type="search" id="cv-q" placeholder="Search ${lvl}s${n.level === 'group' ? ' or cities' : ''}" value="${esc(ui.q)}" aria-label="Search">
        ${regions.length > 2 ? `<div class="cv-chips">${regions.map(r => `<button class="cv-chip" data-region="${esc(r)}" aria-pressed="${ui.region === r}">${esc(r)}</button>`).join('')}</div>` : ''}
        <select id="cv-sort" aria-label="Sort">${SORTS.map(([v, l]) => `<option value="${v}"${ui.sort === v ? ' selected' : ''}>${l}</option>`).join('')}</select>
        <select id="cv-view" aria-label="View"><option value="ranked"${ui.view !== 'tiles' ? ' selected' : ''}>Ranked list</option><option value="tiles"${ui.view === 'tiles' ? ' selected' : ''}>Tiles</option></select>
        <span class="cv-count" id="cv-count"></span>
      </div>
      <div id="cv-kidlist"></div></section>`;
  }
  function renderKids(n) {
    const box = document.getElementById('cv-kidlist');
    if (!box) return;
    const all = n.children || [];
    const ranks = {};
    all.filter(k => k.grade != null).sort((a, b) => b.grade - a.grade).forEach((k, i) => { ranks[k.id] = i + 1; });
    const list = sorted(filtered(all));
    document.getElementById('cv-count').textContent = `${list.length} of ${all.length} shown`;
    const S = scaleFor(all);
    if (ui.view === 'tiles') { box.className = 'cv-tiles'; box.innerHTML = list.length ? list.map((k, i) => tile(k, i, false)).join('') : '<p class="cv-empty">No match.</p>'; }
    else { box.className = 'cv-ranked'; box.innerHTML = rankHead(S) + (list.length ? list.map((k, i) => rankRow(k, i, S, ranks)).join('') : '<p class="cv-empty">No match.</p>'); }
    host.querySelectorAll('#cv-sort option').forEach(o => { o.selected = o.value === ui.sort; });
    drawStrip(filtered(all));
    grow(box);
  }

  // ------------------------------------------------------------------ department: KPI bullet graphs
  function kpiSection(n) {
    const groups = D.pillars.map(p => ({ p, ks: (n.kpis || []).filter(k => k.pillar === p.key) })).filter(g => g.ks.length);
    return `<section class="cv-card cv-sec cv-kids"><div class="cv-kids-head"><h2>KPIs <small>tap any KPI for its weekly trend and evidence</small></h2>
      <div class="cv-key" style="margin:0"><span><i class="k-bar"></i>This month</span><span><i class="k-tgt" style="background:${css('--crit')}"></i>Safe limit</span><span><i class="k-tgt"></i>Target</span></div></div>
      ${groups.map(g => `<div class="cv-kgroup"><h3>${esc(g.p.label)}</h3>${g.ks.map(kpiRow).join('')}</div>`).join('')}</section>`;
  }
  const fmtV = (v, u) => v == null ? '–' : (Math.abs(v) >= 100 ? Math.round(v) : +(+v).toFixed(1)) + (u === '%' ? '%' : u ? ' ' + u : '');
  const CLS = { 'NABH': 'NABH', 'NABH-S': 'NABH speciality', 'Core': 'Guideline', 'Hosp': 'Hospital' };
  const CLS_NOTE = { 'NABH': 'One of the 32 KPIs every NABH-accredited hospital must monitor.',
    'NABH-S': 'One of the 18 NABH speciality indicators.', 'Core': 'Widely used clinical or regulatory indicator.',
    'Hosp': 'Set by the hospital for its own priorities.' };
  const clsBadge = k => k.cls ? `<span class="cv-cls ${k.cls === 'NABH' || k.cls === 'NABH-S' ? 'nabh' : k.cls.toLowerCase()}">${CLS[k.cls] || esc(k.cls)}</span>` : '';
  const STATE = { insufficient: 'Too few cases', overdue: 'No entries yet', not_applicable: 'Not applicable', not_due: 'Not due' };
  function kpiRow(k) {
    const s = k.score, at = s === 0;
    const bar = s == null ? `<span class="cv-state">${STATE[k.state] || k.state}${k.value != null ? ' · ' + fmtV(k.value, k.unit) : ''}</span>`
      : `<span class="tr"></span><span class="lim"></span><span class="tg"></span><span class="fill" data-w="${Math.max(1, s * 100)}%"></span><span class="mk" style="left:0" data-l="${s * 100}%"></span>`;
    return `<button class="cv-krow${at ? ' floor' : ''}" data-kpi="${k.id}">
      <span class="nm">${esc(k.name)}<small>${clsBadge(k)}${esc(k.code)}</small></span>
      <span class="cv-bullet">${bar}${s == null ? '' : `<span class="ends"><span>limit ${fmtV(k.floor, k.unit)}</span><span>target ${fmtV(k.target, k.unit)}</span></span>`}</span>
      <span class="v">${s == null ? '–' : fmtV(k.value, k.unit)}<small>${s == null ? '' : at ? 'at the safe limit' : Math.round(s * 100) + ' / 100'}</small></span></button>`;
  }

  // ------------------------------------------------------------------ KPI evidence: weekly run chart with control limits
  const seriesCache = {};
  function seriesFor(dept) {
    const url = STATIC ? `series/h${hospitalOf(dept.id)}.json` : `/api/series/${dept.id}`;
    if (!seriesCache[url]) seriesCache[url] = fetch(url, { credentials: 'same-origin' }).then(r => { if (!r.ok) throw new Error(r.status); return r.json(); })
      .catch(e => { delete seriesCache[url]; throw e; });
    return seriesCache[url];
  }
  // XmR (individuals) chart, the standard choice for one value per week.
  // Limits = mean ± 2.66 × average moving range. Signals: a point beyond a limit,
  // 7 in a row on one side of the mean (a shift), or 6 rising/falling in a row (a trend).
  function spc(pts, k) {
    const done = pts.filter(p => !p.partial && p.v != null);
    if (done.length < 12) return { ok: false, n: done.length };
    const xs = done.map(p => p.v), mean = avg(xs);
    const mr = avg(xs.slice(1).map((x, i) => Math.abs(x - xs[i])));
    const nonneg = xs.every(x => x >= 0);
    const ucl = mean + 2.66 * mr, lcl = nonneg ? Math.max(0, mean - 2.66 * mr) : mean - 2.66 * mr;
    const sig = xs.map(x => x > ucl ? 'hi' : x < lcl ? 'lo' : null), why = xs.map(x => x > ucl ? 'above the upper limit' : x < lcl ? 'below the lower limit' : '');
    let run = 0, side = 0;
    xs.forEach((x, i) => {
      const s = x > mean ? 1 : x < mean ? -1 : 0;
      if (s && s === side) run++; else { side = s; run = s ? 1 : 0; }
      if (run >= 7) for (let j = i - run + 1; j <= i; j++) { sig[j] = sig[j] || (side > 0 ? 'hi' : 'lo'); why[j] = why[j] || '7+ weeks in a row on one side of the average'; }
    });
    let up = 1, dn = 1;
    for (let i = 1; i < xs.length; i++) {
      up = xs[i] > xs[i - 1] ? up + 1 : 1; dn = xs[i] < xs[i - 1] ? dn + 1 : 1;
      if (up >= 6) for (let j = i - up + 1; j <= i; j++) { sig[j] = sig[j] || 'hi'; why[j] = why[j] || '6+ weeks rising in a row'; }
      if (dn >= 6) for (let j = i - dn + 1; j <= i; j++) { sig[j] = sig[j] || 'lo'; why[j] = why[j] || '6+ weeks falling in a row'; }
    }
    let recent = null;
    for (let i = xs.length - 1; i >= Math.max(0, xs.length - 8); i--) if (sig[i]) { recent = sig[i]; break; }
    const good = s => (s === 'hi') !== !!k.lower_is_better;
    const verdict = recent ? (good(recent) ? 'improving' : 'deteriorating') : 'stable';
    const t = k.target;
    const cap = t == null ? null : k.lower_is_better ? (ucl <= t ? 'always' : lcl > t ? 'never' : 'sometimes') : (lcl >= t ? 'always' : ucl < t ? 'never' : 'sometimes');
    const map = new Map(done.map((p, i) => [p.w, { sig: sig[i], why: why[i], good: sig[i] ? good(sig[i]) : null }]));
    return { ok: true, mean, ucl, lcl, verdict, cap, map, n: done.length };
  }
  const VERDICT = {
    improving: ['Improving', 'A real change for the better, not chance: the recent weeks break the usual pattern.'],
    deteriorating: ['Deteriorating', 'A real change for the worse, not chance: the recent weeks break the usual pattern. Worth a look now.'],
    stable: ['Stable: normal variation only', 'The ups and downs are within the usual range. No real change, so no need to react week to week.'],
    insufficient: ['Not enough weekly data yet', 'Control limits need at least 12 complete weeks. Until then, read the line with caution.']
  };
  const CAP = {
    always: 'At its current variation it will keep meeting the target.',
    sometimes: 'It will meet the target in some weeks and miss it in others, by chance alone.',
    never: 'It will not reach the target unless the way the work is done changes.'
  };
  function niceStep(span) { const p = Math.pow(10, Math.floor(Math.log10(span))), f = span / p; return (f < 1.5 ? 1 : f < 3 ? 2 : f < 7 ? 5 : 10) * p; }
  function kpiChart(k, pts, S) {
    const W = 560, H = 236, L = 40, R = 92, T = 12, B = 30;
    const vals = pts.map(p => p.v).filter(v => v != null);
    const refs = [k.target, k.floor].filter(v => v != null);
    let lo = Math.min(...vals, ...refs, S.ok ? S.lcl : Infinity), hi = Math.max(...vals, ...refs, S.ok ? S.ucl : -Infinity);
    const pad = (hi - lo) * 0.08 || 1; lo -= pad; hi += pad;
    if (lo < 0 && Math.min(...vals, ...refs) >= 0) lo = 0;
    const step = niceStep((hi - lo) / 4); lo = Math.floor(lo / step) * step; hi = Math.ceil(hi / step) * step;
    const n = pts.length, X = i => L + (n === 1 ? 0.5 : i / (n - 1)) * (W - L - R), Y = v => T + (1 - (v - lo) / (hi - lo)) * (H - T - B);
    const C = { ink: css('--ink'), muted: css('--muted'), faint: css('--faint'), line: css('--line'), blue: css('--blue'), crit: css('--crit'), critInk: css('--crit-ink'),
      good: css('--good'), warn: css('--warn'), card: css('--card') };
    let g = '';
    for (let v = lo; v <= hi + step / 2; v += step) g += `<line x1="${L}" x2="${W - R}" y1="${Y(v)}" y2="${Y(v)}" stroke="${C.line}"/><text x="${L - 6}" y="${Y(v) + 3.5}" text-anchor="end" font-size="10.5" fill="${C.muted}">${+v.toFixed(2)}</text>`;
    let lastM = '';
    pts.forEach((p, i) => { const m = p.w.slice(0, 7); if (m !== lastM) { lastM = m; g += `<line x1="${X(i)}" x2="${X(i)}" y1="${H - B}" y2="${H - B + 4}" stroke="${C.faint}"/><text x="${X(i)}" y="${H - B + 16}" font-size="10.5" fill="${C.muted}">${MONTHS[+m.slice(5) - 1]}</text>`; } });
    const labels = [];
    if (S.ok) {
      g += `<rect x="${L}" y="${Y(S.ucl)}" width="${W - L - R}" height="${Math.max(0, Y(S.lcl) - Y(S.ucl))}" fill="${C.blue}" opacity=".08"/>`;
      g += `<line x1="${L}" x2="${W - R}" y1="${Y(S.ucl)}" y2="${Y(S.ucl)}" stroke="${C.muted}" stroke-dasharray="2 3"/><line x1="${L}" x2="${W - R}" y1="${Y(S.lcl)}" y2="${Y(S.lcl)}" stroke="${C.muted}" stroke-dasharray="2 3"/>`;
      g += `<line x1="${L}" x2="${W - R}" y1="${Y(S.mean)}" y2="${Y(S.mean)}" stroke="${C.faint}" stroke-width="1"/>`;
      labels.push({ y: Y(S.ucl), t: 'Upper limit', c: C.muted }, { y: Y(S.lcl), t: 'Lower limit', c: C.muted }, { y: Y(S.mean), t: 'Average', c: C.muted });
    }
    if (k.floor != null) { g += `<line x1="${L}" x2="${W - R}" y1="${Y(k.floor)}" y2="${Y(k.floor)}" stroke="${C.crit}" stroke-width="1.5" stroke-dasharray="6 4"/>`; labels.push({ y: Y(k.floor), t: 'Safe limit ' + fmtV(k.floor, k.unit), c: C.critInk, b: 1 }); }
    if (k.target != null) { g += `<line x1="${L}" x2="${W - R}" y1="${Y(k.target)}" y2="${Y(k.target)}" stroke="${C.ink}" stroke-width="1.5" stroke-dasharray="6 4"/>`; labels.push({ y: Y(k.target), t: 'Target ' + fmtV(k.target, k.unit), c: C.ink, b: 1 }); }
    labels.sort((a, b) => a.y - b.y);
    for (let i = 1; i < labels.length; i++) if (labels[i].y < labels[i - 1].y + 12) labels[i].y = labels[i - 1].y + 12;
    const over = labels.length ? labels[labels.length - 1].y - (H - B) : 0;
    if (over > 0) labels.forEach(l => { l.y -= over; });
    g += labels.map(l => `<text x="${W - R + 6}" y="${l.y + 3.5}" font-size="10.5" font-weight="${l.b ? 600 : 400}" fill="${l.c}">${esc(l.t)}</text>`).join('');
    const segs = []; let cur = [];
    pts.forEach((p, i) => { if (p.v == null) { if (cur.length) segs.push(cur); cur = []; } else cur.push(`${X(i).toFixed(1)},${Y(p.v).toFixed(1)}`); });
    if (cur.length) segs.push(cur);
    g += segs.map(s => `<polyline points="${s.join(' ')}" fill="none" stroke="${C.blue}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>`).join('');
    g += pts.map((p, i) => {
      if (p.v == null) return '';
      const m = S.ok ? S.map.get(p.w) : null;
      const tip = `Week of ${dayMon(p.w)}: ${fmtV(p.v, k.unit)} from ${plural(p.n, 'entry')}${p.partial ? ' (week in progress)' : ''}${m && m.sig ? ' · unusual: ' + m.why : ''}`;
      if (p.partial) return `<circle cx="${X(i)}" cy="${Y(p.v)}" r="4" fill="${C.card}" stroke="${C.blue}" stroke-width="2" data-tip="${esc(tip)}"/>`;
      if (m && m.sig) return `<circle cx="${X(i)}" cy="${Y(p.v)}" r="5.5" fill="${m.good ? C.good : C.warn}" stroke="${C.card}" stroke-width="2" data-tip="${esc(tip)}"/>`;
      return `<circle cx="${X(i)}" cy="${Y(p.v)}" r="3.5" fill="${C.blue}" stroke="${C.card}" stroke-width="1.5" data-tip="${esc(tip)}"/>`;
    }).join('');
    const aria = `Weekly values of ${k.name} over ${pts.length} weeks${S.ok ? `, average ${fmtV(S.mean, k.unit)}, normal range ${fmtV(S.lcl, k.unit)} to ${fmtV(S.ucl, k.unit)}` : ''}. ${VERDICT[S.ok ? S.verdict : 'insufficient'][0]}.`;
    return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(aria)}">${g}</svg>`;
  }
  function chartKey(S) {
    const sw = (inner) => `<svg viewBox="0 0 22 10" aria-hidden="true">${inner}</svg>`;
    return `<div class="cv-ckey">
      <span>${sw(`<line x1="0" x2="22" y1="5" y2="5" stroke="${css('--blue')}" stroke-width="2"/><circle cx="11" cy="5" r="3.2" fill="${css('--blue')}"/>`)}Weekly value</span>
      <span>${sw(`<line x1="0" x2="22" y1="5" y2="5" stroke="${css('--ink')}" stroke-width="1.5" stroke-dasharray="5 3"/>`)}Target</span>
      <span>${sw(`<line x1="0" x2="22" y1="5" y2="5" stroke="${css('--crit')}" stroke-width="1.5" stroke-dasharray="5 3"/>`)}Safe limit</span>
      ${S.ok ? `<span>${sw(`<rect x="0" y="1" width="22" height="8" fill="${css('--blue')}" opacity=".12"/><line x1="0" x2="22" y1="1" y2="1" stroke="${css('--muted')}" stroke-dasharray="2 2"/><line x1="0" x2="22" y1="9" y2="9" stroke="${css('--muted')}" stroke-dasharray="2 2"/>`)}Normal variation (control limits)</span>
      <span>${sw(`<circle cx="6" cy="5" r="4" fill="${css('--good')}"/><circle cx="16" cy="5" r="4" fill="${css('--warn')}"/>`)}Unusual week: better / worse</span>` : ''}
      <span>${sw(`<circle cx="11" cy="5" r="3.5" fill="${css('--card')}" stroke="${css('--blue')}" stroke-width="2"/>`)}Week in progress</span></div>`;
  }

  let drawer, scrim;
  function findKpi(id) {
    for (const n of Object.values(byId)) { const f = (n.kpis || []).find(x => x.id === id); if (f) return [f, n]; }
    return [null, null];
  }
  function openKpi(id) {
    const [k, dept] = findKpi(id);
    if (!k) return;
    const h = byId[hospitalOf(dept.id)];
    const tier = k.score == null ? `<span class="cv-tier none">${STATE[k.state] || k.state}</span>`
      : (t => `<span class="cv-tier ${t}">${ICON[t]}${Math.round(k.score * 100)} / 100 this month</span>`)(k.score >= .85 ? 'strong' : k.score >= .7 ? 'watch' : 'act');
    drawer.innerHTML = `<div class="grab" aria-hidden="true"></div><button class="x" aria-label="Close">×</button>
      <p class="cv-sub" style="margin:0">${esc(k.code)} · ${esc(dept.name)}${h ? ' · ' + esc(h.name) : ''}</p><h2>${esc(k.name)}</h2>
      <div style="display:flex;flex-wrap:wrap;gap:.4rem;align-items:center">${clsBadge(k)}${tier}</div>
      <div class="cv-stats">
        <div><span>This month</span><b>${fmtV(k.value, k.unit)}</b></div>
        <div><span>Sample size</span><b>${k.volume}</b> <span style="display:inline">of ${k.min_volume} needed</span></div>
        <div><span>Target · ${k.lower_is_better ? 'lower' : 'higher'} is better</span><b>${fmtV(k.target, k.unit)}</b></div>
      </div>
      <div id="cv-kchart"><p class="cv-loading-s">Loading the weekly trend…</p></div>
      <h3>About this KPI</h3>
      <dl><dt>Target</dt><dd>${fmtV(k.target, k.unit)} (${k.lower_is_better ? 'lower is better' : 'higher is better'})</dd>
      <dt>Safe limit</dt><dd>${fmtV(k.floor, k.unit)}. At or beyond it the KPI scores zero.</dd>
      <dt>Source</dt><dd>${clsBadge(k)}${esc(k.ref || '–')}${CLS_NOTE[k.cls] ? '<br><span class="cv-note" style="margin:0">' + CLS_NOTE[k.cls] + '</span>' : ''}</dd>
      <dt>Owner</dt><dd>${esc(k.owner || '–')}</dd>
      <dt>Status</dt><dd>${k.illustrative ? 'Illustrative target, awaiting sign-off by the HOD and quality head' : 'Ratified'}</dd></dl>
      ${STATIC ? '<p class="cv-note">In the live system this opens every entry, who made it, and every correction.</p>' : `<a class="btn" href="/kpi/${k.id}">Open full record and evidence</a>`}`;
    drawer.classList.add('on'); scrim.classList.add('on'); drawer.scrollTop = 0; drawer.querySelector('.x').focus({ preventScroll: true });
    seriesFor(dept).then(sr => {
      const box = drawer.querySelector('#cv-kchart');
      if (!box || !drawer.classList.contains('on')) return;
      const raw = (sr.kpis || {})[k.id] || [];
      const pts = raw.map(([w, v, n, partial]) => ({ w, v, n, partial }));
      if (!pts.length) { box.innerHTML = '<p class="cv-note">No weekly entries yet.</p>'; return; }
      const S = spc(pts, k);
      const vk = S.ok ? S.verdict : 'insufficient';
      box.innerHTML = `<div class="cv-verdict ${vk}">${ICON[vk]}<div><b>${VERDICT[vk][0]}</b>${VERDICT[vk][1]}${S.ok && S.cap ? ' ' + CAP[S.cap] : ''}</div></div>
        <h3>Weekly trend · last ${pts.length} weeks</h3><div class="cv-chart">${kpiChart(k, pts, S)}</div>${chartKey(S)}
        <details><summary>Show the numbers</summary><table><thead><tr><th>Week of</th><th>Value</th><th>Entries</th></tr></thead><tbody>
        ${pts.slice().reverse().map(p => `<tr><td>${dayMon(p.w)}${p.partial ? ' (in progress)' : ''}</td><td>${fmtV(p.v, k.unit)}</td><td>${p.n}</td></tr>`).join('')}</tbody></table>
        ${S.ok ? `<p class="cv-note">Average ${fmtV(S.mean, k.unit)}; normal range ${fmtV(S.lcl, k.unit)} to ${fmtV(S.ucl, k.unit)} (XmR control limits from ${S.n} complete weeks).</p>` : ''}</details>`;
    }).catch(() => { const box = drawer.querySelector('#cv-kchart'); if (box) box.innerHTML = '<p class="cv-note">The weekly trend could not load.</p>'; });
  }
  function closeKpi() { drawer.classList.remove('on'); scrim.classList.remove('on'); if (location.hash.startsWith('#k-')) history.back(); }

  // ------------------------------------------------------------------ views
  function view(n) {
    const dark = isDark(n);
    host.classList.toggle('dark', dark); document.body.classList.toggle('cv-dark', dark);
    const periodSel = STATIC || D.periods.length < 2 ? `<span>${mon(D.period)}</span>` :
      `<label>Month <select id="cv-period">${D.periods.slice().reverse().map(p => `<option value="${p}"${p === D.period ? ' selected' : ''}>${mon(p)}</option>`).join('')}</select></label>`;
    const body = n.level === 'department' ? kpiSection(n) : kidsSection(n);
    host.innerHTML = `<div class="cv-top"><nav class="cv-crumbs" aria-label="Breadcrumb">${crumbs(n)}</nav>${backLink(n)}
      <div class="cv-period">${periodSel}<button class="cv-theme" id="cv-theme" title="Auto: dark for the group command centre, light elsewhere">${ICON.moon}<span>${THEME_LABEL[ui.theme] || THEME_LABEL.auto}</span></button></div></div>
      ${hero(n)}<div class="cv-grid2">${pillars(n)}${attention(n)}</div>${body}`;
    countUp(document.getElementById('cv-num'), n.grade);
    renderKids(n); grow(host);
    if (n.level === 'department') seriesFor(n).catch(() => {});
    document.title = n.name + ' · PrecisionGate';
  }
  function route() {
    if (!D) return;
    const h = location.hash;
    if (h.startsWith('#k-')) {
      const kid = +h.slice(3);
      if (shown == null) { const [, d] = findKpi(kid); view(d || byId[rootId]); shown = (d || byId[rootId]).id; }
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
    const th = e.target.closest('#cv-theme');
    if (th) { ui.theme = { auto: 'dark', dark: 'light', light: 'auto' }[ui.theme] || 'auto'; save(); const n = cur(); shown = null; view(n); shown = n.id; return; }
    const sb = e.target.closest('[data-sort]');
    if (sb) { ui.sort = ui.sort === sb.dataset.sort && sb.dataset.alt ? sb.dataset.alt : sb.dataset.sort; save(); renderKids(cur()); return; }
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
  const showTip = e => {
    const c = e.target.closest && e.target.closest('[data-tip]');
    if (!c) { tip.classList.remove('on'); return; }
    tip.textContent = c.dataset.tip; tip.classList.add('on');
    const x = Math.max(8, Math.min(e.clientX + 14, innerWidth - tip.offsetWidth - 8));
    tip.style.left = x + 'px'; tip.style.top = Math.max(8, e.clientY - tip.offsetHeight - 12) + 'px';
  };
  [host, drawer].forEach(el => { el.addEventListener('pointermove', showTip); el.addEventListener('pointerdown', showTip); el.addEventListener('pointerleave', () => tip.classList.remove('on')); });
  drawer.addEventListener('scroll', () => tip.classList.remove('on'));
  function cur() { const h = location.hash; return byId[h.startsWith('#u-') ? +h.slice(3) : rootId] || byId[rootId]; }
  const ro = new ResizeObserver(() => { if (D && document.getElementById('cv-strip-svg')) drawStrip(filtered(cur().children || [])); });
  ro.observe(host);
  addEventListener('hashchange', route);
  load();
})();
