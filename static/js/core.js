/* Y-finder front end, first script: shared helpers and state (DOM shortcuts, storage, fit labels, visit counts).
   The front end is classic scripts without a build step, loaded in this order by index.html: projects.js,
   js/core.js, js/map.js, js/graph.js, js/insights.js, js/history.js, js/share.js, js/welcome.js and app.js.
   They share names through window.YFApp: each script takes what earlier ones export, reaches functions of later
   ones through small wrappers (called only after the page has loaded), and exports what the others use. */
(() => {
  'use strict';
  const ns = window.YFApp = {};

  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  // a missing link is no link (new URL(undefined) would make it the relative page 'undefined')
  const safeUrl = (u) => { if (!u) return ''; try { const x = new URL(u, location.href); return /^https?:$/.test(x.protocol) ? x.href : ''; } catch { return ''; } };
  const store = { get(k) { try { return sessionStorage.getItem(k); } catch { return null; } }, set(k, v) { try { sessionStorage.setItem(k, v); } catch { /* private mode */ } } };
  // localStorage keeps conversations across visits (this browser only)
  const local = { get(k) { try { return localStorage.getItem(k); } catch { return null; } }, set(k, v) { try { localStorage.setItem(k, v); return true; } catch { return false; } } };

  const PALETTE = ['#2563eb', '#db2777', '#059669', '#7c3aed', '#ea580c', '#0891b2', '#65a30d', '#be123c'];
  // Short starters; the demo cases cover the longer stories.
  const EXAMPLES = [
    ['Tree canopy and heat', 'How has tree canopy changed in New Haven neighborhoods since 2012, and is canopy loss linked to summer heat?'],
    ['Polling place access', 'How long do people travel to their polling places in Connecticut, and does it differ by income?'],
    ['Rooftop solar', 'Which Yale campus buildings in New Haven have the best rooftop solar potential?'],
    ['Permits and income', 'How did new housing permits change in Connecticut towns after the 2021 zoning reform, and do they track median household income?'],
  ];

  const state = {
    sid: store.get('yf_sid') || '', model: '', busy: false, code: store.get('yf_code') || '',
    layers: new Map(), removed: new Map(), colorIdx: 0, mapReady: false, pending: [],
    graph: null, scope: null, picks: [], methods: [], nextSteps: [], cy: null, config: null,
    gisMode: false, gisFull: true, catKind: 'any', catAccess: 'any', conv: null, restoring: null,
  };

  // ------------------------------------------------------------------ helpers
  // estimated cost of a turn at the model's list prices (api/config gives US dollars per million tokens)
  function turnCost(usage, model) {
    // the page inlines the prices (window.YF_PRICES), so turns restored before api/config answers still get a cost
    const p = ((state.config || {}).prices || window.YF_PRICES || {})[String(model || '').replace(/^recorded\s*·\s*/, '')]; if (!p || !usage) return null;
    const cached = usage.cached || 0; const fresh = Math.max(0, (usage.input || 0) - cached);
    return (fresh * p.input + cached * p.cached + (usage.output || 0) * p.output) / 1e6;
  }
  const fmtCost = (c) => c == null ? '' : c < 0.01 ? 'under 1¢' : c < 1 ? `${Math.round(c * 100)}¢` : `$${c.toFixed(2)}`;
  function toast(msg, ms = 3200) {
    const t = $('#toast'); t.textContent = msg; t.hidden = false;
    clearTimeout(toast._t); toast._t = setTimeout(() => { t.hidden = true; }, ms);
  }
  function headers(json = true) {
    const h = {}; if (json) h['Content-Type'] = 'application/json'; if (state.code) h['X-Access-Code'] = state.code; return h;
  }
  async function getJSON(url) { const r = await fetch(url, { headers: headers(false) }); const j = await r.json().catch(() => ({})); if (!r.ok) throw Object.assign(new Error(j.error || r.statusText), { status: r.status, body: j }); return j; }
  // Visit counts: the server adds 1 to a daily total per step (POST api/event). Only the step's name is sent: no text,
  // no links, no identifiers. Each step is sent at most once per page load, and nothing is sent from browsers that ask
  // not to be tracked (Do Not Track, Global Privacy Control) or from robots and automated browsers.
  const COUNTED = new Set();
  const NO_COUNT = !!navigator.webdriver || /bot|crawl|spider|slurp|headless|lighthouse|preview/i.test(navigator.userAgent || '')
    || navigator.doNotTrack === '1' || window.doNotTrack === '1' || navigator.globalPrivacyControl === true;
  function countStep(name) {
    if (NO_COUNT || COUNTED.has(name)) return;
    COUNTED.add(name);
    try {
      const body = JSON.stringify({ e: name });
      if (!(navigator.sendBeacon && navigator.sendBeacon('api/event', body))) fetch('api/event', { method: 'POST', body, keepalive: true }).catch(() => {});
    } catch { /* counting never gets in the way */ }
  }
  function md(text) {
    const html = DOMPurify.sanitize(marked.parse(text || '', { breaks: false, gfm: true }));
    const d = document.createElement('div'); d.innerHTML = html;
    $$('a', d).forEach((a) => { const u = safeUrl(a.getAttribute('href')); if (u) a.href = u; else a.removeAttribute('href'); a.target = '_blank'; a.rel = 'noopener'; });
    if (state.projectOpen) $$('img,video,audio,iframe', d).forEach(e => e.remove());
    return d.innerHTML;
  }
  // "Fits, needs a check" (overall "likely"): everything that could be checked fits, but the metadata leave out
  // something the study asks for; overall_reason says what to check and how. Badges use the short form.
  const fitLabel = { good: 'Fits', likely: 'Fits, needs a check', partial: 'Partly fits', poor: 'Poor fit', unknown: 'Not checked' };
  const fitShort = { ...fitLabel, likely: 'Needs a check' };
  const FIT_TIP = { good: 'Fits your scope on everything the study asks for', likely: 'Fits on what the metadata state, but they leave out something your study asks for: check it' };
  const FIT_MEANS = '"Fits, needs a check" means what the metadata state fits, but they leave out something your study asks for (dates, area or detail); the note under the dataset says what to check and how.';
  // the reason behind a dimension's label, and the frequency hint the time check may add
  const dimText = (x) => [x?.reason, x?.hint].filter(Boolean).join(' ');
  // Small links of a paid, licensed or restricted card: its pricing, terms and sample pages and the day it was checked.
  // Cards never carry a price, only these links.
  const licLinks = (c) => {
    const one = (k, label) => { const u = safeUrl(c[k]); return u ? `<a href="${esc(u)}" target="_blank" rel="noopener noreferrer">${label}</a>` : ''; };
    const links = [one('pricing_url', 'Pricing'), one('license_url', 'Terms'), one('sample_url', 'Sample')].filter(Boolean);
    const day = /^\d{4}-\d{2}-\d{2}$/.test(c.checked_on || '') ? `checked ${esc(c.checked_on)}` : '';
    return links.length || day ? `<div class="lic-links small muted">${[...links, day].filter(Boolean).join(' &middot; ')}</div>` : '';
  };
  const srcName = (s) => (s === 'YCGS curated' ? 'Curated' : s); // the old name, still in recorded demos
  const accessLabel = { open: 'Open', yale: 'Yale access', request: 'Registration', paid: 'Paid', unknown: 'Check access' };
  function badge(kind, label, title) { return `<span class="badge ${esc(kind)}" title="${esc(title || '')}">${esc(label)}</span>`; }
  function fitBadges(f) {
    if (!f) return '';
    const part = (k, name) => f[k] ? badge(f[k].label, `${name}: ${f[k].label === 'good' ? 'yes' : f[k].label}`, dimText(f[k])) : '';
    return badge(f.overall, fitShort[f.overall] || f.overall, f.overall_reason || FIT_TIP[f.overall] || 'Overall fit to your scope') + part('extent', 'Area') + part('time', 'Time') +
      part('resolution', 'Detail') + (f.access ? badge(f.access.label, accessLabel[f.access.label] || f.access.label, f.access.reason) : '');
  }

  const msgs = $('#msgs');
  Object.assign(ns, { $, $$, EXAMPLES, FIT_MEANS, NO_COUNT, PALETTE, accessLabel, badge, countStep, dimText, esc, fitBadges,
    fitLabel, fitShort, fmtCost, getJSON, headers, licLinks, local, md, msgs, safeUrl, srcName, state, store, toast, turnCost });
})();
