/* Y-finder front end, last script: chat (server-sent events), refine, the Data tab, feedback, similar studies,
   the research guide, watches, the catalog, the panel layout, and the start-up. The other parts are in
   static/js/ (see js/core.js for the load order); they share names through window.YFApp. */
(() => {
  'use strict';
  const ns = window.YFApp;
  const { $, $$, EXAMPLES, FIT_MEANS, NO_COUNT, accessLabel, addLayer, badge, bindPreviewButtons, convRecord, convSave,
    convStart, convTurn, copyProjectLink, countStep, destroyGraph, dimText, earthNote, esc, fit, fitBadges, fitLabel, fitShort, fmtCost,
    getData, getJSON, graphLib, headers, histLoad, importProject, layoutLib, loadDemos, loadProjectLink, local, map, md, msgs,
    openConv, openTour, playDemo, projectNotices, projectSnapshot, pvLine, removeLayer, renderGraph, renderHist,
    licLinks, renderInsights, renderScope, safeUrl, setHist, setMode, showLayers, srcName, state, store, thumbSVG, toast,
    toggleLayer, turnCost, watchPreviews, xMarkers, xStale } = ns;
  // what the other scripts call; function declarations are hoisted, so these are ready before the start-up runs
  Object.assign(ns, { autosize, botMsg, clearView, directionChips, fitTopBar, guideMarkdown, guideShort, handle, handleRefine, handleStudies,
    isWide: (...args) => isWide(...args), mapResized, newConversation, openHandbook, refineCard, refineControls,
    refineStatus, renderData, renderStudies, renderStudiesEntry, scrollChat, send, setRefine, step, switchTab,
    userMsg, watchDialog });

  const PAID_TIP = 'About $0.12 per search in three live checks; $0.23 in the longer demo. Dataset license fees are separate.';
  function searchPaid() {
    return send('Search paid and licensed data for this question', null, 'Paid data search', 'paid');
  }
  function paidNote(m) {
    const g = state.graph; if (!g || m.mode === 'paid') return;
    const gaps = g.nodes.filter((n) => n.core && !state.picks.some((p) =>
      p.verified !== 'unverified' && (p.factors || []).includes(n.id) && ['good', 'likely', 'partial'].includes(p.fit?.overall)));
    if (!gaps.length || (state.paidShown ||= new Set()).has(g.question)) return;
    state.paidShown.add(g.question);
    const row = m.seg('paid-note muted small');
    row.append(document.createTextNode('Open data leave gaps for: ' + gaps.map((n) => n.label).join(', ') + '. '));
    const b = document.createElement('button'); b.type = 'button'; b.className = 'btn';
    b.textContent = 'Search paid data'; b.title = PAID_TIP; b.onclick = searchPaid; row.appendChild(b);
  }

  // ------------------------------------------------------------------ chat

  // state.holdTop: a finished example is read from its question down; the reader's next message follows the chat again
  function scrollChat() { if (state.holdTop) return; const t = $('#tab-chat'); t.scrollTop = t.scrollHeight; }
  function userMsg(text, tag) {
    if (!state.demo) state.holdTop = false;
    $('#welcome').hidden = true;
    const d = document.createElement('div'); d.className = 'msg user'; d.textContent = text; msgs.appendChild(d); scrollChat();
    state.lastUserText = text;
    if (tag) { const t = document.createElement('small'); t.className = 'refined-tag'; t.textContent = tag; d.prepend(t); }
  }
  // A bot message is: one collapsible status line, a row of result pills, the answer text, quick replies, sources.
  function botMsg() {
    const el = document.createElement('div'); el.className = 'msg bot'; msgs.appendChild(el);
    const m = { el, chips: {}, raw: '', tools: 0, pills: {}, start: Date.now(), userText: state.lastUserText || '' };
    el.innerHTML = `<details class="act"><summary><span class="st run"></span><span class="lbl">Thinking</span><span class="cnt"></span></summary><div class="steps"></div></details>
      <div class="strip" hidden></div><div class="md"></div><div class="tail"></div>`;
    m.act = $('.act', el); m.steps = $('.steps', el); m.strip = $('.strip', el); m.text = $('.md', el); m.tail = $('.tail', el);
    m.thinking = { remove() {} };
    m.seg = (cls) => { const s = document.createElement('div'); s.className = cls; m.tail.appendChild(s); return s; };
    m.addText = (delta) => {
      m.raw += delta; const raw = m.raw;
      cancelAnimationFrame(m._raf); m._raf = requestAnimationFrame(() => { m.text.innerHTML = md(raw); scrollChat(); });
    };
    m.chip = (ev) => {
      let c = m.chips[ev.id];
      if (!c) { c = document.createElement('div'); c.className = 'stp'; m.steps.appendChild(c); m.chips[ev.id] = c; m.tools++; }
      c.className = 'stp ' + ev.state;
      c.innerHTML = `<span class="tx">${esc(ev.label)}${ev.summary ? ` <span class="sum">· ${esc(ev.summary)}</span>` : ''}</span>`;
      m.lastChip = c;
      if (ev.state === 'start') $('.lbl', m.act).textContent = ev.label;
      $('.cnt', m.act).textContent = ` · step ${m.tools}`;
      scrollChat();
    };
    // result pills: one per kind, updated in place (graph, scope, map, data, handbook)
    m.pill = (key, html, onClick) => {
      let b = m.pills[key];
      if (!b) { b = document.createElement('button'); b.className = 'rpill'; m.strip.appendChild(b); m.pills[key] = b; m.strip.hidden = false; }
      b.innerHTML = html; b.onclick = onClick; scrollChat(); return b;
    };
    m.card = (html) => { const s = document.createElement('div'); s.innerHTML = html; return s; }; // legacy no-op for replays
    m.layers = 0;
    return m;
  }

  // ------------------------------------------------------------------ progress: the Frame and Data tabs get a check mark
  const REFINE_DIRS = {
    fit: ['Match the data', 'Rewrite it so the available data can answer it.'],
    deeper: ['Why and how', 'Ask why or how it happens, or who is most affected.'],
    focused: ['Narrow the focus', 'Keep one outcome, one main factor and one group.'],
    larger: ['Broader extent', 'Compare more places, or study a wider area or a longer period.'],
    smaller: ['Finer detail', 'Study one neighborhood, site or season closely.'],
    specific: ['Make it measurable', 'Name the measures, place, years and unit to test.'],
    method: ['Study design', 'Use an analysis design the data supports, named plainly.'],
    case: ['Case study', 'Choose one well-covered place or event and explain why it is useful.'],
  };
  const REFINE_HEADS = {
    fit: 'Versions the data can answer', deeper: 'Versions that ask why and how', focused: 'More focused versions',
    larger: 'Versions over a broader extent', smaller: 'Versions with finer detail', specific: 'Measurable versions',
    method: 'Versions built on a study design', case: 'Case study versions',
  };
  const ROUGH_EXAMPLES = [
    'Does green space make people healthier?',
    'Why does flooding affect some places more than others in Bangladesh?',
    'Are clinics too far from people in Kenya?',
    'How is forest loss changing the Amazon?',
  ];
  state.refineOn = local.get('yf_refine') !== '0';
  const refineToggle = document.createElement('button');
  refineToggle.id = 'refineToggle'; refineToggle.type = 'button'; refineToggle.className = 'refine-toggle';
  refineToggle.innerHTML = '<i aria-hidden="true"></i>Refine'; $('#btnAttach').after(refineToggle);
  function refineControls() {
    const search = $('#graphReading button'); if (search) search.disabled = state.busy;
    const on = state.refineOn;
    document.body.classList.toggle('refine-off', !on);
    refineToggle.setAttribute('aria-pressed', String(on));
    refineToggle.title = `Refine suggestions are ${on ? 'on' : 'off'}: Y-finder ${on ? 'offers' : 'can offer'} better versions of your question, checked against the data. Click to turn ${on ? 'off' : 'on'}.`;
    $('#refineFirst').hidden = !on || state.busy || $('#q').value.trim().split(/\s+/).filter(Boolean).length < 5;
    $('#tourRefine').checked = on;
  }
  function noteBeside(el, msg, ms = 4200) {
    // a short note just above the control it is about; a toast over the map is far from it and easy to miss
    const host = $('#ask'); let t = host.querySelector(':scope > .near-tip');
    if (!t) { t = document.createElement('div'); t.className = 'near-tip'; t.setAttribute('role', 'status'); host.appendChild(t); }
    t.textContent = msg; t.hidden = false;
    // just above the control, kept inside the ask box's width; the arrow points at the control's middle
    const w = Math.min(300, host.clientWidth * 0.92); const left = Math.max(0, Math.min(el.offsetLeft - 6, host.clientWidth - w));
    t.style.width = w + 'px'; t.style.left = left + 'px'; t.style.bottom = (host.clientHeight - el.offsetTop + 9) + 'px';
    t.style.setProperty('--arrow', `${Math.round(el.offsetLeft + el.offsetWidth / 2 - left)}px`);
    clearTimeout(noteBeside._t); noteBeside._t = setTimeout(() => { t.hidden = true; }, ms);
  }
  function setRefine(on) {
    state.refineOn = on; local.set('yf_refine', on ? '1' : '0'); refineControls();
    const t = $('#ask > .near-tip');
    if (!on) noteBeside(refineToggle, 'Refine suggestions are off. Click Refine to turn them back on.');
    else if (t) t.hidden = true;
  }
  refineToggle.onclick = () => setRefine(!state.refineOn);
  $('#q').addEventListener('input', refineControls);
  $('#refineFirst').onclick = () => startRefine($('#q').value, 'fit', true);
  refineControls();

  function directionChips(question, draft, selected) {
    const row = document.createElement('div'); row.className = 'refine-directions';
    const label = document.createElement('span'); label.textContent = 'Refine the question:'; row.appendChild(label);
    Object.entries(REFINE_DIRS).forEach(([key, [title, tip]]) => {
      const b = document.createElement('button'); b.type = 'button'; b.textContent = title; b.title = tip;
      b.className = 'refine-chip'; if (selected === key) b.setAttribute('aria-pressed', 'true');
      b.onclick = () => { if (!row.classList.contains('used')) startRefine(question, key, draft); }; row.appendChild(b);
    });
    return row;
  }
  function refineCard(request) {
    if (!state.demo) state.holdTop = false;
    $('#welcome').hidden = true;
    const el = document.createElement('div'); el.className = 'msg bot refine-card';
    el.innerHTML = `<div class="refine-heading"><b>${esc(REFINE_HEADS[request.direction] || 'Refined versions of your question')}</b><span class="refine-cost small muted"></span></div>
      <p class="refine-from">From: “${esc(request.question)}”</p><div class="refine-versions" aria-live="polite"></div>
      <p class="refine-status" role="status"><span class="st"></span><span class="lbl">Writing better versions of your question</span><span class="secs"></span></p>
      <p class="refine-foot small muted">Checked against the Y-finder catalog. The full search also looks at live sources.</p>`;
    if (request.draft) $('.refine-from', el).after(directionChips(request.question, true, request.direction));
    msgs.appendChild(el); scrollChat();
    const card = { el, request, versions: [], checks: {}, t0: Date.now() };
    const tick = () => { const s = $('.refine-status .secs', el); if (s) s.textContent = `${Math.round((Date.now() - card.t0) / 1000)} s`; };
    tick(); card.timer = setInterval(tick, 1000);
    return card;
  }
  // One status line for the whole refine: the catalog checks, then the web search if it is still running.
  function refineProgress(card) {
    const n = card.versions.length, left = n - Object.keys(card.checks).length;
    const what = n === 1 ? 'the version' : `the ${n} versions`;
    if (left > 0) refineStatus(card, `Checking ${what} against the catalog${card.webPending ? ' and the web' : ''}`);
    else if (card.webPending) refineStatus(card, 'Searching the web for more data');
  }
  function refineStatus(card, text) {
    const s = $('.refine-status', card.el); if (!s) return;
    if (text) { $('.lbl', s).textContent = text; return; }
    clearInterval(card.timer); s.remove();  // finished, failed or stopped: the line goes
  }
  function renderRefineVersion(card, v, i) {
    const node = document.createElement('section'); node.className = 'refine-version checking'; node.dataset.i = i;
    node.innerHTML = `<b class="refine-question">${esc(v.question)}</b><p>${esc(v.change)}</p><p>Why it is better: ${esc(v.why)}</p>
      <details class="refine-data"><summary>Checking data...</summary><div></div></details><div class="refine-actions">
      <button type="button" class="btn ghost" data-r="search">Search data for this</button><button type="button" class="btn ghost" data-r="further">Refine further</button><button type="button" class="linkbtn" data-r="edit">Edit</button></div>`;
    $('[data-r=search]', node).onclick = () => send(v.question, { id: card.id, i }, `Refined · ${REFINE_DIRS[v.direction]?.[0] || v.direction}`);
    $('[data-r=further]', node).onclick = () => {
      let row = $('.refine-directions', node); if (row) { row.hidden = !row.hidden; return; }
      row = directionChips(v.question, false); node.appendChild(row); scrollChat();
    };
    $('[data-r=edit]', node).onclick = () => { $('#q').value = v.question; switchTab('chat'); autosize(); refineControls(); $('#q').focus(); };
    return node;
  }
  function handleRefine(ev, card) {
    if (ev.type === 'session') { state.sid = ev.sid; store.set('yf_sid', ev.sid); }
    if (ev.type === 'refine_candidates') {
      card.id = ev.id; card.versions = ev.versions;
      card.webPending = !!ev.web_pending;
      const box = $('.refine-versions', card.el); box.innerHTML = '';
      ev.versions.forEach((v, i) => box.appendChild(renderRefineVersion(card, v, i)));
      refineProgress(card);
    } else if (ev.type === 'refine_check') {
      card.checks[ev.i] = ev; const n = $(`.refine-version[data-i="${ev.i}"]`, card.el); if (!n) return;
      n.className = 'refine-version ' + ev.readiness;
      const found = ev.needs.filter((x) => x.found).length;
      const webOnly = ev.needs.filter((x) => x.via === 'web').length;
      const label = { ready: 'Ready', partial: 'Partial', gaps: 'Gaps' }[ev.readiness];
      $('summary', n).textContent = label ? `${label}: data found for ${found} of ${ev.needs.length} needs${webOnly ? `, ${webOnly} on the web` : ''}` : 'Data not checked in time';
      $('.refine-data div', n).innerHTML = ev.needs.map((x, j) => {
        const leads = x.web || (card.web?.leads || []).filter((l) => l.version === ev.i && l.need === j);
        const source = x.via === 'web' ? 'Found on the web' : x.best ? `${safeUrl(x.best.url) ? `<a href="${esc(safeUrl(x.best.url))}" target="_blank" rel="noopener noreferrer">${esc(x.best.title)}</a>` : esc(x.best.title)} &middot; ${esc(x.best.source || '')} ${fitBadges(x.best.fit)}` : esc(x.note || 'No relevant source found');
        const unsure = x.best && x.uncertain ? `<p class="muted small">${/^Check the /.test(x.uncertain) ? '' : 'Not yet certain: '}${esc(x.uncertain)}</p>` : '';
        return `<div class="refine-need"><p><b>${esc(x.measure)}</b>: ${source}</p>${unsure}${leads.map((l) => safeUrl(l.url) ? `<p class="refine-web-lead">${badge('unknown', 'Web')} <a href="${esc(safeUrl(l.url))}" target="_blank" rel="noopener noreferrer">${esc(l.title)}</a> <span class="muted">${esc(l.publisher)}</span></p>` : '').join('')}</div>`;
      }).join('');
      // Keep versions in their original positions while checks and web leads arrive.
      refineProgress(card);
    } else if (ev.type === 'refine_web') {
      card.web = ev; card.webPending = false;
      const foot = $('.refine-foot', card.el);
      foot.textContent = ev.note ? `Checked against the Y-finder catalog. ${ev.note}. The full search can look for more data.` :
        'Checked against the Y-finder catalog and the web. Web finds are leads; the full search checks their fit.';
      Object.values(card.checks).forEach((c) => handleRefine(c, card));
    } else if (ev.type === 'done') {
      refineStatus(card);
      const c = $('.refine-cost', card.el); c.textContent = `${ev.elapsed} s · ${fmtCost(ev.cost_usd)}`;
      c.title = `Estimated cost: $${(ev.cost_usd || 0).toFixed(4)} · ${ev.model}`;
    } else if (ev.type === 'error') {
      refineStatus(card);
      const p = document.createElement('p'); p.className = 'err'; p.textContent = ev.message; card.el.appendChild(p);
      $$('.checking summary', card.el).forEach((x) => { x.textContent = 'Check interrupted'; });
    }
    scrollChat();
  }
  async function startRefine(question, direction = 'fit', draft = false) {
    question = question.trim(); if (state.busy || !question) return;
    countStep('question_asked');
    state.busy = true; $('#btnSend').disabled = true; $('#q').value = ''; autosize(); refineControls(); switchTab('chat');
    if (state.restoring) await state.restoring;
    const request = { question, direction, draft }; if (!state.conv) convStart(question);
    const t = { r: request, ev: [] }; state.conv.turns.push(t); const card = refineCard(request);
    try {
      const r = await fetch('api/refine', { method: 'POST', headers: headers(), body: JSON.stringify({sid: state.sid, ...request}) });
      if (!r.ok) { if (r.status === 401) askCode(); throw new Error((await r.json()).error || r.statusText); }
      const reader = r.body.getReader(), dec = new TextDecoder(); let buf = '', finished = false;
      for (;;) {
        const {value, done} = await reader.read(); if (done) break; buf += dec.decode(value, {stream: true});
        let i; while ((i = buf.indexOf('\n\n')) >= 0) {
          const chunk = buf.slice(0, i); buf = buf.slice(i + 2);
          for (const line of chunk.split('\n')) if (line.startsWith('data: ')) {
            const ev = JSON.parse(line.slice(6)); convRecord(t, ev); handleRefine(ev, card); if (ev.type === 'done') finished = true;
          }
        }
      }
      if (!finished && !t.ev.some((e) => e.type === 'error')) throw new Error('Refinement interrupted. Please try again.');
    } catch (err) { const ev = {type: 'error', message: err.message}; convRecord(t, ev); handleRefine(ev, card); }
    finally { refineStatus(card); state.busy = false; $('#btnSend').disabled = false; refineControls(); convSave(); }
  }

  const STEPS = ['frame', 'scope', 'data', 'map'];
  function step(name, status) {
    const tab = { frame: 'frame', scope: 'frame', data: 'data' }[name]; if (!tab) return;
    $(`.tabs button[data-tab="${tab}"]`).classList.toggle('done', status === 'done');
  }

  async function send(text, refineHint, tag, mode) {
    text = (text || '').trim(); if (!text || state.busy) return;
    state.busy = true; $('#btnSend').disabled = true; switchTab('chat');
    refineControls(); $$('.refine-row', msgs).forEach((r) => r.classList.add('used'));
    if (state.restoring) await state.restoring;
    if (!state.graph) step('frame', 'active');
    countStep('question_asked'); graphLib(layoutLib(state.layout)); // the graph layout loads while the model frames the question
    userMsg(text, tag); $('#q').value = ''; autosize();
    const m = botMsg(); const turn = convTurn(text); m.turn = state.conv.turns.length - 1;
    if (tag) turn.tag = tag;
    if (mode === 'paid') { turn.mode = mode; m.mode = mode; }
    try {
      const r = await fetch('api/chat', { method: 'POST', headers: headers(), body: JSON.stringify({ sid: state.sid, message: text, ...(refineHint ? {refine: refineHint} : {}), ...(mode === 'paid' ? {mode} : {}) }) });
      if (!r.ok) {
        const j = await r.json().catch(() => ({}));
        if (r.status === 401) { askCode(); }
        throw new Error(j.error || `Server error ${r.status}`);
      }
      const reader = r.body.getReader(); const dec = new TextDecoder(); let buf = '';
      for (;;) {
        const { value, done } = await reader.read(); if (done) break;
        buf += dec.decode(value, { stream: true });
        let i;
        while ((i = buf.indexOf('\n\n')) >= 0) {
          const chunk = buf.slice(0, i); buf = buf.slice(i + 2);
          chunk.split('\n').forEach((line) => { if (line.startsWith('data: ')) { try { const ev = JSON.parse(line.slice(6)); convRecord(turn, ev); handle(ev, m); if (ev.type === 'recommendations') m.recs = true; } catch (err) { console.warn(err); } } });
        }
      }
    } catch (err) {
      m.seg('md').innerHTML = `<p style="color:var(--poor)">${esc(err.message || err)}</p>`;
      convRecord(turn, { type: 'error', message: String(err.message || err) });
      m.failed = true; $('.refine-row', m.el)?.remove();
    } finally {
      m.thinking.remove(); state.busy = false; $('#btnSend').disabled = false; scrollChat(); convSave();
      refineControls();
      if (m.recs) watchPreviews(false);
      if (m.recs && !m.failed && state.picks.length) countStep('first_recommendation'); // the first dataset cards of a live answer
    }
  }

  function handle(ev, m) {
    if (ev.type === 'studies') { handleStudies(ev); return; }
    switch (ev.type) {
      case 'session': state.sid = ev.sid; store.set('yf_sid', ev.sid); break;
      case 'text': m.addText(ev.delta); break;
      case 'tool': m.chip(ev); break;
      case 'results': if (m.lastChip && ev.items && ev.items.length) {
        const ul = document.createElement('ul');
        ul.innerHTML = ev.items.slice(0, 8).map((x) => `<li>${safeUrl(x.url) ? `<a href="${esc(safeUrl(x.url))}" target="_blank" rel="noopener">${esc(x.title)}</a>` : esc(x.title)}</li>`).join('');
        m.lastChip.appendChild(ul);
      } break;
      case 'choices': m.choices = ev; break;
      case 'graph': m.graphQuestion = ev.graph.question; state.graph = ev.graph; renderGraph(); step('frame', 'done');
        if (m.pill) m.pill('graph', `<b>Graph</b> ${ev.graph.nodes.length} factors`, () => switchTab('frame')); break;
      case 'scope': state.scope = ev.scope; m.scopeSet = true; renderScope(); step('scope', 'done'); if (m.pill) {
        const s = ev.scope; const t0 = String(s.time_start || '').slice(0, 7), t1 = String(s.time_end || '').slice(0, 7);
        m.pill('scope', `<b>Scope</b> ${esc((s.extent_name || 'Study area').split(',')[0])} · ${esc(t0)}${t1 && t1 !== t0 ? '–' + esc(t1) : ''}${s.spatial_resolution_m ? ' · ' + esc(s.spatial_resolution_m) + ' m' : ''}`,
          () => { switchTab('frame'); setTimeout(() => $('#scopeCard').scrollIntoView({ behavior: 'smooth' }), 60); });
      } break;
      case 'layer': {
        if (state.replayingProject) break; // Portable layer records are legend text, never map sources.
        const pill = (e) => {
          if (ev.layer.style === 'scope' || !m.pill) return;
          m.layers++;
          m.pill('map', `${e && e.fc ? thumbSVG(e.fc, e.color) : ''}<b>Map</b> ${m.layers} layer${m.layers > 1 ? 's' : ''}`, () => { fit(ev.layer.bbox); showLayers(true); });
        };
        if (!state.mapReady) { addLayer(ev.layer); pill(null); } // queued until the map loads (a replay right after a reload)
        else addLayer(ev.layer).then((e) => { if (e) pill(e); });
      } break;
      case 'zoom': fit(ev.bbox); break;
      case 'recommendations': state.picks = ev.picks || []; state.methods = ev.methods || []; state.nextSteps = ev.next_steps || []; renderData(); step('data', 'done');
        if (state.graph) renderGraph(); // coverage shows once datasets are known (a replay may bring the graph first)
        if (m.pill) {
        const good = state.picks.filter((p) => p.fit.overall === 'good').length, likely = state.picks.filter((p) => p.fit.overall === 'likely').length;
        m.pill('data', `<b>Data</b> ${good + likely} of ${state.picks.length} fit${likely ? ` (${likely} need${likely === 1 ? 's' : ''} a check)` : ''}`, () => switchTab('data'));
      } break;
      case 'handbook': if (m.pill) m.pill('hb', '<b>Handbook</b> open', () => openHandbook(ev.ref, ev.title)); break;
      case 'citations': {
        m.cites = (m.cites || []).concat(ev.items);
        let s = $('.cites', m.tail); if (!s) s = m.seg('cites');
        s.innerHTML = `<details><summary>Sources (${m.cites.length})</summary>${m.cites.slice(0, 10).map((c) => safeUrl(c.url) ? `<a href="${esc(safeUrl(c.url))}" target="_blank" rel="noopener">${esc((c.title || c.url).slice(0, 70))}</a>` : '').join('')}</details>`;
      } break;
      case 'error': m.failed = true; m.seg('err').innerHTML = `<p style="color:var(--poor)">${esc(ev.message)}</p>`; break;
      case 'done': {
        if (ev.response_id && state.conv) state.conv.rid = ev.response_id;
        if (m.act) {
          const st = $('.st', m.act); st.className = 'st ok';
          $('.lbl', m.act).textContent = `${m.tools} step${m.tools === 1 ? '' : 's'}`;
          const u = ev.usage || {}; const tok = (u.input || 0) + (u.output || 0);
          const cost = ev.cost_usd != null ? ev.cost_usd : turnCost(u, ev.model);
          const modelId = String(ev.model || '').replace(/^recorded\s*·\s*/, '');
          const c = $('.cnt', m.act);
          c.textContent = ` · ${ev.elapsed}s${tok ? ` · ${tok >= 1000 ? Math.round(tok / 1000) + 'k' : tok} tokens` : ''}${cost != null && tok ? ` · ${cost < 0.01 ? '' : 'about '}${fmtCost(cost)}` : ''}${String(ev.model || '').startsWith('recorded') ? ' · recorded' : ''}`;
          c.title = tok ? `${(u.input || 0).toLocaleString()} input tokens${u.cached ? ` (${u.cached.toLocaleString()} from cache)` : ''} and ${(u.output || 0).toLocaleString()} output tokens over ${u.steps || '?'} model calls${cost != null ? `; about $${cost.toFixed(3)} at list prices` : ''}` : '';
        }
        if (m.choices && m.choices.options && m.choices.options.length) {
          const box = m.seg('choices');
          m.choices.options.forEach((o) => { const b = document.createElement('button'); b.textContent = o; b.onclick = () => { box.classList.add('used'); send(o); }; box.appendChild(b); });
        }
        if (!m.failed && m.el && ((state.picks || []).length || m.graphQuestion)) takeawayRow(m);
        if (!m.failed && m.el) {
          if (m.mode === 'paid' && state.graph) {
            (state.paidSearched ||= new Set()).add(state.graph.question); renderData();
          } else paidNote(m);
        }
        if (m.scopeSet && !m.failed && m.el) earthNote(m);
        if (m.graphQuestion && !m.failed && m.el) {
          $$('.refine-row', msgs).forEach((r) => r.classList.add('used'));
          const row = directionChips(m.graphQuestion, false); row.classList.add('refine-row'); refineFold(m, row);
        }
        m.model = String(ev.model || '').replace(/^recorded\s*·\s*/, '') || undefined; // the model that answered, for the feedback row
        if (!m.fb && state.conv && !m.failed) feedbackRow(m); // a failed turn is not an answer to rate
      } break;
      default: break;
    }
  }

  // What to do with an answer: get the data first (js/getdata.js), then the research guide, Share and Refine.
  // All reuse what the answer already holds; nothing here calls the model until a refinement is chosen.
  function takeawayRow(m) {
    $$('.takeaway', msgs).forEach((r) => r.remove());
    const row = m.seg('takeaway');
    if (!(state.picks || []).length) return; // an answer with a graph and no datasets: Refine only
    row.innerHTML = `<button type="button" class="btn primary" data-t="get" title="Where to get each dataset, with your study area and dates for the download pages">Get these data</button><button type="button" class="btn ghost" data-t="guide" title="${esc(GUIDE_TIP)}">Save research guide</button><button type="button" class="btn ghost" data-t="share" title="Copy a link to a copy of this conversation (you are asked first)">Share</button>`;
    $('[data-t=get]', row).onclick = getData;
    $('[data-t=guide]', row).onclick = () => guideOpen(false);
    $('[data-t=share]', row).onclick = shareNow;
  }
  // the eight ways to refine stay folded under one button until asked for
  function refineFold(m, row) {
    const b = document.createElement('button'); b.type = 'button'; b.className = 'btn ghost'; b.dataset.t = 'refine';
    b.textContent = 'Refine the question'; b.title = 'Eight ways to rewrite your question, checked against the data'; b.setAttribute('aria-expanded', 'false');
    b.onclick = () => { row.hidden = !row.hidden; b.setAttribute('aria-expanded', String(!row.hidden)); if (!row.hidden) row.scrollIntoView({ block: 'nearest' }); };
    const bar = $('.takeaway', m.el); bar.appendChild(b); row.hidden = true; bar.after(row);
  }
  function shareNow() {
    if (!state.conv?.turns.length || state.busy || state.restoring) { toast('Wait for the current answer to finish.'); return; }
    copyProjectLink().catch((err) => toast(err.message));
  }

  // ------------------------------------------------------------------ data tab
  const verifiedText = { catalog: 'From the Y-finder catalog', search: 'From a live search', web: 'From a web source', unverified: 'Not verified: not found by a search' };
  const yearOf = (s) => { const m = String(s ?? '').match(/(\d{4})(?:-(\d{2}))?/); return m ? +m[1] + ((+m[2] || 1) - 1) / 12 : null; };
  function timeBar(p) {
    const s0 = yearOf(state.scope?.time_start), s1 = yearOf(state.scope?.time_end); const d0 = yearOf(p.t0);
    if (s0 == null || d0 == null) return '';
    const now = new Date().getFullYear() + 0.99; const d1 = p.t1 != null ? yearOf(p.t1) + 0.99 : Math.max(now, (s1 ?? s0) + 0.99);
    const e1 = (s1 ?? s0) + (String(state.scope.time_end || '').length === 4 ? 0.99 : 0.08);
    const lo = Math.min(d0, s0) - 0.5, hi = Math.max(d1, e1) + 0.5; const X = (v) => (((v - lo) / (hi - lo)) * 96 + 2).toFixed(2);
    const ongoing = p.t1 == null;
    const win = String(state.scope.time_start).slice(0, 4) + (String(state.scope.time_end).slice(0, 4) !== String(state.scope.time_start).slice(0, 4) ? '-' + String(state.scope.time_end).slice(0, 4) : '');
    // each label sits where its years are: the study window above the bar, the data's first and last year below it
    const wMid = (+X(s0) + +X(e1)) / 2; const wPos = wMid > 82 ? `right:${(100 - +X(e1)).toFixed(1)}%` : wMid < 18 ? `left:${X(s0)}%` : `left:${wMid.toFixed(1)}%;transform:translateX(-50%)`;
    const dEnd = ongoing ? 'ongoing' : String(Math.floor(d1 - 0.01)); const close = +X(d1) - +X(d0) < 22;
    const dLabels = close ? `<span style="left:${X(d0)}%">${Math.floor(d0)}${dEnd !== String(Math.floor(d0)) ? '–' + dEnd : ''}</span>`
      : `<span style="left:${X(d0)}%">${Math.floor(d0)}</span><span style="right:${(100 - +X(d1)).toFixed(1)}%">${dEnd}</span>`;
    return `<div class="tb"><div class="tb-w" style="${wPos}">Your study: ${esc(win)}</div><svg class="timebar" viewBox="0 0 100 16" preserveAspectRatio="none" aria-label="Data years versus your study window">
      <rect x="${X(d0)}" y="5" width="${Math.max(0.6, X(d1) - X(d0))}" height="6" rx="2" fill="#9db4d6"/>${ongoing ? `<rect x="${X(now)}" y="5" width="${Math.max(0, X(d1) - X(now))}" height="6" fill="#9db4d6" opacity=".35"/>` : ''}
      <rect x="${X(s0)}" y="1.5" width="${Math.max(1.4, X(e1) - X(s0))}" height="13" rx="2" fill="#00356b" fill-opacity=".1" stroke="#00356b" stroke-width="1.2" vector-effect="non-scaling-stroke"/></svg>
      <div class="tb-l">${dLabels}</div></div>`;
  }
  function showCoverage(p) {
    if (!state.mapReady || !p.bbox) { toast('Coverage for this source is not listed.'); return; }
    const [w, s, e, n] = p.bbox; const global = e - w >= 300;
    const fc = { type: 'FeatureCollection', features: [{ type: 'Feature', properties: {}, geometry: { type: 'Polygon', coordinates: [[[w, s], [e, s], [e, n], [w, n], [w, s]]] } }] };
    if (map.getSource('coverage')) map.getSource('coverage').setData(fc);
    else { map.addSource('coverage', { type: 'geojson', data: fc }); map.addLayer({ id: 'coverage', type: 'line', source: 'coverage', paint: { 'line-color': '#db2777', 'line-width': 2.5, 'line-dasharray': [1, 1] } }); }
    if (global) { toast(`${p.title}: global coverage`); return; }
    const sb = state.scope?.bbox; const b = sb ? [Math.min(w, sb[0]), Math.min(s, sb[1]), Math.max(e, sb[2]), Math.max(n, sb[3])] : p.bbox;
    fit(b); toast(`Pink box: area covered by ${p.title}`);
  }
  const DOT_KEY = { good: 'Fits', likely: 'Fits, needs a check', partial: 'Partly fits', poor: 'Does not fit', unknown: 'Not listed' };
  function renderMatrix(ps) {
    if (!ps.length) { $('#matrix').innerHTML = ''; return; }
    const cell = (x) => `<td title="${esc(dimText(x))}"><span class="fitdot ${esc(x?.label || 'unknown')}"></span></td>`;
    // what the dots mean, in words: only the kinds shown in this table
    const shown = new Set(ps.flatMap((p) => [p.fit.extent, p.fit.time, p.fit.resolution, { label: p.fit.overall }].map((x) => x?.label || 'unknown')));
    const dotKey = `<div class="dot-key">${Object.entries(DOT_KEY).filter(([k]) => shown.has(k)).map(([k, t]) => `<span><i class="fitdot ${k}"></i>${t}</span>`).join('')}</div>`;
    $('#matrix').innerHTML = `<table class="matrix"><thead><tr><th>Dataset</th><th>Area</th><th>Time</th><th>Detail</th><th title="Overall fit: the weakest of area, time and detail. A hollow dot: fits, needs a check (the metadata leave out something your study asks for)">Fit</th><th>Access</th></tr></thead><tbody>${
      ps.map((p) => `<tr><td data-ref="${esc(p.ref)}" title="${esc(p.title)}">${esc(p.title)}</td>${cell(p.fit.extent)}${cell(p.fit.time)}${cell(p.fit.resolution)}${cell({ label: p.fit.overall, reason: p.fit.overall === 'likely' ? `${fitLabel.likely}. ${p.fit.overall_reason || ''}` : fitLabel[p.fit.overall] })}<td>${badge(p.fit.access?.label || 'unknown', { open: 'Open', yale: 'Yale', request: 'Reg.', paid: 'Paid' }[p.fit.access?.label] || '?', p.fit.access?.reason)}</td></tr>`).join('')}</tbody></table>${dotKey}`;
    $$('#matrix td[data-ref]').forEach((td) => { td.onclick = () => {
      const c = $$('.dcard').find((x) => x.dataset.ref === td.dataset.ref);
      if (c) { c.scrollIntoView({ behavior: 'smooth', block: 'center' }); c.animate([{ boxShadow: '0 0 0 3px #286dc0' }, { boxShadow: 'none' }], { duration: 1400 }); }
    }; });
  }
  function renderData() {
    renderStudiesEntry();
    const ps = state.picks || []; const hide = $('#hidePoor').checked;
    const order = { core: 0, supporting: 1, alternative: 2 };
    renderMatrix(ps.slice().sort((a, b) => (order[a.role] ?? 1) - (order[b.role] ?? 1)));
    $('#dataEmpty').hidden = ps.length > 0; $('#hidePoorWrap').hidden = !ps.length;
    $('#nData').hidden = !ps.length; $('#nData').textContent = ps.length;
    const groups = [['core', 'Core data'], ['supporting', 'Supporting data'], ['alternative', 'Alternatives']];
    const nodeLabel = (id) => (state.graph?.nodes.find((n) => n.id === id) || {}).label || id;
    let html = '';
    groups.forEach(([role, name]) => {
      const g = ps.filter((p) => (p.role || 'supporting') === role && !(hide && p.fit.overall === 'poor')); if (!g.length) return;
      html += `<div class="group-h">${esc(name)}<span class="gcount">${g.length}</span></div>`;
      g.forEach((p) => {
        // one line that matters most: the first dimension that does not fit, else "fits"
        const worst = ['resolution', 'extent', 'time'].map((k) => p.fit[k]).find((x) => x && (x.label === 'poor' || x.label === 'partial'));
        const dimName = { extent: 'area', time: 'time', resolution: 'detail' };
        const goods = Object.keys(dimName).filter((k) => p.fit[k]?.label === 'good').map((k) => dimName[k]);
        const tableNoDetail = p.data_type === 'table' && p.fit.resolution?.label === 'unknown'; // a table has no cell size to check
        const unknown = Object.keys(dimName).filter((k) => p.fit[k]?.label === 'unknown' && !(k === 'resolution' && tableNoDetail)).map((k) => dimName[k]);
        const list = (xs) => xs.length > 1 ? xs.slice(0, -1).join(', ') + ' and ' + xs[xs.length - 1] : xs[0];
        const likely = !worst && p.fit.overall === 'likely' && `${fitLabel.likely}. ${p.fit.overall_reason || ''}`.trim(); // what to check, and how
        const one = (worst ? worst.reason : likely ? likely : !unknown.length ? (tableNoDetail ? `Fits your ${list(goods) || 'question'} (a table)` : 'Fits your area, time and detail')
          : goods.length ? `Fits your ${list(goods)}; ${list(unknown)} not listed` : 'Details not listed; check the source');
        const reasons = ['extent', 'time', 'resolution'].map((k) => p.fit[k]).filter((x) => x && x.label !== 'unknown').map((x) => `<li>${esc(x.reason)}</li>`).join('');
        const url = safeUrl(p.url); const acc = p.fit.access?.label || 'unknown';
        html += `<div class="dcard ${p.fit.overall === 'poor' ? 'poorfit' : ''}" data-ref="${esc(p.ref)}">
          <div class="t"><span class="fitdot ${esc(p.fit.overall)}" title="${esc(fitLabel[p.fit.overall] || '')}"></span><span class="tt" title="${esc(p.title)}">${esc(p.title)}</span>${p.data_type === 'table' ? '<span class="tbl-badge" title="Non-spatial data: a table (statistics, survey, records). It is joined to a map when it has place codes.">Table</span>' : ''}${acc !== 'open' && acc !== 'unknown' ? badge(acc, accessLabel[acc], p.fit.access?.reason) : ''}${p.verified === 'unverified' ? badge('poor', 'Not verified', verifiedText.unverified) : ''}<span class="chev">›</span></div>
          <div class="src">${esc([srcName(p.source), p.resolution, p.time].filter(Boolean).join(' · '))}</div>
          ${licLinks(p)}
          <div class="one ${esc(worst ? worst.label : likely ? 'likely' : unknown.length ? 'unknown' : p.fit.overall)}">${esc(one)}</div>
          ${p.fit.time?.hint ? `<div class="fhint" title="How often the data have a value, against your study window">${esc(p.fit.time.hint)}</div>` : ''}
          <div class="pv" data-pv="${esc(p.ref)}">${pvLine(p.ref)}</div>
          <div class="more" hidden><div class="well">
            ${timeBar(p)}
            ${reasons ? `<ul class="reasons">${reasons}</ul>` : ''}
            ${p.why ? `<div class="why">${esc(p.why)}</div>` : ''}
            ${p.limitations ? `<div class="lim"><b>Limits:</b> ${esc(p.limitations)}</div>` : ''}
            ${p.yale_note ? `<div class="yale-note">${esc(p.yale_note)}</div>` : ''}
            ${p.factors && p.factors.length ? `<div class="factors">${p.factors.map((f) => `<span>${esc(nodeLabel(f))}</span>`).join('')}</div>` : ''}
            </div><div class="row">${url ? `<a class="btn" href="${esc(url)}" target="_blank" rel="noopener">Source</a>` : ''}<button class="btn" data-act="hb">How to access</button><button class="btn" data-act="cov">Coverage</button>${p.stac_collection ? '<button class="btn" data-act="preview">Preview</button>' : ''}${p.map && (state.previews[p.ref] || {}).status !== 'ready' ? '<button class="btn" data-act="map" title="Draw its layers on the map">Map</button>' : ''}<button class="btn" data-act="ask">Ask</button>
              <span class="verified">${esc(verifiedText[p.verified] || '')}</span></div>
          </div></div>`;
      });
    });
    $('#picks').innerHTML = html;
    $$('.dcard').forEach((c) => {
      const p = ps.find((x) => x.ref === c.dataset.ref); if (!p) return;
      c.onclick = (e) => { if (e.target.closest('button, a')) return; const mo = $('.more', c); mo.hidden = !mo.hidden; c.classList.toggle('open', !mo.hidden); };
      c.querySelector('[data-act=hb]').onclick = () => openHandbook(p.ref, p.title);
      c.querySelector('[data-act=cov]').onclick = () => showCoverage(p);
      const pv = c.querySelector('[data-act=preview]'); if (pv) pv.onclick = () => send(`Show a recent preview of ${p.title} (${p.stac_collection}) for my study area on the map.`);
      const mb = c.querySelector('[data-act=map]'); if (mb) mb.onclick = () => mapItem(p.ref, mb);
      c.querySelector('[data-act=ask]').onclick = () => { $('#q').value = `About ${p.title}: `; switchTab('chat'); $('#q').focus(); autosize(); };
    });
    bindPreviewButtons();
    let paid = $('#paidDataRow');
    if (!paid) {
      $('#methods').insertAdjacentHTML('beforebegin', '<div id="paidDataRow" class="earth-note"></div>');
      paid = $('#paidDataRow');
    }
    paid.hidden = !(state.graph && ps.length);
    paid.innerHTML = 'Paid and licensed data can cover what open data miss: vendors and data marketplaces such as Dewey Data. ';
    if (!paid.hidden) {
      const b = document.createElement('button'); b.type = 'button'; b.className = 'btn'; b.id = 'btnPaid';
      b.textContent = state.paidSearched?.has(state.graph.question) ? 'Search paid data again' : 'Search paid data';
      b.title = PAID_TIP; b.onclick = searchPaid; paid.appendChild(b);
    }
    const ms = state.methods || [];
    $('#methods').innerHTML = (ms.length ? '<div class="group-h">Methods</div><ul class="mlist">' + ms.map((x) => `<li title="${esc(x.why)}"><b>${esc(x.name)}</b> <span class="muted">${esc(x.tools)}</span></li>`).join('') + '</ul>' : '') +
      ((state.nextSteps || []).length ? '<div class="group-h">Next steps</div><ol class="mlist small">' + state.nextSteps.slice(0, 3).map((s) => `<li>${esc(s)}</li>`).join('') + '</ol>' : '') +
      (ps.length ? `<div class="data-foot"><button class="btn primary" id="btnGet" title="Where to get each dataset, with your study area and dates for the download pages">Get these data</button><button class="btn" id="btnGuide" title="${esc(GUIDE_TIP)}">Save research guide</button><button class="btn" id="btnGuideShort" title="${esc(SHORT_TIP)}">Short version</button><button class="btn" id="btnWatch" title="Search again on a schedule and post updates to a private link">Keep looking for me</button>
        <button class="btn" id="btnConsult" title="One-page summary to take to a data consultant">Summary for a consultant</button></div>` : '');
    const bd = $('#btnGet'); if (bd) bd.onclick = getData;
    const bg = $('#btnGuide'); if (bg) bg.onclick = () => guideOpen(false);
    const bs = $('#btnGuideShort'); if (bs) bs.onclick = () => guideOpen(true);
    const bw = $('#btnWatch'); if (bw) bw.onclick = watchDialog;
    const bc = $('#btnConsult'); if (bc) bc.onclick = consultDialog;
  }
  $('#hidePoor').onchange = renderData;

  // ------------------------------------------------------------------ feedback: a Yes or No under each answer
  // Stored on the server without the conversation (the question's first 300 characters only), to build the
  // evaluation set from real use.
  function feedbackRow(m) {
    // which turn this row sits under is fixed now: a restored conversation has a row under every answer
    const c = state.conv || {}; const turns = c.turns || [];
    const turn = m.turn != null ? m.turn : Math.max(0, turns.length - 1);
    // one id per vote: a No and the comment that follows it are two rows with the same id
    m.fbInfo = { id: Math.random().toString(36).slice(2, 12) + Date.now().toString(36), turn,
      question: String((turns[turn] || {}).q || c.title || '').slice(0, 300), model: m.model || state.model, demo: c.demo || null };
    m.fb = m.seg('fb');
    m.fb.innerHTML = `<span>Was this useful?</span><button type="button" data-v="up">Yes</button><button type="button" data-v="down">No</button>`;
    $$('button', m.fb).forEach((b) => { b.onclick = () => sendFeedback(m, b.dataset.v); });
  }
  async function sendFeedback(m, vote, comment) {
    const body = { vote, comment: comment || '', ...m.fbInfo, sid: state.sid };
    try {
      const r = await fetch('api/feedback', { method: 'POST', headers: headers(), body: JSON.stringify(body) });
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || `Server error ${r.status}`);
      if (vote === 'down' && comment == null) {
        m.fb.innerHTML = `<span>Thanks. What was missing?</span><input type="text" maxlength="500" placeholder="One line is enough" aria-label="What was missing"><button type="button">Send</button>`;
        const inp = $('input', m.fb); const go = $('button', m.fb);
        go.onclick = () => { if (inp.value.trim()) sendFeedback(m, 'down', inp.value.trim()); else m.fb.innerHTML = '<span>Thanks.</span>'; };
        inp.onkeydown = (e) => { if (e.key === 'Enter') go.click(); };
        inp.focus();
      } else m.fb.innerHTML = '<span>Thanks.</span>';
    } catch (err) { m.fb.innerHTML = `<span>${esc(err.message || err)}</span>`; }
  }

  // ------------------------------------------------------------------ similar studies (only the invitation starts a request)
  function studiesTab() {
    let b = $('#studiesTab');
    if (!b) {
      b = document.createElement('button'); b.id = 'studiesTab'; b.dataset.tab = 'studies';
      b.setAttribute('role', 'tab'); b.hidden = true;
      b.innerHTML = 'Studies <span id="nStudies" class="count" hidden></span>';
      b.onclick = () => switchTab('studies');
      $('.tabs button[data-tab="insights"]').after(b);
    }
    return b;
  }
  function studiesButton(id) {
    const b = document.createElement('button'); b.id = id; b.type = 'button'; b.className = 'btn ghost';
    b.textContent = (state.studies || []).some(r => r.question === state.graph.question) ? 'Find similar studies again' : 'Find similar studies';
    b.title = 'Searches OpenAlex and the web, then reads the study abstracts. About 2 cents a run, so it runs only when you click.';
    b.disabled = !!state.studiesBusy; b.onclick = startStudies;
    return b;
  }
  function renderStudiesEntry() {
    // Two places offer the same click: a row at the top of the Data tab, and the Studies tab itself, which is
    // shown as soon as there is a graph (with an explanation until the first run). Nothing runs on its own.
    let row = $('#studiesDataRow');
    if (!row) { $('#matrix').insertAdjacentHTML('beforebegin', '<div id="studiesDataRow" class="earth-note"></div>'); row = $('#studiesDataRow'); }
    row.hidden = !state.graph;
    studiesTab().hidden = !state.graph && !(state.studies || []).length;
    row.innerHTML = 'See which data and methods similar published studies used. ';
    if (row.hidden) return;
    row.appendChild(studiesButton('btnStudies'));
    if (!(state.studies || []).length && !state.studiesBusy) {
      $('#studiesStatus').textContent = '';
      $('#studiesResults').innerHTML = `<div class="studies-intro"><p>See how published studies close to your question measured its factors: which data they used, at which unit, place and years, and how they analysed them.</p>
        <p class="muted small">Y-finder searches OpenAlex (an open index of scholarly papers) and the web, picks up to 20 close studies and reads their abstracts. A run takes about 30 seconds and costs about 2 cents, so it starts only when you click.</p></div>`;
      $('.studies-intro').appendChild(studiesButton('btnStudiesIntro'));
    }
  }
  function resetStudies() {
    state.studies = []; state.studiesBusy = false;
    studiesTab().hidden = true; $('#studiesResults').innerHTML = ''; $('#studiesStatus').textContent = '';
  }
  function renderStudies() {
    const r = (state.studies || []).at(-1); if (!r) return;
    studiesTab().hidden = false;
    $('#nStudies').hidden = false; $('#nStudies').textContent = (r.studies || []).length;
    $('#studiesStatus').textContent = `Similar studies for: ${r.question}`;
    // Instruments (questionnaires, devices, models) are how a study collected data, not data to find in the catalog.
    const groups = (r.groups || []).slice(0, 8).map((g, i) => `<li>${esc(g.name)}: ${Number(g.count)} ${Number(g.count) === 1 ? 'study' : 'studies'} ${g.kind === 'instrument'
      ? '<span class="muted small" title="A questionnaire, device or model the studies used to collect or estimate data">instrument, not a dataset</span>'
      : `<button type="button" class="linkbtn" data-study-data="${i}">Find in Y-finder</button>`}</li>`).join('');
    const dataNames = (c) => (c.data || []).map((d) => d.name + (d.kind === 'instrument' ? ' (instrument)' : '')).join('; ');
    $('#studiesResults').innerHTML = (r.warnings || []).map(w => `<p class="muted small">${esc(w)}</p>`).join('') +
      `<section class="studies-data"><h3>${(r.groups || [])[0]?.count >= 2 ? 'Data used most often' : 'Data named in these studies'}</h3>${groups ? `<ul>${groups}</ul>` : '<p>No named data sources were stated in these summaries.</p>'}</section>` +
      (r.studies || []).map(c => {
        const link = safeUrl(c.url), free = safeUrl(c.free_url);
        const authors = (c.authors || []).slice(0, 2).join(', ') + ((c.authors || []).length > 2 ? ' et al.' : '');
        return `<article class="study-card"><h3>${link ? `<a href="${esc(link)}" target="_blank" rel="noopener">${esc(c.title)}</a>` : esc(c.title)}</h3>
          <p class="muted small">${esc([authors, c.year, c.venue, c.citations == null ? '' : `${c.citations} citations`].filter(Boolean).join(' · '))}
          ${c.open_access ? (free ? `<a class="badge good" href="${esc(free)}" target="_blank" rel="noopener">Free copy</a>` : '<span class="badge good">Open access</span>') : ''}</p>
          <p class="muted small">Found on ${(c.found_on || []).map(s => esc(s === 'web' ? 'the web' : s)).join(' and ')}${c.evidence_kind === 'page' ? '. Found on the web; details read from the page' : ''}</p>
          <dl><dt>Data</dt><dd>${esc(dataNames(c) || 'not stated')}</dd>
          <dt>Scope</dt><dd>${esc([c.unit, c.place, c.years].filter((v) => v && v !== 'not stated').join('; ') || 'not stated')}</dd>
          <dt>Methods</dt><dd>${esc(c.methods)}</dd><dt>Why similar</dt><dd>${c.match ? `${c.match === 'same_design' ? 'Same design' : 'Same outcome and factor'}${c.shared ? ` (${esc(c.shared)})` : ''}. ` : ''}${esc(c.why_similar)}</dd></dl></article>`;
      }).join('') + `<p class="muted small">Found with OpenAlex and the web. Data and methods are read from the abstracts or study pages by the AI model; check the paper before relying on them.</p>
      <p class="muted small">${esc(r.elapsed)} s · Estimated cost $${Number(r.cost_usd || 0).toFixed(4)}, including web search · ${Number(r.usage?.input || 0).toLocaleString()} input and ${Number(r.usage?.output || 0).toLocaleString()} output tokens, plus web search tokens.</p>
      <p class="muted small studies-share">To send these studies to someone, share the conversation: they open their own copy. <button type="button" class="btn ghost" data-share>Share</button></p>`;
    $$('[data-study-data]').forEach(b => { b.onclick = () => findStudyData(r.groups[Number(b.dataset.studyData)].name); });
    $('#studiesResults [data-share]').onclick = shareNow;
  }
  function findStudyData(name) {
    state.catKind = 'any'; state.catAccess = 'any'; state.catSource = '';
    $$('#catChips button').forEach(b => b.classList.toggle('on', b.dataset.kind === 'any'));
    state.studyCatalogName = name; $('#catQ').value = name; switchTab('catalog');
  }
  function handleStudies(ev) {
    studiesTab().hidden = false;
    if (ev.type === 'status') $('#studiesStatus').textContent = ev.text;
    if (ev.type === 'error') $('#studiesStatus').textContent = ev.message;
    if (ev.type === 'studies') {
      state.studies = [...(state.studies || []), ev.result].slice(-3);
      renderStudies(); renderStudiesEntry();
    }
  }
  async function startStudies() {
    if (!state.graph || state.busy || state.studiesBusy || state.demo) return;
    state.studiesBusy = true; state.busy = true; $('#btnSend').disabled = true;
    const owner = state.conv;
    studiesTab().hidden = false; switchTab('studies'); $('.studies-intro')?.remove();
    $('#studiesStatus').textContent = 'Starting study search'; renderStudiesEntry();
    try {
      if (state.restoring) await state.restoring;
      const response = await fetch('api/studies', {method: 'POST', headers: headers(), body: JSON.stringify({sid: state.sid})});
      if (!response.ok) { if (response.status === 401) askCode(); throw new Error((await response.json()).error || response.statusText); }
      const reader = response.body.getReader(), decoder = new TextDecoder(); let buf = '', completed = false;
      for (;;) {
        const {value, done} = await reader.read(); if (done) break; buf += decoder.decode(value, {stream: true});
        let i; while ((i = buf.indexOf('\n\n')) >= 0) {
          const chunk = buf.slice(0, i); buf = buf.slice(i + 2);
          for (const line of chunk.split('\n')) if (line.startsWith('data: ')) {
            const ev = JSON.parse(line.slice(6));
            if (state.conv === owner) handleStudies(ev);
            if (ev.type === 'studies' || ev.type === 'error') completed = true;
          }
        }
      }
      if (!completed) throw new Error('Study search interrupted. Please try again.');
    } catch (err) { $('#studiesStatus').textContent = err.message; }
    finally { state.studiesBusy = false; state.busy = false; $('#btnSend').disabled = false; renderStudiesEntry(); convSave(); }
  }
  function appendStudiesGuide(lines) {
    const r = (state.studies || []).at(-1); if (!r) return;
    lines.push('', '## Similar studies', '', `Question: ${r.question}`, '');
    for (const c of r.studies || []) lines.push(`- ${c.title} (${c.year || 'year not stated'}): <${safeUrl(c.url)}>`,
      `  Data: ${(c.data || []).map(d => d.name + (d.kind === 'instrument' ? ' (instrument)' : '')).join('; ') || 'not stated'}. Scope: ${[c.unit, c.place, c.years].filter((v) => v && v !== 'not stated').join('; ') || 'not stated'}. Methods: ${c.methods}`);
    lines.push('', 'Found with OpenAlex and the web. Check each paper before relying on these summaries.', '');
  }

  // ------------------------------------------------------------------ the research guide: one document to keep, print or send
  const GUIDE_TIP = 'One document with the scope, every dataset and its fit, methods, next steps and what the previews showed: print it, save it as a PDF or copy it as Markdown';
  const SHORT_TIP = 'One page: the best sources, the gaps that remain and the next steps';
  // The short version: the sources that fit best, what is still missing, and what to do next.
  function guideShort() {
    const g = state.graph || {}; const s = state.scope || {};
    const today = new Date().toLocaleDateString('en-US', { year: 'numeric', month: 'long', day: 'numeric' });
    const rank = { good: 0, likely: 1, partial: 2 };
    const best = (state.picks || []).filter((p) => (p.fit || {}).overall in rank && p.verified !== 'unverified')
      .sort((a, b) => rank[a.fit.overall] - rank[b.fit.overall] || (a.role === 'core' ? 0 : 1) - (b.role === 'core' ? 0 : 1)).slice(0, 5);
    const fitWord = { good: 'fits your scope', likely: 'fits your scope, needs a check', partial: 'partly fits your scope' };
    const lc = (t) => t.charAt(0).toLowerCase() + t.slice(1);
    const L = [`# Research guide, short version: ${g.question || (state.conv || {}).title || 'your question'}`, '',
      `Prepared with Y-finder on ${today}. Y-finder is a research prototype: confirm access routes with each data provider before relying on them.`, '',
      `Scope: ${s.extent_name || 'area not set'}; ${s.time_start || '?'} to ${s.time_end || '?'}; ${s.spatial_resolution_m ? s.spatial_resolution_m + ' m detail' : 'reporting units'}${s.unit_of_analysis ? `; unit: ${s.unit_of_analysis}` : ''}.`, '',
      '## Best sources', ''];
    if (!best.length) L.push('No source fits the scope yet.');
    best.forEach((p) => {
      const note = p.fit.overall === 'partial' ? ` (${lc((['extent', 'time', 'resolution'].map((k) => p.fit[k]).find((x) => x && x.label === 'partial') || {}).reason || 'check the details')})` : '';
      const check = p.fit.overall === 'likely' && p.fit.overall_reason ? ` ${p.fit.overall_reason}` : '';
      const hint = p.fit.time?.hint ? ` ${p.fit.time.hint}` : '';
      const url = safeUrl(p.url);
      L.push(`- **${p.title}** (${srcName(p.source) || 'source not named'}): ${fitWord[p.fit.overall]}${note}.${check}${hint}${p.fit.access?.reason ? ` Access: ${p.fit.access.reason}.` : ''}${url ? ` <${url}>` : ''}`);
    });
    const gaps = (g.nodes || []).filter((n) => n.core && n.data_coverage !== 'covered')
      .map((n) => `- ${n.label}: ${n.data_coverage === 'partial' ? 'partly covered' : 'no data yet'}${n.observable ? ` (measured by ${n.observable})` : ''}`);
    if ((s.assumed || []).length) gaps.push(`- Defaults Y-finder chose, not yet confirmed: ${s.assumed.join(', ')}`);
    L.push('', '## Gaps', '', ...(gaps.length ? gaps : ['Every core factor has data that fits.']));
    L.push('', '## Next steps', '', ...((state.nextSteps || []).length ? state.nextSteps.map((t, i) => `${i + 1}. ${t}`)
      : ['No next steps were suggested yet. Ask Y-finder in the chat what to do next.']));
    L.push('', 'The full research guide lists every dataset with its fit, access and limits, the methods, and what the previews showed.', '');
    return L.join('\n');
  }
  function guideMarkdown() {
    const g = state.graph || {}; const s = state.scope || {}; const ps = (state.picks || []).slice();
    const order = { core: 0, supporting: 1, alternative: 2 }; ps.sort((a, b) => (order[a.role] ?? 1) - (order[b.role] ?? 1));
    // Findings from an earlier scope or graph are left out: they answer a different study.
    const x = YFProject.currentExplore(state.explore, state.scope, state.graph) || {}; const fs = x.findings || []; const sy = x.synthesis;
    const oldFindings = xStale() && (state.explore.findings || []).length;
    const cites = [];
    ((state.conv || {}).turns || []).forEach((t) => (t.ev || []).forEach((e) => { if (e.type === 'citations') (e.items || []).forEach((k) => { if (safeUrl(k.url) && !cites.some((o) => o.url === k.url)) cites.push(k); }); }));
    const core = (g.nodes || []).filter((n) => n.core);
    const cov = { covered: 'data found', partial: 'partly covered', none: 'no data yet' };
    const dim = (p, k) => p.fit && p.fit[k] && p.fit[k].label !== 'unknown' ? p.fit[k].reason : '';
    const today = new Date().toLocaleDateString('en-US', { year: 'numeric', month: 'long', day: 'numeric' });
    const L = [];
    L.push(`# Research guide: ${g.question || (state.conv || {}).title || 'your question'}`, '');
    L.push(`Prepared with Y-finder on ${today}. Y-finder is a research prototype: confirm access routes with each data provider before relying on them.`, '');
    L.push('## Scope', '');
    L.push(`- Area: ${s.extent_name || 'not set'}`);
    L.push(`- Years: ${s.time_start || '?'} to ${s.time_end || '?'}`);
    L.push(`- Detail: ${s.spatial_resolution_m ? s.spatial_resolution_m + ' m' : 'reporting units'}; unit of analysis: ${s.unit_of_analysis || 'not set'}`);
    if ((s.assumed || []).length) L.push(`- Defaults Y-finder chose, not yet confirmed: ${s.assumed.join(', ')}`);
    L.push('');
    if (core.length) { L.push('## Factors behind the question', ''); core.forEach((n) => L.push(`- ${n.label}${n.observable ? ` (measured by ${n.observable})` : ''}: ${cov[n.data_coverage] || 'no data yet'}`)); L.push(''); }
    if (ps.length) {
      L.push('## Data', '');
      if (ps.some((p) => (p.fit || {}).overall === 'likely')) L.push(`"Fits" means the metadata confirm the area, years and detail your study asks for. ${FIT_MEANS}`, '');
      ps.forEach((p) => {
        const reasons = ['extent', 'time', 'resolution'].map((k) => dim(p, k)).filter(Boolean);
        const url = safeUrl(p.url);
        L.push(`### ${p.title}${p.data_type === 'table' ? ' (table)' : ''}`);
        L.push(`${[srcName(p.source), p.resolution, p.time].filter(Boolean).join(' · ')}${url ? `  \n<${url}>` : ''}`);
        const fitWord = { good: 'fits your scope', likely: 'fits your scope, needs a check', partial: 'partly fits your scope', poor: 'a poor fit for your scope' }[(p.fit || {}).overall] || 'not checked';
        const lc = (t) => t.charAt(0).toLowerCase() + t.slice(1);
        L.push(`- Fit: ${fitWord}${p.verified === 'unverified' ? '; not verified (no search returned this source)' : ''}${reasons.length ? ' (' + reasons.map(lc).join('; ') + ')' : ''}`);
        if ((p.fit || {}).overall === 'likely' && p.fit.overall_reason) L.push(`- ${p.fit.overall_reason}`);
        if (p.fit?.time?.hint) L.push(`- Time: ${p.fit.time.hint}`);
        if (p.fit && p.fit.access && p.fit.access.reason) L.push(`- Access: ${p.fit.access.reason}`);
        if (p.why) L.push(`- Why: ${p.why}`);
        if (p.limitations) L.push(`- Limits: ${p.limitations}`);
        if (p.yale_note) L.push(`- At Yale: ${p.yale_note}`);
        if (safeUrl(p.pricing_url)) L.push(`- Pricing: <${safeUrl(p.pricing_url)}>${/^\d{4}-\d{2}-\d{2}$/.test(p.checked_on || '') ? ` (checked ${p.checked_on})` : ''}`);
        if (safeUrl(p.license_url)) L.push(`- Terms: <${safeUrl(p.license_url)}>`);
        const pv = (state.previews || {})[p.ref]; if (pv && pv.note) L.push(`- Preview: ${pv.note}`);
        L.push('');
      });
    }
    const ms = state.methods || [];
    if (ms.length) { L.push('## Methods', ''); ms.forEach((m) => L.push(`- ${m.name}${m.tools ? ` (${m.tools})` : ''}${m.why ? `: ${m.why}` : ''}`)); L.push(''); }
    if ((state.nextSteps || []).length) { L.push('## Next steps', ''); state.nextSteps.forEach((t, i) => L.push(`${i + 1}. ${t}`)); L.push(''); }
    if (fs.length) {
      L.push('## What the previews showed', '');
      if (sy && sy.summary) L.push(sy.summary.replace(/\[(\d+(?:\s*,\s*\d+)*)\]/g, '(finding $1)'), '');
      fs.forEach((f, i) => L.push(`${i + 1}. ${f.headline}${f.detail ? ` ${f.detail}` : ''}`));
      if (sy && sy.caveat) L.push('', `Careful: ${sy.caveat}`);
      L.push('', 'These findings come from the map previews, which are samples, not from the full datasets. A correlation across places is a lead to check, not a test of the link.', '');
    } else if (oldFindings) L.push('## What the previews showed', '', 'Findings from an earlier scope were left out. Explore again in Y-finder to update them.', '');
    if (cites.length) { L.push('## Sources read', ''); cites.slice(0, 15).forEach((k) => L.push(`- ${k.title || k.url}: <${safeUrl(k.url)}>`)); L.push(''); }
    appendStudiesGuide(L);
    return L.join('\n');
  }
  function guideOpen(short = false) {
    const text = short ? guideShort() : guideMarkdown(); const q = (state.graph || {}).question || '';
    const name = short ? 'Research guide, short version' : 'Research guide';
    const html = `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>${esc(q ? name + ': ' + q.slice(0, 60) : name)}</title>
<style>
  body { margin: 0; background: #e9edf2; font-family: system-ui, -apple-system, "Segoe UI", Roboto, Arial, sans-serif; color: #1d2433; font-size: 14px; line-height: 1.5; }
  .bar { max-width: 820px; margin: 16px auto 0; padding: 0 16px; display: flex; gap: 8px; justify-content: flex-end; }
  .bar button { font: inherit; padding: 7px 14px; border-radius: 8px; border: 1px solid #c3cfdf; background: #fff; cursor: pointer; }
  .bar button.primary { background: #00356b; color: #fff; border-color: #00356b; }
  .page { max-width: 820px; margin: 12px auto 32px; background: #fff; padding: 36px 44px; border-radius: 12px; box-shadow: 0 2px 6px rgba(20,30,50,.12), 0 8px 24px rgba(20,30,50,.10); }
  h1 { font-size: 22px; line-height: 1.25; color: #00356b; margin: 0 0 6px; }
  h2 { font-size: 15px; color: #00356b; margin: 22px 0 6px; padding-bottom: 4px; border-bottom: 1px solid #e3e7ee; }
  h3 { font-size: 14px; margin: 14px 0 2px; }
  p, ul, ol { margin: 4px 0 8px; } li { margin: 2px 0; } a { color: #286dc0; word-break: break-all; }
  @media (max-width: 600px) { .page { padding: 20px 16px; margin: 8px; } }
  @media print { body { background: #fff; } .bar { display: none; } .page { box-shadow: none; margin: 0; padding: 0; max-width: none; border-radius: 0; } }
</style></head><body>
<div class="bar"><button type="button" id="copy">Copy as Markdown</button><button type="button" class="primary" onclick="print()">Print or save as PDF</button></div>
<div class="page">${md(text)}</div><pre id="src" hidden>${esc(text)}</pre>
<script>document.getElementById('copy').onclick = function () { var t = document.getElementById('src').textContent; var b = this; navigator.clipboard.writeText(t).then(function () { b.textContent = 'Copied'; }, function () { b.textContent = 'Select the text and copy it'; }); };</script>
</body></html>`;
    // a Blob URL: the tab gets a real address, so the browser's Save, Print and Reload work on it
    const url = URL.createObjectURL(new Blob([html], { type: 'text/html' }));
    const w = window.open(url, '_blank'); if (!w) { toast('Allow pop-ups for this site to open the guide.'); return; }
    countStep('guide_saved');
  }

  // ------------------------------------------------------------------ hand-off to a data consultant (human in the loop)
  function consultSummary() {
    const g = state.graph || {}; const s = state.scope || {}; const ps = state.picks || [];
    const lab = (p) => fitLabel[p.fit.overall] || p.fit.overall;
    const gaps = (g.nodes || []).filter((n) => n.core && n.data_coverage !== 'covered').map((n) => n.label);
    const assumed = (s.assumed || []).join(', ');
    return [`Consultation request (prepared with Y-finder)`, ``,
      `Question: ${g.question || '(see conversation)'}`,
      `Scope: ${s.extent_name || '?'}; ${s.time_start || '?'} to ${s.time_end || '?'}; detail ${s.spatial_resolution_m ? s.spatial_resolution_m + ' m' : 'reporting units'}; unit ${s.unit_of_analysis || '?'}${assumed ? ` (defaults not yet confirmed: ${assumed})` : ''}`,
      ``, `Data found so far:`, ...ps.map((p) => `- ${p.title} [${lab(p)}; ${p.fit.access?.reason || p.access || ''}] ${p.url || ''}`),
      ``, `Core factors still without good data: ${gaps.join(', ') || 'none'}`,
      `Methods suggested: ${(state.methods || []).map((m) => m.name).join('; ') || 'none yet'}`,
      ``, `What I need help with: (write one or two sentences)`].join('\n');
  }
  function consultDialog() {
    $('#dlgTitle').textContent = 'Take this to a data consultant';
    $('#dlgBody').innerHTML = `<p>Copy this summary into the request form of your library or GIS help desk, or bring it to a consultation. Edit it first; nothing is sent automatically.</p>
      <textarea id="consultText" style="width:100%;height:280px;font:12.5px/1.45 ui-monospace,Consolas,monospace;border:1px solid var(--line);border-radius:8px;padding:8px"></textarea>
      <p><button class="btn primary" id="consultCopy">Copy summary</button></p>`;
    $('#consultText').value = consultSummary();
    $('#consultCopy').onclick = async () => { try { await navigator.clipboard.writeText($('#consultText').value); toast('Copied.'); } catch { $('#consultText').select(); toast('Press Ctrl+C to copy.'); } };
    $('#dlg').showModal();
  }

  // ------------------------------------------------------------------ follow-up watches (opt-in)
  function watchDialog() {
    const c = state.config || {};
    $('#dlgTitle').textContent = 'Keep looking for me';
    $('#dlgBody').innerHTML = `<p>Y-finder will re-run the search for <b>${esc(state.graph?.question || 'your question')}</b> within your current scope, look for new releases and better-fitting sources, and write a short note each round.</p>
      <div class="scope-grid" style="grid-template-columns:120px 1fr;margin:10px 0">
        <label for="w_cad">How often</label><select id="w_cad"><option value="7">Every week</option><option value="14">Every two weeks</option></select>
        <label for="w_rounds">For</label><select id="w_rounds"><option value="2">2 rounds</option><option value="4" selected>4 rounds</option><option value="8">8 rounds</option></select>
        ${c.watch_email ? '<label for="w_email">Email (optional)</label><input id="w_email" type="email" placeholder="you@example.edu">' : ''}
      </div>
      <label class="toggle" style="align-items:flex-start"><input type="checkbox" id="w_ok"> <span>${esc(c.watch_consent || 'I agree that Y-finder stores my question and scope and searches again on this schedule.')}</span></label>
      <p class="small muted">${c.watch_email ? '' : 'Updates appear on a private link and an Atom feed. '}You can stop or delete the watch at any time from that link.</p>
      <button class="btn primary" id="w_go" disabled>Start</button> <span id="w_msg" class="small"></span>`;
    $('#w_ok').onchange = () => { $('#w_go').disabled = !$('#w_ok').checked; };
    $('#w_go').onclick = async () => {
      try {
        const r = await fetch(`api/session/${encodeURIComponent(state.sid)}/watch`, { method: 'POST', headers: headers(), body: JSON.stringify({
          consent: $('#w_ok').checked, cadence_days: +$('#w_cad').value, rounds: +$('#w_rounds').value, email: $('#w_email') ? $('#w_email').value : null }) });
        const j = await r.json(); if (!r.ok) throw new Error(j.error);
        const link = new URL(j.link, location.href).href; const feed = new URL(j.feed, location.href).href;
        $('#dlgBody').innerHTML = `<p>Done. The first follow-up runs on <b>${esc(j.watch.next_run.slice(0, 10))}</b>.</p>
          <p>Your private link (keep it; anyone with it can see the updates):<br><a href="${esc(link)}" target="_blank" rel="noopener">${esc(link)}</a></p>
          <p class="small">Feed for a reader app: <a href="${esc(feed)}" target="_blank" rel="noopener">Atom feed</a></p>`;
      } catch (err) { $('#w_msg').textContent = err.message; $('#w_msg').style.color = 'var(--poor)'; }
    };
    $('#dlg').showModal();
  }
  async function watchView(token) {
    $('#dlgTitle').textContent = 'Follow-up searches';
    const render = (w) => {
      const ups = (w.updates || []).slice().reverse();
      $('#dlgBody').innerHTML = `<p><b>${esc(w.question)}</b></p>
        <p class="small muted">Status: ${esc(w.status)} · ${esc(w.rounds_left)} round(s) left · next run ${esc((w.next_run || '').slice(0, 10))} · consent given ${esc((w.consent_at || '').slice(0, 10))}</p>
        <div class="row" style="display:flex;gap:6px;margin-bottom:10px">${w.status === 'active' ? '<button class="btn primary" id="wv_run">Run a round now</button><button class="btn" id="wv_stop">Stop</button>' : ''}<button class="btn" id="wv_del">Delete my data</button></div>
        ${ups.length ? ups.map((u) => `<div class="mcard"><b>${esc(u.at.slice(0, 10))}</b>${md(u.summary)}${u.new.length ? '<div class="small"><b>New sources:</b><ul>' + u.new.map((n) => `<li>${safeUrl(n.url) ? `<a href="${esc(safeUrl(n.url))}" target="_blank" rel="noopener">${esc(n.title)}</a>` : esc(n.title)} <span class="badge ${esc(n.fit?.overall || 'unknown')}" title="${esc(n.fit?.overall_reason || '')}">${esc(fitShort[n.fit?.overall] || '')}</span></li>`).join('') + '</ul></div>' : ''}</div>`).join('') : '<p class="muted">No rounds have run yet.</p>'}`;
      const run = $('#wv_run'); if (run) run.onclick = async () => { run.disabled = true; run.textContent = 'Searching (about a minute)...'; try { const r = await fetch(`api/watch/${token}/run`, { method: 'POST', headers: headers() }); const j = await r.json(); if (!r.ok) throw new Error(j.error); render(j.watch); } catch (e) { toast(e.message); run.disabled = false; run.textContent = 'Run a round now'; } };
      const stop = $('#wv_stop'); if (stop) stop.onclick = async () => { const r = await fetch(`api/watch/${token}/stop`, { method: 'POST', headers: headers() }); render((await r.json()).watch); };
      $('#wv_del').onclick = async () => { if (!confirm('Delete this watch and all its updates? This cannot be undone.')) return; await fetch(`api/watch/${token}/delete`, { method: 'POST', headers: headers() }); $('#dlgBody').innerHTML = '<p>Deleted.</p>'; };
    };
    try { const j = await getJSON(`api/watch/${encodeURIComponent(token)}`); render(j.watch); $('#dlg').showModal(); }
    catch (err) { toast('Follow-up link not found or deleted.'); }
  }
  const wtok = new URLSearchParams(location.search).get('watch'); if (wtok) watchView(wtok);

  // ------------------------------------------------------------------ handbooks
  async function openHandbook(ref, title) {
    const dlg = $('#dlg'); $('#dlgTitle').textContent = 'How to access: ' + (title || ref); $('#dlgBody').innerHTML = '<p class="muted">Loading...</p>'; dlg.showModal();
    try {
      const j = await getJSON('api/handbook?ref=' + encodeURIComponent(ref));
      showHandbook(j.handbook);
    } catch (err) {
      const can = err.body && err.body.can_generate;
      const p = state.picks.find((x) => x.ref === ref);
      $('#dlgBody').innerHTML = `<p>No access handbook for this source yet.</p>${p && safeUrl(p.url) ? `<p>Start at the source: <a href="${esc(safeUrl(p.url))}" target="_blank" rel="noopener">${esc(p.url)}</a></p>` : ''}
        ${can ? '<p><button class="btn primary" id="hbGen">Write a handbook now</button> <span class="muted small">Uses AI with web search, about 30 to 60 seconds. It is saved for everyone as a draft.</span></p>' : '<p class="muted small">Handbooks are written in batches when compute is available (scripts/write_handbooks.py).</p>'}`;
      const b = $('#hbGen'); if (b) b.onclick = async () => {
        b.disabled = true; b.textContent = 'Writing...';
        try { const j = await getJSON(`api/handbook?generate=1&ref=${encodeURIComponent(ref)}&sid=${encodeURIComponent(state.sid)}`); showHandbook(j.handbook); }
        catch (e2) { $('#dlgBody').insertAdjacentHTML('beforeend', `<p style="color:var(--poor)">${esc(e2.message)}</p>`); b.disabled = false; b.textContent = 'Try again'; }
      };
    }
  }
  function showHandbook(hb) {
    const st = hb.meta.status || 'draft';
    $('#dlgBody').innerHTML = `<p class="small muted">${esc(st === 'reviewed' ? 'Reviewed handbook' : 'Draft handbook written by ' + (hb.meta.generated_by || 'AI') + ' on ' + (hb.meta.generated_on || '') + '. Test the example before relying on it.')}
      · <a href="api/handbook.md?ref=${encodeURIComponent(hb.ref)}" download>SKILL.md</a> · <a href="api/handbook.toml?ref=${encodeURIComponent(hb.ref)}" download>LLM-Find TOML</a></p>${md(hb.markdown)}`;
  }
  $('#dlgClose').onclick = () => $('#dlg').close();

  // ------------------------------------------------------------------ layers collected in GeoLibre, drawn from a card
  async function mapItem(ref, btn) {
    if (btn) { btn.disabled = true; btn.textContent = 'Loading...'; }
    try {
      if (state.restoring) await state.restoring;
      const r = await fetch('api/map_layer', { method: 'POST', headers: headers(), body: JSON.stringify({ sid: state.sid, ref }) });
      const j = await r.json().catch(() => ({}));
      if (j.sid && j.sid !== state.sid) { state.sid = j.sid; store.set('yf_sid', j.sid); }
      if (!r.ok) throw new Error(j.error || `Server error ${r.status}`);
      const t = state.conv ? convTurn(null) : null;
      (j.events || []).forEach((ev) => { if (t) convRecord(t, ev); handle(ev, {}); });
      if (t) convSave();
      const notes = ((j.result && j.result.layers) || []).map((l) => l.note).filter(Boolean);
      toast(`Added ${j.summary}${notes.length ? ' · ' + notes[0] : ''}`);
      if (innerWidth <= 720 && sheetLevel() === 2) setSheet(1); // phones: show the map the layer went on
      showLayers(true);
    } catch (err) { toast(err.message); }
    finally { if (btn) { btn.disabled = false; btn.textContent = 'Map'; } }
  }

  // ------------------------------------------------------------------ data files from a link, kept on the server for this session
  $('#dlForm').onsubmit = async (e) => {
    e.preventDefault(); const url = $('#dlUrl').value.trim(); if (!url) return;
    const b = $('#dlGo'); b.disabled = true; b.textContent = 'Downloading...';
    try {
      if (state.restoring) await state.restoring;
      const r = await fetch('api/download', { method: 'POST', headers: headers(), body: JSON.stringify({ sid: state.sid, url }) });
      const j = await r.json().catch(() => ({}));
      if (j.sid && j.sid !== state.sid) { state.sid = j.sid; store.set('yf_sid', j.sid); }
      if (!r.ok) throw new Error(j.error || `Server error ${r.status}`);
      const t = state.conv ? convTurn(null) : null;
      (j.events || []).forEach((ev) => { if (t) convRecord(t, ev); handle(ev, {}); });
      if (t) convSave();
      const notes = ((j.result && j.result.layers) || []).map((l) => l.note).filter(Boolean);
      toast(`Added ${j.summary}${notes.length ? ' · ' + notes[0] : ''}`); $('#dlUrl').value = '';
    } catch (err) { toast(err.message); }
    finally { b.disabled = false; b.textContent = 'Add'; }
  };

  // ------------------------------------------------------------------ catalog tab
  // Typing runs the quick keyword search; the search by meaning (embeddings) runs on Enter or after a pause.
  function catTyping(search, ms = [250, 800]) {
    let quick = null, full = null;
    const stop = () => { clearTimeout(quick); clearTimeout(full); };
    return {
      stop,
      input() { stop(); quick = setTimeout(() => search(false), ms[0]); full = setTimeout(() => search(true), ms[1]); },
      enter() { stop(); search(true); },
    };
  }
  async function catNews() {
    try {
      const j = await getJSON('api/catalog/news');
      const w = j.week || {}; const el = $('#catNews');
      const changed = (w.new_cards || 0) + (w.removed_cards || 0) + (w.new_portals || 0)
        + (w.portals?.approved?.length || 0) + (w.portals?.rejected?.length || 0);
      el.hidden = !changed;
      el.textContent = changed ? `This week: ${(w.new_cards || 0).toLocaleString()} new cards; ${(w.new_portals || 0).toLocaleString()} new portals` : '';
    } catch (_) { $('#catNews').hidden = true; }
  }
  // Catalog tab: words search the catalog; a chip with no words lists its cards. Results come 30 at a time with a
  // loading line, and the next page loads when the end of the list scrolls into view.
  const CAT_PAGE = 30;
  const cat = { seq: 0, offset: 0, more: false, loading: false, url: '', q: '', live: false, n: 0, byId: new Map() };
  const catSeen = 'IntersectionObserver' in window ? new IntersectionObserver((es) => { if (es.some((e) => e.isIntersecting)) catPage(); }) : null;
  function catMetaText() {
    const sc = state.scope ? ' · fit labels use your current scope' : '';
    const more = cat.more ? '; more load as you scroll' : '';
    if (cat.live) return cat.q ? `${cat.n} results from Harvard Dataverse${more}${sc}` : `The newest Harvard Dataverse datasets with maps or GIS files${more}. Type a word to search the whole repository.${sc}`;
    if (cat.q) return `${cat.n} results${more}${sc}`;
    return `${cat.n} cards${more}. Type a word to search them.${sc}`;
  }
  async function catSearch(meaning = true) {
    const q = $('#catQ').value.trim(); const srcF = state.catSource || 'any';
    const live = srcF === 'Harvard Dataverse';
    if (live && !meaning) return; // a live Harvard Dataverse search waits for the pause or Enter
    if (meaning) catNews();
    // The search by meaning for the words already shown keeps those cards on screen until its results replace them.
    const keep = meaning && !live && q && q === cat.q && !!$('#catRes .ccard');
    const seq = ++cat.seq; Object.assign(cat, { offset: 0, more: false, loading: false, q, live, n: 0 }); cat.byId.clear(); if (catSeen) catSeen.disconnect();
    $('#catMeta').classList.remove('loading');
    if (!q && srcF === 'any' && state.catKind === 'any' && state.catAccess === 'any') {
      const c = state.config?.catalog || {};
      $('#catRes').innerHTML = ''; $('#catMeta').textContent = state.config ? `${Number(c.counts?.total || 0).toLocaleString()} cards from curated and public data catalogs. Updated ${c.index_updated || c.built}.` : ''; return;
    }
    if (live && q && q.length < 3) { $('#catRes').innerHTML = ''; $('#catMeta').textContent = 'Type at least three letters to search Harvard Dataverse.'; return; }
    cat.url = `api/catalog/search?q=${encodeURIComponent(q)}&kind=${state.catKind}&access=${state.catAccess}&source=${encodeURIComponent(srcF)}&sid=${encodeURIComponent(state.sid)}&limit=${CAT_PAGE}${!meaning || q === state.studyCatalogName ? '&keywords_only=1' : ''}`;
    if (!keep) $('#catRes').innerHTML = '';
    $('#catMeta').textContent = live ? (q ? 'Searching Harvard Dataverse...' : 'Loading the newest Harvard Dataverse datasets with maps or GIS files...') : q ? 'Searching...' : 'Loading cards...';
    $('#catMeta').classList.add('loading');
    await catPage(seq);
  }
  // Other versions of the same product (other years or releases) are grouped under the card the search kept.
  function catVersions(c) {
    const v = Array.isArray(c.versions) ? c.versions : [];
    if (!v.length) return '';
    const li = v.map((x) => {
      const t = esc(x.title || x.id || 'Version'), u = safeUrl(x.url), yrs = x.years ? ` <span class="muted">${esc(String(x.years))}</span>` : '';
      return `<li>${u ? `<a href="${esc(u)}" target="_blank" rel="noopener">${t}</a>` : t}${yrs}</li>`;
    }).join('');
    return `<details class="versions"><summary>${v.length} other version${v.length > 1 ? 's' : ''}</summary><ul>${li}</ul></details>`;
  }
  async function catPage(seq = cat.seq) {
    if (cat.loading || seq !== cat.seq || (cat.offset && !cat.more)) return;
    cat.loading = true;
    const first = cat.offset === 0; const foot = $('#catMore');
    if (foot) { foot.textContent = 'Loading more...'; foot.classList.add('loading'); foot.disabled = true; }
    try {
      const j = await getJSON(`${cat.url}&offset=${cat.offset}`);
      if (seq !== cat.seq) return;
      const fresh = j.results.filter((c) => !cat.byId.has(c.id)); fresh.forEach((c) => cat.byId.set(c.id, c));
      cat.offset += j.results.length; cat.n += fresh.length; cat.more = !!j.more && j.results.length > 0;
      $('#catMeta').classList.remove('loading');
      if (first && !cat.n) { $('#catRes').innerHTML = `<div class="empty">${cat.q ? 'No cards match. Try other words.' : 'No cards here yet.'}</div>`; $('#catMeta').textContent = cat.live ? 'Harvard Dataverse sent no results.' : ''; return; }
      $('#catMeta').textContent = catMetaText();
      if (first) $('#catRes').innerHTML = '';
      if (foot) { if (catSeen) catSeen.unobserve(foot); foot.remove(); }
      $('#catRes').insertAdjacentHTML('beforeend', fresh.map((c) => `<div class="ccard" data-id="${esc(c.id)}"><div class="t">${safeUrl(c.url) ? `<a href="${esc(safeUrl(c.url))}" target="_blank" rel="noopener">${esc(c.title)}</a>` : esc(c.title)}${c.data_type === 'table' ? '<span class="tbl-badge" title="Non-spatial data: a table">Table</span>' : ''}</div>
        <div class="src">${esc([c.kind !== 'dataset' ? c.kind : '', srcName(c.source), c.provider, c.resolution, c.time].filter(Boolean).join(' · '))}</div>
        <div class="d">${esc(c.description || '')}</div>${licLinks(c)}${catVersions(c)}
        <div class="row">${c.fit ? fitBadges(c.fit) : badge(c.access_class || 'unknown', accessLabel[c.access_class] || c.access || '', c.access)}${c.map ? '<button class="btn primary" data-act="map" title="Draw its layers on the map">Map</button>' : ''}${safeUrl(c.viewer) ? `<a class="btn" href="${esc(safeUrl(c.viewer))}" target="_blank" rel="noopener" title="The original, styled map in GeoLibre">GeoLibre</a>` : ''}<button class="btn" data-act="ask">Ask Y-finder</button><button class="btn" data-act="hb">How to access</button></div></div>`).join(''));
      $$('#catRes .ccard:not([data-bound])').forEach((el) => {
        const c = cat.byId.get(el.dataset.id); el.dataset.bound = '1'; if (!c) return;
        el.querySelector('[data-act=ask]').onclick = () => send(`Does "${c.title}" (${c.id}) fit my study? If there is no study yet, tell me what it is good for.`);
        el.querySelector('[data-act=hb]').onclick = () => openHandbook(c.id, c.title);
        const mb = el.querySelector('[data-act=map]'); if (mb) mb.onclick = () => mapItem(c.id, mb);
      });
      if (cat.more) {
        $('#catRes').insertAdjacentHTML('beforeend', '<button type="button" id="catMore" class="cat-more">Show more</button>');
        const b = $('#catMore'); b.onclick = () => catPage(); if (catSeen) catSeen.observe(b);
      }
    } catch (err) {
      if (seq !== cat.seq) return;
      $('#catMeta').classList.remove('loading');
      if (first) { $('#catRes').innerHTML = `<div class="empty">${esc(err.message)}</div>`; $('#catMeta').textContent = ''; }
      else if (foot) { foot.textContent = 'Could not load more. Try again'; foot.classList.remove('loading'); foot.disabled = false; }
    } finally { if (seq === cat.seq) cat.loading = false; }
  }
  const catType = catTyping(catSearch);
  $('#catQ').oninput = () => catType.input();
  $('#catQ').onkeydown = (e) => { if (e.key === 'Enter') { e.preventDefault(); catType.enter(); } };
  $$('#catThemes button').forEach((b) => { b.onclick = () => { $('#catQ').value = b.dataset.q; catSearch(); }; });
  for (const source of ['STAC', 'ArcGIS Online', 'ArcGIS Hub', 'NASA Earthdata', 'HDX', 'OpenGeoMetadata', 'AWS Open Data', 'Harvard Dataverse']) {
    const b = document.createElement('button'); b.textContent = source;
    b.dataset.kind = 'dataset'; b.dataset.access = 'any'; b.dataset.source = source;
    if (source === 'Harvard Dataverse') b.title = 'Harvard Dataverse, the largest academic data repository: its newest map datasets, or a live search of it';
    $('#catChips').appendChild(b);
  }
  $$('#catChips button').forEach((b) => { b.onclick = () => { $$('#catChips button').forEach((x) => x.classList.remove('on')); b.classList.add('on'); state.catKind = b.dataset.kind; state.catAccess = b.dataset.access; state.catSource = b.dataset.source || 'any'; catSearch(); }; });

  // ------------------------------------------------------------------ misc UI
  function switchTab(name) {
    $$('.tabs button').forEach((b) => b.classList.toggle('on', b.dataset.tab === name));
    $$('.tab').forEach((t) => t.classList.toggle('on', t.id === 'tab-' + name));
    if (name === 'frame' && state.drawGraph) { const d = state.drawGraph; state.drawGraph = null; d(); }
    if (name === 'frame' && state.cy) state.cy.resize();
    if (name === 'catalog') catSearch();
  }
  $$('.tabs button').forEach((b) => { b.onclick = () => switchTab(b.dataset.tab); });
  function autosize() { const q = $('#q'); q.style.height = 'auto'; q.style.height = Math.min(q.scrollHeight, 220) + 'px'; }
  $('#q').addEventListener('input', autosize);
  if (innerWidth <= 720) $('#q').placeholder = 'Ask a question'; // fits one line beside the Refine switch, on a narrow phone too
  $('#q').addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); send($('#q').value); } });
  $('#ask').onsubmit = (e) => { e.preventDefault(); send($('#q').value); };
  // The map container changes size with the panel; keep the same place in view.
  function mapResized() {
    // the layout can change before the map has loaded (the large chat is chosen at startup): resize anyway,
    // otherwise the canvas keeps its first width and every zoom centres too far to the right
    if (!state.mapReady) { try { map.resize(); } catch { /* not ready to measure yet */ } return; }
    const c = map.getCenter(); map.resize(); map.setCenter(c);
  }
  $('#btnCollapse').onclick = () => { const c = document.body.classList.toggle('collapsed'); $('#btnCollapse').setAttribute('aria-expanded', String(!c)); requestAnimationFrame(mapResized); };
  // On phones the sheet's measured height (--sheet-h) places the Layers button, the exploration pill and GeoLibre just
  // above it. On any screen, GeoLibre's menu switch in the top bar steps aside when it would run into the chat panel
  // (a phone held sideways, a narrow window, a wide chat).
  function fitTopBar() {
    const bar = $('#gisBar'); bar.classList.remove('tight');
    if (bar.hidden || innerWidth <= 720) return;
    const p = $('#panel').getBoundingClientRect(); const t = $('.topright').getBoundingClientRect();
    if (t.left < p.right + 8 && t.top < p.bottom) bar.classList.add('tight');
  }
  function sheetSized() { document.documentElement.style.setProperty('--sheet-h', Math.round($('#panel').getBoundingClientRect().height) + 'px'); fitTopBar(); }
  if (window.ResizeObserver) new ResizeObserver(sheetSized).observe($('#panel'));
  addEventListener('resize', sheetSized); sheetSized();
  const isWide = () => document.body.classList.contains('wide');
  function setWide(w) {
    document.body.classList.toggle('wide', w); $('#btnWide').setAttribute('aria-pressed', String(w));
    $('#btnWide').title = w ? 'Smaller chat (more map)' : 'Larger chat';
    setHist(w); // the large chat shows the conversation list beside it
    local.set('yf_wide', w ? '1' : '0');
    if (typeof restorePanelWidth === 'function') restorePanelWidth();
    requestAnimationFrame(mapResized);
    setTimeout(() => { if (state.cy) { state.cy.resize(); state.cy.fit(undefined, 18); } }, 60);
  }
  // Phones: the sheet has three heights: folded (0), half (1, the default) and full (2, below the top bar). The arrows
  // button switches between half and full; a swipe on the sheet's header (banner and name) moves one step, and a tap
  // on a folded sheet's header opens it.
  const sheetLevel = () => (document.body.classList.contains('collapsed') ? 0 : document.body.classList.contains('sheet-full') ? 2 : 1);
  function setSheet(level) {
    const body = document.body; level = Math.max(0, Math.min(2, level));
    body.classList.toggle('collapsed', level === 0); if (level) body.classList.toggle('sheet-full', level === 2);
    const full = sheetLevel() === 2;
    $('#btnCollapse').setAttribute('aria-expanded', String(level > 0));
    $('#btnWide').setAttribute('aria-pressed', String(full)); $('#btnWide').title = full ? 'Smaller chat (more map)' : 'Larger chat';
    requestAnimationFrame(mapResized); setTimeout(() => { if (state.cy) { state.cy.resize(); state.cy.fit(undefined, 18); } }, 60);
  }
  $('#btnWide').onclick = () => (innerWidth <= 720 ? setSheet(sheetLevel() === 2 ? 1 : 2) : setWide(!isWide()));
  {
    let y0 = null;
    $('#panel').addEventListener('touchstart', (e) => {
      const t = e.target; y0 = innerWidth <= 720 && e.touches.length === 1 && t.closest('.sheet-grip, header.brand') && !t.closest('button, a') ? e.touches[0].clientY : null;
    }, { passive: true });
    $('#panel').addEventListener('touchend', (e) => {
      if (y0 == null) return; const dy = e.changedTouches[0].clientY - y0; y0 = null;
      if (Math.abs(dy) >= 30) setSheet(sheetLevel() + (dy < 0 ? 1 : -1)); else if (sheetLevel() === 0) setSheet(1);
    }, { passive: true });
    $('#panel').addEventListener('touchcancel', () => { y0 = null; }, { passive: true });
  }

  // ------------------------------------------------------------------ drag the border between the panel and the map
  // The width is kept per mode (normal and large chat), so the Larger chat button still switches between two sizes.
  const panelKey = () => (isWide() ? 'yf_panel_w_wide' : 'yf_panel_w');
  const panelLimits = () => [340, Math.max(360, innerWidth - 300)]; // the map always keeps at least 300 px
  function setPanelWidth(px, save) {
    const [lo, hi] = panelLimits();
    if (px == null) { document.body.style.removeProperty('--panel-w'); if (save) local.set(panelKey(), ''); }
    else { const w = Math.round(Math.min(hi, Math.max(lo, px))); document.body.style.setProperty('--panel-w', w + 'px'); if (save) local.set(panelKey(), String(w)); }
    $('#panelResizer').setAttribute('aria-valuenow', String(Math.round($('.panel').getBoundingClientRect().width)));
  }
  function restorePanelWidth() { const v = parseInt(local.get(panelKey()) || '', 10); setPanelWidth(Number.isFinite(v) && v > 0 ? v : null, false); }
  {
    const rz = $('#panelResizer'); let raf = 0;
    const redraw = () => { cancelAnimationFrame(raf); raf = requestAnimationFrame(() => { mapResized(); if (state.cy) state.cy.resize(); }); };
    rz.addEventListener('pointerdown', (e) => {
      if (e.button !== 0) return;
      e.preventDefault(); rz.setPointerCapture(e.pointerId); document.body.classList.add('resizing');
      const move = (ev) => { setPanelWidth(ev.clientX - 18, false); redraw(); };
      const up = () => {
        rz.removeEventListener('pointermove', move); rz.removeEventListener('pointerup', up); rz.removeEventListener('pointercancel', up);
        document.body.classList.remove('resizing'); setPanelWidth($('.panel').getBoundingClientRect().width, true); redraw();
        setTimeout(() => { if (state.cy) state.cy.fit(undefined, 18); }, 60);
      };
      rz.addEventListener('pointermove', move); rz.addEventListener('pointerup', up); rz.addEventListener('pointercancel', up);
    });
    rz.addEventListener('dblclick', () => { setPanelWidth(null, true); redraw(); });
    rz.addEventListener('keydown', (e) => {
      const step = e.shiftKey ? 96 : 32; const w = $('.panel').getBoundingClientRect().width;
      if (e.key === 'ArrowLeft') setPanelWidth(w - step, true); else if (e.key === 'ArrowRight') setPanelWidth(w + step, true);
      else if (e.key === 'Home' || e.key === 'Escape') setPanelWidth(null, true); else return;
      e.preventDefault(); redraw();
    });
    addEventListener('resize', () => { if (document.body.style.getPropertyValue('--panel-w')) restorePanelWidth(); });
  }
  $('#q').addEventListener('focus', () => { if (document.body.classList.contains('collapsed')) { document.body.classList.remove('collapsed'); requestAnimationFrame(mapResized); } });

  $('#btnAttach').onclick = () => $('#file').click();
  $('#file').onchange = async () => {
    const f = $('#file').files[0]; if (!f) return;
    const fd = new FormData(); fd.append('file', f); fd.append('sid', state.sid);
    $('#attachInfo').hidden = false; $('#attachInfo').textContent = 'Reading ' + f.name + '...';
    try {
      const r = await fetch('api/upload', { method: 'POST', body: fd, headers: state.code ? { 'X-Access-Code': state.code } : {} });
      const j = await r.json(); if (!r.ok) throw new Error(j.error);
      state.sid = j.sid; store.set('yf_sid', j.sid);
      state.hadUploads = true; if (state.conv) { state.conv.had_uploads = true; convSave(); }
      $('#attachInfo').innerHTML = `Attached <b>${esc(j.name)}</b> (${j.words.toLocaleString()} words). It is read with your next message. <button type="button" id="attachX">remove</button>`;
      $('#attachX').onclick = () => {
        fetch(`api/session/${encodeURIComponent(state.sid)}/proposal/clear`, { method: 'POST', headers: headers() }).catch(() => {});
        $('#attachInfo').hidden = true;
      };
      if (!$('#q').value.trim()) { $('#q').value = 'Here is my proposal. Help me find data for it.'; autosize(); }
    } catch (err) { $('#attachInfo').textContent = err.message; }
    $('#file').value = '';
  };

  $('#btnNew').onclick = () => { if (state.demo) state.demo.stop = true; if (!state.busy) newConversation(); };
  // A new conversation keeps the old one in the history (and its server session, until it expires).
  function newConversation() {
    clearView();
    state.sid = ''; store.set('yf_sid', ''); store.set('yf_conv', '');
    renderHist();
  }
  function clearView() {
    state.projectOpen = false; state.previewsPaused = false; state.hadUploads = false; projectNotices();
    resetStudies();
    state.pending.length = 0;
    [...state.layers.keys()].forEach(removeLayer); state.removed.clear(); state.undoId = null; state.earthShown = null; state.paidShown = null; state.paidSearched = null;
    Object.assign(state, { graph: null, scope: null, picks: [], methods: [], nextSteps: [], conv: null, previews: {} });
    clearTimeout(state.pvTimer); state.pvGen = (state.pvGen || 0) + 1;
    state.explore = null; state.xSeen = false; clearTimeout(state.xTimer); state.xGen = (state.xGen || 0) + 1; xMarkers([]);
    destroyGraph();
    msgs.innerHTML = ''; $('#welcome').hidden = false; $('#nodeInfo').hidden = true; $('#attachInfo').hidden = true;
    STEPS.forEach((s) => step(s, null));
    if (state.mapReady && map.getSource('coverage')) map.getSource('coverage').setData({ type: 'FeatureCollection', features: [] });
    if (state.gisMode) setMode(false);
    renderGraph(); renderScope(); renderData(); renderInsights(); switchTab('chat');
  }

  // Large chat by default on big screens; the choice is remembered.
  { const pref = local.get('yf_wide'); if (innerWidth > 980 && (pref === '1' || (pref == null && innerWidth >= 1280))) setWide(true); else { restorePanelWidth(); renderHist(); } }

  loadDemos();
  $('#btnAbout').onclick = () => {
    $('#dlgTitle').textContent = 'About Y-finder';
    $('#dlgBody').innerHTML = md(`**Y-finder** is a geospatial data guide built by [Huan Ning](https://www.huanning.me/). It is a research prototype, not an official service of any institution. The [design notes](design) say how it was built and tested and what it costs.

**How it works (tri-projection).** Y-finder turns a research question into an *influence graph* of factors, agrees a *scope* with you (area, time window, resolution, unit of analysis), then searches for *data* and labels how each source fits that scope. The fit labels come from catalog metadata and simple rules, not from the language model. ${FIT_MEANS}

**Where the data comes from.** ${state.config ? Number(state.config.catalog.counts?.total || 0).toLocaleString() : '3,000+'} catalog cards: hand-curated cards (some with Yale access routes), Microsoft Planetary Computer, Google Earth Engine and its community catalog, the layers collected in [GeoLibre](https://geolibre.app/), World Bank indicators, and public catalogs collected ahead of time (STAC catalogs, ArcGIS Online and Hub, NASA Earthdata, HDX, university map libraries and AWS Open Data). Live searches cover Yale Dataverse, Harvard Dataverse, Yale Library GeoBlacklight, ArcGIS Online, Data.gov, US open data portals (including Connecticut Open Data), Planetary Computer imagery and the web.

**Maps and tables.** Many factors are measured by tables (statistics, surveys, records) as well as maps; Y-finder looks for both and marks tables with a *Table* badge.

**Previews.** For each recommended dataset Y-finder draws an online map service directly, or downloads a small slice for your study area (up to 100 MB) and shows it on the map or as a table preview with a CSV. Licensed and account-only sources say why there is no preview.

**Map and GIS.** Layers you see can be downloaded as GeoJSON, or opened in [GeoLibre](https://web.geolibre.app/) with *Full GIS*. *Past images* (in the Scope card and the Layers panel) opens the study area or the map view in [Google Earth](https://earth.google.com/web/) on the web, where *Historical imagery* and *Timelapse* compare images over the years. Influence graphs export to [Research Architect](https://app.researcharchitect.ai/).

**Access handbooks.** Each data source can have a handbook in the style of an Agent Skill: access route, endpoint, a Python example and pitfalls. It extends the handbooks of [LLM-Find](https://github.com/gladcolor/llm-find).

**What a consult costs.** Under each answer: the time, the tokens and an estimated cost at the model's list prices. A typical turn reads about 50,000 tokens and writes 2,000, which is about 6 cents on GPT-6.1 Terra before caching.

**Get the data.** *Get these data*, under each finished answer and on the Data tab, lists the recommended datasets by how you can reach them (open, registration, Yale sign-in, paid), with a link to each data page and your study area and dates to paste into download forms.

**Your guide and your feedback.** *Save research guide*, under each finished answer and on the Data tab, makes one document with the scope, every dataset and its fit, methods, next steps and what the previews showed; print it, save it as a PDF or copy it as Markdown. *Short version* keeps one page: the best sources, the gaps and the next steps. The *Yes* or *No* under each answer is stored with the question's first 300 characters only, never the conversation, to build the evaluation set from real use.

**Privacy.** Do not paste protected or confidential data. Questions are sent to an OpenAI model to generate answers, and web searches go to ${state.config && state.config.web_search === 'deepseek' ? "DeepSeek's search service" : "OpenAI's web search"}. Your conversations are saved in this browser only; delete them from the conversation list. Data files you or Y-finder download are kept on the server only for your session (about 6 hours after your last action) and then deleted, along with their map layers. Y-finder counts a few steps per day, such as visits and guides saved, as totals only: no text, links, addresses or identifiers. Browsers that send Do Not Track or Global Privacy Control are not counted.`);
    $('#dlg').showModal();
    const tourButton = document.createElement('button'); tourButton.className = 'btn ghost'; tourButton.textContent = 'Take the tour'; tourButton.onclick = openTour; $('#dlgBody').appendChild(tourButton);
  };
  function askCode() {
    const c = prompt('This Y-finder server needs an access code:'); if (c) { state.code = c; store.set('yf_code', c); if (state.pendingProjectLink) loadProjectLink(state.pendingProjectLink); }
  }

  // examples
  $('#examples').innerHTML = EXAMPLES.map(([label, q], i) => `<button class="example" data-i="${i}" title="${esc(q)}">${esc(label)}</button>`).join('');
  $$('.example').forEach((b) => { b.onclick = () => send(EXAMPLES[+b.dataset.i][1]); });
  $('#roughExamples').innerHTML = ROUGH_EXAMPLES.map((q, i) => `<button class="example rough-example" data-i="${i}">${esc(q)}</button>`).join('');
  $$('.rough-example').forEach((b) => { b.onclick = () => state.refineOn ? startRefine(ROUGH_EXAMPLES[+b.dataset.i], 'fit', true) : send(ROUGH_EXAMPLES[+b.dataset.i]); });

  // config
  getJSON('api/config').then((c) => {
    state.config = c;
    $('#catQ').placeholder = `Search ${c.catalog.counts?.total || ''} datasets and tools`;
    if (c.access_code && !state.code) askCode();
  }).catch(() => toast('Could not reach the Y-finder server.'));

  // restore this tab's conversation after a page reload (full history), or an older session without one
  const lastConv = store.get('yf_conv');
  const sharedProject = new URLSearchParams(location.search).get('p');
  // Session links are retired: studies are shared with the conversation, through Share and its consent step.
  if (new URLSearchParams(location.search).has('session')) toast('Session links are no longer used. Ask the sender to share the conversation with its Share button.');
  if (sharedProject) loadProjectLink(sharedProject);
  else if (lastConv && histLoad().some((x) => x.id === lastConv)) openConv(lastConv);
  else if (state.sid) getJSON(`api/session/${encodeURIComponent(state.sid)}`).then((s) => {
    if (!s.turns) return;
    state.graph = s.graph; state.scope = s.scope && Object.keys(s.scope).length ? s.scope : null; state.picks = s.picks || []; state.methods = s.methods || [];
    state.studies = s.studies || []; renderStudies();
    renderGraph(); renderScope(); renderData(); (s.layers || []).forEach((l) => addLayer(l));
    $('#welcome').hidden = true; msgs.innerHTML = '<div class="muted small">Restored your last session. Earlier messages are not shown.</div>';
  }).catch(() => { state.sid = ''; store.set('yf_sid', ''); });

  const opening = new URLSearchParams(location.search);
  if (opening.has('demo') && !sharedProject) playDemo(opening.get('demo'));
  // A followed link to a dataset, catalog card, paper or cited page counts once per page load as source_opened.
  const onSource = (e) => {
    const a = e.target.closest && e.target.closest('a[href]');
    if (a && /^https?:/.test(a.href) && a.origin !== location.origin && a.closest('#tab-data, #tab-catalog, #tab-studies, #msgs, .get-data') && !a.closest('.demo-head')) countStep('source_opened');
  };
  document.addEventListener('click', onSource); document.addEventListener('auxclick', onSource);
  // Daily visit counts. The only thing kept in this browser for them is the date of the last visit.
  if (!NO_COUNT) {
    countStep('landing');
    const today = new Date().toLocaleDateString('en-CA'), last = local.get('yf_last_visit');
    if (last && last < today) countStep('return_visit');
    if (last !== today) local.set('yf_last_visit', today);
  }
  window.YF = { state, send, map, addLayer, removeLayer, toggleLayer, startRefine, openTour, projectSnapshot, importProject }; // for debugging and browser tests
})();
