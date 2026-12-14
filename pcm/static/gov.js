// PrecisionGate: question pop-ups, the "ask a question" dialog and the AI coordinator panel.
(function () {
  'use strict';
  var esc = function (s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]; }); };
  var ROLE = { ceo: 'Group CEO', leader: 'Senior leadership', director: 'Hospital director', manager: 'Manager', quality: 'Quality head', hod: 'HOD', owner: 'Staff', reviewer: 'Reviewer' };
  function j(url, opt) {
    opt = opt || {};
    opt.headers = Object.assign({ Accept: 'application/json' }, opt.headers || {});
    return fetch(url, opt).then(function (r) { if (!r.ok) return r.json().catch(function () { return {}; }).then(function (b) { throw new Error(b.detail || ('Error ' + r.status)); }); return r.json(); });
  }
  function form(url, data) {
    var fd = new URLSearchParams();
    Object.keys(data).forEach(function (k) { if (data[k] != null && data[k] !== '') fd.append(k, data[k]); });
    return j(url, { method: 'POST', body: fd, headers: { 'Content-Type': 'application/x-www-form-urlencoded' } });
  }
  function el(html) { var d = document.createElement('div'); d.innerHTML = html.trim(); return d.firstChild; }
  function toast(msg) { var t = el('<div class="g-toast">' + esc(msg) + '</div>'); document.body.appendChild(t); setTimeout(function () { t.classList.add('out'); }, 2600); setTimeout(function () { t.remove(); }, 3200); }

  // ---------------------------------------------------------------- question pop-up
  var shown = {};
  function popup(q) {
    if (shown[q.id] || document.querySelector('.g-modal')) return;
    shown[q.id] = true;
    var m = el('<div class="g-modal" role="dialog" aria-modal="true" aria-labelledby="gq-t"><div class="g-dialog g-question ' + (q.senior ? 'senior' : '') + '">' +
      '<div class="g-q-eyebrow">' + (q.senior ? 'Question from leadership' : 'Question for you') + '</div>' +
      '<h2 id="gq-t">' + esc(q.from) + ' <span class="g-role">' + esc(ROLE[q.from_role] || q.from_role) + '</span></h2>' +
      '<p class="g-q-about">About: <b>' + esc(q.about) + '</b> · ' + esc(q.unit) + '</p>' +
      '<blockquote>' + esc(q.question) + '</blockquote>' +
      '<label class="g-lbl">Your answer<textarea rows="4" placeholder="Answer here. It goes straight back to ' + esc(q.from.split(' (')[0]) + '."></textarea></label>' +
      '<div class="g-row"><button class="g-btn" data-a="send">Send answer</button><button class="g-btn ghost" data-a="later">Answer later</button></div>' +
      '<p class="g-fine">Answering is recorded with your name and time.</p></div></div>');
    document.body.appendChild(m);
    var ta = m.querySelector('textarea'); ta.focus();
    form('/api/inbox/' + q.id + '/seen', {}).catch(function () {});
    m.addEventListener('click', function (e) {
      var a = e.target.getAttribute('data-a');
      if (a === 'later') { m.remove(); badge(); }
      if (a === 'send') {
        if (!ta.value.trim()) { ta.focus(); return; }
        form('/flags/' + q.id + '/answer', { answer: ta.value }).then(function () { m.remove(); toast('Answer sent'); poll(); })
          .catch(function (err) { toast(err.message); });
      }
    });
  }
  var count = 0;
  function badge() { var b = document.querySelector('[data-inbox-count]'); if (b) { b.textContent = count || ''; b.hidden = !count; } }
  function poll() {
    j('/api/inbox').then(function (d) {
      count = d.items.length; badge();
      var first = d.items.find(function (q) { return !q.seen || q.senior; });
      if (first && location.pathname !== '/inbox') popup(first);
    }).catch(function () {});
  }
  if (document.body.dataset.user) { poll(); setInterval(poll, 30000); }

  // ---------------------------------------------------------------- ask dialog
  function ask(opts) {
    if (document.querySelector('.g-modal')) document.querySelector('.g-modal').remove();
    var m = el('<div class="g-modal" role="dialog" aria-modal="true"><div class="g-dialog">' +
      '<h2>Ask a question</h2><p class="g-fine">It pops up on their screen straight away and stays until they answer.</p>' +
      '<label class="g-lbl">To<select data-f="to"><option value="">Head of department</option></select></label>' +
      '<label class="g-lbl">Question<textarea data-f="q" rows="4"></textarea></label>' +
      '<div class="g-row"><button class="g-btn ai" data-a="draft">✦ Draft with coordinator</button><span class="g-ai-why"></span></div>' +
      '<div class="g-row"><button class="g-btn" data-a="send">Send</button><button class="g-btn ghost" data-a="close">Cancel</button></div></div></div>');
    document.body.appendChild(m);
    var sel = m.querySelector('[data-f=to]'), ta = m.querySelector('[data-f=q]');
    ta.value = opts.draft || '';
    j('/api/people/' + opts.unit_id).then(function (ppl) {
      ppl.forEach(function (p) { sel.appendChild(el('<option value="' + p.id + '">' + esc(p.name) + ' · ' + esc(ROLE[p.role] || p.role) + '</option>')); });
      if (opts.to_user_id) sel.value = String(opts.to_user_id);
    }).catch(function () {});
    m.addEventListener('click', function (e) {
      var a = e.target.getAttribute('data-a');
      if (a === 'close' || e.target === m) m.remove();
      if (a === 'draft') {
        e.target.disabled = true; e.target.textContent = '✦ Thinking…';
        var qs = 'unit_id=' + opts.unit_id + (opts.kpi_id ? '&kpi_id=' + opts.kpi_id : '') + (opts.incident_id ? '&incident_id=' + opts.incident_id : '');
        j('/api/coordinator/question?' + qs).then(function (s) {
          var act = s.cards[0].actions[0] || {};
          ta.value = act.draft || s.cards[0].text;
          if (act.to_user_id) sel.value = String(act.to_user_id);
          m.querySelector('.g-ai-why').textContent = (s.cards[0].evidence[0] || {}).label || '';
          e.target.textContent = '✦ Drafted. Edit as you like'; m.dataset.sid = s.id;
        }).catch(function (err) { e.target.textContent = err.message; });
      }
      if (a === 'send') {
        if (!ta.value.trim()) { ta.focus(); return; }
        form('/flags', { unit_id: opts.unit_id, kpi_id: opts.kpi_id, incident_id: opts.incident_id, to_user_id: sel.value, question: ta.value })
          .then(function () {
            if (m.dataset.sid) j('/api/coordinator/' + m.dataset.sid + '/outcome', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ outcome: 'used' }) }).catch(function () {});
            m.remove(); toast('Question sent. It will pop up on their screen.');
          }).catch(function (err) { toast(err.message); });
      }
    });
  }
  window.pgAsk = ask;
  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-ask]');
    if (!b) return;
    e.preventDefault();
    ask({ unit_id: b.dataset.unit, kpi_id: b.dataset.kpi, incident_id: b.dataset.incident, to_user_id: b.dataset.to, draft: b.dataset.draft });
  });

  // ---------------------------------------------------------------- coordinator
  function cardHtml(c) {
    var ev = (c.evidence || []).map(function (x) { return x.link ? '<a href="' + esc(x.link) + '">' + esc(x.label) + '</a>' : '<span>' + esc(x.label) + '</span>'; }).join(' · ');
    var acts = (c.actions || []).map(function (a, i) {
      if (a.type === 'open' || a.type === 'report') return '<a class="g-btn sm' + (i ? ' ghost' : '') + '" href="' + esc(a.link) + '">' + esc(a.label) + '</a>';
      return '<button class="g-btn sm' + (i ? ' ghost' : '') + '" data-ai-ask=\'' + esc(JSON.stringify(a)) + '\'>' + esc(a.label) + '</button>';
    }).join('');
    return '<div class="g-card ' + esc(c.kind) + '"><div class="g-card-t">' + esc(c.title) + '</div><p>' + esc(c.text) + '</p>' +
      (ev ? '<div class="g-ev">Based on: ' + ev + '</div>' : '') + (acts ? '<div class="g-row">' + acts + '</div>' : '') + '</div>';
  }
  function suggestionHtml(s) {
    var st = s.provider === 'simulated'
      ? '<span class="g-chip sim" title="No AI model is connected. The same facts are worded by fixed templates.">Simulated · MedGemma not connected</span>'
      : '<span class="g-chip live">' + esc(s.model) + ' · on your server</span>';
    return '<div class="g-sugg" data-sid="' + s.id + '"><div class="g-sugg-h"><b>' + esc(s.headline) + '</b>' + st + '</div>' +
      s.cards.map(cardHtml).join('') +
      '<div class="g-foot">' + esc(s.note) + ' <button class="g-link" data-outcome="dismissed">Not helpful</button></div></div>';
  }
  window.pgSuggestion = suggestionHtml;
  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-ai-ask]');
    if (b) { e.preventDefault(); ask(JSON.parse(b.getAttribute('data-ai-ask'))); }
    var o = e.target.closest('[data-outcome]');
    if (o) {
      var sg = o.closest('[data-sid]');
      j('/api/coordinator/' + sg.dataset.sid + '/outcome', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ outcome: o.dataset.outcome }) })
        .then(function () { o.replaceWith(document.createTextNode('Thanks, noted.')); }).catch(function () {});
    }
  });

  var drawer;
  function openCoordinator() {
    if (!drawer) {
      drawer = el('<aside class="g-drawer" aria-label="Coordinator"><div class="g-drawer-h"><span class="g-spark">✦</span><b>Coordinator</b><button class="g-x" aria-label="Close">×</button></div>' +
        '<div class="g-drawer-b"><div class="g-loading">Looking through everything you have access to…</div></div>' +
        '<div class="g-drawer-f">Suggests, drafts and reminds. It never changes scores, weights, approvals, safety gates or access. <a href="/coordinator">How it works</a></div></aside>');
      document.body.appendChild(drawer);
      drawer.querySelector('.g-x').onclick = function () { drawer.classList.remove('open'); };
    }
    drawer.classList.add('open');
    var body = drawer.querySelector('.g-drawer-b');
    body.innerHTML = '<div class="g-loading">Looking through everything you have access to…</div>';
    j('/api/coordinator/digest').then(function (s) { body.innerHTML = suggestionHtml(s); })
      .catch(function (err) { body.innerHTML = '<p>' + esc(err.message) + '</p>'; });
  }
  document.addEventListener('click', function (e) { if (e.target.closest('[data-coordinator]')) { e.preventDefault(); openCoordinator(); } });
  if (/[?&]coordinator=1/.test(location.search)) openCoordinator();

  // inline coordinator boxes: <div data-ai-src="/api/coordinator/kpi/12"><button>…</button></div>
  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-ai-run]');
    if (!b) return;
    var box = b.closest('[data-ai-src]');
    b.disabled = true; b.textContent = '✦ Thinking…';
    j(box.dataset.aiSrc).then(function (s) { box.innerHTML = suggestionHtml(s); })
      .catch(function (err) { b.textContent = err.message; });
  });

  // incident triage
  var tri = document.querySelector('[data-triage]');
  if (tri) tri.addEventListener('click', function (e) {
    e.preventDefault();
    var f = tri.closest('form'), text = f.title.value + '. ' + f.description.value, out = document.querySelector('[data-triage-out]');
    if (!text.trim().replace('.', '')) { f.title.focus(); return; }
    tri.textContent = '✦ Thinking…';
    j('/api/coordinator/triage', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text: text }) })
      .then(function (s) {
        tri.textContent = '✦ Suggest priority';
        out.innerHTML = suggestionHtml(s) + '<button class="g-btn sm" data-use-pri="' + esc(s.headline) + '">Use ' + esc(s.headline) + '</button>';
      });
  });
  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-use-pri]');
    if (!b) return;
    e.preventDefault();
    document.querySelector('select[name=priority]').value = b.dataset.usePri;
    b.textContent = 'Priority set to ' + b.dataset.usePri + '. You can still change it.';
  });
})();
