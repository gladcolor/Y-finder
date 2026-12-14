/* Data-only portable project format and browser exports. No requests or UI side effects. */
(() => {
  'use strict';
  const MAX = 2 * 1024 * 1024;
  const drop = new Set(('sid session session_id rid response_id prev_response_id model code access_code token delete_token api_key key ' +
    'tiles tile_url tile_key cog_key cog_url previews preview series samples rows features geometry coordinates ' +
    'proposal uploads files meta chart focus __proto__ constructor prototype').split(' '));
  const events = new Set(('text tool results choices graph scope layer zoom recommendations handbook citations error done ' +
    'refine_candidates refine_check refine_web').split(' '));
  const obj = x => !!x && typeof x === 'object' && !Array.isArray(x);
  function url(value) {
    if (typeof value !== 'string' || !/^https?:\/\//i.test(value)) return '';
    try {
      const u = new URL(value);
      if (u.username || u.password || /\/api\/(cog|layers)\//.test(u.pathname)) return '';
      [...u.searchParams.keys()].forEach(k => { if (/key|token|signature|credential|secret/i.test(k)) u.searchParams.delete(k); });
      return u.href;
    } catch { return ''; }
  }
  function clean(value, depth = 0) {
    if (depth > 35) throw new Error('This project has too many nested fields.');
    if (Array.isArray(value)) return value.map(x => clean(x, depth + 1));
    if (!obj(value)) return value;
    if (['Feature', 'FeatureCollection'].includes(value.type)) return null;
    const out = {};
    for (const [k, v] of Object.entries(value)) {
      if (drop.has(k.toLowerCase())) continue;
      if (k === 'data') {
        if (Array.isArray(v)) out[k] = v.filter(x => obj(x) && typeof x.name === 'string').map(x => x.kind === 'instrument' ? {name: x.name, kind: 'instrument'} : {name: x.name});
      } else if (k === 'layer') {
        if (obj(v)) out[k] = Object.fromEntries(['id', 'title', 'kind', 'source', 'style'].filter(f => typeof v[f] === 'string' && !/https?:\/\/|api\//.test(v[f])).map(f => [f, v[f]]));
      } else if (k !== 'layers') out[k] = ['url', 'free_url', 'viewer', 'link'].includes(k) ? url(v) : clean(v, depth + 1);
    }
    return out;
  }
  function validate(p) {
    if (!obj(p) || p.format !== 'yfinder-project' || p.version !== 1) throw new Error('Choose a Y-finder project file with version 1.');
    const c = p.conversation;
    if (!obj(c) || typeof c.title !== 'string' || !Array.isArray(c.turns) || !c.turns.length) throw new Error('This project has no valid conversation.');
    const turns = c.turns.map(t => {
      if (!obj(t) || !Array.isArray(t.ev) || (t.q != null && typeof t.q !== 'string')) throw new Error('This project contains an invalid turn.');
      const ev = t.ev.filter(e => obj(e) && events.has(e.type)).map(e => clean(e));
      for (const e of ev) {
        if ((e.type === 'graph' && (!obj(e.graph) || !Array.isArray(e.graph.nodes) || !Array.isArray(e.graph.edges) || !e.graph.nodes.every(obj) || !e.graph.edges.every(obj))) ||
            (e.type === 'scope' && !obj(e.scope)) || (e.type === 'recommendations' && (!Array.isArray(e.picks) || !e.picks.every(obj))) ||
            (e.type === 'text' && typeof e.delta !== 'string')) throw new Error('This project contains an invalid event.');
        if (e.type === 'recommendations') e.picks.forEach(p => { if (!obj(p.fit)) p.fit = {overall: 'unknown'}; });
      }
      return {...clean(Object.fromEntries(['q', 'tag', 'mode', 'r'].filter(k => k in t).map(k => [k, t[k]]))), ev};
    });
    const conversation = {...clean(Object.fromEntries(['title', 'created', 'updated', 'studies', 'explore', 'had_uploads'].filter(k => k in c).map(k => [k, c[k]]))), turns};
    if (conversation.studies && (!Array.isArray(conversation.studies) || !conversation.studies.every(obj))) throw new Error('This project contains invalid studies.');
    const out = {format: 'yfinder-project', version: 1, saved_at: String(p.saved_at || new Date().toISOString()).slice(0, 80), app_version: String(p.app_version || '').slice(0, 80), conversation};
    if (new Blob([JSON.stringify(out)]).size > MAX) throw new Error('This project is too large. The file limit is 2 MB.');
    return out;
  }
  const slug = title => String(title || 'project').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 80) || 'project';
  function csv(picks) {
    const columns = ['title', 'source', 'provider', 'link', 'access_class', 'fit', 'fit_note', 'area_reason', 'time_reason', 'detail_reason', 'access_reason', 'years', 'spatial_detail', 'factors', 'role', 'license_or_access_note'];
    const cell = v => {
      let s = String(v ?? '');
      if (/^[=+\-@\t\r]/.test(s)) s = "'" + s;
      return '"' + s.replace(/"/g, '""') + '"';
    };
    // the fit as the page words it; fit_note says what to check, and a frequency hint follows the time reason
    const fitWords = {good: 'fits', likely: 'fits, needs a check', partial: 'partly fits', poor: 'poor fit', unknown: 'not checked'};
    const rows = picks.map(p => [p.title, p.source, p.provider, url(p.url), p.access_class || p.fit?.access?.label,
      fitWords[p.fit?.overall] || p.fit?.overall, p.fit?.overall_reason, p.fit?.extent?.reason,
      [p.fit?.time?.reason, p.fit?.time?.hint].filter(Boolean).join(' '), p.fit?.resolution?.reason, p.fit?.access?.reason,
      p.time || [p.t0, p.t1].filter(Boolean).join(' - '), p.resolution || p.res_m, (p.factors || []).join('; '), p.role,
      p.license || p.access || p.limitations]);
    return '\ufeff' + [columns, ...rows].map(row => row.map(cell).join(',')).join('\r\n') + '\r\n';
  }
  function ris(run) {
    const line = (tag, v) => v == null || v === '' ? '' : `${tag}  - ${String(v).replace(/[\r\n\u0000-\u001f]+/g, ' ')}\r\n`;
    return (run?.studies || []).map(c => line('TY', c.venue ? 'JOUR' : 'GEN') + line('TI', c.title) +
      (c.authors || []).map(a => line('AU', a)).join('') + line('PY', c.year) + line('JO', c.venue) + line('DO', c.doi) +
      line('UR', url(c.url)) + line('AB', `Data: ${(c.data || []).map(d => d.name + (d.kind === 'instrument' ? ' (instrument)' : '')).join('; ') || 'not stated'}; Methods: ${c.methods || 'not stated'}`) +
      line('N1', 'Found with Y-finder') + 'ER  - \r\n').join('\r\n');
  }
  // Exploration findings answer one scope (area, years, unit) and one graph. After either changes they are stale:
  // shown as earlier findings, never exported or counted as checked links.
  function exploreBasis(scope, graph) {
    const s = obj(scope) ? scope : {}, g = obj(graph) ? graph : {};
    return JSON.stringify([['bbox', 'time_start', 'time_end', 'unit_of_analysis'].map(k => s[k] ?? null),
      String(g.question || ''), String(g.outcome || ''),
      (Array.isArray(g.nodes) ? g.nodes : []).filter(obj).map(n => `${n.id}:${n.label}`).sort(),
      (Array.isArray(g.edges) ? g.edges : []).filter(obj).map(e => `${e.source}>${e.target}`).sort()]);
  }
  function exploreStale(x, scope, graph) {
    if (!obj(x)) return false;
    if (typeof x.basis === 'string') return x.basis !== exploreBasis(scope, graph);
    return x.outdated === true;
  }
  const currentExplore = (x, scope, graph) => obj(x) && !exploreStale(x, scope, graph) ? x : null;
  // A short fingerprint of what a shared copy holds, to tell whether the conversation changed after it was shared.
  // The times that change on every save (created, updated, saved_at) are left out.
  function fingerprint(project) {
    const c = obj(project) && obj(project.conversation) ? {...project.conversation} : {};
    delete c.created; delete c.updated;
    const s = JSON.stringify(c); let h1 = 0xdeadbeef, h2 = 0x41c6ce57;
    for (let i = 0; i < s.length; i++) { const ch = s.charCodeAt(i); h1 = Math.imul(h1 ^ ch, 2654435761); h2 = Math.imul(h2 ^ ch, 1597334677); }
    h1 = Math.imul(h1 ^ (h1 >>> 16), 2246822507) ^ Math.imul(h2 ^ (h2 >>> 13), 3266489909);
    h2 = Math.imul(h2 ^ (h2 >>> 16), 2246822507) ^ Math.imul(h1 ^ (h1 >>> 13), 3266489909);
    return (h2 >>> 0).toString(36) + '-' + (h1 >>> 0).toString(36);
  }
  // What Copy link does with a link this browser made: 'new' (none, or expired), 'copy' (nothing changed since it was
  // shared: copy it as it is) or 'ask' (the conversation changed: the shared copy is updated only after the person agrees).
  function shareStep(own, print, now = Date.now()) {
    if (!obj(own) || !own.id || !own.token || !(Date.parse(own.expires) > now)) return 'new';
    return own.print && own.print === print ? 'copy' : 'ask';
  }
  // The links of conversations being deleted (all links when owners is null): their shared copies are deleted too.
  function linksFor(links, owners) {
    return Object.entries(obj(links) ? links : {}).filter(([owner, l]) => obj(l) && l.id && (!owners || owners.includes(owner)))
      .map(([owner, l]) => ({owner, id: l.id, token: l.token, expires: l.expires}));
  }
  window.YFProject = {MAX, clean, validate, csv, ris, slug, exploreBasis, exploreStale, currentExplore, fingerprint, shareStep, linksFor};
})();
