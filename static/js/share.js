/* Y-finder front end: portable projects and share links: export, import, share copies and their updates and
   deletion. Shares names through window.YFApp (see js/core.js). */
(() => {
  'use strict';
  const ns = window.YFApp;
  const { $, $$, addLayer, convSave, countStep, ensureSession, fit, getJSON, headers, histLoad, histWrite, local,
    msgs, openConv, renderHist, safeUrl, state, toast, turnCost, watchPreviews } = ns;
  const later = (name) => (...args) => ns[name](...args); // a function of a script that loads after this one
  const step = later('step');

  // ------------------------------------------------------------------ portable projects and small share copies
  function projectSnapshot() {
    if (!state.conv?.turns.length) throw new Error('Start a conversation first.');
    convSave();
    const c = JSON.parse(JSON.stringify(state.conv));
    // Capture edits and the most recent analysis even if they arrived outside a chat turn.
    c.turns.push({q: null, ev: [state.graph && {type: 'graph', graph: state.graph}, state.scope && {type: 'scope', scope: state.scope},
      {type: 'recommendations', picks: state.picks, methods: state.methods, next_steps: state.nextSteps}].filter(Boolean)});
    const x = YFProject.currentExplore(state.explore || c.explore, state.scope, state.graph); // stale findings stay out
    if (x) c.explore = x; else delete c.explore;
    c.studies = state.studies || [];
    c.had_uploads = !!(c.had_uploads || state.hadUploads || c.turns.some(t => t.ev.some(e => e.type === 'layer' && /upload|attach/i.test(e.layer?.source || ''))));
    c.turns.forEach(t => t.ev.forEach(e => { if (e.type === 'done' && e.cost_usd == null) e.cost_usd = turnCost(e.usage, e.model); }));
    return YFProject.validate({format: 'yfinder-project', version: 1, saved_at: new Date().toISOString(), app_version: window.YF_VERSION || '', conversation: c});
  }
  function projectDownload(content, suffix, type = 'application/json') {
    const blob = new Blob([typeof content === 'string' ? content : JSON.stringify(content, null, 2)], {type});
    const href = URL.createObjectURL(blob), a = document.createElement('a');
    a.href = href; a.download = YFProject.slug(state.conv?.title) + suffix; a.click();
    setTimeout(() => URL.revokeObjectURL(href), 30000);
  }
  function ownLinks() { try { return JSON.parse(local.get('yf_share_links_v1') || '{}'); } catch { return {}; } }
  function rememberLink(value, owner = state.conv?.id) {
    const links = ownLinks(); if (value) links[owner] = value; else delete links[owner];
    if (!local.set('yf_share_links_v1', JSON.stringify(links))) toast('The link could not be remembered in this browser.');
  }
  function projectMenu(open) {
    const menu = $('#projectMenu'); menu.hidden = !open; $('#btnProject').setAttribute('aria-expanded', String(open));
    if (!open) return;
    const own = ownLinks()[state.conv?.id], ready = !!state.conv?.turns.length && !state.busy && !state.restoring;
    const reasons = {share: ready ? '' : 'Start a conversation or wait for it to finish.', save: ready ? '' : 'Start a conversation or wait for it to finish.',
      csv: state.picks.length ? '' : 'No picked datasets yet.', ris: state.studies?.length ? '' : 'Find similar studies first.',
      notebook: state.picks.some(p => ['core', 'supporting'].includes(p.role)) ? '' : 'No core or supporting datasets yet.', graph: state.graph ? '' : 'No influence graph yet.', open: state.busy ? 'Wait for the current answer to finish.' : ''};
    $$('[data-project]', menu).forEach(b => { b.disabled = !!reasons[b.dataset.project]; b.title = reasons[b.dataset.project] || ''; });
    $('[data-project=delete]', menu).hidden = !own;
    $('#projectExpiry').hidden = !own;
    $('#projectExpiry').textContent = own ? `Expires ${new Date(own.expires).toLocaleDateString()}` : '';
  }
  function projectScopeBox() {
    // Built here from the saved scope's numbers, not from any layer record in the project.
    const b = state.scope?.bbox;
    if (!Array.isArray(b) || b.length !== 4 || !b.every(Number.isFinite) || b[0] >= b[2] || b[1] >= b[3]) return;
    addLayer({id: 'project-scope', title: 'Study area box', kind: 'geojson', source: 'Y-finder scope', style: 'scope', bbox: b, n: 1,
      data: {type: 'FeatureCollection', features: [{type: 'Feature', properties: {name: 'Study area'},
        geometry: {type: 'Polygon', coordinates: [[[b[0], b[1]], [b[2], b[1]], [b[2], b[3]], [b[0], b[3]], [b[0], b[1]]]]}}]}});
    fit(b);
  }
  function projectNotices() {
    // The chat gets the same quiet line at the top, so a project opened in the Chat tab explains its empty map.
    if (state.projectOpen && !$('#projectPreviewChat')) msgs.insertAdjacentHTML('afterbegin', '<div id="projectPreviewChat" class="muted small project-preview project-chat-note"></div>');
    for (const selector of ['#projectPreviewChat', '#projectPreviewData', '#projectPreviewLayers']) {
      const box = $(selector); if (!box) continue;
      box.hidden = !state.projectOpen;
      const from = selector === '#projectPreviewChat' ? (state.conv?.opened_from === 'link' ? 'Opened from a shared link; this is your own copy. ' : 'Opened from a saved project. ') : '';
      box.innerHTML = state.projectOpen ? from + 'Map layers are not saved with a project; they load again from their sources. <button type="button" class="btn ghost project-load" data-redraw>Load map layers</button>' : '';
      if (state.projectOpen && state.conv?.had_uploads) box.appendChild(Object.assign(document.createElement('div'), {textContent: 'Uploaded files are not saved; attach them again to use them.'}));
      if (state.projectOpen && selector === '#projectPreviewLayers') {
        const names = [...new Set(state.conv.turns.flatMap(t => t.ev).filter(e => e.type === 'layer').map(e => e.layer?.title).filter(Boolean))];
        if (names.length) box.appendChild(Object.assign(document.createElement('div'), {textContent: 'Saved layer names: ' + names.join('; ')}));
      }
      const b = $('[data-redraw]', box);
      if (b) b.onclick = async () => {
        b.disabled = true;
        try {
          if (state.restoring) await state.restoring;
          if (!state.sid) await ensureSession(state.conv);
          if (!state.sid) throw new Error('Could not restore this conversation. Try again.');
          state.previewsPaused = false; watchPreviews(true);
        } catch (err) { toast(err.message); }
        finally { b.disabled = false; }
      };
    }
  }
  async function importProject(raw, from = 'file') {
    if (state.busy) throw new Error('Wait for the current answer to finish.');
    const p = YFProject.validate(raw), now = Date.now();
    const c = {...p.conversation, id: 'c' + crypto.randomUUID(), created: now, updated: now, portable: true, opened_from: from === 'link' ? 'link' : 'file'};
    if (!histWrite([...histLoad(), c])) throw new Error('Could not save this project in browser history. Free some browser storage and try again.');
    renderHist(); await openConv(c.id);
    if (state.restoring) await state.restoring;
    return c;
  }
  function shareConsent() {
    return new Promise(resolve => {
      const dlg = $('#dlg'); $('#dlgTitle').textContent = 'Share this conversation?';
      $('#dlgBody').innerHTML = `<p>Anyone with the link can open a copy of this conversation: the questions, the datasets found and the studies. No data files are stored. The copy is kept for ${state.config?.share_days || 90} days; you can delete it at any time.</p><div class="actions"><button type="button" class="btn primary" id="shareConfirm">Copy link</button><button type="button" class="btn ghost" id="shareCancel">Cancel</button></div>`;
      let agreed = false;
      dlg.addEventListener('close', () => resolve(agreed), {once: true});
      $('#shareConfirm').onclick = () => { agreed = true; dlg.close(); };
      $('#shareCancel').onclick = () => dlg.close(); dlg.showModal();
    });
  }
  function shareAsk() {
    // The conversation changed after it was shared. The server copy changes only after "Update and copy".
    return new Promise(resolve => {
      const dlg = $('#dlg'); $('#dlgTitle').textContent = 'Update the shared copy with your new messages?';
      $('#dlgBody').innerHTML = `<p>This conversation changed after you shared it. The link opens the earlier version until you update it.</p><div class="actions"><button type="button" class="btn primary" id="shareUpdate">Update and copy</button><button type="button" class="btn" id="shareOld">Copy the earlier version</button><button type="button" class="btn ghost" id="shareCancel">Cancel</button></div>`;
      let choice = null;
      dlg.addEventListener('close', () => resolve(choice), {once: true});
      $('#shareUpdate').onclick = () => { choice = 'update'; dlg.close(); };
      $('#shareOld').onclick = () => { choice = 'old'; dlg.close(); };
      $('#shareCancel').onclick = () => dlg.close(); dlg.showModal();
    });
  }
  async function copyLink(link, note) {
    try { await navigator.clipboard.writeText(link); toast(note); }
    catch { $('#dlgTitle').textContent = 'Your conversation link'; $('#dlgBody').innerHTML = ''; $('#dlgBody').appendChild(Object.assign(document.createElement('a'), {href: safeUrl(link), textContent: link})); $('#dlg').showModal(); }
  }
  async function copyProjectLink() {
    const owner = state.conv.id, own = ownLinks()[owner];
    const snap = projectSnapshot(), print = YFProject.fingerprint(snap);
    let step = YFProject.shareStep(own, print);
    if (step === 'new' && !await shareConsent()) return;
    if (step === 'ask') { const choice = await shareAsk(); if (!choice) return; if (choice === 'old') step = 'copy'; }
    if (state.conv?.id !== owner) return;
    if (step === 'copy') return copyLink(new URL(own.url || '?p=' + own.id, location.href).href, 'Link copied.');
    const update = step === 'ask';
    const r = await fetch(update ? `api/share/${encodeURIComponent(own.id)}` : 'api/share', {
      method: update ? 'PUT' : 'POST', headers: {...headers(), ...(update ? {'X-Delete-Token': own.token} : {})}, body: JSON.stringify(snap)});
    const j = await r.json();
    if (!r.ok) { if (r.status === 404) rememberLink(null, owner); throw new Error(r.status === 404 ? 'The shared copy is gone or has expired. Choose Copy link again to share a new one.' : j.error || 'Could not share this conversation.'); }
    const link = new URL(j.url || '?p=' + j.id, location.href).href;
    rememberLink({id: j.id, token: j.delete_token, expires: j.expires, print, url: j.url || ''}, owner);
    if (!update) countStep('share_created');
    await copyLink(link, update ? 'Link copied and updated.' : 'Link copied.');
  }
  // Deleting a conversation also deletes its shared copies on the server, with the token this browser kept.
  // A copy that could not be deleted keeps its token, marked pending, so the person can try again.
  async function deleteShares(owners) {
    const links = ownLinks(), todo = YFProject.linksFor(links, owners); if (!todo.length) return true;
    let failed = 0;
    for (const l of todo) {
      let gone = !(Date.parse(l.expires) > Date.now());
      if (!gone) try {
        const r = await fetch(`api/share/${encodeURIComponent(l.id)}`, {method: 'DELETE', headers: {...headers(), 'X-Delete-Token': l.token || ''}});
        gone = r.ok || r.status === 404;
      } catch { gone = false; }
      if (gone) delete links[l.owner]; else { links[l.owner] = {...links[l.owner], pending: true}; failed++; }
    }
    local.set('yf_share_links_v1', JSON.stringify(links)); renderHistShares();
    if (failed) toast(`The shared link could not be deleted now. It is kept in this browser: use Try again in the conversation list.`);
    return !failed;
  }
  function renderHistShares() {
    const box = $('#histShares'); if (!box) return;
    const live = new Set(histLoad().map(c => c.id));
    const left = YFProject.linksFor(ownLinks(), null).filter(l => !live.has(l.owner));
    box.hidden = !left.length;
    box.innerHTML = left.length ? `${left.length} shared link${left.length === 1 ? '' : 's'} of deleted conversations could not be deleted yet. <button type="button" class="linkbtn" id="histSharesRetry">Try again</button>` : '';
    if (left.length) $('#histSharesRetry').onclick = async () => { if (await deleteShares(left.map(l => l.owner))) toast('Shared links deleted.'); };
  }
  async function loadProjectLink(id) {
    try { await importProject(await getJSON('api/share/' + encodeURIComponent(id)), 'link'); state.pendingProjectLink = null; }
    catch (err) {
      if (err.status === 401) { state.pendingProjectLink = id; return; }
      $('#welcome').hidden = true; msgs.textContent = err.status === 404 ? 'This link is gone or has expired.' : err.message;
    }
  }
  $('#btnProject').onclick = () => projectMenu($('#projectMenu').hidden);
  $('#btnProject').onkeydown = e => { if (e.key === 'ArrowDown') { e.preventDefault(); projectMenu(true); $('#projectMenu button:not(:disabled)').focus(); } };
  document.addEventListener('pointerdown', e => { if (!e.target.closest('.project-controls')) projectMenu(false); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && !$('#projectMenu').hidden) { projectMenu(false); $('#btnProject').focus(); } });
  $('#projectMenu').onkeydown = e => {
    const buttons = $$('button:not(:disabled)', $('#projectMenu')).filter(b => !b.hidden);
    const index = buttons.indexOf(document.activeElement);
    if (['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(e.key)) {
      e.preventDefault(); const next = e.key === 'Home' ? 0 : e.key === 'End' ? buttons.length - 1 : (index + (e.key === 'ArrowDown' ? 1 : -1) + buttons.length) % buttons.length;
      buttons[next]?.focus();
    }
    if (e.key === 'Tab') projectMenu(false);
  };
  $('#projectFile').onchange = async e => {
    const file = e.target.files[0];
    try { if (file) { if (file.size > YFProject.MAX) throw new Error('This project is too large. The file limit is 2 MB.'); await importProject(JSON.parse(await file.text())); toast('Project opened.'); } }
    catch (err) { toast(err.message); }
    e.target.value = '';
  };
  $('#histOpenProject').onclick = () => $('#projectFile').click();
  $('#projectMenu').onclick = async e => {
    const action = e.target.closest('[data-project]')?.dataset.project; if (!action) return;
    projectMenu(false);
    try {
      if (action === 'open') $('#projectFile').click();
      if (action === 'save') projectDownload(projectSnapshot(), '.yfinder.json');
      if (action === 'csv') projectDownload(YFProject.csv(state.picks), '-datasets.csv', 'text/csv;charset=utf-8');
      if (action === 'ris') projectDownload(YFProject.ris(state.studies.at(-1)), '-studies.ris', 'application/x-research-info-systems');
      if (action === 'share') await copyProjectLink();
      if (action === 'delete') {
        const owner = state.conv.id, own = ownLinks()[owner];
        if (!own) return;
        const r = await fetch(`api/share/${encodeURIComponent(own.id)}`, {method: 'DELETE', headers: {...headers(), 'X-Delete-Token': own.token}});
        if (!r.ok && r.status !== 404) throw new Error((await r.json()).error);
        rememberLink(null, owner); toast('Link deleted.');
      }
      if (action === 'notebook') {
        const r = await fetch('api/project/notebook', {method: 'POST', headers: headers(), body: JSON.stringify(projectSnapshot())});
        const nb = await r.json(); if (!r.ok) throw new Error(nb.error); projectDownload(nb, '.ipynb');
      }
      if (action === 'graph') {
        if (state.restoring) await state.restoring;
        if (!state.sid) await ensureSession(state.conv);
        const r = await fetch(`api/session/${encodeURIComponent(state.sid)}/graph.graphml`, {headers: headers(false)});
        if (!r.ok) throw new Error('Could not export the graph.'); projectDownload(await r.text(), '.graphml', 'application/xml');
      }
    } catch (err) { toast(err.message); }
  };
  Object.assign(ns, { copyProjectLink, deleteShares, importProject, loadProjectLink, ownLinks, projectNotices,
    projectScopeBox, projectSnapshot, renderHistShares });
})();
