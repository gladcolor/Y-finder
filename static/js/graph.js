/* Y-finder front end: the Frame tab: the influence graph (Cytoscape, layout scripts on demand), its reading, the
   scope card. Shares names through window.YFApp (see js/core.js). */
(() => {
  'use strict';
  const ns = window.YFApp;
  const { $, EARTH_TIP, earthUrl, esc, fit, headers, local, padding, state, toast } = ns;
  const later = (name) => (...args) => ns[name](...args); // a function of a script that loads after this one
  const convRecord = later('convRecord'), convSave = later('convSave'), convTurn = later('convTurn'),
    renderData = later('renderData'), renderInsights = later('renderInsights'),
    renderStudiesEntry = later('renderStudiesEntry'), send = later('send'), switchTab = later('switchTab'),
    watchPreviews = later('watchPreviews'), xFindings = later('xFindings'), xStale = later('xStale');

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
  Object.assign(ns, { destroyGraph, graphLib, layoutLib, renderGraph, renderGraphReading, renderScope });
})();
