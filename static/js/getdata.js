/* Y-finder front end: "Get these data", the next step after an answer. One list of the recommended datasets in the
   order a person can get them, with the study area and years that download pages ask for. Nothing here calls the model.
   Shares names through window.YFApp (see js/core.js). */
(() => {
  'use strict';
  const ns = window.YFApp;
  const { $, $$, esc, safeUrl, state, toast } = ns;
  const later = (name) => (...args) => ns[name](...args); // a function of a script that loads after this one
  const openHandbook = later('openHandbook');

  const ROUTES = [
    ['open', 'Open data'],
    ['request', 'Register or ask first'],
    ['yale', 'Sign in with Yale'],
    ['paid', 'Paid'],
    ['unknown', 'Check how to get access'],
  ];
  const ROLE = { core: 0, supporting: 1, alternative: 2 };

  // what a download page asks for: the box around the study area and the years
  function studyBox(s) {
    const b = s && s.bbox; const out = [];
    if (Array.isArray(b) && b.length === 4 && b.every((v) => Number.isFinite(+v))) {
      const r = (v) => (+v).toFixed(3).replace(/\.?0+$/, '');
      out.push(['Area', `west ${r(b[0])}, south ${r(b[1])}, east ${r(b[2])}, north ${r(b[3])}`]);
    }
    const t0 = String((s || {}).time_start || ''), t1 = String((s || {}).time_end || '');
    if (t0) out.push(['Dates', t1 && t1 !== t0 ? `${t0} to ${t1}` : t0]);
    return out;
  }
  // the first list: what the study needs and the data can give. Alternatives and poor fits wait below it.
  function split(ps) {
    const sorted = ps.slice().sort((a, b) => (ROLE[a.role] ?? 1) - (ROLE[b.role] ?? 1));
    const first = sorted.filter((p) => p.role !== 'alternative' && (p.fit || {}).overall !== 'poor');
    return first.length ? [first, sorted.filter((p) => !first.includes(p))] : [sorted, []];
  }
  const routeOf = (p) => { const l = ((p.fit || {}).access || {}).label; return ROUTES.some(([k]) => k === l) ? l : 'unknown'; };

  function itemHTML(p) {
    const url = safeUrl(p.url); const pv = (state.previews || {})[p.ref] || {};
    const guide = ((state.config || {}).handbook_refs || []).includes(p.ref);
    const how = ((p.fit || {}).access || {}).reason || p.access || '';
    const fit = p.fit || {};
    const lc = (t) => t.charAt(0).toLowerCase() + t.slice(1);
    const worst = ['resolution', 'extent', 'time'].map((k) => fit[k]).find((x) => x && x.label === fit.overall);
    const check = fit.overall === 'likely' && fit.overall_reason ? `Before you use it: ${lc(fit.overall_reason)}`
      : fit.overall === 'partial' && worst ? `Partly fits: ${lc(worst.reason)}`
        : fit.overall === 'poor' && worst ? `Poor fit: ${lc(worst.reason)}` : '';
    return `<li data-ref="${esc(p.ref)}"><div class="get-t"><b>${esc(p.title)}</b><span class="get-how">${esc(how)}</span>${
      check ? `<span class="get-check">${esc(check)}</span>` : ''}</div>
      <div class="get-b">${url ? `<a class="btn primary" href="${esc(url)}" target="_blank" rel="noopener">Open data page</a>` : '<span class="muted small">No link listed</span>'}${
        pv.csv ? `<a class="btn" href="api/session/${encodeURIComponent(state.sid)}/sample/${encodeURIComponent(pv.csv)}" download title="The small sample Y-finder drew, not the full dataset">Sample CSV</a>` : ''}${
        guide ? '<button type="button" class="btn" data-g="hb">Access guide</button>' : ''}</div></li>`;
  }
  function listHTML(ps) {
    return ROUTES.map(([key, name]) => {
      const g = ps.filter((p) => routeOf(p) === key);
      return g.length ? `<h3>${esc(name)}</h3><ul class="get-list">${g.map(itemHTML).join('')}</ul>` : '';
    }).join('');
  }
  function getData() {
    const ps = state.picks || []; if (!ps.length) return;
    const [first, rest] = split(ps); const box = studyBox(state.scope);
    const poor = rest.filter((p) => (p.fit || {}).overall === 'poor').length; const some = (n, one) => `${n} ${one}${n === 1 ? '' : 's'}`;
    const more = [rest.length - poor && some(rest.length - poor, 'alternative'), poor && some(poor, 'poor fit')].filter(Boolean).join(' and ');
    const dlg = $('#dlg'); $('#dlgTitle').textContent = 'Get these data';
    $('#dlgBody').innerHTML = `<div class="get-data">${box.length ? `<div class="get-box"><div><span class="small muted">Your study, for the download pages</span>${
      box.map(([k, v]) => `<div><b>${k}:</b> ${esc(v)}</div>`).join('')}</div><button type="button" class="btn" data-g="copy">Copy</button></div>` : ''}${
      listHTML(first)}${rest.length ? `<details><summary>${more}</summary>${listHTML(rest)}</details>` : ''}</div>`;
    const copy = $('[data-g=copy]', dlg);
    if (copy) copy.onclick = () => navigator.clipboard.writeText(box.map(([k, v]) => `${k}: ${v}`).join('\n'))
      .then(() => { copy.textContent = 'Copied'; }, () => toast('Select the text and copy it.'));
    $$('[data-g=hb]', dlg).forEach((b) => { b.onclick = () => { const p = ps.find((x) => x.ref === b.closest('li').dataset.ref); openHandbook(p.ref, p.title); }; });
    if (!dlg.open) dlg.showModal();
    $('#dlgBody').scrollTop = 0;
  }
  Object.assign(ns, { getData });
})();
