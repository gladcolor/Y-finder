/* Y-finder front end: the map: basemaps, cloud-optimized GeoTIFFs, layers and their styles, the legend, the style
   editor, GeoLibre (Full GIS). Shares names through window.YFApp (see js/core.js). */
(() => {
  'use strict';
  const ns = window.YFApp;
  const { $, $$, PALETTE, esc, local, safeUrl, state, toast } = ns;
  const later = (name) => (...args) => ns[name](...args); // a function of a script that loads after this one
  const fitTopBar = later('fitTopBar'), mapResized = later('mapResized'),
    refreshPreviewLines = later('refreshPreviewLines'), renderInsights = later('renderInsights'), step = later('step');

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
  Object.assign(ns, { EARTH_TIP, addBack, addLayer, earthNote, earthUrl, fit, fmtNum, map, padding, removeLayer,
    setMode, showLayers, thumbSVG, toggleLayer });
})();
