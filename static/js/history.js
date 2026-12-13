/* Y-finder front end: the conversation list: conversations kept in this browser, reopened by replaying their events.
   Shares names through window.YFApp (see js/core.js). */
(() => {
  'use strict';
  const ns = window.YFApp;
  const { $, $$, esc, getJSON, headers, local, msgs, renderGraph, renderInsights, state, store, toast, xLive } = ns;
  const later = (name) => (...args) => ns[name](...args); // a function of a script that loads after this one
  const botMsg = later('botMsg'), clearView = later('clearView'), deleteShares = later('deleteShares'),
    handle = later('handle'), handleRefine = later('handleRefine'), isWide = later('isWide'),
    mapResized = later('mapResized'), newConversation = later('newConversation'), ownLinks = later('ownLinks'),
    projectNotices = later('projectNotices'), projectScopeBox = later('projectScopeBox'),
    refineCard = later('refineCard'), refineStatus = later('refineStatus'),
    renderHistShares = later('renderHistShares'), renderStudies = later('renderStudies'),
    renderStudiesEntry = later('renderStudiesEntry'), scrollChat = later('scrollChat'), userMsg = later('userMsg');

  // ------------------------------------------------------------------ conversation history (ChatGPT-style list, this browser only)
  // Each conversation keeps its turns as the event stream the UI received, so reopening it replays the same view.
  const HKEY = 'yf_conversations_v1', HMAX = 30, HBYTES = 2.5e6;
  function histLoad() {
    try { const a = JSON.parse(local.get(HKEY) || '[]'); return Array.isArray(a) ? a.filter((x) => x && x.id && Array.isArray(x.turns)) : []; } catch { return []; }
  }
  function histWrite(list) {
    list = list.slice().sort((a, b) => b.updated - a.updated).slice(0, HMAX);
    for (;;) {
      const s = JSON.stringify(list);
      if ((s.length <= HBYTES || list.length <= 1) && local.set(HKEY, s)) return true;
      if (list.length <= 1) return false; // even one conversation does not fit
      list.pop(); // over the budget: drop the oldest
    }
  }
  function histPut(c, bump = true) {
    if (!c || !c.turns.length) return;
    if (bump) c.updated = Date.now();
    const list = histLoad().filter((x) => x.id !== c.id); list.push(c);
    if (!histWrite(list)) toast('This conversation is too large to keep in the browser.');
    renderHist();
  }
  function convStart(title, extra = {}) {
    const now = Date.now();
    state.conv = { id: 'c' + now.toString(36) + Math.random().toString(36).slice(2, 6), title: String(title || 'Conversation').slice(0, 90), created: now, updated: now, sid: state.sid, turns: [], ...extra };
    store.set('yf_conv', state.conv.id);
  }
  function convTurn(q) { if (!state.conv) convStart(q); const t = { q, ev: [] }; state.conv.turns.push(t); return t; }
  const KEEP_LAST = new Set(['graph', 'scope', 'recommendations']); // only the final value matters for these
  function convRecord(t, ev) {
    if (!t || !ev || ev.type === 'status' || ev.type === 'session') return;
    const last = t.ev[t.ev.length - 1];
    if (ev.type === 'text') { if (last && last.type === 'text') last.delta += ev.delta; else t.ev.push({ type: 'text', delta: ev.delta }); return; }
    if (ev.type === 'layer' && ev.layer && ev.layer.data) {
      if (!ev.layer.url) return; // inline-only layer: too big to keep
      const { data, ...rest } = ev.layer; ev = { ...ev, layer: rest };
    }
    if (KEEP_LAST.has(ev.type)) { const i = t.ev.findIndex((x) => x.type === ev.type); if (i >= 0) { t.ev[i] = ev; return; } }
    t.ev.push(ev);
  }
  function convSave() { const c = state.conv; if (!c) return; c.sid = state.sid; c.model = state.model; c.studies = state.studies || []; if (state.hadUploads) c.had_uploads = true; histPut(c); }

  function replayConv(c) {
    $('#welcome').hidden = true;
    const quiet = { chip() {}, addText() {}, seg() { return document.createElement('div'); } };
    for (const t of c.turns) {
      if (t.r) { const card = refineCard(t.r); t.ev.forEach((ev) => handleRefine(ev, card)); refineStatus(card); continue; }
      if (t.q == null) { t.ev.forEach((ev) => handle(ev, quiet)); continue; }
      $$('.refine-row', msgs).forEach((r) => r.classList.add('used'));
      userMsg(t.q, t.tag); const m = botMsg(); m.mode = t.mode; m.turn = c.turns.indexOf(t);
      t.ev.forEach((ev) => handle(ev, m));
      if (!t.ev.some((e) => e.type === 'done')) { $('.st', m.act).className = 'st ok'; $('.lbl', m.act).textContent = 'Interrupted'; }
    }
    $$('.choices', msgs).slice(0, -1).forEach((b) => b.classList.add('used')); // only the latest quick replies stay active
    scrollChat();
  }
  async function openConv(id) {
    if (state.conv && state.conv.id === id) { if (!isWide()) setHist(false); return; }
    if (state.busy) { toast('Wait for the current answer to finish.'); return; }
    const c = histLoad().find((x) => x.id === id); if (!c) return;
    clearView();
    state.conv = c; store.set('yf_conv', c.id);
    state.projectOpen = !!c.portable; state.previewsPaused = !!c.portable; state.replayingProject = !!c.portable;
    state.sid = c.sid || ''; store.set('yf_sid', state.sid);
    replayConv(c); state.studies = c.studies || []; renderStudies(); renderStudiesEntry(); renderHist();
    state.replayingProject = false; projectNotices(); if (c.portable) projectScopeBox();
    if (c.explore) { state.explore = { ...c.explore, status: xLive(c.explore.status) ? 'stopped' : c.explore.status }; state.xSeen = true; renderInsights(); if (state.graph) renderGraph(); }
    if (!isWide()) setHist(false);
    if (state.sid || c.portable) { const p = ensureSession(c); state.restoring = p; p.finally(() => { if (state.restoring === p) state.restoring = null; }); }
  }
  // Server sessions end after 6 hours or a restart; rebuild one from what this browser kept so follow-ups keep their context.
  async function ensureSession(c) {
    if (c.sid) try {
      const live = await getJSON(`api/session/${encodeURIComponent(c.sid)}`);
      if (state.conv === c && live.studies?.length) {
        state.studies = live.studies; c.studies = live.studies;
        renderStudies(); renderStudiesEntry(); histPut(c);
      }
      return;
    } catch (err) { if (err.status !== 404) return; }
    const said = (t) => t.ev.filter((e) => e.type === 'text').map((e) => e.delta).join('').trim().slice(0, 700);
    const layers = []; const ids = new Set();
    c.turns.forEach((t) => t.ev.forEach((e) => { if (e.type === 'layer' && e.layer && !ids.has(e.layer.id)) { ids.add(e.layer.id); layers.push(e.layer); } }));
    const body = { sid: c.sid, model: c.portable ? undefined : c.model || state.model, prev_response_id: c.portable ? null : c.rid || null, graph: state.graph, scope: state.scope,
      picks: state.picks, methods: state.methods, next_steps: state.nextSteps, layers: c.portable ? [] : layers, studies: c.studies || [],
      recap: c.turns.filter((t) => t.q).slice(-4).map((t) => ({ q: t.q.slice(0, 500), a: said(t) })) };
    try {
      const r = await fetch('api/session/restore', { method: 'POST', headers: headers(), body: JSON.stringify(body) });
      const j = await r.json(); if (!r.ok) throw new Error(j.error || r.statusText);
      if (state.conv === c) { state.sid = j.sid; store.set('yf_sid', j.sid); }
      if (c.sid !== j.sid) { c.sid = j.sid; histPut(c, false); }
    } catch (err) { console.warn('Could not restore the server session', err); }
  }
  function deleteConv(id) {
    const c = histLoad().find((x) => x.id === id); if (!c) return;
    const shared = YFProject.linksFor(ownLinks(), [id]).length;
    if (!confirm(`Delete "${c.title}"?\nIt is removed from this browser and from the server${shared ? ', and its shared link will stop working' : ''}. This cannot be undone.`)) return;
    histWrite(histLoad().filter((x) => x.id !== id));
    if (c.sid) fetch(`api/session/${encodeURIComponent(c.sid)}/reset`, { method: 'POST', headers: headers() }).catch(() => {});
    if (state.conv && state.conv.id === id) { if (state.busy) state.conv = null; else newConversation(); }
    renderHist(); deleteShares([id]);
  }
  function renderHist() {
    const list = histLoad().sort((a, b) => b.updated - a.updated); const cur = state.conv && state.conv.id; const box = $('#histList');
    $('#histClear').hidden = !list.length; renderHistShares();
    if (!list.length) { box.innerHTML = '<div class="hist-empty muted small">Your conversations appear here, including the demos you watch.</div>'; return; }
    const t0 = new Date(); t0.setHours(0, 0, 0, 0); const today = t0.getTime(), day = 864e5;
    const grp = (u) => (u >= today ? 'Today' : u >= today - day ? 'Yesterday' : u >= today - 6 * day ? 'Previous 7 days' : 'Older');
    let html = '', last = '';
    list.forEach((c) => {
      const g = grp(c.updated); if (g !== last) { html += `<div class="hist-grp">${g}</div>`; last = g; }
      const n = c.turns.filter((t) => t.q).length;
      const when = new Date(c.updated).toLocaleString([], g === 'Today' || g === 'Yesterday' ? { hour: 'numeric', minute: '2-digit' } : { month: 'short', day: 'numeric' });
      html += `<div class="hitem${c.id === cur ? ' on' : ''}" data-id="${esc(c.id)}"><button class="hopen" title="${esc(c.title)}"><span class="ht">${esc(c.title)}</span>
        <span class="hm">${c.demo ? 'Demo · ' : ''}${n} question${n === 1 ? '' : 's'} · ${esc(when)}</span></button><button class="hdel" title="Delete" aria-label="Delete conversation">&times;</button></div>`;
    });
    box.innerHTML = html;
    $$('.hitem', box).forEach((el) => { $('.hopen', el).onclick = () => openConv(el.dataset.id); $('.hdel', el).onclick = () => deleteConv(el.dataset.id); });
  }
  function setHist(open) {
    document.body.classList.toggle('hist-open', open); $('#btnHist').setAttribute('aria-expanded', String(open));
    if (open) renderHist();
    setTimeout(() => { if (state.cy) state.cy.resize(); }, 60);
  }
  $('#btnHist').onclick = () => { document.body.classList.remove('collapsed'); requestAnimationFrame(mapResized); setHist(!document.body.classList.contains('hist-open')); };
  $('#histNew').onclick = () => { if (state.demo) state.demo.stop = true; if (!state.busy) newConversation(); if (!isWide()) setHist(false); };
  $('#histClear').onclick = () => {
    const list = histLoad(); if (!list.length) return;
    const shared = YFProject.linksFor(ownLinks(), null).length;
    if (!confirm(`Delete all ${list.length} conversations?\nThey are removed from this browser and from the server${shared ? ', and their shared links will stop working' : ''}. This cannot be undone.`)) return;
    list.forEach((c) => { if (c.sid) fetch(`api/session/${encodeURIComponent(c.sid)}/reset`, { method: 'POST', headers: headers() }).catch(() => {}); });
    histWrite([]); if (!state.busy) newConversation(); else state.conv = null; renderHist(); deleteShares(null);
  };
  $('.pmain').addEventListener('pointerdown', () => { if (!isWide() && document.body.classList.contains('hist-open')) setHist(false); });
  Object.assign(ns, { convRecord, convSave, convStart, convTurn, ensureSession, histLoad, histWrite, openConv,
    renderHist, setHist });
})();
