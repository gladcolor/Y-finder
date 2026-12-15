/* Y-finder front end: the welcome screen: the tour, the recorded demo cases and the finished example. Shares names
   through window.YFApp (see js/core.js). */
(() => {
  'use strict';
  const ns = window.YFApp;
  const { $, $$, convRecord, convSave, convStart, convTurn, countStep, esc, getJSON, headers, local, msgs, safeUrl,
    setMode, state, store, toast, watchPreviews } = ns;
  const later = (name) => (...args) => ns[name](...args); // a function of a script that loads after this one
  const botMsg = later('botMsg'), directionChips = later('directionChips'), handle = later('handle'),
    handleRefine = later('handleRefine'), handleStudies = later('handleStudies'), mapResized = later('mapResized'),
    newConversation = later('newConversation'), openHandbook = later('openHandbook'),
    refineCard = later('refineCard'), refineControls = later('refineControls'), refineStatus = later('refineStatus'),
    scrollChat = later('scrollChat'), setRefine = later('setRefine'), switchTab = later('switchTab'),
    userMsg = later('userMsg'), watchDialog = later('watchDialog');

  const TOUR_STEPS = [
    ['Start with a rough idea', 'Type a question, even a vague one, or attach a proposal. Y-finder helps you sharpen it, the way an advisor would.'],
    ['Refine before you search', 'Refine first offers two to four better versions. Each is checked against the catalog, so you see which ones the data can answer.'],
    ['Refine again after the search', 'Under each answer, pick a direction: match the data, why and how, narrow the focus, a broader extent, finer detail, make it measurable, a study design or a case study. The data found, its fit and its gaps shape the next versions.'],
    ['Keep going, or switch it off', 'Refine further branches off in a new direction; Search data for this runs the full search. The Refine switch by the question box turns suggestions off at any time.'],
  ];
  let tourStep = 0;
  function showTourStep() {
    $('#tourTitle').textContent = TOUR_STEPS[tourStep][0]; $('#tourText').textContent = TOUR_STEPS[tourStep][1];
    $('#tourCount').textContent = `${tourStep + 1} of 4`; $('#tourBack').hidden = !tourStep;
    $('#tourNext').textContent = tourStep === 3 ? 'Start' : 'Next'; $('#tourDemo').hidden = tourStep !== 3;
    $('#tourPreference').hidden = tourStep !== 3; $('#tourRefine').checked = state.refineOn;
    const pic = $('#tourPicture');
    const ask = (extra) => `<div class="tour-ask"><div class="tour-q">Does green space make people healthier?</div><div class="tour-bar">${extra}<span class="send"><svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true"><path d="M12 19V5M6 11l6-6 6 6" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/></svg></span></div></div>`;
    const ver = (cls, q, status) => `<section class="refine-version ${cls}"><b class="refine-question">${q}</b><p class="tour-status">${status}</p></section>`;
    const v1 = 'Across New York City census tracts in 2020, did adult obesity differ between tracts with more and less tree canopy?';
    pic.innerHTML = tourStep === 0 ? ask('<span class="tour-clip"><svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"><path d="M21 11.5l-8.6 8.6a5 5 0 01-7.1-7.1l8.6-8.6a3.3 3.3 0 014.7 4.7l-8.6 8.6a1.7 1.7 0 01-2.4-2.4l7.9-7.9" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg></span><span class="refine-toggle" aria-pressed="true"><i></i>Refine</span><span class="grow"></span>') :
      tourStep === 1 ? ask('<span class="grow"></span><span class="tour-link">Refine first</span>') +
        ver('ready', v1, 'Ready: data found for 2 of 2 needs') +
        ver('partial', 'How did the link between tree canopy and adult asthma differ between New York City and New Haven tracts in 2020?', 'Partial: data found for 1 of 2 needs') :
      tourStep === 2 ? '<p class="tour-answer">Tract canopy and CDC PLACES health estimates fit the scope; hospital visits by tract are not public.</p><div class="strip"><span class="rpill"><b>Graph</b> 9 factors</span><span class="rpill"><b>Data</b> 5 of 7 fit</span></div>' :
        `<section class="refine-version ready"><b class="refine-question">${v1}</b><div class="refine-actions"><span class="btn ghost">Search data for this</span><span class="btn ghost">Refine further</span><span class="linkbtn">Edit</span></div></section>`;
    if (tourStep === 2) { const row = directionChips('', false); $$('button', row).forEach((b) => { b.disabled = true; b.tabIndex = -1; }); pic.appendChild(row); }
  }
  function openTour() { if (state.busy) return; $('#dlg').close(); tourStep = 0; showTourStep(); $('#tour').showModal(); }
  function closeTour() { $('#tour').close(); }
  $('#tourSkip').onclick = closeTour; $('#tourBack').onclick = () => { tourStep--; showTourStep(); };
  $('#tourNext').onclick = () => { if (tourStep === 3) closeTour(); else { tourStep++; showTourStep(); } };
  $('#tourDemo').onclick = () => { closeTour(); playDemo('refine_student'); };
  $('#tourRefine').onchange = () => setRefine($('#tourRefine').checked); $('#takeTour').onclick = openTour;

  // ------------------------------------------------------------------ demo cases (recorded runs, replayed, then live)
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const DEMO_THEMES = [['health', 'Health'], ['environment', 'Environment'], ['society', 'Cities and society'], ['history', 'History and culture']];
  // One finished answer a new visitor can open: a plain question with datasets, map layers and a stated limitation.
  const EXAMPLE_DEMO = 'catalog_kenya';
  // Six demos up front, mixed: plain questions, public catalogs and two Yale research cases. Missing ids are skipped.
  const FEATURED = ['beijing_olympics', 'catalog_arizona', 'yale_trees', 'catalog_aletsch', 'mobility_health', 'yale_dura'];
  async function loadDemos() {
    try {
      const j = await getJSON('static/demos/index.json?v=' + (window.YF_VERSION || '')); if (!j.cases || !j.cases.length) return;
      const words = (c) => [c.title, c.field, c.program, c.who, c.based_on, c.group === 'catalogs' ? 'Public catalogs' : '', ...(c.shows || [])].join(' ').toLowerCase();
      const card = (c) => `<button class="demo-card" data-id="${esc(c.id)}" data-theme="${esc(c.theme || '')}" data-group="${esc(c.group || '')}" data-text="${esc(words(c))}" title="${esc(c.who + (c.program ? '\nBased on: ' + c.program : '') + '\nShows: ' + c.shows.join('; '))}">
        <div class="field">${esc(c.program ? c.program : c.field)}</div><div class="title">${esc(c.title)}</div></button>`;
      const example = j.cases.find((c) => c.id === EXAMPLE_DEMO);
      if (example) {
        $('#exampleWhat').textContent = `${example.title} A complete answer with datasets, map layers and limits.`;
        $('#seeExample').onclick = () => playDemo(EXAMPLE_DEMO, {example: true});
        $('#exampleWrap').hidden = false;
      }
      const featured = FEATURED.map((id) => j.cases.find((c) => c.id === id)).filter(Boolean);
      const rest = j.cases.filter((c) => !featured.includes(c));
      // a long list gets theme chips and a search box (words from the title, field, program, person and what it shows)
      const themes = DEMO_THEMES.filter(([k]) => rest.some((c) => c.theme === k));
      const finder = rest.length > 9 ? `<div class="demo-find"><div class="demo-chips" role="group" aria-label="Show demos by theme">
          <button type="button" data-t="" aria-pressed="true">All ${rest.length}</button>${rest.some((c) => c.group === 'catalogs') ? `<button type="button" data-t="catalogs" aria-pressed="false">Public catalogs ${rest.filter((c) => c.group === 'catalogs').length}</button>` : ''}${themes.map(([k, label]) => `<button type="button" data-t="${k}" aria-pressed="false">${label} ${rest.filter((c) => c.theme === k).length}</button>`).join('')}</div>
          <input type="search" id="demoQ" placeholder="Find a demo: place, field or data" aria-label="Find a demo by place, field or data"></div>` : '';
      $('#demos').innerHTML = featured.length
        ? `<div class="demo-grid">${featured.map(card).join('')}</div>${rest.length ? `<details class="more-demos"><summary>More demos (${rest.length})</summary>${finder}<div class="demo-grid" id="moreGrid">${rest.map(card).join('')}</div><p class="demo-none" hidden>No demo matches. Try another word or theme.</p></details>` : ''}`
        : `<div class="demo-grid">${rest.map(card).join('')}</div>`;
      $$('.demo-card').forEach((b) => { b.onclick = () => playDemo(b.dataset.id); });
      if (finder) {
        let theme = '';
        const filter = () => {
          const q = $('#demoQ').value.toLowerCase().split(/\s+/).filter(Boolean);
          let n = 0;
          $$('#moreGrid .demo-card').forEach((b) => {
            const show = (!theme || (theme === 'catalogs' ? b.dataset.group === 'catalogs' : b.dataset.theme === theme)) && q.every((w) => b.dataset.text.includes(w));
            b.hidden = !show; n += show;
          });
          $('.more-demos .demo-none').hidden = n > 0;
        };
        $$('.demo-chips button').forEach((b) => { b.onclick = () => {
          theme = b.dataset.t; $$('.demo-chips button').forEach((x) => x.setAttribute('aria-pressed', String(x === b))); filter();
        }; });
        $('#demoQ').oninput = filter;
      }
      $('#demoWrap').hidden = false;
    } catch { /* no recorded demos on this server */ }
  }
  function demoNote(text) {
    if (!text) return;
    const d = document.createElement('div'); d.className = 'demo-note'; d.textContent = text;
    msgs.appendChild(d); scrollChat();
    if (!$('#tab-chat').classList.contains('on')) toast(text, Math.max(2500, 5200 / state.demo.speed));
  }
  async function pace(ev) {
    const sp = state.demo.speed;
    const ms = ev.type === 'text' ? Math.min(ev.delta.length * 7, 160) : ev.type === 'tool' ? (ev.state === 'start' ? 420 : 220)
      : ['graph', 'scope', 'recommendations', 'layer'].includes(ev.type) ? 650 : 60;
    if (sp < 50) await wait(ms / sp);
  }
  async function playDemo(id, opt = {}) {
    if (state.busy) return;
    let demo;
    try { demo = await getJSON(`static/demos/${encodeURIComponent(id)}.json?v=${window.YF_VERSION || ''}`); } catch { toast('Demo not found.'); return; }
    newConversation(); convStart(demo.title, { demo: id });
    state.holdTop = !!opt.example; // an example stays at its question and main answer, also when map layers arrive later
    state.busy = true; $('#btnSend').disabled = true; $('#welcome').hidden = true; countStep('example_opened');
    // The finished example opens at once ("skip to the end"); the saved replay speed is left as it was.
    state.demo = { stop: false, speed: opt.example ? 100 : +(store.get('yf_demo_speed') || 2), example: !!opt.example };
    const head = document.createElement('div'); head.className = opt.example ? 'demo-head finished' : 'demo-head';
    const based = demo.program && safeUrl(demo.program_url) ? `<div class="based">Based on <a href="${esc(safeUrl(demo.program_url))}" target="_blank" rel="noopener">${esc(demo.program)}</a>${demo.based_on ? ': ' + esc(demo.based_on) : ''}</div>` : '';
    head.innerHTML = `<div class="field">Demo · ${esc(demo.field)}</div><h3>${esc(demo.title)}</h3><div class="who">${esc(demo.who)}</div>${based}
      <div class="demo-ctl" title="Recorded ${esc(demo.recorded)}"><label>Replay <select id="demoSpeed" aria-label="Replay speed">${[1, 2, 4, 100].map((v) => `<option value="${v}"${v === state.demo.speed ? ' selected' : ''}>${v === 100 ? 'skip to the end' : v === 1 ? 'at 1x' : `at ${v}x`}</option>`).join('')}</select></label>
        <button type="button" class="linkbtn" id="demoStop" title="Stop the replay; then ask your own follow-up questions">Stop</button></div>`;
    msgs.appendChild(head);
    $('#demoSpeed', head).onchange = (e) => { if (!state.demo) return; state.demo.speed = +e.target.value; store.set('yf_demo_speed', e.target.value); };
    $('#demoStop', head).onclick = () => { if (state.demo) state.demo.stop = true; };
    let load = { layers: {} };
    try {
      const r = await fetch(`api/demo/${encodeURIComponent(id)}/load`, { method: 'POST', headers: headers() });
      if (r.ok) { load = await r.json(); state.sid = load.sid; store.set('yf_sid', load.sid); }
    } catch { /* replay still works with inline layers */ }
    const sub = (ev) => {
      if (ev.type !== 'layer' || ev.layer.kind !== 'geojson') return ev;
      const nd = load.layers && load.layers[ev.layer.id];
      return { ...ev, layer: nd ? { ...nd } : { ...ev.layer, data: demo.layers[ev.layer.id] } };
    };
    try {
      for (const st of demo.steps) {
        if (state.demo.stop) break;
        const sp = () => state.demo.speed;
        if (st.type === 'upload') {
          $('#attachInfo').hidden = false; $('#attachInfo').innerHTML = `Attached <b>${esc(st.name)}</b> (${esc(st.words)} words).`;
          demoNote(`${demo.who.split(' (')[0]} attaches a proposal (${st.words} words). Y-finder reads it with the next message.`); await wait(2200 / sp());
        } else if (st.type === 'studies') {
          for (const ev of st.events || []) handleStudies(ev);
          switchTab('studies');
        } else if (st.type === 'refine') {
          switchTab('chat'); demoNote(st.note || 'Start with a rough idea and compare questions the catalog can support.');
          const request = {question: st.question, direction: st.direction, draft: st.draft};
          const card = refineCard(request); const t = {r: request, ev: []}; state.conv.turns.push(t);
          for (const ev of st.events) { if (state.demo.stop) break; await pace(ev); convRecord(t, ev); handleRefine(ev, card); }
          refineStatus(card);
          if (Number.isInteger(st.chosen)) { const n = $(`.refine-version[data-i="${st.chosen}"]`, card.el); n?.classList.add('chosen'); n?.scrollIntoView({block:'nearest'}); }
          await wait(2000 / sp());
        } else if (st.type === 'turn') {
          if (st.note) demoNote(st.note);
          switchTab('chat'); userMsg(st.message, st.mode === 'paid' ? 'Paid data search' : undefined); await wait(500 / sp());
          const m = botMsg(); const t = convTurn(st.message);
          if (st.mode === 'paid') { m.mode = t.mode = 'paid'; t.tag = 'Paid data search'; }
          m.turn = state.conv.turns.length - 1;
          for (const ev of st.events) {
            if (state.demo.stop) break; await pace(ev); if (ev.type === 'done') ev.model = 'recorded · ' + (ev.model || '');
            const e2 = sub(ev); convRecord(t, e2); handle(e2, m);
          }
          m.thinking.remove(); $('#attachInfo').hidden = true; await wait(900 / sp());
        } else if (st.type === 'ui') {
          const hold = Math.max(1200, 5600 / sp());
          if (st.action === 'tab') { switchTab(st.tab); demoNote(st.note); await wait(hold); }
          else if (st.action === 'scope_edit') {
            switchTab('frame'); await wait(300); $('#scopeCard').scrollIntoView({ behavior: 'smooth' });
            Object.entries(st.set).forEach(([k, v]) => { const inp = { time_start: '#sc_t0', time_end: '#sc_t1', spatial_resolution_m: '#sc_res', unit_of_analysis: '#sc_unit' }[k]; if (inp && $(inp)) { $(inp).value = v; $(inp).animate([{ background: '#fff4c2' }, { background: '#fff' }], { duration: 1800 }); } });
            demoNote(st.note); await wait(hold / 2);
            const quiet = { graphCard: true, card(html) { const d = document.createElement('div'); d.innerHTML = html; return d; }, chip() {}, addText() {}, seg() { return document.createElement('div'); } };
            const t = convTurn(null);
            for (const ev of st.events) { convRecord(t, ev); handle(ev, quiet); }
            await wait(hold / 2); switchTab('data'); await wait(hold / 2);
          } else if (st.action === 'handbook') { demoNote(st.note); openHandbook(st.ref, st.title); await wait(hold * 1.3); $('#dlg').close(); }
          else if (st.action === 'gis') { demoNote(st.note); setMode(true); await wait(hold * 1.4); setMode(false); }
          else if (st.action === 'map') { demoNote(st.note); document.body.classList.add('collapsed'); requestAnimationFrame(mapResized); await wait(hold); document.body.classList.remove('collapsed'); requestAnimationFrame(mapResized); }
          else if (st.action === 'watch') { demoNote(st.note); watchDialog(); await wait(hold); $('#dlg').close(); }
        }
      }
    } finally {
      const end = document.createElement('div'); end.className = 'demo-end';
      end.textContent = state.demo.stop ? 'Demo stopped. Keep asking from here.' : state.demo.example
        ? 'Finished example. See Data for each dataset\'s fit and limits, or ask your own question.' : 'Demo done. Ask a follow-up; it continues live.';
      if (state.demo.example && !state.demo.stop) head.after(end); else msgs.appendChild(end); // the example is read from the top
      scrollChat();
      const ctl = head.querySelector('.demo-ctl');  // the speed buttons only work while it plays
      if (ctl) {
        ctl.innerHTML = '<button type="button" class="linkbtn" title="Play the recording again from the start">Replay this demo</button>';
        ctl.querySelector('button').onclick = () => playDemo(id);
      }
      state.demo = null; state.busy = false; $('#btnSend').disabled = false; refineControls(); convSave();
      if (!state.demo && state.picks && state.picks.length) watchPreviews(true);
    }
  }
  Object.assign(ns, { loadDemos, openTour, playDemo });
})();
