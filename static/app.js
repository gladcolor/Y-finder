/* Y-finder front end: map, chat (server-sent events), frame graph, data cards, catalog, GeoLibre hand-off. */
(() => {
  'use strict';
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
  // "Likely fits": everything that could be checked fits, but the metadata leave out something the study asks for.
  const fitLabel = { good: 'Fits', likely: 'Likely fits', partial: 'Partly fits', poor: 'Poor fit', unknown: 'Not checked' };
  const FIT_TIP = { good: 'Fits your scope on everything the study asks for', likely: 'Fits on what the metadata say; confirm what they leave out' };
  const srcName = (s) => (s === 'YCGS curated' ? 'Curated' : s); // the old name, still in recorded demos
  const accessLabel = { open: 'Open', yale: 'Yale access', request: 'Registration', paid: 'Paid', unknown: 'Check access' };
  function badge(kind, label, title) { return `<span class="badge ${esc(kind)}" title="${esc(title || '')}">${esc(label)}</span>`; }
  function fitBadges(f) {
    if (!f) return '';
    const part = (k, name) => f[k] ? badge(f[k].label, `${name}: ${f[k].label === 'good' ? 'yes' : f[k].label}`, f[k].reason) : '';
    return badge(f.overall, fitLabel[f.overall] || f.overall, f.overall_reason || FIT_TIP[f.overall] || 'Overall fit to your scope') + part('extent', 'Area') + part('time', 'Time') +
      part('resolution', 'Detail') + (f.access ? badge(f.access.label, accessLabel[f.access.label] || f.access.label, f.access.reason) : '');
  }
  function padding() {
    const mobile = innerWidth <= 720; const collapsed = document.body.classList.contains('collapsed');
    // desktop: the map container already starts right of the panel (app.css), so only a margin is needed
    // phones: the sheet's real height; a full sheet counts as half, so the view is right when it shrinks
    return mobile ? { top: 70, left: 30, right: 30, bottom: (collapsed ? $('#panel').getBoundingClientRect().height : innerHeight * 0.62) + 20 }
      : { top: 80, right: 50, bottom: 50, left: 50 };
  }
  function fit(bbox) {
    if (!bbox || bbox.length !== 4) return;
    if (!state.mapReady) { state.pendingFit = bbox; return; } // a replay right after the page opens: zoom once the map loads
    try { map.fitBounds([[bbox[0], bbox[1]], [bbox[2], bbox[3]]], { padding: padding(), maxZoom: 16, duration: 900 }); } catch { /* invalid bounds */ }
  }

  // Past images in Google Earth: a link to Google Earth on the web at an area, where Historical imagery and
  // Timelapse (top left there) step through the years. Only a link; nothing from Google loads in Y-finder.
  const EARTH_TIP = 'Opens Google Earth on the web at this area. Click Historical imagery or Timelapse at the top left to compare images from past years.';
  function earthKm(b) {  // width and height of a bbox in km
    const lat = (b[1] + b[3]) / 2;
    return [Math.abs(b[2] - b[0]) * 111.32 * Math.cos(lat * Math.PI / 180), Math.abs(b[3] - b[1]) * 110.57];
  }
  function earthUrl(b) {
    if (!b || b.length !== 4 || !b.every(Number.isFinite)) return '';
    const [w, h] = earthKm(b);
    // camera distance that shows the whole area with Google Earth's 35 degree view (0.63 of the distance is in view)
    const d = Math.round(Math.min(Math.max(Math.max(h, w * 0.6) * 1000 / 0.63 * 1.1, 1500), 2e7));
    return `https://earth.google.com/web/@${((b[1] + b[3]) / 2).toFixed(5)},${((b[0] + b[2]) / 2).toFixed(5)},0a,${d}d,35y,0h,0t,0r`;
  }
  function earthViewUrl() {
    if (!state.mapReady) return 'https://earth.google.com/web/';
    const v = map.getBounds(); return earthUrl([v.getWest(), v.getSouth(), v.getEast(), v.getNorth()]) || 'https://earth.google.com/web/';
  }
  // Under an answer: only when the question is about visible change on the ground over two or more years,
  // the area is a city or region (not a continent), the years reach the satellite era, and only once per area.
  const CHANGE_WORDS = /\b(chang|grow|expan|develop|sprawl|built|build|construct|urbani[sz]|land[ -]?(use|cover)|deforest|forest loss|shorelin|coastlin|erosion|glacier|retreat|flood|fire|burn|mining|mine[sd]?\b|dam\b|reservoir|transform|rebuil|damage|destroy|redevelop|demoli|reclaim|regenerat|olympic)/i;
  function earthNote(m) {
    const s = state.scope; if (!s || !s.bbox) return;
    const y0 = parseInt(String(s.time_start || ''), 10), y1 = parseInt(String(s.time_end || ''), 10);
    const [w, h] = earthKm(s.bbox);
    const q = [m.graphQuestion || state.graph?.question || '', m.userText || ''].join(' ');
    if (!(y1 - y0 >= 2 && y1 >= 1985 && Math.max(w, h) <= 1500 && CHANGE_WORDS.test(q))) return;
    const key = `${s.extent_name}|${s.bbox.map((x) => Number(x).toFixed(2)).join(',')}`;
    state.earthShown = state.earthShown || new Set(); if (state.earthShown.has(key)) return; state.earthShown.add(key);
    const place = (s.extent_name || 'the study area').split(',')[0];
    m.seg('earth-note').innerHTML = `<a href="${esc(earthUrl(s.bbox))}" target="_blank" rel="noopener" title="${esc(EARTH_TIP)}">Compare past images of ${esc(place)} in Google Earth</a> <span class="muted">(click Historical imagery or Timelapse at the top left)</span>`;
  }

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

  // ------------------------------------------------------------------ map
  const OSM_CREDIT = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';
  const esriTiles = (service) => [`https://server.arcgisonline.com/ArcGIS/rest/services/${service}/MapServer/tile/{z}/{y}/{x}`];
  const BASE_SOURCES = {
    'esri-imagery': { tiles: esriTiles('World_Imagery'), maxzoom: 19,
      attribution: 'Source: Esri, Vantor, Earthstar Geographics, and the GIS User Community' },
    'esri-roads': { tiles: esriTiles('Reference/World_Transportation'), maxzoom: 23,
      attribution: `Esri, HERE, Garmin, ${OSM_CREDIT}` },
    'esri-places': { tiles: esriTiles('Reference/World_Boundaries_and_Places'), maxzoom: 23,
      attribution: `Esri, HERE, Garmin, ${OSM_CREDIT}, and the GIS user community` },
    // CARTO's Voyager and Dark Matter now need a key (their tiles come back watermarked), so Colour and Dark are Esri's
    'esri-streets': { tiles: esriTiles('World_Street_Map'), maxzoom: 23,
      attribution: `Sources: Esri, HERE, Garmin, USGS, Intermap, INCREMENT P, NRCan, Esri Japan, METI, Esri China (Hong Kong), Esri Korea, Esri (Thailand), NGCC, ${OSM_CREDIT}, and the GIS User Community` },
    'esri-topo': { tiles: esriTiles('World_Topo_Map'), maxzoom: 23,
      attribution: `Sources: Esri, HERE, Garmin, Intermap, increment P Corp., GEBCO, USGS, FAO, NPS, NRCAN, GeoBase, IGN, Kadaster NL, Ordnance Survey, Esri Japan, METI, Esri China (Hong Kong), ${OSM_CREDIT}, and the GIS User Community` },
    'esri-dark': { tiles: esriTiles('Canvas/World_Dark_Gray_Base'), maxzoom: 16,
      attribution: `Esri, HERE, Garmin, ${OSM_CREDIT}, and the GIS user community` },
    'esri-dark-labels': { tiles: esriTiles('Canvas/World_Dark_Gray_Reference'), maxzoom: 16,
      attribution: `Esri, HERE, Garmin, ${OSM_CREDIT}, and the GIS user community` },
  };
  const BASEMAPS = {
    streets: [], satellite: ['esri-imagery'], hybrid: ['hybrid-imagery', 'esri-roads', 'esri-places'],
    colour: ['esri-streets'], topographic: ['esri-topo'], dark: ['esri-dark', 'esri-dark-labels'],
  };
  // Queue COG requests in this browser, matching the server's two render slots.
  // Panning aborts queued requests before they consume server work.
  const cogQueues = [Promise.resolve(), Promise.resolve()]; let cogNext = 0;
  maplibregl.addProtocol('yf-cog', (params, controller) => {
    const slot = cogNext++ % 2;
    const work = cogQueues[slot].catch(() => {}).then(async () => {
      if (controller.signal.aborted) throw new DOMException('Aborted', 'AbortError');
      const url = new URL(params.url.slice('yf-cog://'.length));
      if (url.origin !== location.origin) throw new Error('COG tiles must use this server');
      let response;
      for (let attempt = 0; attempt < 3; attempt++) {
        response = await fetch(url.href, { signal: controller.signal });
        if (response.status !== 503 || attempt === 2) break;
        await new Promise(resolve => setTimeout(resolve, 250 * (attempt + 1)));
      }
      if (!response.ok) throw new Error('COG preview: ' + response.status);
      return { data: await response.arrayBuffer() };
    });
    cogQueues[slot] = work.then(() => {}, () => {});
    return work;
  });
  const pmProtocol = window.pmtiles ? new pmtiles.Protocol() : null;
  if (pmProtocol) maplibregl.addProtocol('pmtiles', pmProtocol.tile);
  const map = new maplibregl.Map({
    container: 'map', style: 'https://tiles.openfreemap.org/styles/positron',
    center: [-72.925, 41.31], zoom: 11.6, attributionControl: { compact: true }, hash: false,
  });
  map.addControl(new maplibregl.NavigationControl({ visualizePitch: false }), 'bottom-right');
  map.addControl(new maplibregl.ScaleControl({ unit: 'metric' }), 'bottom-left'); // beside the Layers button; the legend sits bottom right
  // The attribution box grows with every source on the map. When it would reach the scale bar (a narrow map beside a
  // large chat) it folds to its "i" button, MapLibre's compact mode; a click opens it again and it then stays as the user left it.
  function fitAttribution() {
    const a = document.querySelector('.maplibregl-ctrl-attrib'); const sc = document.querySelector('.maplibregl-ctrl-scale');
    if (!a || !sc || a.dataset.user || !a.classList.contains('maplibregl-compact-show')) return;
    if (!a.dataset.bound) { a.dataset.bound = '1'; a.addEventListener('click', () => { a.dataset.user = '1'; }); }
    if (a.getBoundingClientRect().left < sc.getBoundingClientRect().right + 12) { a.classList.remove('maplibregl-compact-show'); a.removeAttribute('open'); }
  }
  // throttled, not debounced: tiles keep arriving, and a timer that restarts on every one would never fire
  let attribTimer = 0; const attribSoon = () => { if (!attribTimer) attribTimer = setTimeout(() => { attribTimer = 0; fitAttribution(); }, 300); };
  map.on('load', attribSoon); map.on('resize', attribSoon); map.on('sourcedata', attribSoon);
  map.on('load', () => {
    map.resize(); // the panel may have changed size while the style loaded
    const original = map.getStyle().layers;
    state.streetLayers = original.map((l) => ({ id: l.id, visibility: l.layout?.visibility || 'visible' }));
    const firstSymbol = (original.find((l) => l.type === 'symbol') || {}).id;
    Object.entries(BASE_SOURCES).forEach(([id, source]) => map.addSource(id, { type: 'raster', tileSize: 256, ...source }));
    // These layers are always below the street style and every application overlay, including late arrivals.
    ['hybrid-imagery', 'esri-roads', 'esri-places', 'esri-streets', 'esri-topo', 'esri-dark', 'esri-dark-labels'].forEach((id) => {
      map.addLayer({ id, type: 'raster', source: id === 'hybrid-imagery' ? 'esri-imagery' : id,
        layout: { visibility: 'none' }, paint: { 'raster-fade-duration': 0 } }, original[0].id);
    });
    // Satellite retains the existing style's labels; Hybrid uses only Esri's reference labels.
    map.addLayer({ id: 'esri-imagery', type: 'raster', source: 'esri-imagery', layout: { visibility: 'none' },
      paint: { 'raster-fade-duration': 0 } }, firstSymbol);
    state.firstSymbol = firstSymbol;
    state.mapReady = true;
    setBase(local.get('yf_basemap'));
    const p = state.pending.splice(0); p.forEach((d) => addLayer(d));
    const later = state.pendingFit; state.pendingFit = null;
    if (later) fit(later); else if (p.length && state.scope && state.scope.bbox) fit(state.scope.bbox);
  });
  map.on('error', (e) => { if (e && e.error && /tiles|style/i.test(String(e.error.message))) console.warn(e.error); });

  function setBase(choice) {
    if (!state.mapReady) return;
    const name = Object.hasOwn(BASEMAPS, choice) ? choice : 'streets';
    const streetStyle = name === 'streets' || name === 'satellite';
    state.streetLayers.forEach((l) => map.setLayoutProperty(l.id, 'visibility', streetStyle ? l.visibility : 'none'));
    const shown = BASEMAPS[name];
    Object.values(BASEMAPS).flat().forEach((id) => map.setLayoutProperty(id, 'visibility', shown.includes(id) ? 'visible' : 'none'));
    $$('.basemap-grid button').forEach((b) => {
      const on = b.dataset.base === name; b.classList.toggle('on', on); b.setAttribute('aria-pressed', String(on));
    });
    $('#btnLayers').classList.toggle('sat', name === 'satellite' || name === 'hybrid');
    state.basemap = name; local.set('yf_basemap', name); attribSoon();
  }
  $$('.basemap-grid button').forEach((b) => { b.onclick = () => setBase(b.dataset.base); });
  map.on('moveend', () => { $('#earthView').href = earthViewUrl(); });
  $('#earthView').onclick = (e) => { e.currentTarget.href = earthViewUrl(); };
  // Phones: a map tool that needs the room the chat sheet takes (Layers, Full GIS) folds the sheet like a map app,
  // and closing the tool unfolds the sheet again if that tool was what folded it.
  function foldFor(tool, on) {
    if (innerWidth > 720) return;
    const body = document.body; const k = 'foldedFor' + tool;
    if (on && !body.classList.contains('collapsed')) { state[k] = true; body.classList.add('collapsed'); }
    else if (!on && state[k]) { state[k] = false; body.classList.remove('collapsed'); }
    else return;
    $('#btnCollapse').setAttribute('aria-expanded', String(!body.classList.contains('collapsed'))); requestAnimationFrame(mapResized);
  }
  function showLayers(open) {
    const p = $('#layerPanel'); if (open === undefined) open = p.hidden; p.hidden = !open;
    foldFor('Layers', open);
  }
  $('#btnLayers').onclick = () => showLayers();

  function firstVectorId() {
    for (const e of state.layers.values()) if (e.d.kind !== 'raster' && e.ids.length) return e.ids[0];
    return state.firstSymbol;
  }
  const IS_POLY = ['in', ['geometry-type'], ['literal', ['Polygon', 'MultiPolygon']]];
  const IS_LINE = ['in', ['geometry-type'], ['literal', ['LineString', 'MultiLineString']]];
  const IS_POINT = ['in', ['geometry-type'], ['literal', ['Point', 'MultiPoint']]];

  // ------------------------------------------------------------------ layer styles
  // Each layer has one style (entry.sty). Map view draws it (paintOf), the legend and the layer glyph show it, the
  // style editor in Layers changes it, and Full GIS gets it as a style file GeoLibre reads (gisStyleUrl,
  // yfinder/gl_style.py), so both views look the same. Classes are GeoLibre's: graduated stops are class lower
  // bounds (a `step`), categorized stops exact values (a `match`), as in GeoLibre's vectorColorExpression.
  //   sty = { color, mode, property, stops, other, label, opacity, edge, width, radius, edgeWidth, lineOpacity, dash,
  //           ramp, classes, method }
  //   opacity: the main mark (area fill, line, point); width: area outline, or line width for line layers;
  //   edge: outline colour, '' for automatic (areas: the fill colour, or white when classed; points: white)
  const HEXC = /^#[0-9a-f]{3,8}$/i;
  const RAMPS = { // ColorBrewer 9-class sequential ramps and viridis; n classes are sampled from the second colour on
    Blues: ['#f7fbff', '#deebf7', '#c6dbef', '#9ecae1', '#6baed6', '#4292c6', '#2171b5', '#08519c', '#08306b'],
    Greens: ['#f7fcf5', '#e5f5e0', '#c7e9c0', '#a1d99b', '#74c476', '#41ab5d', '#238b45', '#006d2c', '#00441b'],
    Reds: ['#fff5f0', '#fee0d2', '#fcbba1', '#fc9272', '#fb6a4a', '#ef3b2c', '#cb181d', '#a50f15', '#67000d'],
    Purples: ['#fcfbfd', '#efedf5', '#dadaeb', '#bcbddc', '#9e9ac8', '#807dba', '#6a51a3', '#54278f', '#3f007d'],
    'Yellow-red': ['#ffffcc', '#ffeda0', '#fed976', '#feb24c', '#fd8d3c', '#fc4e2a', '#e31a1c', '#bd0026', '#800026'],
    Viridis: ['#440154', '#472d7b', '#3b528b', '#2c728e', '#21918c', '#28ae80', '#5ec962', '#addc30', '#fde725'],
  };
  const CATS = ['#4e79a7', '#f28e2b', '#e15759', '#76b7b2', '#59a14f', '#edc948', '#b07aa1', '#ff9da7', '#9c755f'];
  const OTHER = '#a3abb8'; // categories past the nine most common
  const hexRGB = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
  function rampColors(name, n) {
    const r = RAMPS[name] || RAMPS.Blues; const lo = name === 'Viridis' ? 0 : 1; // the lightest colours vanish on a light map
    return Array.from({ length: n }, (_, i) => {
      const t = lo + ((r.length - 1 - lo) * i) / Math.max(1, n - 1); const a = Math.floor(t), f = t - a;
      const A = hexRGB(r[a]), B = hexRGB(r[Math.min(r.length - 1, a + 1)]);
      return '#' + A.map((x, j) => Math.round(x + (B[j] - x) * f).toString(16).padStart(2, '0')).join('');
    });
  }
  function nearestRamp(stops) { // the ramp a server-made class set looks like, so new classes keep its colours
    const last = hexRGB(String((stops[stops.length - 1] || [])[1] || '#08519c').padEnd(7, '0'));
    let best = 'Blues', d0 = Infinity;
    for (const [k, r] of Object.entries(RAMPS)) {
      const d = hexRGB(r[r.length - 1]).reduce((t, x, j) => t + (x - last[j]) ** 2, 0) + hexRGB(r[r.length - 2]).reduce((t, x, j) => t + (x - last[j]) ** 2, 0);
      if (d < d0) { d0 = d; best = k; }
    }
    return best;
  }
  // the classes of a graduated or categorized style, checked again here (they come from the server or from storage)
  function cleanRenderer(P) {
    if (!P || typeof P.property !== 'string' || !P.property || P.property.length > 80) return null;
    const stops = (Array.isArray(P.stops) ? P.stops : []).slice(0, 40).filter((s) => Array.isArray(s) && HEXC.test(s[1] || ''));
    if (P.mode === 'graduated') {
      const st = stops.filter((s) => Number.isFinite(s[0])).sort((a, b) => a[0] - b[0]).filter((s, i, a) => !i || s[0] > a[i - 1][0]);
      return st.length >= 2 ? { mode: 'graduated', property: P.property, stops: st.map((s) => [s[0], s[1]]) } : null;
    }
    if (P.mode === 'categorized') {
      const seen = new Set(); const st = stops.filter((s) => { const k = String(s[0]); if (seen.has(k)) return false; seen.add(k); return true; });
      return st.length ? { mode: 'categorized', property: P.property, stops: st.map((s) => [String(s[0]).slice(0, 80), s[1]]) } : null;
    }
    return null;
  }
  function colorExpr(s) {
    if (s.mode === 'graduated') return ['step', ['to-number', ['get', s.property], s.stops[0][0]], s.stops[0][1], ...s.stops.slice(1).flatMap((x) => [x[0], x[1]])];
    if (s.mode === 'categorized') return ['match', ['to-string', ['get', s.property]], ...s.stops.flatMap((x) => [String(x[0]), x[1]]), s.other || s.color];
    return s.color;
  }
  const edgeOf = (s, k) => s.edge || (k === 'point' || s.mode ? '#ffffff' : s.color);
  const swatchColor = (s) => (s.mode && s.stops.length ? s.stops[Math.floor(s.stops.length * 0.7)][1] : s.color);
  // ------------------------------------------------------------------ what a layer is: image tiles, areas, lines, points
  const GEOM_TIP = { image: 'Image tiles (raster)', polygon: 'Areas (polygons)', line: 'Lines', point: 'Points', footprint: 'Scene footprints: outlines of the images found',
    scope: 'Your study area', boundary: 'A boundary (outline only)', mixed: 'Points, lines and areas' };
  const GEOM_NOUN = { polygon: ['area', 'areas'], line: ['line', 'lines'], point: ['point', 'points'], footprint: ['scene', 'scenes'], boundary: ['area', 'areas'], mixed: ['feature', 'features'] };
  function geomKind(e) {
    const d = e.d;
    if (d.kind === 'raster') return 'image';
    if (d.kind === 'vector_tiles') return 'mixed';
    if (d.style === 'scope') return 'scope';
    if (d.style === 'footprint') return 'footprint';
    const seen = new Set(); const fs = (e.fc && e.fc.features) || [];
    for (let i = 0; i < fs.length && i < 400; i++) {
      const t = ((fs[i] || {}).geometry || {}).type || '';
      if (/Point/.test(t)) seen.add('point'); else if (/Line/.test(t)) seen.add('line'); else if (/Polygon/.test(t)) seen.add('polygon');
    }
    const k = seen.size === 1 ? [...seen][0] : seen.size ? 'mixed' : 'polygon';
    return d.style === 'boundary' && k === 'polygon' ? 'boundary' : k;
  }
  // a small picture of the layer: a landscape for image tiles, a filled shape for areas (with the colour ramp when the
  // layer is graduated or categorized), a stroke for lines, dots for points, dashed outlines for footprints and the study box
  function layerGlyph(e) {
    const k = geomKind(e); const P = e.sty || {}; const c = HEXC.test(P.color || '') ? P.color : HEXC.test(e.color || '') ? e.color : '#2563eb';
    let ramp = P.mode === 'graduated' || P.mode === 'categorized' ? (P.stops || []).map((s) => (s || [])[1]).filter((x) => HEXC.test(x || '')) : [];
    if (ramp.length > 4) ramp = [0, 1, 2, 3].map((i) => ramp[Math.round((i * (ramp.length - 1)) / 3)]);
    const gid = 'lg-' + String(e.d.id).replace(/[^\w-]/g, '') + '-' + (state.glyphN = (state.glyphN || 0) + 1);
    const grad = ramp.length > 1 ? `<defs><linearGradient id="${gid}" x1="0" x2="1">${ramp.map((x, i) => (P.mode === 'categorized'
      ? `<stop offset="${i / ramp.length}" stop-color="${x}"/><stop offset="${(i + 1) / ramp.length}" stop-color="${x}"/>`
      : `<stop offset="${i / (ramp.length - 1)}" stop-color="${x}"/>`)).join('')}</linearGradient></defs>` : '';
    const fill = grad ? `url(#${gid})` : c; const edge = 'rgba(15,23,42,.32)';
    const AREA = 'M3 4.6 9.6 1.8 17.2 3.9 18.2 11.4 11 14.4 2.6 12.4Z';
    let body;
    if (k === 'image') body = '<rect x="1" y="1" width="18" height="14" rx="2.4" fill="#eef3ea" stroke="#64748b" stroke-width="1.1"/><path d="M1.6 14.4 7.4 8.2l3.7 3.6 2.6-2.5 4.7 5.1Z" fill="#76a067"/><circle cx="14.6" cy="5" r="1.8" fill="#e0ad3e"/>';
    else if (k === 'scope') body = `<rect x="2" y="2.5" width="16" height="11" rx="1" fill="${c}" fill-opacity=".1" stroke="${c}" stroke-width="1.4" stroke-dasharray="2.6 1.8"/>`;
    else if (k === 'footprint') body = `<rect x="1.5" y="1.5" width="11" height="8.5" fill="none" stroke="${c}" stroke-width="1.3" stroke-dasharray="2.2 1.4"/><rect x="7.5" y="6" width="11" height="8.5" fill="none" stroke="${c}" stroke-width="1.3" stroke-dasharray="2.2 1.4"/>`;
    else if (k === 'boundary') body = `<path d="${AREA}" fill="none" stroke="${c}" stroke-width="1.7" stroke-linejoin="round"/>`;
    else if (k === 'line') body = `<path d="M1.6 12.6c3.2-.4 3.6-8.6 7.6-8.6s3.4 7.4 9.2 6.2" fill="none" stroke="${fill}" stroke-width="2.6" stroke-linecap="round"/>`;
    else if (k === 'point') {
      const cs = ramp.length > 1 ? [ramp[0], ramp[Math.floor(ramp.length / 2)], ramp[ramp.length - 1]] : [c, c, c];
      body = [[4.6, 10.8], [10.2, 4.6], [15.6, 11.2]].map(([x, y], i) => `<circle cx="${x}" cy="${y}" r="3" fill="${cs[i]}" stroke="${edge}" stroke-width=".9"/>`).join('');
    } else if (k === 'mixed') body = `<path d="${AREA}" fill="${fill}" fill-opacity=".4" stroke="${c}" stroke-width="1.2" stroke-linejoin="round"/><circle cx="14.4" cy="5.6" r="2.8" fill="${c}" stroke="#fff" stroke-width="1.1"/>`;
    else body = `<path d="${AREA}" fill="${fill}" fill-opacity="${grad ? 1 : 0.45}" stroke="${grad ? edge : c}" stroke-width="${grad ? 0.9 : 1.4}" stroke-linejoin="round"/>`;
    return `<svg class="gl" viewBox="0 0 20 16" role="img" aria-label="${esc(GEOM_TIP[k])}"><title>${esc(GEOM_TIP[k])}</title>${grad}${body}</svg>`;
  }
  // "naip footprints" (a collection id) reads "NAIP scene footprints"
  const ACRO = new Set(['naip', 'hls', 'modis', 'esa', 'jrc', 'io', 'lulc', 'dem', 'dsm', 'dtm', 'hag', 'cop', 'glo', 'alos', 'nlcd', 'cdl', 'mtbs', 'gnatsgo',
    'nasadem', 'usgs', 'noaa', 'goes', 'aster', 'gpm', 'era5', 'l2a', 'l1c', 'c2', 'l2', 'l1', 's30', 'l30', 'sar', 'grd', 'rtc', '3dep', 'v02', 'fia', 'gbif']);
  function prettyColl(id) {
    const out = [];
    String(id).split('-').forEach((w) => {
      if (/^\d+$/.test(w) && out.length) out[out.length - 1] += '-' + w;
      else out.push(ACRO.has(w.toLowerCase()) ? w.toUpperCase() : w.charAt(0).toUpperCase() + w.slice(1));
    });
    return out.join(' ');
  }
  function layerName(d) {
    const m = d.style === 'footprint' && /^([a-z0-9][a-z0-9-]*) footprints$/.exec(String(d.title || ''));
    return m ? `${prettyColl(m[1])} scene footprints` : String(d.title || 'Layer');
  }
  function swatchOf(P, fallback) {
    if (!P) return fallback;
    const st = (P.stops || []).filter((s) => HEXC.test((s || [])[1] || ''));
    return st.length ? st[Math.floor(st.length * 0.7)][1] : HEXC.test(P.fill || '') ? P.fill : fallback;
  }
  // the style a layer starts with: Y-finder's defaults per geometry, or the colours a layer brings (a GeoLibre gallery
  // map, a preview the server coloured by its variable)
  function startStyle(e) {
    const d = e.d, k = geomKind(e), P = d.paint;
    if (d.kind === 'vector_tiles') return { color: e.color, opacity: 1 };
    if (k === 'image') return { color: e.color, opacity: 0.92 };
    if (k === 'scope') return { color: e.color, opacity: 0.04, width: 2, lineOpacity: 0.9, dash: [2, 1.5] };
    if (k === 'footprint') return { color: e.color, opacity: 0, width: 0.9, lineOpacity: 0.6, dash: [3, 2] }; // in the background
    const s = { color: e.color, edge: '', radius: 4.5, edgeWidth: 1.3, lineOpacity: 0.9,
      opacity: k === 'line' ? 0.9 : k === 'point' ? 1 : k === 'boundary' ? 0.02 : 0.33, width: k === 'line' ? 2.2 : k === 'boundary' ? 1.2 : 1.1 };
    if (!P) return s;
    Object.assign(s, { color: HEXC.test(P.fill || '') ? P.fill : e.color, edge: HEXC.test(P.stroke || '') ? P.stroke : '#ffffff', edgeWidth: 0.6,
      opacity: k === 'line' || k === 'point' ? 0.9 : Math.min(0.8, Number.isFinite(P.opacity) ? P.opacity : 0.7),
      width: k === 'line' ? 1.8 : Math.max(0.3, Math.min(2, P.width || 0.5)), radius: Math.max(2.5, Math.min(7, (P.radius || 6) * 0.7)),
      label: typeof P.label === 'string' ? P.label : '' });
    return Object.assign(s, cleanRenderer(P) || {});
  }
  // MapLibre paint for each part of a layer: F areas, S outlines and lines, P points, L image tiles
  function paintOf(e) {
    const s = e.sty, k = geomKind(e);
    if (k === 'image') return { L: { 'raster-opacity': s.opacity } };
    const c = colorExpr(s);
    return {
      F: { 'fill-color': c, 'fill-opacity': s.opacity },
      S: { 'line-color': k === 'line' ? c : ['case', IS_LINE, c, edgeOf(s, 'polygon')], 'line-width': k === 'line' ? s.width : ['case', IS_LINE, 2, s.width],
        'line-opacity': k === 'line' ? s.opacity : s.lineOpacity },
      P: { 'circle-color': c, 'circle-radius': s.radius, 'circle-opacity': k === 'point' ? s.opacity : 0.9, 'circle-stroke-color': edgeOf(s, 'point'), 'circle-stroke-width': s.edgeWidth },
    };
  }
  function applyStyle(e) {
    if (e.d.kind === 'vector_tiles') {
      e.ids.forEach((id) => {
        const l = map.getLayer(id); if (!l) return;
        const prefix = { fill: 'fill', line: 'line', circle: 'circle', symbol: 'text', 'fill-extrusion': 'fill-extrusion' }[l.type];
        if (prefix) {
          const originalOpacity = e.originalPaint?.[id]?.[prefix + '-opacity'] ?? 1;
          map.setPaintProperty(id, prefix + '-opacity', typeof originalOpacity === 'number' ? originalOpacity * e.sty.opacity : ['*', originalOpacity, e.sty.opacity]);
          if (l.type === 'symbol') map.setPaintProperty(id, 'icon-opacity', e.sty.opacity);
          map.setPaintProperty(id, prefix + '-color', e.sty.color !== e.start.color ? e.sty.color : e.originalPaint?.[id]?.[prefix + '-color'] ?? null);
        }
      }); e.color = e.sty.color; return;
    }
    const p = paintOf(e);
    e.ids.forEach((id) => { const part = p[id.split('-')[0]]; if (part && map.getLayer(id)) for (const [k, v] of Object.entries(part)) map.setPaintProperty(id, k, v); });
    e.color = swatchColor(e.sty);
  }
  // styles changed in the editor are kept in this browser, by layer id (a reload or a reopened conversation keeps them)
  const STYLE_KEY = 'yf_styles';
  function savedStyles() { try { const o = JSON.parse(local.get(STYLE_KEY) || '{}'); return o && typeof o === 'object' ? o : {}; } catch { return {}; } }
  function keepStyle(id, sty) {
    const all = savedStyles(); delete all[id]; if (sty) all[id] = sty;
    const ks = Object.keys(all); ks.slice(0, Math.max(0, ks.length - 200)).forEach((x) => delete all[x]);
    local.set(STYLE_KEY, JSON.stringify(all));
  }
  function restoreStyle(base, s) { // a saved style, value by value, over the layer's own (storage can hold anything)
    const out = JSON.parse(JSON.stringify(base)); // a copy: the editor changes sty, and Reset goes back to the start
    if (!s || typeof s !== 'object') return out;
    ['mode', 'property', 'stops', 'other'].forEach((x) => delete out[x]);
    if (HEXC.test(s.color || '')) out.color = s.color;
    if ('edge' in base && (s.edge === '' || HEXC.test(s.edge || ''))) out.edge = s.edge;
    for (const [x, lo, hi] of [['opacity', 0, 1], ['width', 0, 8], ['radius', 1, 20], ['edgeWidth', 0, 6]]) if (x in base && Number.isFinite(s[x])) out[x] = Math.max(lo, Math.min(hi, s[x]));
    const r = cleanRenderer(s);
    if (r) Object.assign(out, r, HEXC.test(s.other || '') ? { other: s.other } : {}, typeof s.label === 'string' ? { label: s.label.slice(0, 120) } : {});
    if (RAMPS[s.ramp]) out.ramp = s.ramp;
    if ([3, 4, 5, 6, 7].includes(s.classes)) out.classes = s.classes;
    if (['quantile', 'equal'].includes(s.method)) out.method = s.method;
    return out;
  }

  async function addLayer(d) {
    if (!state.mapReady) { state.pending.push(d); return null; }
    if (state.layers.has(d.id)) return state.layers.get(d.id);
    // the same data drawn twice (same name, source and feature count) stays one entry
    const twin = d.kind === 'geojson' && d.style !== 'scope' ? [...state.layers.values()].find((e) => e.d.kind === 'geojson' && e.d.title === d.title && e.d.source === d.source && e.d.n === d.n)
      // the same map service drawn by the answer and again by its card's preview
      : d.kind === 'raster' && Array.isArray(d.tiles) ? [...state.layers.values()].find((e) => e.d.kind === 'raster' && Array.isArray(e.d.tiles) && e.d.tiles[0] === d.tiles[0]) : null;
    if (twin) return twin;
    if (d.style === 'scope') for (const [id, e] of state.layers) if (e.d.style === 'scope') removeLayer(id);
    let color = d.style === 'scope' ? '#2b4f8a' : d.style === 'boundary' ? '#1d2433' : d.style === 'footprint' ? '#d97706' : PALETTE[state.colorIdx++ % PALETTE.length];
    if (d.paint) color = swatchOf(d.paint, color);
    const src = 'src-' + d.id; const entry = { d, color, ids: [], srcs: [], visible: true, fc: null };
    state.layers.set(d.id, entry);
    try {
      if (d.kind === 'vector_tiles') {
        let style = JSON.parse(JSON.stringify(d.vector_style));
        if (style.pmtiles) {
          if (!pmProtocol) throw new Error('PMTiles unavailable');
          const archive = new pmtiles.PMTiles(style.pmtiles); pmProtocol.add(archive);
          const header = await archive.getHeader();
          d.map_only = false; d.gis_url = style.pmtiles;
          if (!Array.isArray(d.bbox)) d.bbox = [header.minLon, header.minLat, header.maxLon, header.maxLat];
          const meta = await archive.getMetadata();
          const names = (meta.vector_layers || []).map(l => l.id).slice(0, 100);
          style.layers = names.flatMap((name, i) => [
            { id: `f${i}`, type: 'fill', source: 'data', 'source-layer': name, filter: ['==', ['geometry-type'], 'Polygon'], paint: { 'fill-color': color, 'fill-opacity': 0.45 } },
            { id: `l${i}`, type: 'line', source: 'data', 'source-layer': name, filter: ['==', ['geometry-type'], 'LineString'], paint: { 'line-color': color, 'line-width': 1.5 } },
            { id: `p${i}`, type: 'circle', source: 'data', 'source-layer': name, filter: ['==', ['geometry-type'], 'Point'], paint: { 'circle-color': color, 'circle-radius': 3 } }]);
          if (!style.layers.length) throw new Error('Archive has no vector_layers');
        }
        if (state.layers.get(d.id) !== entry) return null;
        entry.start = startStyle(entry); entry.sty = restoreStyle(entry.start, savedStyles()[d.id]);
        if (style.glyphs && map.setGlyphs) map.setGlyphs(style.glyphs);
        if (style.sprite && map.addSprite) { map.addSprite(d.id, style.sprite); entry.sprite = d.id; }
        Object.entries(style.sources).forEach(([name, source]) => {
          const sid = src + '-' + name; map.addSource(sid, source); entry.srcs.push(sid);
        });
        entry.originalPaint = {};
        style.layers.forEach((l, i) => {
          const layer = { ...l, id: 'V-' + d.id + '-' + i, source: src + '-' + l.source };
          if (entry.sprite && typeof layer.layout?.['icon-image'] === 'string') layer.layout['icon-image'] = d.id + ':' + layer.layout['icon-image'];
          entry.originalPaint[layer.id] = JSON.parse(JSON.stringify(l.paint || {}));
          map.addLayer(layer); entry.ids.push(layer.id);
        });
        if (savedStyles()[d.id]) applyStyle(entry);
      } else if (d.kind === 'raster') { // same-date scenes arrive as parts of one entry
        entry.start = startStyle(entry); entry.sty = restoreStyle(entry.start, savedStyles()[d.id]);
        const parts = [{ tiles: d.tiles, bbox: d.bbox, image: d.image, coordinates: d.coordinates }].concat(Array.isArray(d.parts) ? d.parts : []);
        parts.forEach((p, k) => {
          if (p.image && /^https:\/\//.test(p.image) && Array.isArray(p.coordinates)) {
            const sid = `${src}-img-${k}`, lid = `L-${d.id}-img-${k}`;
            map.addSource(sid, { type: 'image', url: p.image, coordinates: p.coordinates }); entry.srcs.push(sid);
            map.addLayer({ id: lid, type: 'raster', source: sid, paint: paintOf(entry).L }, firstVectorId()); entry.ids.push(lid); return;
          }
          if (!Array.isArray(p.tiles) || !p.tiles.length || !p.tiles.every((t) => /^https:\/\//.test(t) || /^api\/cog\/\{z\}\/\{x\}\/\{y\}\.png\?sid=[A-Za-z0-9-]+&key=[A-Za-z0-9_-]+$/.test(t))) return;
          const sid = k ? `${src}-${k}` : src, lid = k ? `L-${d.id}-${k}` : 'L-' + d.id;
          const opts = { type: 'raster', tiles: p.tiles.map(t => /^api\/cog\//.test(t) ? 'yf-cog://' + new URL(t, location.href).href.replace(/%7B/gi, '{').replace(/%7D/gi, '}') : t), tileSize: 256, minzoom: d.minzoom || 0, maxzoom: Math.min(d.maxzoom || 18, 20), attribution: d.source || '' };
          if (p.bbox && p.bbox.length === 4) opts.bounds = p.bbox;
          map.addSource(sid, opts); entry.srcs.push(sid);
          map.addLayer({ id: lid, type: 'raster', source: sid, paint: paintOf(entry).L }, firstVectorId());
          entry.ids.push(lid);
        });
      } else {
        const fc = d.data || await fetch(d.url).then((r) => {
          if (r.status === 404) throw new Error(d.session_only || d.style === 'download' ? 'gone' : 'missing');
          return r.json();
        });
        if (state.layers.get(d.id) !== entry) return null; // removed (or new conversation) while loading
        entry.fc = fc;
        entry.start = startStyle(entry); entry.sty = restoreStyle(entry.start, savedStyles()[d.id]); entry.color = swatchColor(entry.sty);
        map.addSource(src, { type: 'geojson', data: fc }); entry.srcs.push(src);
        const before = state.firstSymbol; const p = paintOf(entry); const scope = d.style === 'scope';
        const dash = entry.sty.dash ? { 'line-dasharray': entry.sty.dash } : {};
        // the study box has no filters (its one feature is an area); other layers split areas, lines and points
        map.addLayer({ id: 'F-' + d.id, type: 'fill', source: src, ...(scope ? {} : { filter: IS_POLY }), paint: p.F }, before);
        map.addLayer({ id: 'S-' + d.id, type: 'line', source: src, ...(scope ? {} : { filter: ['any', IS_POLY, IS_LINE] }), paint: { ...p.S, ...dash } }, before);
        entry.ids.push('F-' + d.id, 'S-' + d.id);
        if (!scope) {
          map.addLayer({ id: 'P-' + d.id, type: 'circle', source: src, filter: IS_POINT, paint: p.P });
          entry.ids.push('P-' + d.id);
          ['F-', 'P-'].forEach((x) => { map.on('mouseenter', x + d.id, () => { map.getCanvas().style.cursor = 'pointer'; }); map.on('mouseleave', x + d.id, () => { map.getCanvas().style.cursor = ''; }); });
        }
      }
    } catch (err) {
      console.warn('layer failed', d, err);
      entry.ids.forEach(id => { if (map.getLayer(id)) map.removeLayer(id); });
      entry.srcs.forEach(id => { if (map.getSource(id)) map.removeSource(id); });
      if (entry.sprite && map.removeSprite) map.removeSprite(entry.sprite);
      state.layers.delete(d.id);
      if (err.message === 'gone' || err.message === 'missing') {
        state.goneN = (state.goneN || 0) + 1; clearTimeout(state.goneT);
        state.goneT = setTimeout(() => { toast(`${state.goneN} layer${state.goneN > 1 ? 's were' : ' was'} kept only for an earlier session and ${state.goneN > 1 ? 'have' : 'has'} been deleted.`); state.goneN = 0; }, 600);
      } else toast('Could not draw layer: ' + (d.title || d.id));
      return null;
    }
    if (d.hidden) { // hidden at first in the original GeoLibre map; Show in Layers turns it on
      entry.visible = false; entry.ids.forEach((l) => map.getLayer(l) && map.setLayoutProperty(l, 'visibility', 'none'));
    }
    renderLayerList();
    return entry;
  }
  // One popup per click: every Y-finder layer under the pointer, top-most first, with arrows to step through them
  // (one handler per layer used to open a popup each, stacked on top of one another).
  const HIDE_FIELD = /^(objectid|fid|oid|shape.*|mtfcc|funcstat|lsadc|lsad|aland|awater|globalid|intptlat|intptlon|centlat|centlon|basename|stgeometry.*)$/i;
  function fmtVal(v) {
    if (typeof v === 'number') return Number.isInteger(v) ? v.toLocaleString() : (Math.abs(v) < 1000 ? +v.toFixed(3) : Math.round(v).toLocaleString()).toString();
    return String(v).slice(0, 140);
  }
  function popupHTML(hits, i) {
    const { entry, f } = hits[i]; const props = Object.entries(f.properties || {}).filter(([k, v]) => !HIDE_FIELD.test(k) && v !== null && v !== '');
    const rows = props.slice(0, 16).map(([k, v]) => `<tr><td>${esc(k.replace(/_/g, ' '))}</td><td>${esc(fmtVal(v))}</td></tr>`).join('');
    const nav = hits.length > 1 ? `<span class="pp-nav"><button data-pp="-1" aria-label="Previous layer">&#8249;</button>${i + 1} of ${hits.length}<button data-pp="1" aria-label="Next layer">&#8250;</button></span>` : '';
    return `<div class="pp-head">${layerGlyph(entry)}<b>${esc(layerName(entry.d))}</b>${nav}</div>
      <table>${rows || '<tr><td>No attributes</td></tr>'}</table>${props.length > 16 ? `<div class="muted small">${props.length - 16} more fields</div>` : ''}`;
  }
  map.on('click', (e) => {
    const owner = {};
    for (const entry of state.layers.values()) if (entry.visible && entry.d.style !== 'scope') entry.ids.forEach((id) => { if (/^[FPS]-/.test(id) && map.getLayer(id)) owner[id] = entry; });
    const ids = Object.keys(owner); if (!ids.length) return;
    const seen = new Set(); const hits = [];
    for (const f of map.queryRenderedFeatures(e.point, { layers: ids })) { // already ordered top-most first
      const entry = owner[f.layer.id]; if (!entry || seen.has(entry.d.id)) continue;
      seen.add(entry.d.id); hits.push({ entry, f });
    }
    if (!hits.length) return;
    if (state.popup) state.popup.remove();
    let i = 0; const pp = state.popup = new maplibregl.Popup({ maxWidth: '340px', className: 'yf-pop' }).setLngLat(e.lngLat).setHTML(popupHTML(hits, i)).addTo(map);
    const wire = () => $$('[data-pp]', pp.getElement()).forEach((b) => { b.onclick = (ev) => {
      ev.stopPropagation(); i = (i + Number(b.dataset.pp) + hits.length) % hits.length; pp.setHTML(popupHTML(hits, i)); wire();
    }; });
    wire();
  });
  function removeLayer(id) {
    const e = state.layers.get(id); if (!e) return;
    e.ids.forEach((l) => { if (map.getLayer(l)) map.removeLayer(l); });
    (e.srcs.length ? e.srcs : ['src-' + id]).forEach((sid) => { if (map.getSource(sid)) map.removeSource(sid); });
    if (e.sprite && map.removeSprite) map.removeSprite(e.sprite);
    state.layers.delete(id); if (state.styleOpen === id) state.styleOpen = null; renderLayerList();
  }
  // Removed by the user: the description is kept, so Undo, "Removed layers" and the data card can add it back.
  // Removals Y-finder makes itself (a new conversation, a new study area) are not kept.
  function removeByUser(id) {
    const e = state.layers.get(id); if (!e) return;
    state.removed.delete(id); state.removed.set(id, e.d);
    state.undoId = id; clearTimeout(state.undoT);
    state.undoT = setTimeout(() => { state.undoId = null; renderLayerList(); }, 10000);
    removeLayer(id); refreshPreviewLines();
  }
  async function addBack(id) {
    const d = state.removed.get(id); if (!d) return null;
    state.removed.delete(id); if (state.undoId === id) state.undoId = null;
    const e = await addLayer(d); renderLayerList(); refreshPreviewLines();
    return e;
  }
  function toggleLayer(id) {
    const e = state.layers.get(id); if (!e) return; e.visible = !e.visible;
    e.ids.forEach((l) => map.getLayer(l) && map.setLayoutProperty(l, 'visibility', e.visible ? 'visible' : 'none'));
    renderLayerList();
  }
  const ICON = {
    eye: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/></svg>',
    eyeOff: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M3 3l18 18M10.6 5.1A10.4 10.4 0 0 1 12 5c6.4 0 10 7 10 7a17 17 0 0 1-3.2 4.1M6.6 6.6C3.9 8.3 2 12 2 12s3.6 7 10 7c1.6 0 3-.4 4.3-1"/><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"/></svg>',
    zoom: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><circle cx="10.5" cy="10.5" r="6.5"/><path d="M15.5 15.5 21 21M10.5 7.5v6M7.5 10.5h6"/></svg>',
    style: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3a9 9 0 1 0 0 18c1.2 0 1.6-.8 1.6-1.6 0-.7-.4-1.1-.4-1.8 0-.9.7-1.5 1.6-1.5h1.9A4.4 4.4 0 0 0 21 11.7C21 6.9 17 3 12 3Z"/><circle cx="7.6" cy="11" r="1.1" fill="currentColor"/><circle cx="10.4" cy="7.2" r="1.1" fill="currentColor"/><circle cx="15" cy="7.4" r="1.1" fill="currentColor"/></svg>',
    dl: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 4v11M7 10l5 5 5-5M5 20h14"/></svg>',
    x: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M6 6l12 12M18 6 6 18"/></svg>',
  };
  // ------------------------------------------------------------------ map legend: visible data layers, top-most first
  const fmtNum = (v) => (Math.abs(v) >= 1000 ? Math.round(v).toLocaleString() : String(+Number(v).toFixed(1)));
  function legendItem(e) {
    const d = e.d, P = e.sty && (e.sty.mode || e.sty.label) ? e.sty : null;
    const sub = P && P.label && !String(d.title).toLowerCase().includes(String(P.label).toLowerCase()) ? P.label : ''; // no repeats
    const head = `<div class="ml-t"><span>${esc(layerName(d))}</span>${sub ? `<small>${esc(sub)}</small>` : ''}</div>`;
    if (P && P.mode === 'graduated' && Array.isArray(P.stops) && P.stops.length >= 2) {
      const st = P.stops.filter((s) => Array.isArray(s) && HEXC.test(s[1] || '') && Number.isFinite(s[0]));
      const rows = st.map((s, i) => {
        const range = i < st.length - 1 ? `${fmtNum(s[0])} – ${fmtNum(st[i + 1][0])}` : `≥ ${fmtNum(s[0])}`;
        return `<div class="ml-r"><i style="background:${s[1]}"></i>${esc(range)}</div>`;
      }).join('');
      return `<div class="ml-i">${head}${rows}</div>`;
    }
    if (P && P.mode === 'categorized' && Array.isArray(P.stops) && P.stops.length) {
      const rows = P.stops.slice(0, 12).filter((s) => HEXC.test((s || [])[1] || '')).map((s) => `<div class="ml-r"><i style="background:${s[1]}"></i>${esc(String(s[0]))}</div>`).join('');
      const other = P.other ? `<div class="ml-r"><i style="background:${P.other}"></i>Other values</div>` : '';
      return `<div class="ml-i">${head}${rows}${P.stops.length > 12 ? `<div class="ml-r muted">+ ${P.stops.length - 12} more</div>` : ''}${other}</div>`;
    }
    if (d.kind === 'raster') {
      const img = d.legend && safeUrl(d.legend) ? `<img src="${esc(safeUrl(d.legend))}" alt="Legend for ${esc(d.title)}" loading="lazy" onerror="this.remove()">` : '';
      return `<div class="ml-i"><div class="ml-r">${layerGlyph(e)}<span>${esc(layerName(d))}</span></div>${img}</div>`;
    }
    if (P && P.label) return `<div class="ml-i">${head}<div class="ml-r">${layerGlyph(e)}one value</div></div>`;
    return `<div class="ml-i"><div class="ml-r">${layerGlyph(e)}<span>${esc(layerName(d))}</span></div></div>`;
  }
  function renderLegend() {
    const items = [...state.layers.values()].reverse().filter((e) => e.visible && !['scope', 'boundary', 'footprint'].includes(e.d.style)).slice(0, 8);
    $('#mapLegend').hidden = !items.length || state.gisMode;
    $('#mlBody').innerHTML = items.map(legendItem).join('');
  }
  $('#mlToggle').onclick = () => {
    const open = $('#mapLegend').classList.toggle('closed') === false;
    $('#mlToggle').setAttribute('aria-expanded', String(open)); local.set('yf_legend', open ? '1' : '0');
  };
  // phones (upright or sideways) start with the legend folded (the map is small there); a choice the user made is kept
  if (local.get('yf_legend') === '0' || (local.get('yf_legend') == null && (innerWidth <= 720 || innerHeight <= 500))) { $('#mapLegend').classList.add('closed'); $('#mlToggle').setAttribute('aria-expanded', 'false'); }

  // ------------------------------------------------------------------ the style editor (the glyph button in Layers)
  const asNumber = (v) => (typeof v === 'number' ? v : typeof v === 'string' && /^-?(0|[1-9]\d*)(\.\d+)?$/.test(v.trim()) ? Number(v) : NaN); // "06001": a code, not a number
  // fields that can colour the map: numbers (classes) or a few repeated values (categories); ids, codes and links cannot
  function fieldsOf(e) {
    const fs = (e.fc && e.fc.features) || []; const keys = new Set(); const out = [];
    fs.slice(0, 300).forEach((f) => Object.keys((f && f.properties) || {}).forEach((x) => keys.add(x)));
    for (const x of keys) {
      if (HIDE_FIELD.test(x) || /(^|[_ ])(o?id|fid|gid)$|^geo_?id|fips/i.test(x) || x.length > 80) continue;
      const vals = fs.map((f) => ((f && f.properties) || {})[x]).filter((v) => v !== null && v !== undefined && v !== '' && typeof v !== 'object');
      const distinct = new Set(vals.map(String)).size;
      if (vals.length < 2 || distinct < 2 || vals.some((v) => typeof v === 'string' && /^https?:/i.test(v))) continue;
      if (vals.filter((v) => Number.isFinite(asNumber(v))).length >= vals.length * 0.9) out.push({ name: x, type: 'number' });
      else if (distinct <= 40) out.push({ name: x, type: 'text' });
    }
    return out.slice(0, 40);
  }
  // classes over every feature: quantiles or equal intervals (lower bounds, as GeoLibre stores them), or the nine most
  // common values with the rest (and empty values) in grey
  function classify(e, field, s) {
    const fs = (e.fc && e.fc.features) || []; const get = (f) => ((f && f.properties) || {})[field.name];
    if (field.type === 'number') {
      const vals = fs.map((f) => asNumber(get(f))).filter(Number.isFinite).sort((a, b) => a - b);
      if (vals.length < 2) return null;
      const n = s.classes || 5, cs = rampColors(s.ramp || 'Blues', n), lo = vals[0], hi = vals[vals.length - 1]; const stops = [];
      for (let i = 0; i < n; i++) {
        const b = s.method === 'equal' ? lo + ((hi - lo) * i) / n : vals[Math.min(vals.length - 1, Math.floor((i * vals.length) / n))];
        const v = i ? +b.toPrecision(4) : b; // the first lower bound stays the minimum itself
        if (!stops.length || v > stops[stops.length - 1][0]) stops.push([v, cs[i]]);
      }
      return stops.length >= 2 ? { mode: 'graduated', property: field.name, stops } : null;
    }
    const count = new Map(); let empty = 0;
    fs.forEach((f) => { const v = get(f); if (v === null || v === undefined || v === '' || typeof v === 'object') { empty++; return; } const x = String(v).slice(0, 80); count.set(x, (count.get(x) || 0) + 1); });
    const top = [...count.entries()].sort((a, b) => b[1] - a[1]).slice(0, CATS.length);
    if (!top.length) return null;
    return { mode: 'categorized', property: field.name, stops: top.map(([x], i) => [x, CATS[i]]), ...(count.size > top.length || empty ? { other: OTHER } : {}) };
  }
  const to6 = (h) => { h = String(h || ''); if (/^#[0-9a-f]{3,4}$/i.test(h)) return '#' + [1, 2, 3].map((i) => h[i] + h[i]).join(''); return /^#[0-9a-f]{6}/i.test(h) ? h.slice(0, 7).toLowerCase() : '#2563eb'; };
  const fmtStyle = (k, v) => (k === 'opacity' ? `${Math.round(v * 100)}%` : `${+Number(v).toFixed(1)} px`);
  function styleEditor(e) {
    const s = e.sty, k = geomKind(e); const fields = ['image', 'scope', 'footprint'].includes(k) ? [] : fieldsOf(e);
    if (s.mode && !fields.some((f) => f.name === s.property)) fields.unshift({ name: s.property, type: s.mode === 'graduated' ? 'number' : 'text' });
    const row = (label, html) => `<div class="sr"><span class="k">${label}</span>${html}</div>`;
    const range = (key, label, min, max, step) => row(`<label for="st-${key}">${label}</label>`,
      `<span class="rng"><input id="st-${key}" type="range" data-k="${key}" min="${min}" max="${max}" step="${step}" value="${s[key]}"><output>${fmtStyle(key, s[key])}</output></span>`);
    const opt = (f) => `<option value="${esc(f.name)}"${s.mode && f.name === s.property ? ' selected' : ''}>${esc(f.name.replace(/_/g, ' '))}</option>`;
    const nums = fields.filter((f) => f.type === 'number'), texts = fields.filter((f) => f.type === 'text');
    let html = '';
    if (fields.length) html += row('<label for="st-by">Colour by</label>', `<select id="st-by" data-k="by"><option value="">One colour</option>${nums.length ? `<optgroup label="Numbers, in classes">${nums.map(opt).join('')}</optgroup>` : ''}${texts.length ? `<optgroup label="Categories">${texts.map(opt).join('')}</optgroup>` : ''}</select>`);
    if (k !== 'image' && !s.mode) {
      html += row('Colour', `<span class="sw">${PALETTE.map((c) => `<button type="button" data-color="${c}" style="background:${c}" class="${to6(s.color) === c ? 'on' : ''}" aria-label="Colour ${c}"></button>`).join('')}<span class="any"><input type="color" data-k="color" value="${to6(s.color)}" title="Any colour" aria-label="Any colour"></span></span>`);
    } else if (s.mode === 'graduated') {
      const cur = s.ramp || nearestRamp(s.stops), n = s.classes || s.stops.length;
      html += row('Colours', `<span class="ramps">${Object.keys(RAMPS).map((r) => `<button type="button" data-ramp="${r}" class="${r === cur ? 'on' : ''}" title="${r}" aria-label="${r} colours" style="background:linear-gradient(90deg,${rampColors(r, 5).join(',')})"></button>`).join('')}</span>`);
      html += row('<label for="st-classes">Classes</label>', `<span class="cls"><select id="st-classes" data-k="classes">${[3, 4, 5, 6, 7].map((x) => `<option${x === n ? ' selected' : ''}>${x}</option>`).join('')}</select><select data-k="method" aria-label="How to split the values"><option value="quantile"${s.method !== 'equal' ? ' selected' : ''}>Equal counts</option><option value="equal"${s.method === 'equal' ? ' selected' : ''}>Equal ranges</option></select></span>`);
    } else if (s.mode === 'categorized') {
      html += `<div class="note">The ${s.stops.length} most common values have their own colour${s.other ? '; the rest are grey' : ''}.</div>`;
    }
    if (!['scope', 'footprint'].includes(k)) html += range('opacity', ['polygon', 'boundary', 'mixed'].includes(k) ? 'Fill opacity' : 'Opacity', 0, 1, 0.05);
    if (k === 'line') html += range('width', 'Line width', 0.5, 8, 0.1);
    else if (k !== 'image' && e.d.kind !== 'vector_tiles' && k !== 'point') html += range('width', 'Outline', 0, 4, 0.1);
    if (e.d.kind !== 'vector_tiles' && (k === 'point' || k === 'mixed')) html += range('radius', 'Point size', 1.5, 12, 0.5);
    const changed = JSON.stringify(s) !== JSON.stringify(e.start);
    html += `<div class="foot"><span class="note">${e.d.gis_url ? 'Full GIS opens the PMTiles source in its own colours.' : e.d.map_only || k === 'image' ? 'Map-only layer.' : 'Full GIS draws the layer in this style too.'}</span><button type="button" class="btn small" data-act="reset"${changed ? '' : ' disabled'}>Reset</button></div>`;
    return html;
  }
  function wireStyleEditor(box, e) {
    const s = e.sty; const row = box.previousElementSibling;
    const redraw = () => {
      applyStyle(e); const b = row && row.querySelector('.lsty'); if (b) b.innerHTML = layerGlyph(e); renderLegend();
      box.querySelector('[data-act=reset]').disabled = JSON.stringify(e.sty) === JSON.stringify(e.start);
    };
    const commit = () => { keepStyle(e.d.id, e.sty); renderLayerList(); };
    const reclass = (field) => {
      ['mode', 'property', 'stops', 'other'].forEach((x) => delete s[x]);
      const r = classify(e, field, s);
      if (r) Object.assign(s, r, { label: e.start.property === field.name && e.start.label ? e.start.label : field.name.replace(/_/g, ' ') });
      else { s.label = ''; toast('That field has too few values to colour the map.'); }
      redraw(); commit();
    };
    $$('input[type=range]', box).forEach((r) => {
      r.oninput = () => { s[r.dataset.k] = Number(r.value); r.nextElementSibling.textContent = fmtStyle(r.dataset.k, s[r.dataset.k]); redraw(); };
      r.onchange = () => keepStyle(e.d.id, e.sty);
    });
    $$('[data-color]', box).forEach((b) => { b.onclick = () => { s.color = b.dataset.color; redraw(); commit(); }; });
    const pick = box.querySelector('input[type=color]');
    if (pick) { pick.oninput = () => { s.color = pick.value; redraw(); }; pick.onchange = () => { s.color = pick.value; redraw(); commit(); }; }
    const by = box.querySelector('[data-k=by]');
    if (by) by.onchange = () => {
      if (!by.value) { ['mode', 'property', 'stops', 'other'].forEach((x) => delete s[x]); s.label = ''; redraw(); commit(); return; }
      if (s.property !== by.value) delete s.ramp;
      reclass(fieldsOf(e).find((f) => f.name === by.value) || { name: by.value, type: by.selectedOptions[0]?.parentElement?.label === 'Categories' ? 'text' : 'number' });
    };
    const again = () => { s.ramp = s.ramp || nearestRamp(s.stops); reclass({ name: s.property, type: 'number' }); };
    $$('[data-ramp]', box).forEach((b) => { b.onclick = () => { s.ramp = b.dataset.ramp; again(); }; });
    const cl = box.querySelector('[data-k=classes]'); if (cl) cl.onchange = () => { s.classes = Number(cl.value); again(); };
    const me = box.querySelector('[data-k=method]'); if (me) me.onchange = () => { s.method = me.value; again(); };
    box.querySelector('[data-act=reset]').onclick = () => { e.sty = JSON.parse(JSON.stringify(e.start)); keepStyle(e.d.id, null); applyStyle(e); renderLayerList(); };
  }

  function renderLayerList() {
    renderLegend();
    const list = $('#layerList'); const n = state.layers.size;
    $('#nLayers').textContent = n ? `${n}` : '';
    $('#nLayersBadge').textContent = n; $('#nLayersBadge').hidden = !n;
    const gone = [...state.removed.values()].reverse();
    const undo = state.undoId && state.removed.has(state.undoId)
      ? `<div class="lundo" role="status"><span>Removed “${esc(layerName(state.removed.get(state.undoId)))}”.</span><button type="button" class="linkbtn" data-undo="${esc(state.undoId)}">Undo</button></div>` : '';
    const removedHTML = gone.length ? `<details class="lremoved"${state.removedOpen ? ' open' : ''}><summary>Removed layers (${gone.length})</summary>${gone.map((d) =>
      `<div class="lgone"><span title="${esc(layerName(d))}">${esc(layerName(d))}</span><button type="button" class="btn ghost" data-addback="${esc(d.id)}">Add back</button></div>`).join('')}</details>` : '';
    const wireRemoved = () => {
      $$('[data-undo], [data-addback]', list).forEach((b) => { b.onclick = () => addBack(b.dataset.undo || b.dataset.addback); });
      const det = $('.lremoved', list); if (det) det.ontoggle = () => { state.removedOpen = det.open; };
    };
    if (!n) { list.innerHTML = undo + '<div class="muted small">Layers that Y-finder adds appear here.</div>' + removedHTML; wireRemoved(); return; }
    list.innerHTML = undo + [...state.layers.values()].reverse().map((e) => {
      const d = e.d;
      // image layers have nothing to download: an empty slot keeps the buttons in columns
      const dl = d.kind === 'geojson' ? `<a href="${esc(d.url)}" download="${esc((d.title || 'layer').replace(/[^\w-]+/g, '_'))}.geojson" title="Download GeoJSON" aria-label="Download GeoJSON">${ICON.dl}</a>` : '<span class="lgap" aria-hidden="true"></span>';
      const src = String(d.source || '').replace(/\s*\(.*?\)\s*$/, '');
      const k = geomKind(e); const noun = GEOM_NOUN[k];
      const what = k === 'image' ? 'Image tiles' : k === 'scope' ? '' : k === 'boundary' && d.n === 1 ? 'Boundary' : d.n && noun ? `${Number(d.n).toLocaleString()} ${noun[d.n === 1 ? 0 : 1]}` : '';
      const sub = [d.date && !String(d.title).includes(d.date) ? d.date : '', what, src].filter(Boolean).join(' · ');
      const name = layerName(d); const open = state.styleOpen === d.id && !!e.sty;
      // the glyph is the style button: it opens the style editor under the row
      return `<div class="lrow${e.visible ? '' : ' off'}" data-id="${esc(d.id)}"><button class="lsty" type="button" data-act="sty" title="Change style" aria-label="Change style of ${esc(name)}" aria-expanded="${open}"${e.sty ? '' : ' disabled'}>${layerGlyph(e)}</button>
        <div class="lmain" title="${esc(name)}${d.source ? '\n' + esc(d.source) : ''}"><div class="nm">${esc(name)}${d.session_only ? '<span class="tag" title="Downloaded to the server for this session; deleted when it ends">session</span>' : ''}</div>${sub ? `<div class="ls">${esc(sub)}</div>` : ''}</div>
        <div class="lact">${e.sty ? `<button data-act="sty2" title="Change style and symbology" aria-label="Change style of ${esc(name)}" aria-expanded="${open}">${ICON.style}</button>` : '<span class="lgap" aria-hidden="true"></span>'}<button data-act="vis" title="${e.visible ? 'Hide' : 'Show'}" aria-label="${e.visible ? 'Hide' : 'Show'} layer">${e.visible ? ICON.eye : ICON.eyeOff}</button><button data-act="zoom" title="Zoom to layer" aria-label="Zoom to layer">${ICON.zoom}</button>${dl}<button data-act="rm" title="Remove" aria-label="Remove layer">${ICON.x}</button></div></div>${open ? `<div class="lsty-ed" data-for="${esc(d.id)}" role="group" aria-label="Style of ${esc(name)}">${styleEditor(e)}</div>` : ''}`;
    }).join('') + removedHTML;
    wireRemoved();
    $$('.lrow', list).forEach((row) => {
      const id = row.dataset.id;
      row.querySelector('[data-act=zoom]').onclick = () => fit(state.layers.get(id)?.d.bbox);
      row.querySelector('[data-act=vis]').onclick = () => toggleLayer(id);
      row.querySelector('[data-act=rm]').onclick = () => removeByUser(id);
      const toggleStyle = () => { state.styleOpen = state.styleOpen === id ? null : id; renderLayerList(); };
      row.querySelector('[data-act=sty]').onclick = toggleStyle;
      const sty2 = row.querySelector('[data-act=sty2]'); if (sty2) sty2.onclick = toggleStyle; // the palette button opens the same editor
    });
    $$('.lsty-ed', list).forEach((box) => { const e = state.layers.get(box.dataset.for); if (e && e.sty) wireStyleEditor(box, e); });
    if (state.gisMode) loadGeoLibre();
  }
  function thumbSVG(fc, color) {
    const feats = (fc && fc.features) || []; if (!feats.length) return '';
    let w0 = Infinity, w1 = -Infinity, s0 = Infinity, s1 = -Infinity;
    const walk = (c, fn) => { if (typeof c[0] === 'number') fn(c); else c.forEach((x) => walk(x, fn)); };
    // Even one detailed polygon can exceed the engine's function argument limit.
    // Accumulate bounds instead of spreading all vertices into Math.min/max.
    feats.slice(0, 400).forEach((f) => f.geometry && walk(f.geometry.coordinates, (p) => {
      if (!Number.isFinite(p[0]) || !Number.isFinite(p[1])) return;
      w0 = Math.min(w0, p[0]); w1 = Math.max(w1, p[0]); s0 = Math.min(s0, p[1]); s1 = Math.max(s1, p[1]);
    }));
    if (!Number.isFinite(w0)) return '';
    const kx = Math.cos(((s0 + s1) / 2) * Math.PI / 180); const W = 64, H = 48, pad = 4;
    const sc = Math.min((W - 2 * pad) / Math.max((w1 - w0) * kx, 1e-9), (H - 2 * pad) / Math.max(s1 - s0, 1e-9));
    const X = (x) => (pad + (x - w0) * kx * sc + ((W - 2 * pad) - (w1 - w0) * kx * sc) / 2).toFixed(1);
    const Y = (y) => (H - pad - (y - s0) * sc - ((H - 2 * pad) - (s1 - s0) * sc) / 2).toFixed(1);
    let path = '', dots = '';
    const ring = (r) => { const step = Math.max(1, Math.floor(r.length / 60)); path += 'M' + r.filter((_, i) => i % step === 0).map((p) => X(p[0]) + ',' + Y(p[1])).join('L'); };
    feats.slice(0, 400).forEach((f) => {
      const g = f.geometry; if (!g) return;
      if (g.type === 'Polygon') ring(g.coordinates[0]); else if (g.type === 'MultiPolygon') g.coordinates.forEach((p) => ring(p[0]));
      else if (g.type === 'LineString') ring(g.coordinates); else if (g.type === 'MultiLineString') g.coordinates.forEach(ring);
      else if (g.type === 'Point') dots += `<circle cx="${X(g.coordinates[0])}" cy="${Y(g.coordinates[1])}" r="1.4" fill="${color}"/>`;
    });
    return `<svg class="thumb-svg" viewBox="0 0 ${W} ${H}"><path d="${path}" fill="${color}" fill-opacity=".18" stroke="${color}" stroke-width="1"/>${dots}</svg>`;
  }

  // ------------------------------------------------------------------ chat
  const msgs = $('#msgs');
  function scrollChat() { const t = $('#tab-chat'); t.scrollTop = t.scrollHeight; }
  function userMsg(text, tag) {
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
        const unsure = x.best && x.uncertain ? `<p class="muted small">Not yet certain: ${esc(x.uncertain)}</p>` : '';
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
  function closeTour() { local.set('yf_tour_seen', '1'); $('#tour').close(); }
  $('#tour').addEventListener('cancel', () => local.set('yf_tour_seen', '1'));
  $('#tourSkip').onclick = closeTour; $('#tourBack').onclick = () => { tourStep--; showTourStep(); };
  $('#tourNext').onclick = () => { if (tourStep === 3) closeTour(); else { tourStep++; showTourStep(); } };
  $('#tourDemo').onclick = () => { closeTour(); playDemo('refine_student'); };
  $('#tourRefine').onchange = () => setRefine($('#tourRefine').checked); $('#takeTour').onclick = openTour;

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
        m.pill('data', `<b>Data</b> ${good} of ${state.picks.length} fit${likely ? `, ${likely} likely` : ''}`, () => switchTab('data'));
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
        if (!m.failed && m.el && (state.picks || []).length) takeawayRow(m);
        if (!m.failed && m.el) {
          if (m.mode === 'paid' && state.graph) {
            (state.paidSearched ||= new Set()).add(state.graph.question); renderData();
          } else paidNote(m);
        }
        if (m.scopeSet && !m.failed && m.el) earthNote(m);
        if (m.graphQuestion && !m.failed && m.el) {
          $$('.refine-row', msgs).forEach((r) => r.classList.add('used'));
          const row = directionChips(m.graphQuestion, false); row.classList.add('refine-row'); m.tail.appendChild(row);
        }
        m.model = String(ev.model || '').replace(/^recorded\s*·\s*/, '') || undefined; // the model that answered, for the feedback row
        if (!m.fb && state.conv && !m.failed) feedbackRow(m); // a failed turn is not an answer to rate
      } break;
      default: break;
    }
  }

  // The main takeaway: under the latest complete answer with datasets, the research guide (full or short) and Share.
  // Both reuse the guide and the consent-based share below; nothing here calls the model.
  function takeawayRow(m) {
    $$('.takeaway', msgs).forEach((r) => r.remove());
    const row = m.seg('takeaway');
    row.innerHTML = `<button type="button" class="btn primary" data-t="guide" title="${esc(GUIDE_TIP)}">Save research guide</button><button type="button" class="btn ghost" data-t="short" title="${esc(SHORT_TIP)}">Short version</button><button type="button" class="btn ghost" data-t="share" title="Copy a link to a copy of this conversation (you are asked first)">Share</button>`;
    $('[data-t=guide]', row).onclick = () => guideOpen(false);
    $('[data-t=short]', row).onclick = () => guideOpen(true);
    $('[data-t=share]', row).onclick = shareNow;
  }
  function shareNow() {
    if (!state.conv?.turns.length || state.busy || state.restoring) { toast('Wait for the current answer to finish.'); return; }
    copyProjectLink().catch((err) => toast(err.message));
  }

  // ------------------------------------------------------------------ frame tab
  // Influence graph in Research Architect's style (app_v2/static/app_v2.js): node colour by graph role
  // (source green, internal sky blue, sink violet), labels below on white chips, springy edges, data
  // coverage as transparency, dagre top-down layout, hover and tap-to-focus, a pulse on the outcome.
  // One change: coverage fades the circle, not the label, so factors without data stay readable.
  // The layout extras are not part of the first page load: the layered layouts (dagre) load once a graph arrives, the
  // elastic one (webcola, which must load before cytoscape-cola) when it is chosen. Until they are there, and if a CDN
  // does not answer, the graph is drawn with a built-in layout and laid out again when the extra arrives.
  const GRAPH_LIBS = {
    dagre: ['https://cdnjs.cloudflare.com/ajax/libs/dagre/0.8.5/dagre.min.js', 'https://cdn.jsdelivr.net/npm/cytoscape-dagre@2.5.0/cytoscape-dagre.min.js'],
    cola: ['https://cdn.jsdelivr.net/npm/webcola@3.4.0/WebCola/cola.min.js', 'https://cdn.jsdelivr.net/npm/cytoscape-cola@2.5.1/cytoscape-cola.min.js'],
  };
  const graphLibLoads = {};
  const graphLibReady = (name) => (name === 'dagre' ? !!window.cytoscapeDagre : name === 'cola' ? !!window.cytoscapeCola : true);
  const loadScript = (src) => new Promise((ok, fail) => {
    const s = document.createElement('script'); s.src = src; s.async = false; s.onload = ok; s.onerror = () => { s.remove(); fail(new Error(src)); };
    document.head.appendChild(s);
  });
  function graphLib(name) {
    if (!GRAPH_LIBS[name] || graphLibReady(name)) return Promise.resolve();
    return graphLibLoads[name] ||= GRAPH_LIBS[name].reduce((p, src) => p.then(() => loadScript(src)), Promise.resolve()).then(() => {
      try { cytoscape.use(name === 'dagre' ? window.cytoscapeDagre : window.cytoscapeCola); } catch { /* the plugin registered itself */ }
    }).catch((err) => { console.warn('graph layout not loaded', err.message); graphLibLoads[name] = null; }); // try again next time
  }
  const layoutLib = (name) => (String(name).startsWith('dagre') ? 'dagre' : name === 'cola' ? 'cola' : '');
  // Layouts offered in the Frame tab, as in Research Architect (applyLayout in app_v2.js), plus left-to-right layers.
  const LAYOUT_NAMES = ['dagre-tb', 'dagre-lr', 'cola', 'cose', 'breadthfirst', 'concentric', 'circle', 'grid'];
  // phones start with left-to-right layers: the factors stack down the tall, narrow canvas instead of shrinking to fit one row
  state.layout = LAYOUT_NAMES.includes(local.get('yf_layout')) ? local.get('yf_layout') : innerWidth <= 720 ? 'dagre-lr' : 'dagre-tb';
  function layoutOpts(name, animate) {
    const anim = { animate, animationDuration: 300, fit: true, padding: 22 };
    const dagre = (dir) => ({ name: 'dagre', rankDir: dir, ranker: 'tight-tree', nodeSep: dir === 'LR' ? 18 : 28, rankSep: dir === 'LR' ? 90 : 64,
      edgeSep: 14, nodeDimensionsIncludeLabels: true, ...anim });
    return {
      'dagre-tb': dagre('TB'), 'dagre-lr': dagre('LR'),
      // cola with infinite: edges act like springs and the graph follows when a node is dragged
      cola: { name: 'cola', animate: true, refresh: 1, infinite: true, fit: false, nodeSpacing: 34, edgeLength: 120,
        edgeSymDiffLength: 24, maxSimulationTime: 1500, avoidOverlap: true, handleDisconnected: true, nodeDimensionsIncludeLabels: true },
      cose: { name: 'cose', idealEdgeLength: 100, nodeRepulsion: 8000, nodeDimensionsIncludeLabels: true, ...anim },
      breadthfirst: { name: 'breadthfirst', directed: true, spacingFactor: 1.25, nodeDimensionsIncludeLabels: true, ...anim },
      concentric: { name: 'concentric', concentric: (n) => (n.data('target') ? 3 : n.data('core') ? 2 : 1), levelWidth: () => 1,
        minNodeSpacing: 34, avoidOverlap: true, startAngle: -Math.PI / 2, nodeDimensionsIncludeLabels: true, ...anim },
      circle: { name: 'circle', avoidOverlap: true, nodeDimensionsIncludeLabels: true, ...anim },
      grid: { name: 'grid', avoidOverlap: true, nodeDimensionsIncludeLabels: true, ...anim },
    }[name];
  }
  function runLayout(cy, name, animate) {
    if (state.cyLive) { try { state.cyLive.stop(); } catch { /* already stopped */ } state.cyLive = null; }
    if (!layoutOpts(name, animate)) name = 'dagre-tb';
    let opts = layoutOpts(name, animate);
    if (!graphLibReady(opts.name)) { // not loaded yet: a built-in layout now, the chosen one when its script arrives
      graphLib(opts.name).then(() => { if (state.cy === cy && !cy.destroyed() && state.layout === name && graphLibReady(opts.name)) runLayout(cy, name, false); });
      opts = layoutOpts(opts.name === 'cola' ? 'cose' : 'concentric', false); // not animated: nothing left running when the real one starts
    }
    try {
      const l = cy.layout(opts); l.run();
      state.cyLive = l; // stopped before the next layout or when the graph is drawn again (cola runs on; an animation may too)
      if (!(opts.name === 'cola' && opts.infinite) && !opts.fit) cy.fit(undefined, 22);
    } catch (err) { console.warn('layout failed', name, err); cy.layout(layoutOpts('concentric', false)).run(); }
  }
  $('#layoutSel').value = state.layout;
  $('#layoutSel').onchange = (e) => {
    state.layout = e.target.value; local.set('yf_layout', state.layout);
    if (state.cy && !state.cy.destroyed()) runLayout(state.cy, state.layout, true); else graphLib(layoutLib(state.layout));
  };
  $('#btnFitGraph').onclick = () => { if (state.cy && !state.cy.destroyed()) state.cy.animate({ fit: { padding: 22 } }, { duration: 250 }); };
  const RA_STYLE = [
    { selector: 'node', style: {
      'background-color': '#93c5fd', 'background-opacity': 0.95, label: 'data(label)', color: '#0f172a',
      'text-valign': 'bottom', 'text-halign': 'center', 'text-margin-y': 4, 'text-wrap': 'wrap', 'text-max-width': 110,
      'text-background-color': '#ffffff', 'text-background-opacity': 0.78, 'text-background-padding': 3, 'text-background-shape': 'roundrectangle',
      'font-size': 11, 'font-family': 'Inter, system-ui, sans-serif', 'font-weight': 600,
      width: 'mapData(len, 0, 30, 16, 34)', height: 'mapData(len, 0, 30, 16, 34)',
      'border-width': 2, 'border-color': '#fff', 'underlay-shape': 'ellipse', 'overlay-shape': 'ellipse', 'overlay-opacity': 0,
      'transition-property': 'background-color, background-opacity, border-color, border-width, opacity, overlay-opacity, overlay-padding',
      'transition-duration': '180ms', 'transition-timing-function': 'ease-out' } },
    { selector: 'node[core = 1]', style: { 'border-color': '#334155' } },
    { selector: 'node[role = "source"]', style: { 'background-color': '#6ee7b7' } },
    { selector: 'node[role = "sink"]', style: { 'background-color': '#c4b5fd', 'border-color': '#a78bfa', 'border-width': 3, 'overlay-color': '#6d28d9' } },
    { selector: 'node[?target]', style: { 'overlay-color': '#2563eb' } },
    { selector: 'edge', style: {
      'line-color': '#94a3b8', 'target-arrow-color': '#94a3b8', 'target-arrow-shape': 'triangle',
      'curve-style': 'unbundled-bezier', 'control-point-distances': [-12, 12], 'control-point-weights': [0.25, 0.75],
      width: 1.5, opacity: 0.65, 'arrow-scale': 0.95,
      'transition-property': 'line-color, target-arrow-color, width, opacity', 'transition-duration': '140ms', 'transition-timing-function': 'ease-out' } },
    // data coverage (Research Architect's opacities: covered 1, partial 0.5, uncovered 0.18)
    // factors without data: a pale fill and a dashed outline (at 0.18 alone they were nearly invisible)
    { selector: 'node.cov-partial', style: { 'background-opacity': 0.55, 'border-opacity': 0.7 } },
    { selector: 'node.cov-uncovered', style: { 'background-opacity': 0.3, 'border-style': 'dashed', 'border-opacity': 0.9, color: '#475569' } },
    { selector: 'node.cov-uncovered[core != 1][role != "sink"]', style: { 'border-color': '#94a3b8', 'border-width': 1.5 } },
    { selector: 'edge.cov-covered-edge', style: { opacity: 0.95 } },
    { selector: 'edge.cov-partial-edge', style: { opacity: 0.66 } },
    { selector: 'edge.cov-uncovered-edge', style: { opacity: 0.42 } },
    // links Y-finder compared on the preview data, labelled with the statistic
    { selector: 'edge.tested', style: { label: 'data(rl)', 'font-size': 10, 'font-weight': 700, color: '#00356b', 'text-background-color': '#ffffff',
      'text-background-opacity': 0.95, 'text-background-padding': 2, 'text-background-shape': 'roundrectangle', 'text-border-width': 1,
      'text-border-color': '#c3cfdf', 'text-border-opacity': 1, 'line-color': '#286dc0', 'target-arrow-color': '#286dc0', width: 2.6, opacity: 1 } },
    { selector: 'edge.indirect', style: { 'line-style': 'dashed', 'line-dash-pattern': [6, 4], 'curve-style': 'bezier' } },
    // interaction states follow the analytical symbology, as in Research Architect
    { selector: 'node.dim', style: { opacity: 0.25, 'background-color': '#cccccc' } },
    { selector: 'edge.dim', style: { opacity: 0.15, 'line-color': '#dddddd', 'target-arrow-color': '#dddddd' } },
    { selector: 'node.dim-strong', style: { opacity: 0.15, 'background-color': '#cccccc' } },
    { selector: 'edge.dim-strong', style: { opacity: 0.10, 'line-color': '#dddddd', 'target-arrow-color': '#dddddd' } },
    { selector: 'node.is-hover', style: { 'overlay-color': '#6366f1', 'overlay-opacity': 0.12, 'overlay-padding': 4 } },
    { selector: 'node:selected, node.anchor', style: { 'overlay-color': '#e8590c', 'overlay-opacity': 0.22, 'overlay-padding': 7 } },
    { selector: 'edge.is-hover', style: { 'line-color': '#6366f1', 'target-arrow-color': '#6366f1', width: 2.5, opacity: 1 } },
    { selector: 'edge:selected, edge.anchor', style: { 'line-color': '#e8590c', 'target-arrow-color': '#e8590c', width: 4, opacity: 1 } },
  ];
  function graphElements(g, withCoverage) {
    const indeg = {}, outdeg = {};
    g.edges.forEach((e) => { outdeg[e.source] = (outdeg[e.source] || 0) + 1; indeg[e.target] = (indeg[e.target] || 0) + 1; });
    const cov = Object.fromEntries(g.nodes.map((n) => [n.id, n.data_coverage || 'uncovered']));
    const nodes = g.nodes.map((n) => {
      const i = indeg[n.id] || 0, o = outdeg[n.id] || 0;
      const role = i === 0 && o > 0 ? 'source' : o === 0 && i > 0 ? 'sink' : 'internal'; // Research Architect's tagNodeRoles
      return { data: { id: n.id, label: n.label, len: String(n.label || '').length, role, kind: n.role, core: n.core ? 1 : 0,
        target: n.role === 'outcome' || n.id === g.outcome }, classes: withCoverage ? 'cov-' + cov[n.id] : '' };
    });
    const tested = {};
    xFindings().forEach((f) => { if (f.edge && f.rho != null) tested[f.edge.join('>')] = f; });
    const lab = (f) => `${f.chart && f.chart.type === 'groups' ? 'effect' : 'ρ'} ${f.rho > 0 ? '+' : ''}${f.rho}`;
    const edges = g.edges.map((e, i) => {
      const a = cov[e.source], b = cov[e.target];
      const cls = !withCoverage ? '' : a === 'uncovered' || b === 'uncovered' ? 'cov-uncovered-edge' : a === 'partial' || b === 'partial' ? 'cov-partial-edge' : 'cov-covered-edge';
      const t = tested[e.source + '>' + e.target]; if (t) delete tested[e.source + '>' + e.target];
      return { data: { id: 'e' + i, source: e.source, target: e.target, note: e.note, rl: t ? lab(t) : '' }, classes: cls + (t ? ' tested' : '') };
    });
    const ids = new Set(g.nodes.map((n) => n.id));
    Object.values(tested).forEach((f, i) => { if (ids.has(f.edge[0]) && ids.has(f.edge[1])) edges.push({ data: { id: 'x' + i, source: f.edge[0], target: f.edge[1], note: `Compared on the previews through other factors: ${f.headline}`, rl: lab(f) }, classes: 'tested indirect' }); });
    return nodes.concat(edges);
  }
  function destroyGraph() {
    clearInterval(state.cyPulse);
    if (state.cyLive) { try { state.cyLive.stop(); } catch { /* already stopped */ } state.cyLive = null; }
    if (state.cy) { state.cy.destroy(); state.cy = null; }
  }
  function renderGraphReading() {
    const box = $('#graphReading'), g = state.graph;
    box.hidden = !(g && g.nodes && g.nodes.length);
    if (box.hidden) { box.replaceChildren(); return; }
    const els = graphElements(g, !!state.picks?.length);
    const outcome = g.nodes.find((n) => els.some((e) => e.data.id === n.id && e.data.target === true))
      || g.nodes.find((n) => !g.edges.some((e) => e.source === n.id));
    if (!outcome) { box.hidden = true; box.replaceChildren(); return; }
    const label = (id) => g.nodes.find((n) => n.id === id)?.label || id;
    // Hub measure: among factors with a directed path to the outcome, the one with the most
    // distinct factors before it (ancestors) plus after it on the way to the outcome
    // (descendants that still reach the outcome). Counting both keeps a factor at the end
    // of a chain from inheriting its parent's ancestors and winning. At least two
    // ancestors are needed. Ties: the more balanced one (ancestors x descendants), then
    // graph order. Visited sets terminate cycles.
    const reaches = (start, end) => {
      const seen = new Set([start]), todo = [start];
      while (todo.length) {
        const at = todo.pop();
        for (const e of g.edges.filter((e) => e.source === at)) {
          if (e.target === end) return true;
          if (!seen.has(e.target)) { seen.add(e.target); todo.push(e.target); }
        }
      }
      return false;
    };
    const factors = g.nodes.filter((n) => n.id !== outcome.id);
    const onWay = factors.filter((n) => reaches(n.id, outcome.id));
    const hubs = onWay.map((n) => {
      const up = factors.filter((a) => a.id !== n.id && reaches(a.id, n.id)).length;
      const down = onWay.filter((d) => d.id !== n.id && reaches(n.id, d.id)).length;
      return {n, up, down};
    }).filter((h) => h.up >= 2).sort((a, b) => (b.up + b.down) - (a.up + a.down) || b.up * b.down - a.up * a.down);
    const hub = hubs[0];
    const hubLine = !hub ? '' : ` ${esc(hub.n.label)} is the hub: ${hub.up} factors lead into it${hub.down
      ? `, and it leads to ${hub.down} other${hub.down === 1 ? '' : 's'}` : ''} on the way to the outcome.`;
    let html = `<p><b>Reading the graph.</b> ${esc(outcome.label)} is the outcome.${hubLine}</p>`;
    if (!state.picks?.length) { box.innerHTML = html; return; }
    // Use the rendered tested edges, including its latest-per-pair selection and
    // label, so this box cannot disagree with the graph's numbers.
    const findings = xFindings();
    const tested = els.filter((e) => String(e.classes || '').includes('tested')).map((e) => ({e,
      f: [...findings].reverse().find((f) => f.edge?.[0] === e.data.source && f.edge?.[1] === e.data.target)
    })).filter(({f}) => Number.isFinite(f?.rho)).sort((a, b) => Math.abs(b.f.rho) - Math.abs(a.f.rho)).slice(0, 4);
    if (tested.length) {
      const clauses = tested.map(({e, f}) => {
        const v = Math.abs(f.rho), groups = f.chart?.type === 'groups';
        const strength = v < .1 ? 'no clear' : v < .3 ? 'a weak' : v < .5 ? 'a moderate' : 'a strong';
        const kind = groups ? 'difference' : 'relationship';
        const direction = f.rho === 0 ? '' : groups ? `; ${f.rho > 0 ? 'higher' : 'lower'} inside`
          : `; higher ${esc(label(e.data.source))} goes with ${f.rho > 0 ? 'higher' : 'lower'} ${esc(label(e.data.target))}`;
        return `${esc(label(e.data.source))} → ${esc(label(e.data.target))} shows ${strength} ${kind}${direction} (${esc(e.data.rl)})${Number.isFinite(f.n) ? ` across ${f.n} places` : ''}${e.classes.includes('indirect') ? ', compared through other factors' : ''}.`;
      });
      html += `<p><b>Checked on the previews:</b> ${clauses.join(' ')}</p>`;
    }
    const coverage = (n) => n.data_coverage || 'uncovered';
    const count = (kind) => g.nodes.filter((n) => coverage(n) === kind).length;
    const missing = g.nodes.filter((n) => n.core && coverage(n) === 'uncovered');
    const outcomeMissing = coverage(outcome) === 'uncovered';
    const search = outcomeMissing ? outcome : missing[0];
    const nc = count('covered'), np = count('partial'), nu = count('uncovered');
    const parts = [nc ? `${nc} factor${nc === 1 ? '' : 's'} fully covered` : '', np ? `${np} partly covered` : '',
      nu ? `${nu} with no data yet` : ''].filter(Boolean);
    const tally = nc ? parts.join(', ') : `no factor is fully covered yet${parts.length ? '; ' + parts.join(', ') : ''}`;
    html += `<p><b>Data:</b> ${tally[0].toUpperCase() + tally.slice(1)}.${outcomeMissing
      ? ` The outcome itself has no data. The question can't be tested end to end until ${esc(outcome.label)} has data.`
      : missing.length ? ` Core factors without data: ${missing.slice(0, 3).map((n) => esc(n.label)).join(', ')}.`
      : ' Every core factor has data.'}</p>`;
    if (search) html += `<button class="btn" type="button"${state.busy ? ' disabled' : ''}>Search data for ${esc(search.label)}</button>`;
    if (state.explore?.synthesis?.summary && !xStale()) html += '<a href="#tab-insights">See what the findings suggest in Insights</a>';
    box.innerHTML = html;
    const button = box.querySelector('button');
    if (button) button.onclick = () => send(`Find data for "${search.label}": ${search.observable || search.label}`);
    const link = box.querySelector('a');
    if (link) link.onclick = (e) => { e.preventDefault(); switchTab('insights'); };
  }
  function renderGraph() {
    renderGraphReading(); renderStudiesEntry();
    if (state.explore) { state.xWasOld = xStale(); renderInsights(); } // a new graph makes earlier findings stale
    const g = state.graph; const has = !!(g && g.nodes && g.nodes.length);
    $('#graphEmpty').hidden = has; $('#graph').hidden = !has; $('#graphLegend').hidden = !has; $('#frameActions').hidden = !has; $('#graphBar').hidden = !has;
    if (!has) return;
    graphLib(layoutLib(state.layout)); // fetched while the answer is read, so the Frame tab opens with the chosen layout
    $('#btnGraphml').href = `api/session/${encodeURIComponent(state.sid)}/graph.graphml`;
    const withCov = (state.picks || []).length > 0; // coverage is shown once datasets have been checked
    const els = graphElements(g, withCov);
    $('#covLegend').hidden = !withCov;
    $('#testedLegend').hidden = !els.some((e) => e.classes && String(e.classes).includes('tested'));
    ['covered', 'partial', 'uncovered'].forEach((k) => { $(`#covLegend [data-c="${k}"]`).textContent = g.nodes.filter((n) => (n.data_coverage || 'uncovered') === k).length; });
    const draw = () => {
      destroyGraph();
      const cy = state.cy = cytoscape({ container: $('#graph'), elements: els, style: RA_STYLE, wheelSensitivity: 0.25, minZoom: 0.25, maxZoom: 3, layout: { name: 'preset' } });
      runLayout(cy, state.layout, false);
      const clear = () => cy.elements().removeClass('dim dim-strong anchor');
      cy.on('mouseover', 'node', (e) => { e.target.addClass('is-hover'); e.target.connectedEdges().addClass('is-hover'); });
      cy.on('mouseout', 'node', (e) => { e.target.removeClass('is-hover'); e.target.connectedEdges().removeClass('is-hover'); });
      cy.on('mouseover', 'edge', (e) => e.target.addClass('is-hover'));
      cy.on('mouseout', 'edge', (e) => e.target.removeClass('is-hover'));
      cy.on('tap', 'node', (e) => { // focus the node and its neighbours
        const node = e.target; const keep = new Set(node.neighborhood('node').add(node).map((n) => n.id()));
        cy.batch(() => {
          clear(); node.removeStyle();
          cy.nodes().forEach((n) => { if (!keep.has(n.id())) n.addClass('dim'); });
          cy.edges().forEach((ed) => { if (!keep.has(ed.source().id()) || !keep.has(ed.target().id())) ed.addClass('dim'); });
          node.addClass('anchor');
        });
        showNode(node.id());
      });
      cy.on('tap', 'edge', (e) => {
        const ed = e.target; const ends = new Set([ed.source().id(), ed.target().id()]);
        cy.batch(() => {
          clear();
          cy.nodes().forEach((n) => { if (!ends.has(n.id())) n.addClass('dim-strong'); });
          cy.edges().forEach((x) => { if (x.id() !== ed.id()) x.addClass('dim-strong'); });
          ed.addClass('anchor');
        });
        const lab = (id) => (g.nodes.find((n) => n.id === id) || {}).label || id;
        $('#nodeInfo').hidden = false; $('#nodeInfo').innerHTML = `<h4>${esc(lab(ed.data('source')))} → ${esc(lab(ed.data('target')))}</h4>${esc(ed.data('note') || '')}`;
      });
      cy.on('tap', (e) => { if (e.target === cy) { clear(); cy.elements().unselect(); $('#nodeInfo').hidden = true; } });
      // the gentle pulse on the outcome (the research target), only while the Frame tab is open
      const calm = window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches; // no pulse for reduced motion
      state.cyPulse = calm ? null : setInterval(() => {
        if (cy.destroyed() || !$('#tab-frame').classList.contains('on')) return;
        const t = cy.$('node[?target]').not('.anchor'); if (!t.length) return;
        t.animate({ style: { 'overlay-opacity': 0.16, 'overlay-padding': 7 } }, { duration: 700, easing: 'ease-out',
          complete: () => t.animate({ style: { 'overlay-opacity': 0, 'overlay-padding': 0 } }, { duration: 1100, easing: 'ease-in' }) });
      }, 2500);
    };
    if ($('#tab-frame').classList.contains('on')) draw(); else state.drawGraph = draw;
  }
  function showNode(id) {
    const n = state.graph.nodes.find((x) => x.id === id); if (!n) return;
    const ps = state.picks.filter((p) => (p.factors || []).includes(id));
    $('#nodeInfo').hidden = false;
    $('#nodeInfo').innerHTML = `<h4>${esc(n.label)} <span class="muted small">${esc(n.role)}${n.core ? ' · core' : ''}</span></h4>
      <div><span class="muted">Observe:</span> ${esc(n.observable || '')}</div>
      <div style="margin-top:4px">${ps.length ? ps.map((p) => `<div><span class="fitdot ${esc(p.fit.overall)}" style="display:inline-block"></span> ${esc(p.title)}</div>`).join('') : '<span class="muted">No dataset linked yet. Ask Y-finder to search for it.</span>'}</div>`;
  }
  function renderScope() {
    if (state.explore) renderInsights(); // a new area, years or unit makes earlier findings stale
    const s = state.scope; const el = $('#scopeCard'); el.hidden = !s; if (!s) return;
    const a = new Set(s.assumed || []); const tag = (k) => a.has(k) ? '<span class="assumed" title="Y-finder chose this default; edit it if it is wrong">default</span>' : '';
    el.innerHTML = `<h4>Scope <button class="btn primary" id="scopeSave" type="button">Update fit</button></h4>
      <div class="scope-grid">
        <label>Area${tag('extent')}</label><div>${esc(s.extent_name || '')} <a href="#" id="scopeZoom" class="small">zoom</a>${earthUrl(s.bbox) ? ` · <a href="${esc(earthUrl(s.bbox))}" id="scopeEarth" class="small" target="_blank" rel="noopener" title="${esc(EARTH_TIP)}">past images (Google Earth)</a>` : ''}</div>
        <label for="sc_t0">From${tag('time')}</label><input id="sc_t0" value="${esc(s.time_start || '')}" placeholder="YYYY or YYYY-MM-DD">
        <label for="sc_t1">To</label><input id="sc_t1" value="${esc(s.time_end || '')}" placeholder="YYYY or YYYY-MM-DD">
        <label for="sc_res">Detail (m)${tag('resolution')}</label><input id="sc_res" type="number" min="0" step="any" value="${esc(s.spatial_resolution_m ?? '')}" placeholder="blank = reporting units">
        <label for="sc_unit">Unit${tag('unit')}</label><input id="sc_unit" value="${esc(s.unit_of_analysis || '')}">
        <label>Frequency${tag('frequency')}</label><div>${esc(s.temporal_frequency || '')}</div>
      </div>${s.rationale ? `<div class="muted small" style="margin-top:6px">${esc(s.rationale)}</div>` : ''}`;
    $('#scopeZoom').onclick = (e) => { e.preventDefault(); fit(s.bbox); };
    $('#scopeSave').onclick = async () => {
      try {
        const r = await fetch(`api/session/${encodeURIComponent(state.sid)}/scope`, { method: 'POST', headers: headers(), body: JSON.stringify({
          time_start: $('#sc_t0').value, time_end: $('#sc_t1').value, spatial_resolution_m: $('#sc_res').value, unit_of_analysis: $('#sc_unit').value }) });
        const j = await r.json(); if (!r.ok) throw new Error(j.error);
        state.scope = j.scope; state.picks = j.picks; state.graph = j.graph; renderScope(); renderData(); renderGraph(); toast('Scope updated. Fit labels re-checked.');
        watchPreviews(false);
        if (state.conv) {
          const t = convTurn(null);
          [{ type: 'scope', scope: j.scope }, j.graph && { type: 'graph', graph: j.graph }, { type: 'recommendations', picks: j.picks, methods: state.methods, next_steps: state.nextSteps }]
            .filter(Boolean).forEach((e) => convRecord(t, e));
          convSave();
        }
      } catch (err) { toast(err.message); }
    };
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
  function renderMatrix(ps) {
    if (!ps.length) { $('#matrix').innerHTML = ''; return; }
    const cell = (x) => `<td title="${esc(x?.reason || '')}"><span class="fitdot ${esc(x?.label || 'unknown')}"></span></td>`;
    $('#matrix').innerHTML = `<table class="matrix"><thead><tr><th>Dataset</th><th>Area</th><th>Time</th><th>Detail</th><th title="Overall fit: the weakest of area, time and detail. Likely: fits on what the metadata say, but something your study asks for is not stated">Fit</th><th>Access</th></tr></thead><tbody>${
      ps.map((p) => `<tr><td data-ref="${esc(p.ref)}" title="${esc(p.title)}">${esc(p.title)}</td>${cell(p.fit.extent)}${cell(p.fit.time)}${cell(p.fit.resolution)}${cell({ label: p.fit.overall, reason: p.fit.overall_reason || fitLabel[p.fit.overall] })}<td>${badge(p.fit.access?.label || 'unknown', { open: 'Open', yale: 'Yale', request: 'Reg.', paid: 'Paid' }[p.fit.access?.label] || '?', p.fit.access?.reason)}</td></tr>`).join('')}</tbody></table>`;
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
        const likely = !worst && p.fit.overall === 'likely' && p.fit.overall_reason; // what the metadata leave out
        const one = (worst ? worst.reason : likely ? likely : !unknown.length ? (tableNoDetail ? `Fits your ${list(goods) || 'question'} (a table)` : 'Fits your area, time and detail')
          : goods.length ? `Fits your ${list(goods)}; ${list(unknown)} not listed` : 'Details not listed; check the source');
        const reasons = ['extent', 'time', 'resolution'].map((k) => p.fit[k]).filter((x) => x && x.label !== 'unknown').map((x) => `<li>${esc(x.reason)}</li>`).join('');
        const url = safeUrl(p.url); const acc = p.fit.access?.label || 'unknown';
        html += `<div class="dcard ${p.fit.overall === 'poor' ? 'poorfit' : ''}" data-ref="${esc(p.ref)}">
          <div class="t"><span class="fitdot ${esc(p.fit.overall)}"></span><span class="tt" title="${esc(p.title)}">${esc(p.title)}</span>${p.data_type === 'table' ? '<span class="tbl-badge" title="Non-spatial data: a table (statistics, survey, records). It is joined to a map when it has place codes.">Table</span>' : ''}${acc !== 'open' && acc !== 'unknown' ? badge(acc, accessLabel[acc], p.fit.access?.reason) : ''}${p.verified === 'unverified' ? badge('poor', 'Not verified', verifiedText.unverified) : ''}<span class="chev">›</span></div>
          <div class="src">${esc([srcName(p.source), p.resolution, p.time].filter(Boolean).join(' · '))}</div>
          <div class="one ${esc(worst ? worst.label : likely ? 'likely' : unknown.length ? 'unknown' : p.fit.overall)}">${esc(one)}</div>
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
      (ps.length ? `<div class="data-foot"><button class="btn primary" id="btnGuide" title="${esc(GUIDE_TIP)}">Save research guide</button><button class="btn" id="btnGuideShort" title="${esc(SHORT_TIP)}">Short version</button><button class="btn" id="btnWatch" title="Search again on a schedule and post updates to a private link">Keep looking for me</button>
        <button class="btn" id="btnConsult" title="One-page summary to take to a data consultant">Summary for a consultant</button></div>` : '');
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
    const fitWord = { good: 'fits your scope', likely: 'likely fits your scope', partial: 'partly fits your scope' };
    const lc = (t) => t.charAt(0).toLowerCase() + t.slice(1);
    const L = [`# Research guide, short version: ${g.question || (state.conv || {}).title || 'your question'}`, '',
      `Prepared with Y-finder on ${today}. Y-finder is a research prototype: confirm access routes with each data provider before relying on them.`, '',
      `Scope: ${s.extent_name || 'area not set'}; ${s.time_start || '?'} to ${s.time_end || '?'}; ${s.spatial_resolution_m ? s.spatial_resolution_m + ' m detail' : 'reporting units'}${s.unit_of_analysis ? `; unit: ${s.unit_of_analysis}` : ''}.`, '',
      '## Best sources', ''];
    if (!best.length) L.push('No source fits the scope yet.');
    best.forEach((p) => {
      const note = p.fit.overall === 'likely' && p.fit.overall_reason ? ` (${lc(p.fit.overall_reason.replace(/^Likely fit:\s*/, ''))})`
        : p.fit.overall === 'partial' ? ` (${lc((['extent', 'time', 'resolution'].map((k) => p.fit[k]).find((x) => x && x.label === 'partial') || {}).reason || 'check the details')})` : '';
      const url = safeUrl(p.url);
      L.push(`- **${p.title}** (${srcName(p.source) || 'source not named'}): ${fitWord[p.fit.overall]}${note}.${p.fit.access?.reason ? ` Access: ${p.fit.access.reason}.` : ''}${url ? ` <${url}>` : ''}`);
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
      if (ps.some((p) => (p.fit || {}).overall === 'likely')) L.push('"Fits" means the metadata confirm the area, years and detail your study asks for. "Likely fits" means what they state fits, but something your study asks for is not stated; confirm it with the provider.', '');
      ps.forEach((p) => {
        const reasons = ['extent', 'time', 'resolution'].map((k) => dim(p, k)).filter(Boolean);
        const url = safeUrl(p.url);
        L.push(`### ${p.title}${p.data_type === 'table' ? ' (table)' : ''}`);
        L.push(`${[srcName(p.source), p.resolution, p.time].filter(Boolean).join(' · ')}${url ? `  \n<${url}>` : ''}`);
        const fitWord = { good: 'fits your scope', likely: 'likely fits your scope', partial: 'partly fits your scope', poor: 'a poor fit for your scope' }[(p.fit || {}).overall] || 'not checked';
        const lc = (t) => t.charAt(0).toLowerCase() + t.slice(1);
        const unstated = (p.fit || {}).overall === 'likely' && p.fit.overall_reason ? `; ${lc(p.fit.overall_reason.replace(/^Likely fit:\s*/, ''))}` : '';
        L.push(`- Fit: ${fitWord}${unstated}${p.verified === 'unverified' ? '; not verified (no search returned this source)' : ''}${reasons.length ? ' (' + reasons.map(lc).join('; ') + ')' : ''}`);
        if (p.fit && p.fit.access && p.fit.access.reason) L.push(`- Access: ${p.fit.access.reason}`);
        if (p.why) L.push(`- Why: ${p.why}`);
        if (p.limitations) L.push(`- Limits: ${p.limitations}`);
        if (p.yale_note) L.push(`- At Yale: ${p.yale_note}`);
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
        ${ups.length ? ups.map((u) => `<div class="mcard"><b>${esc(u.at.slice(0, 10))}</b>${md(u.summary)}${u.new.length ? '<div class="small"><b>New sources:</b><ul>' + u.new.map((n) => `<li>${safeUrl(n.url) ? `<a href="${esc(safeUrl(n.url))}" target="_blank" rel="noopener">${esc(n.title)}</a>` : esc(n.title)} <span class="badge ${esc(n.fit?.overall || 'unknown')}">${esc(fitLabel[n.fit?.overall] || '')}</span></li>`).join('') + '</ul></div>' : ''}</div>`).join('') : '<p class="muted">No rounds have run yet.</p>'}`;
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

  // ------------------------------------------------------------------ map previews of the recommended datasets
  // The server builds them in the background (previews.py): online services are drawn directly; open data
  // without a service is downloaded in a small slice for this session. Core datasets show, the rest wait hidden.
  state.previews = {}; state.pvOpen = new Set();
  // a small trend line for tables with years (World Bank countries, town tables, survey series)
  function sparkSVG(sr) {
    const pts = (sr && Array.isArray(sr.points) ? sr.points : []).filter((p) => Array.isArray(p) && Number.isFinite(+p[0]) && Number.isFinite(+p[1]));
    if (pts.length < 2) return '';
    const W = 240, H = 46, L = 4, R = 4, T = 6, B = 14;
    const xs = pts.map((p) => +p[0]), ys = pts.map((p) => +p[1]);
    const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
    const X = (x) => (L + ((x - x0) / Math.max(1e-9, x1 - x0)) * (W - L - R)).toFixed(1);
    const Y = (y) => (T + (1 - (y - y0) / Math.max(1e-9, y1 - y0)) * (H - T - B)).toFixed(1);
    const d = pts.map((p, i) => `${i ? 'L' : 'M'}${X(+p[0])},${Y(+p[1])}`).join('');
    const last = pts[pts.length - 1];
    return `<div class="pv-spark"><div class="pv-sl">${esc(sr.label || '')} · ${esc(fmtNum(+pts[0][1]))} (${esc(String(pts[0][0]))}) → <b>${esc(fmtNum(+last[1]))}</b> (${esc(String(last[0]))})</div>
      <svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-label="Trend"><path d="${d}" fill="none" stroke="#286dc0" stroke-width="1.8" vector-effect="non-scaling-stroke"/>
      <circle cx="${X(+last[0])}" cy="${Y(+last[1])}" r="2.6" fill="#286dc0"/><text x="${L}" y="${H - 2}" font-size="9" fill="#64748b">${esc(String(x0))}</text>
      <text x="${W - R}" y="${H - 2}" font-size="9" fill="#64748b" text-anchor="end">${esc(String(x1))}</text></svg></div>`;
  }
  function tableHTML(t) {
    if (!t || !Array.isArray(t.columns)) return '';
    const head = t.columns.map((c) => `<th>${esc(c)}</th>`).join('');
    const rows = (t.rows || []).map((r) => `<tr>${r.map((c) => `<td>${esc(c)}</td>`).join('')}</tr>`).join('');
    const more = t.n_rows > (t.rows || []).length ? `<div class="muted small">${Number(t.n_rows).toLocaleString()} rows, ${t.n_cols} columns; the CSV has them all</div>` : '';
    return `<div class="pv-tbl"><table><thead><tr>${head}</tr></thead><tbody>${rows}</tbody></table></div>${more}`;
  }
  function pvLine(ref) {
    const it = state.previews[ref]; if (!it) return '';
    if (it.status === 'pending') {
      // Y-finder's own browser reports each step: waiting, opening the site, clicking Download, downloading, reading
      const globe = it.browser ? '<svg class="pv-globe" viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="6.2" fill="none" stroke="currentColor" stroke-width="1.3"/><path d="M1.8 8h12.4M8 1.8c2 2.2 2 10.2 0 12.4M8 1.8c-2 2.2-2 10.2 0 12.4" fill="none" stroke="currentColor" stroke-width="1.1"/></svg>' : '';
      return `<span class="pv-dot run"></span>${globe}<span class="muted pv-step">${esc(it.step || 'Preparing a map preview...')}</span>`;
    }
    if (it.status !== 'ready') return `<span class="pv-dot"></span><span class="muted">No map preview: ${esc(it.note || '')}</span>`;
    const csv0 = it.csv ? ` <a class="pv-a" href="api/session/${encodeURIComponent(state.sid)}/sample/${encodeURIComponent(it.csv)}" download>CSV</a>` : '';
    const open = state.pvOpen.has(ref);
    const tblBtn = it.table ? ` <button class="pv-a" data-pvact="table" data-ref="${esc(ref)}">${open ? 'Hide table' : 'View table'}</button>` : '';
    const extra = `${sparkSVG(it.series)}${open ? tableHTML(it.table) : ''}`;
    if (it.kind === 'table') return `<span class="pv-dot ok"></span><span>Table preview</span><span class="muted"> · ${esc(it.note || '')}</span>${tblBtn}${csv0}${extra}`;
    const mine = pvLayers(it);
    if (!mine.length) return `<span class="pv-dot ok"></span><span class="muted">${esc(it.note || 'Already on the map')}</span>`;
    const ids = mine.map((l) => l.id); const vis = ids.some((id) => state.layers.get(id)?.visible);
    if (!ids.some((id) => state.layers.has(id)) && ids.some((id) => state.removed.has(id)))
      return `<span class="pv-dot"></span><span class="muted">Removed from the map</span> <button class="pv-a" data-pvact="toggle" data-ref="${esc(ref)}">Add back</button>${tblBtn}${extra}`;
    if (!(it.layers || []).length) { // the data is a layer drawn earlier (by Y-finder or another card): name it, show or hide it
      const name = mine[0].title || 'a layer on the map';
      return `<span class="pv-dot ok"></span><span>On map</span><span class="muted"> · as “${esc(name)}” in Layers</span>
        <button class="pv-a" data-pvact="toggle" data-ref="${esc(ref)}">${vis ? 'Hide' : 'Show'}</button>`;
    }
    const csv = it.csv ? ` <a class="pv-a" href="api/session/${encodeURIComponent(state.sid)}/sample/${encodeURIComponent(it.csv)}" download>CSV</a>` : '';
    return `<span class="pv-dot ok"></span><span>${it.kind === 'slice' ? 'Sample on map' : 'On map'}</span><span class="muted"> · ${esc(it.note || '')}</span>
      <button class="pv-a" data-pvact="toggle" data-ref="${esc(ref)}">${vis ? 'Hide' : 'Show'}</button>${tblBtn}${csv}${extra}`;
  }
  // a card's layers: its own preview, or the layer drawn earlier that already holds its data ("existing")
  const pvLayers = (it) => ((it.layers || []).length ? it.layers : (it.existing || []));
  function refreshPreviewLines() {
    $$('.pv[data-pv]').forEach((el) => { el.innerHTML = pvLine(el.dataset.pv); });
    if (!$('#insEmpty').hidden) renderInsights(); // the empty state says why nothing is explored, which depends on the previews
    bindPreviewButtons();
  }
  function bindPreviewButtons() {
    $$('[data-pvact=table]').forEach((b) => { b.onclick = (e) => {
      e.stopPropagation(); const r = b.dataset.ref; state.pvOpen.has(r) ? state.pvOpen.delete(r) : state.pvOpen.add(r); refreshPreviewLines();
    }; });
    $$('[data-pvact=toggle]').forEach((b) => { b.onclick = (e) => {
      e.stopPropagation(); const it = state.previews[b.dataset.ref]; if (!it) return;
      const mine = pvLayers(it);
      const back = mine.map((l) => l.id).filter((id) => !state.layers.has(id) && state.removed.has(id));
      if (back.length) { Promise.all(back.map(addBack)).then(() => fit(state.scope?.bbox || mine[0]?.bbox)); return; }
      const ids = mine.map((l) => l.id).filter((id) => state.layers.has(id));
      const show = !ids.some((id) => state.layers.get(id).visible);
      ids.forEach((id) => { if (state.layers.get(id).visible !== show) toggleLayer(id); });
      if (show && mine[0] && mine[0].bbox) fit(state.scope?.bbox || mine[0].bbox);
      refreshPreviewLines();
    }; });
  }
  async function watchPreviews(start) {
    if (state.previewsPaused) return;
    if (!state.sid) return;
    clearTimeout(state.pvTimer); const gen = state.pvGen = (state.pvGen || 0) + 1; const t0 = Date.now();
    const applied = new Set([...state.layers.keys()]);
    const tick = async (first) => {
      if (gen !== state.pvGen) return;
      let j;
      try { j = await (await fetch(`api/session/${encodeURIComponent(state.sid)}/previews`, { method: first && start ? 'POST' : 'GET', headers: headers(),
        ...(first && start && state.projectOpen ? {body: JSON.stringify({refs: state.picks.map(p => p.ref)})} : {}) })).json(); }
      catch { j = null; }
      if (gen !== state.pvGen || !j || !j.items) return;
      const fresh = [];
      Object.entries(j.items).forEach(([ref, it]) => {
        state.previews[ref] = it;
        // a layer drawn earlier that the page no longer has (a failed load, a restart) is drawn again from the server's copy
        (it.layers || []).concat(it.existing || []).forEach((l) => { if (!applied.has(l.id) && !state.removed.has(l.id)) { applied.add(l.id); fresh.push(l); } });
      });
      if (fresh.length) {
        const t = state.conv ? convTurn(null) : null; // kept with the conversation, so reopening shows them
        let shown = [...state.layers.values()].some((e) => e.visible && e.d.paint && e.d.kind === 'geojson' && e.d.paint.mode);
        fresh.forEach((l) => {
          if (l.kind === 'geojson' && l.paint && l.paint.mode && !l.hidden) { if (shown) l.hidden = true; else shown = true; } // choropleths do not stack
          const ev = { type: 'layer', layer: l }; if (t) convRecord(t, ev); addLayer(l).then(refreshPreviewLines);
        });
        if (t) convSave();
      }
      refreshPreviewLines();
      maybeExplore(); // explore what is ready while the user looks at it
      if (j.running && Date.now() - t0 < 600000) state.pvTimer = setTimeout(() => tick(false), 2000); // the browser can take minutes
    };
    tick(true);
  }

  // ------------------------------------------------------------------ Y-finder explores the previews (Insights tab and map pill)
  // The server reads the preview layers, guided by the question and graph, one step at a time; the user can pause or stop it.
  const xLive = (st) => st === 'running' || st === 'waiting' || st === 'paused';
  const xAuto = () => local.get('yf_explore_auto') !== '0';
  // Findings answer the scope and graph they were explored under. After either changes they are stale: shown dimmed
  // with a note, left out of the graph, the guide and project files, and never restarted without a click.
  function xStale() { return YFProject.exploreStale(state.explore, state.scope, state.graph); }
  function xFindings() { return xStale() ? [] : ((state.explore || {}).findings || []); }
  const INS_EMPTY = 'When map previews of your data are ready, Y-finder explores them here, guided by your question and graph: where values are high, which factors vary together, and what to check next. You can pause or stop it at any time.';
  const xAnyReady = () => Object.values(state.previews || {}).some((it) => it.status === 'ready' && ((it.layers || []).some((l) => l.kind === 'geojson') || it.series));
  const xUrl = () => `api/session/${encodeURIComponent(state.sid)}/explore`;
  async function xPost(action) {
    if (!state.sid) return null;
    if (state.restoring) await state.restoring;
    try {
      const r = await fetch(xUrl(), { method: 'POST', headers: headers(), body: JSON.stringify({ action }) });
      const j = await r.json().catch(() => ({}));
      if (j.error) toast(j.error);
      if (j.status) { if (action === 'start') state.xSeen = false; xApply(j); }
      if (xLive(j.status) || action === 'stop') xWatch(); // after Stop, until the step under way has finished
      return j;
    } catch { toast('Could not reach the server.'); return null; }
  }
  async function maybeExplore() {
    if (!state.sid || state.xAsking || !xAuto() || !xAnyReady()) return;
    const st = state.explore && state.explore.status;
    if ((st && st !== 'idle' && st !== 'stale') || xStale()) return; // a new scope or graph waits for "Explore again"
    state.xAsking = true;
    try {
      if (!st) { // first look: the server may already be exploring this session
        const j = await getJSON(xUrl()).catch(() => null);
        if (!j) return;
        xApply(j);
        if (j.status !== 'idle' && j.status !== 'stale') { if (xLive(j.status)) xWatch(); return; }
        if (xStale()) return;
      }
      await xPost('start');
    } finally { state.xAsking = false; }
  }
  function xWatch() {
    clearTimeout(state.xTimer); const sid = state.sid; const gen = state.xGen = (state.xGen || 0) + 1;
    const tick = async () => {
      if (gen !== state.xGen || sid !== state.sid) return;
      let j = null; try { j = await getJSON(xUrl()); } catch { j = null; }
      if (gen !== state.xGen || sid !== state.sid) return;
      if (j) xApply(j);
      const ending = j && j.status === 'stopped' && !/^Stopped/.test(j.step || '') && (state.xEnd = (state.xEnd || 0) + 1) < 30;
      if (!j || j.status === 'running' || j.status === 'waiting' || ending) state.xTimer = setTimeout(tick, j ? 1800 : 5000);
      else state.xEnd = 0;
    };
    state.xTimer = setTimeout(tick, 900);
  }
  const xEdgeKey = () => JSON.stringify(((state.explore || {}).findings || []).filter((f) => f.edge)
    .map((f) => [f.edge, f.rho, f.chart?.type, f.headline]));
  function xApply(j) {
    const before = ((state.explore || {}).findings || []).length; const edges = xEdgeKey();
    // The server says whether the run still answers this session's scope and graph; remember what that was.
    j.basis = j.outdated ? (state.explore && state.explore.basis) || 'outdated' : YFProject.exploreBasis(state.scope, state.graph);
    state.explore = j;
    renderInsights();
    if (xEdgeKey() !== edges && state.graph) renderGraph();
    const n = (j.findings || []).length;
    if (before === 0 && n > 0 && !$('#tab-insights').classList.contains('on')) toast('Y-finder found patterns in your data. See the Insights tab.');
    if (state.conv && n && (j.status === 'done' || j.status === 'stopped') && state.conv.explore !== j) { state.conv.explore = j; convSave(); }
  }
  const X_STATUS = { running: 'Exploring your data', waiting: 'Exploring your data', paused: 'Paused', done: 'Done', stopped: 'Stopped',
    stale: 'Your data changed since this exploration', idle: 'Ready to explore', off: 'Exploration is off on this server' };
  const PAUSE_SVG = '<svg viewBox="0 0 16 16" width="12" height="12" aria-hidden="true"><rect x="3.5" y="3" width="3" height="10" rx="1" fill="currentColor"/><rect x="9.5" y="3" width="3" height="10" rx="1" fill="currentColor"/></svg>';
  const PLAY_SVG = '<svg viewBox="0 0 16 16" width="12" height="12" aria-hidden="true"><path d="M5 3.2v9.6L13 8z" fill="currentColor"/></svg>';
  function renderInsights() {
    renderGraphReading();
    const x = state.explore || { status: 'idle' }; const fs = x.findings || []; const live = xLive(x.status);
    const old = xStale(); // explored under an earlier scope or graph
    $('#nIns').hidden = !fs.length; $('#nIns').textContent = fs.length;
    $('.tabs [data-tab=insights]').classList.toggle('running', x.status === 'running' || x.status === 'waiting');
    const ready = xAnyReady();
    $('#insEmpty').hidden = !(x.status === 'idle' && !fs.length);
    const onlyImages = !ready && Object.values(state.previews || {}).some((it) => it.status === 'ready');
    $('#insEmpty').textContent = onlyImages
      ? 'The previews in this conversation are images and map tiles. Y-finder shows them but does not measure them. Findings appear here when a preview has values: points, areas or a table.'
      : INS_EMPTY;
    let ctl = '';
    if (old) ctl = '<button class="btn primary" data-xa="start">Explore again</button>';
    else if (live) ctl = (x.status === 'paused' ? '<button class="btn primary" data-xa="resume">Resume</button>' : '<button class="btn" data-xa="pause">Pause</button>') + '<button class="btn" data-xa="stop">Stop</button>';
    else if (x.status === 'done' || x.status === 'stopped' || x.status === 'stale') ctl = '<button class="btn" data-xa="start">Explore again</button>';
    else if (x.status === 'idle' && ready) ctl = '<button class="btn primary" data-xa="start">Explore now</button>';
    const plan = x.plan || [];
    const showHead = x.status !== 'idle' || ready;
    $('#insHead').innerHTML = !showHead ? '' : `<div class="xhead ${esc(old ? 'stale' : x.status)}">
      <div class="xh-row"><span class="xdot ${esc(old ? 'stale' : x.status)}"></span><b>${old ? 'Findings are from the earlier scope; explore again' : esc(X_STATUS[x.status] || '')}</b><span class="xh-ctl">${ctl}</span></div>
      ${x.step && x.status !== 'idle' ? `<div class="xh-step">${esc(x.step)}</div>` : ''}
      ${plan.length ? `<details class="xplan"${state.xPlanOpen ? ' open' : ''}><summary>Plan from your question and graph · ${x.done || 0} of ${x.total || plan.length} steps</summary>
        <ol>${plan.map((p) => `<li class="${esc(p.status)}"><span class="pi" aria-hidden="true"></span><span>${esc(p.title)}${p.why ? `<span class="muted"> · ${esc(p.why)}</span>` : ''}</span></li>`).join('')}</ol></details>` : ''}
      <label class="xauto"><input type="checkbox" id="xAutoBox"${xAuto() ? ' checked' : ''}> Explore automatically when previews are ready</label></div>`;
    $$('#insHead [data-xa]').forEach((b) => { b.onclick = () => xPost(b.dataset.xa); });
    const det = $('#insHead details'); if (det) det.ontoggle = () => { state.xPlanOpen = det.open; };
    const ab = $('#xAutoBox'); if (ab) ab.onchange = () => { local.set('yf_explore_auto', ab.checked ? '1' : '0'); if (ab.checked) maybeExplore(); };
    const sy = x.synthesis;
    $('#insSyn').innerHTML = sy && sy.summary ? `<section class="xsyn${old ? ' old' : ''}" aria-label="What the findings suggest">
      <h3>What this suggests for your question</h3>
      <p>${esc(sy.summary).replace(/\[(\d+(?:\s*,\s*\d+)*)\]/g, (_m, g) => g.split(/\s*,\s*/).map((k) => `<button class="xcite" data-f="${k}">${k}</button>`).join(''))}</p>
      ${(sy.next || []).length ? `<div class="xs-sub">Next checks</div><ul>${sy.next.map((t) => `<li>${esc(t)}</li>`).join('')}</ul>` : ''}
      ${sy.caveat ? `<div class="lim"><b>Careful:</b> ${esc(sy.caveat)}</div>` : ''}
      <div class="xs-by">Written by the AI model from the findings below; every number in them was computed by Y-finder.</div></section>` : '';
    $$('#insSyn .xcite').forEach((b) => { b.onclick = () => { const c = $(`#insList [data-n="${b.dataset.f}"]`); if (c) { c.scrollIntoView({ behavior: 'smooth', block: 'center' }); c.classList.add('flash'); setTimeout(() => c.classList.remove('flash'), 1400); } }; });
    const nodeLabel = (id) => ((state.graph?.nodes || []).find((n) => n.id === id) || {}).label || id;
    $('#insList').innerHTML = fs.map((f, i) => {
      const tag = f.kind === 'relate'
        ? (f.edge ? `<span class="xedge" title="The link in your graph that this checks">${esc(nodeLabel(f.edge[0]))} → ${esc(nodeLabel(f.edge[1]))}</span>` : '<span class="xedge">Two layers of the outcome</span>')
          + (f.rho != null ? `<span class="xrho ${Math.abs(f.rho) >= 0.3 ? 'on' : ''}" title="${f.chart && f.chart.type === 'groups' ? 'Rank-biserial effect: inside versus outside' : 'Spearman rank correlation'}">${f.chart && f.chart.type === 'groups' ? 'effect' : 'ρ'} ${f.rho > 0 ? '+' : ''}${esc(f.rho)}</span>` : '')
        : (f.factors || []).slice(0, 1).map((id) => `<span class="xfac">${esc(nodeLabel(id))}</span>`).join('');
      return `<article class="xcard ${esc(f.kind)}${old ? ' old' : ''}" data-n="${i + 1}">
        <div class="xc-top"><span class="xnum">${i + 1}</span>${tag}${f.coverage_warning ? '<span class="badge partial" title="The preview is not an even sample over time">Uneven sample</span>' : ''}</div>
        <h4>${esc(f.headline)}</h4>
        ${xChart(f.chart)}
        <p class="xc-d${state.xOpen && state.xOpen.has(f.id) ? ' open' : ''}">${esc(f.detail)}</p>${(f.detail || '').length > 150 ? `<button class="linkbtn xmore" data-x="more">${state.xOpen && state.xOpen.has(f.id) ? 'Less' : 'More'}</button>` : ''}
        <div class="row">${(f.focus || {}).layers?.length || (f.focus || {}).points?.length ? '<button class="btn" data-x="map">Show on map</button>' : ''}${old ? '' : '<button class="btn" data-x="ask">Ask about this</button>'}</div>
      </article>`;
    }).join('');
    $$('#insList .xcard').forEach((c) => {
      const f = fs[+c.dataset.n - 1]; if (!f) return;
      const mb = c.querySelector('[data-x=map]'); if (mb) mb.onclick = () => xFocus(f, +c.dataset.n);
      const more = c.querySelector('[data-x=more]');
      if (more) more.onclick = () => { state.xOpen = state.xOpen || new Set(); const d = c.querySelector('.xc-d'); const open = d.classList.toggle('open');
        open ? state.xOpen.add(f.id) : state.xOpen.delete(f.id); more.textContent = open ? 'Less' : 'More'; };
      const ask = c.querySelector('[data-x=ask]'); if (ask) ask.onclick = () => { $('#q').value = `About finding ${c.dataset.n} ("${f.headline}"): `; switchTab('chat'); $('#q').focus(); autosize(); };
    });
    $('#insFoot').innerHTML = fs.length || (x.skipped || []).length ? `<div class="xfoot">Computed on the map previews, which are samples, not on the full datasets.
      A correlation across places is a lead to check, not a test of the link.${(x.skipped || []).length ? `<br>Not measured: ${x.skipped.map(esc).join('; ')}.` : ''}</div>` : '';
    // the pill on the map: visible while exploring, and once at the end until the user looks
    const pill = $('#xPill'); const showPill = !old && (live || ((x.status === 'done' || x.status === 'stopped') && fs.length && !state.xSeen));
    pill.hidden = !showPill || state.gisMode;
    if (showPill) {
      pill.className = 'xpill ' + x.status;
      $('#xPillText').textContent = live ? `${x.status === 'paused' ? 'Paused' : 'Exploring'}${fs.length ? ` · ${fs.length} found` : ''} · ${x.step || ''}`
        : `${fs.length} finding${fs.length === 1 ? '' : 's'} in your data · View`;
      $('#xPillPause').hidden = !live; $('#xPillStop').hidden = !live;
      $('#xPillPause').innerHTML = x.status === 'paused' ? PLAY_SVG : PAUSE_SVG;
      $('#xPillPause').title = x.status === 'paused' ? 'Resume' : 'Pause'; $('#xPillPause').setAttribute('aria-label', $('#xPillPause').title);
    }
    // The graph labels links with what the previews showed; redraw it when the findings become stale or current.
    if (old !== !!state.xWasOld) { state.xWasOld = old; if (state.graph) renderGraph(); }
  }
  $('#xPillText').onclick = () => { state.xSeen = true; if (document.body.classList.contains('collapsed')) $('#btnCollapse').click(); switchTab('insights'); renderInsights(); };
  $('#xPillPause').onclick = () => xPost(state.explore && state.explore.status === 'paused' ? 'resume' : 'pause');
  $('#xPillStop').onclick = () => xPost('stop');
  function xMarkers(pts) {
    (state.xMk || []).forEach((m) => m.remove()); state.xMk = [];
    (pts || []).slice(0, 8).forEach((p, i) => {
      if (!Number.isFinite(+p[0]) || !Number.isFinite(+p[1])) return;
      const el = document.createElement('div'); el.className = 'xmk';
      el.innerHTML = `<b>${i + 1}</b>${p[2] ? `<span>${esc(p[2])}</span>` : ''}`; el.title = p[2] || '';
      state.xMk.push(new maplibregl.Marker({ element: el, anchor: 'left' }).setLngLat([+p[0], +p[1]]).addTo(map));
    });
  }
  async function xFocus(f) {
    const fo = f.focus || {}; const ids = new Set(fo.layers || []);
    for (const d of fo.add || []) {
      if (state.layers.has(d.id)) continue;
      const t = state.conv ? convTurn(null) : null; const ev = { type: 'layer', layer: d }; if (t) { convRecord(t, ev); convSave(); }
      await addLayer(d);
    }
    (fo.hide || []).forEach((id) => { const e = state.layers.get(id); if (e && e.visible) toggleLayer(id); });
    // only the finding's layers stay on (the study box, boundaries and imagery too), so it reads on the map; Layers turns others back on
    [...state.layers.entries()].forEach(([id, e]) => { if (e.visible && !ids.has(id) && e.d.kind === 'geojson' && e.d.style !== 'scope' && e.d.style !== 'boundary') toggleLayer(id); });
    ids.forEach((id) => { const e = state.layers.get(id); if (e && !e.visible) toggleLayer(id); else if (!e && state.removed.has(id)) addBack(id); });
    xMarkers(fo.points || []);
    if (fo.bbox) fit(fo.bbox); else if (state.scope && state.scope.bbox) fit(state.scope.bbox);
    if (state.gisMode) setMode(false);
    refreshPreviewLines();
    if (innerWidth <= 720 && !document.body.classList.contains('collapsed')) $('#btnCollapse').click(); // phones: show the map
  }

  // small charts on the finding cards (inline SVG, no library)
  function xChart(c) {
    if (!c || !c.type) return '';
    const W = 300, H = 118, L = 40, R = 10, T = 10, B = 26;
    const f = (v) => fmtNum(+v);
    const cut = (t, n) => (String(t).length > n ? String(t).slice(0, n - 1).trimEnd() + '…' : String(t));
    const frame = (inner, label) => `<figure class="xchart"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(label)}">${inner}</svg></figure>`;
    const axis = `<line x1="${L}" y1="${H - B}" x2="${W - R}" y2="${H - B}" class="ax"/><line x1="${L}" y1="${T}" x2="${L}" y2="${H - B}" class="ax"/>`;
    const sx = (lo, hi) => (v) => L + ((v - lo) / Math.max(1e-12, hi - lo)) * (W - L - R);
    const sy = (lo, hi) => (v) => H - B - ((v - lo) / Math.max(1e-12, hi - lo)) * (H - T - B);
    if (c.type === 'scatter') {
      // skewed values: log when all are positive (server's choice), square root when many are zero
      const skew = (a) => { const s = a.map(Number).sort((p, q) => p - q); const med = s[s.length >> 1]; return s[0] >= 0 && (med === 0 || s[s.length - 1] / med > 25); };
      const mode = (lg, a) => (lg ? 'log' : skew(a) ? 'sqrt' : '');
      const mx = mode(c.logx, c.x || []), my = mode(c.logy, c.y || []);
      const tf = (m) => (m === 'log' ? (v) => Math.log10(Math.max(+v, 1e-9)) : m === 'sqrt' ? (v) => Math.sqrt(Math.max(+v, 0)) : (v) => +v);
      const xs = (c.x || []).map(tf(mx)), ys = (c.y || []).map(tf(my)); if (xs.length < 3) return '';
      const T2 = T + 10; const sy2 = (lo, hi) => (v) => H - B - ((v - lo) / Math.max(1e-12, hi - lo)) * (H - T2 - B);
      const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys); const X = sx(x0, x1), Y = sy2(y0, y1);
      const inv = (m, v) => (m === 'log' ? 10 ** v : m === 'sqrt' ? v * v : v);
      const note = (m) => (m === 'log' ? ' (log scale)' : m === 'sqrt' ? ' (square-root scale)' : '');
      const dots = xs.map((v, i) => `<circle cx="${X(v).toFixed(1)}" cy="${Y(ys[i]).toFixed(1)}" r="2.3"/>`).join('');
      const axis2 = `<line x1="${L}" y1="${H - B}" x2="${W - R}" y2="${H - B}" class="ax"/><line x1="${L}" y1="${T2}" x2="${L}" y2="${H - B}" class="ax"/>`;
      return frame(`${axis2}<g class="dots">${dots}</g>
        <text x="${L}" y="${H - B + 11}" class="tk">${esc(f(inv(mx, x0)))}</text><text x="${W - R}" y="${H - B + 11}" class="tk" text-anchor="end">${esc(f(inv(mx, x1)))}</text>
        <text x="${L - 4}" y="${H - B}" class="tk" text-anchor="end">${esc(f(inv(my, y0)))}</text><text x="${L - 4}" y="${T2 + 6}" class="tk" text-anchor="end">${esc(f(inv(my, y1)))}</text>
        <text x="${(L + W - R) / 2}" y="${H - 3}" class="al" text-anchor="middle">${esc(cut(c.xl + note(mx), 62))}</text>
        <text x="${L}" y="${T + 1}" class="al">↑ ${esc(cut(c.yl + note(my), 58))}</text>`, `Scatter plot of ${c.yl} against ${c.xl}`);
    }
    if (c.type === 'hist' || c.type === 'bars') {
      const items = c.type === 'hist' ? (c.bins || []).map((b) => [b[0], b[2], b[1]]) : (c.items || []);
      if (!items.length) return '';
      const mx = Math.max(...items.map((it) => +it[1]), 1); const bw = (W - L - R) / items.length; const Y = sy(0, mx);
      const peak = items.reduce((a, b) => (+b[1] > +a[1] ? b : a), items[0]);
      const bars = items.map((it, i) => `<rect x="${(L + i * bw + 1).toFixed(1)}" y="${Y(+it[1]).toFixed(1)}" width="${Math.max(1, bw - 2).toFixed(1)}" height="${(H - B - Y(+it[1])).toFixed(1)}" class="${it === peak ? 'pk' : ''}"><title>${esc(String(it[0]))}: ${esc(f(it[1]))}</title></rect>`).join('');
      const first = c.type === 'hist' ? f(items[0][0]) : String(items[0][0]); const last = c.type === 'hist' ? f(items[items.length - 1][2]) + (c.clipped ? `+ (max ${f(c.max)})` : '') : String(items[items.length - 1][0]);
      return frame(`${axis}${bars}<text x="${L}" y="${H - B + 11}" class="tk">${esc(first)}</text><text x="${W - R}" y="${H - B + 11}" class="tk" text-anchor="end">${esc(last)}</text>
        <text x="${L - 4}" y="${T + 7}" class="tk" text-anchor="end">${esc(f(mx))}</text><text x="${L - 4}" y="${H - B}" class="tk" text-anchor="end">0</text>
        <text x="${(L + W - R) / 2}" y="${H - 3}" class="al" text-anchor="middle">${esc(c.type === 'hist' ? (c.label || '') : (c.label || ''))}${c.type === 'hist' ? ' · number of places' : ''}</text>`,
      c.type === 'hist' ? `Histogram of ${c.label}` : `${c.label}`);
    }
    if (c.type === 'line') {
      const ok = (p) => Number.isFinite(+p[0]) && Number.isFinite(+p[1]);
      const pts = (c.points || []).filter(ok); if (pts.length < 2) return '';
      const pts2 = (c.points2 || []).filter(ok); // a second line to compare (weekends against weekdays)
      const xs = pts.concat(pts2).map((p) => +p[0]), ys = pts.concat(pts2).map((p) => +p[1]);
      const X = sx(Math.min(...xs), Math.max(...xs)), y0 = Math.min(...ys), y1 = Math.max(...ys), Y = sy(y0, y1);
      const path = (a) => a.map((p, i) => `${i ? 'L' : 'M'}${X(+p[0]).toFixed(1)},${Y(+p[1]).toFixed(1)}`).join('');
      const d = path(pts) + '';
      return frame(`${axis}${pts2.length > 1 ? `<path d="${path(pts2)}" class="ln ln2"/>` : ''}<path d="${d}" class="ln"/><text x="${L}" y="${H - B + 11}" class="tk">${esc(String(xs[0]))}</text><text x="${W - R}" y="${H - B + 11}" class="tk" text-anchor="end">${esc(String(xs[xs.length - 1]))}</text>
        <text x="${L - 4}" y="${T + 7}" class="tk" text-anchor="end">${esc(f(y1))}</text><text x="${L - 4}" y="${H - B}" class="tk" text-anchor="end">${esc(f(y0))}</text>
        <text x="${(L + W - R) / 2}" y="${H - 3}" class="al" text-anchor="middle">${esc(c.label || '')}</text>`, `Trend of ${c.label}`);
    }
    if (c.type === 'groups') {
      const gs = (c.groups || []).filter((g) => (g[1] || []).length); if (gs.length < 2) return '';
      const all = gs.flatMap((g) => g[1].map(Number)); const X = sx(Math.min(...all), Math.max(...all));
      const rowH = (H - T - B) / gs.length;
      const med = (a) => { const s = a.map(Number).sort((p, q) => p - q); const m = s.length >> 1; return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2; };
      const rows = gs.map((g, r) => { const cy = T + rowH * (r + 0.5); const m = med(g[1]);
        return `<text x="${L - 4}" y="${cy + 3}" class="tk" text-anchor="end">${esc(g[0])}</text>` + g[1].map((v, i) => `<circle cx="${X(+v).toFixed(1)}" cy="${(cy + (((i * 37) % 11) - 5) * rowH / 26).toFixed(1)}" r="2.3"/>`).join('')
          + `<line x1="${X(m).toFixed(1)}" x2="${X(m).toFixed(1)}" y1="${cy - rowH * 0.36}" y2="${cy + rowH * 0.36}" class="md"/>`; }).join('');
      return frame(`<line x1="${L}" y1="${H - B}" x2="${W - R}" y2="${H - B}" class="ax"/><g class="dots">${rows}</g>
        <text x="${L}" y="${H - B + 11}" class="tk">${esc(f(Math.min(...all)))}</text><text x="${W - R}" y="${H - B + 11}" class="tk" text-anchor="end">${esc(f(Math.max(...all)))}</text>
        <text x="${(L + W - R) / 2}" y="${H - 3}" class="al" text-anchor="middle">${esc(c.label || '')} · line = median</text>`, `${c.label} inside and outside`);
    }
    return '';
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
        <div class="d">${esc(c.description || '')}</div>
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

  // ------------------------------------------------------------------ GeoLibre (full GIS)
  function b64url(text) {
    const b = new TextEncoder().encode(text); let bin = '';
    for (let i = 0; i < b.length; i++) bin += String.fromCharCode(b[i]);
    return btoa(bin).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  }
  // the Map view style as GeoLibre reads it: yfinder/gl_style.py turns this spec into the style file
  function gisStyleUrl(e) {
    const s = e.sty, k = geomKind(e), r3 = (x) => Math.round(Number(x) * 1000) / 1000;
    const spec = { k: ['boundary', 'scope', 'line', 'point', 'mixed'].includes(k) ? k : 'polygon', c: to6(s.color), o: r3(s.opacity), w: r3(s.width),
      lo: r3(s.lineOpacity ?? 0.9), e: to6(edgeOf(s, k === 'point' ? 'point' : 'polygon')) };
    if (k === 'point' || k === 'mixed') Object.assign(spec, { r: r3(s.radius), ew: r3(s.edgeWidth) });
    if (s.dash) spec.d = s.dash;
    if (s.mode) Object.assign(spec, { m: s.mode, p: s.property, s: s.stops.map(([v, c]) => [s.mode === 'categorized' ? String(v).slice(0, 60) : v, to6(c)]) },
      s.other ? { x: to6(s.other) } : {});
    return new URL('api/gl_style.json?s=' + b64url(JSON.stringify(spec)), location.href).href;
  }
  function geolibreURL() {
    const p = new URLSearchParams(); let skipped = 0; const items = [];
    for (const e of state.layers.values()) {
      if (!e.visible || !e.sty) continue;
      if (e.d.kind === 'vector_tiles' && /^https:\/\//.test(e.d.vector_style?.pmtiles || '')) {
        items.push({ data: e.d.vector_style.pmtiles, style: '' }); continue;
      }
      if (e.d.kind !== 'geojson') { skipped++; continue; }
      if (e.d.style === 'footprint') continue; // scene outlines belong with the imagery, which stays in Map view
      // a readable file name, since GeoLibre names each layer after its file
      const nice = String(e.d.title || 'layer').replace(/[^A-Za-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 60) || 'layer';
      items.push({ data: new URL(String(e.d.url).replace(/\.geojson$/, '') + '/' + nice + '.geojson', location.href).href, style: gisStyleUrl(e) });
    }
    // GeoLibre pairs each style with the data at the same position. Its host refuses very long addresses, so past about
    // 7,000 characters the longest styles are left out and those layers open in GeoLibre's own colours.
    const size = () => items.reduce((t, x) => t + encodeURIComponent(x.data).length + encodeURIComponent(x.style).length + 13, 0);
    while (size() > 7000) { const big = items.reduce((a, b) => (b.style.length > a.style.length ? b : a)); if (!big.style) break; big.style = ''; }
    items.forEach((x) => { p.append('data', x.data); p.append('style', x.style); });
    if (state.mapReady) { // open GeoLibre where Y-finder is looking
      const c = map.getCenter(); p.set('lat', c.lat.toFixed(4)); p.set('lon', c.lng.toFixed(4)); p.set('zoom', map.getZoom().toFixed(2));
    }
    if (!state.gisFull) { p.set('layout', 'compact'); p.set('panels', 'collapsed'); }
    p.set('welcome', '0');
    return { url: 'https://web.geolibre.app/?' + p.toString(), skipped };
  }
  function loadGeoLibre() {
    const { url, skipped } = geolibreURL(); const f = $('#geolibre');
    if (f.dataset.src !== url) { f.src = url; f.dataset.src = url; }
    const local = /^(localhost|127\.0\.0\.1|\[::1\])$/.test(location.hostname);
    const localData = [...state.layers.values()].some(e => e.visible && e.d.kind === 'geojson');
    const note = local && localData ? 'Running locally: GeoLibre cannot fetch layers from this computer. Download them from Layers and drop them in.'
      : skipped ? `${skipped} Map-only layer${skipped === 1 ? '' : 's'} stay${skipped === 1 ? 's' : ''} in Map view; GeoLibre opens the others.` : (state.layers.size ? 'Your layers are loaded in GeoLibre.' : 'Ask Y-finder for data first, or explore GeoLibre.');
    $('#gisNote').textContent = note; $('#gisBar').title = note;
    if (state.gisMode && note !== state.gisNoteShown) { state.gisNoteShown = note; toast(note); }
  }
  function setMode(gis) {
    state.gisMode = gis; $('#modeGIS').classList.toggle('on', gis); $('#modeMap').classList.toggle('on', !gis);
    document.body.classList.toggle('gis', gis); if (!gis) state.gisNoteShown = null; // GeoLibre starts below the top bar
    $('#geolibre').hidden = !gis; $('#gisBar').hidden = !gis; $('.layers-box').hidden = gis; renderLegend();
    foldFor('Gis', gis); fitTopBar(); // phones: GeoLibre gets the screen above the folded sheet
    if (gis) $('#xPill').hidden = true; else setTimeout(renderInsights, 0); // the exploration pill belongs to Y-finder's map
    if (gis) loadGeoLibre();
  }
  $('#modeMap').onclick = () => setMode(false);
  $('#modeGIS').onclick = () => setMode(true);
  $('#gisSimple').onclick = () => { state.gisFull = false; $('#gisSimple').classList.add('on'); $('#gisFull').classList.remove('on'); loadGeoLibre(); };
  $('#gisFull').onclick = () => { state.gisFull = true; $('#gisFull').classList.add('on'); $('#gisSimple').classList.remove('on'); loadGeoLibre(); };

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
  if (innerWidth <= 720) $('#q').placeholder = 'Ask about data for your question'; // fits the one-line box on a phone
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
  // Large chat by default on big screens; the choice is remembered.
  { const pref = local.get('yf_wide'); if (innerWidth > 980 && (pref === '1' || (pref == null && innerWidth >= 1280))) setWide(true); else { restorePanelWidth(); renderHist(); } }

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

  // ------------------------------------------------------------------ demo cases (recorded runs, replayed, then live)
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const DEMO_THEMES = [['health', 'Health'], ['environment', 'Environment'], ['society', 'Cities and society'], ['history', 'History and culture']];
  // One finished answer a new visitor can open: a plain question with datasets, map layers and a stated limitation.
  const EXAMPLE_DEMO = 'ky_landslides';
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
    state.busy = true; $('#btnSend').disabled = true; $('#welcome').hidden = true; countStep('example_opened');
    // The finished example opens at once ("skip to the end"); the saved replay speed is left as it was.
    state.demo = { stop: false, speed: opt.example ? 100 : +(store.get('yf_demo_speed') || 2), example: !!opt.example };
    const head = document.createElement('div'); head.className = 'demo-head';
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
      msgs.appendChild(end); scrollChat();
      const ctl = head.querySelector('.demo-ctl');  // the speed buttons only work while it plays
      if (ctl) {
        ctl.innerHTML = '<button type="button" class="linkbtn" title="Play the recording again from the start">Replay this demo</button>';
        ctl.querySelector('button').onclick = () => playDemo(id);
      }
      state.demo = null; state.busy = false; $('#btnSend').disabled = false; refineControls(); convSave();
      if (!state.demo && state.picks && state.picks.length) watchPreviews(true);
    }
  }
  loadDemos();
  $('#btnAbout').onclick = () => {
    $('#dlgTitle').textContent = 'About Y-finder';
    $('#dlgBody').innerHTML = md(`**Y-finder** is a geospatial data guide built by [Huan Ning](https://www.huanning.me/). It is a research prototype, not an official service of any institution. The [design notes](design) say how it was built and tested and what it costs.

**How it works (tri-projection).** Y-finder turns a research question into an *influence graph* of factors, agrees a *scope* with you (area, time window, resolution, unit of analysis), then searches for *data* and labels how each source fits that scope. The fit labels come from catalog metadata and simple rules, not from the language model.

**Where the data comes from.** ${state.config ? Number(state.config.catalog.counts?.total || 0).toLocaleString() : '3,000+'} catalog cards: hand-curated cards (some with Yale access routes), Microsoft Planetary Computer, Google Earth Engine and its community catalog, the layers collected in [GeoLibre](https://geolibre.app/), World Bank indicators, and public catalogs collected ahead of time (STAC catalogs, ArcGIS Online and Hub, NASA Earthdata, HDX, university map libraries and AWS Open Data). Live searches cover Yale Dataverse, Harvard Dataverse, Yale Library GeoBlacklight, ArcGIS Online, Data.gov, US open data portals (including Connecticut Open Data), Planetary Computer imagery and the web.

**Maps and tables.** Many factors are measured by tables (statistics, surveys, records) as well as maps; Y-finder looks for both and marks tables with a *Table* badge.

**Previews.** For each recommended dataset Y-finder draws an online map service directly, or downloads a small slice for your study area (up to 100 MB) and shows it on the map or as a table preview with a CSV. Licensed and account-only sources say why there is no preview.

**Map and GIS.** Layers you see can be downloaded as GeoJSON, or opened in [GeoLibre](https://web.geolibre.app/) with *Full GIS*. *Past images* (in the Scope card and the Layers panel) opens the study area or the map view in [Google Earth](https://earth.google.com/web/) on the web, where *Historical imagery* and *Timelapse* compare images over the years. Influence graphs export to [Research Architect](https://app.researcharchitect.ai/).

**Access handbooks.** Each data source can have a handbook in the style of an Agent Skill: access route, endpoint, a Python example and pitfalls. It extends the handbooks of [LLM-Find](https://github.com/gladcolor/llm-find).

**What a consult costs.** Under each answer: the time, the tokens and an estimated cost at the model's list prices. A typical turn reads about 50,000 tokens and writes 2,000, which is about 6 cents on GPT-6.1 Terra before caching.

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
  if (!local.get('yf_tour_seen') && !lastConv && !state.sid && !wtok && !opening.has('p') && !opening.has('session') && !opening.has('demo') && !opening.has('watch') && !window.YF_TEST && !opening.has('test')) openTour();
  if (opening.has('demo') && !sharedProject) playDemo(opening.get('demo'));
  // A followed link to a dataset, catalog card, paper or cited page counts once per page load as source_opened.
  const onSource = (e) => {
    const a = e.target.closest && e.target.closest('a[href]');
    if (a && /^https?:/.test(a.href) && a.origin !== location.origin && a.closest('#tab-data, #tab-catalog, #tab-studies, #msgs') && !a.closest('.demo-head')) countStep('source_opened');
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
