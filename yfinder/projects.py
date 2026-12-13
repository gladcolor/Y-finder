"""Data-only portable projects and notebooks. No network or model access."""
from __future__ import annotations

import datetime as dt
import json
import re
from urllib.parse import urlsplit, parse_qsl, urlencode, urlunsplit

FILE_MAX = 2 * 1024 * 1024
DROP = set('sid session session_id rid response_id prev_response_id model code access_code token delete_token api_key key '
           'tiles tile_url tile_key cog_key cog_url previews preview series samples rows features geometry coordinates '
           'proposal uploads files meta chart focus __proto__ constructor prototype'.split())
EVENTS = set('text tool results choices graph scope layer zoom recommendations handbook citations error done '
             'refine_candidates refine_check refine_web'.split())
LAYER_FIELDS = ('id', 'title', 'kind', 'source', 'style')


def clean_url(value):
    if not isinstance(value, str):
        return ''
    try:
        u = urlsplit(value)
        if u.scheme not in ('http', 'https') or not u.hostname or u.username or u.password:
            return ''
        if '/api/cog/' in u.path or '/api/layers/' in u.path:
            return ''
        query = [(k, v) for k, v in parse_qsl(u.query) if not re.search(r'key|token|signature|credential|secret', k, re.I)]
        return urlunsplit((u.scheme, u.netloc, u.path, urlencode(query), u.fragment))
    except ValueError:
        return ''


def _clean(value, depth=0):
    if depth > 35:
        raise ValueError('This project has too many nested fields.')
    if isinstance(value, list):
        return [_clean(x, depth + 1) for x in value]
    if isinstance(value, dict):
        if value.get('type') in ('Feature', 'FeatureCollection'):
            return None
        out = {}
        for k, v in value.items():
            if k.lower() in DROP:
                continue
            if k == 'data':  # Only study-card source names, never preview or uploaded data.
                if isinstance(v, list):
                    # The instrument mark stays, as in static/projects.js, so shared studies keep it.
                    out[k] = [{'name': str(x['name']), **({'kind': 'instrument'} if x.get('kind') == 'instrument' else {})}
                              for x in v if isinstance(x, dict) and isinstance(x.get('name'), str)]
                continue
            if k == 'layer':
                if isinstance(v, dict):
                    out[k] = {f: v[f] for f in LAYER_FIELDS if isinstance(v.get(f), str) and not re.search(r'https?://|api/', v[f])}
                continue
            if k == 'layers':
                continue
            if k in ('url', 'free_url', 'viewer', 'link'):
                out[k] = clean_url(v)
            elif isinstance(v, (dict, list, str, int, float, bool)) or v is None:
                out[k] = _clean(v, depth + 1)
        return out
    return value


def validate(project):
    if not isinstance(project, dict) or project.get('format') != 'yfinder-project' or type(project.get('version')) is not int or project['version'] != 1:
        raise ValueError('Choose a Y-finder project file with version 1.')
    c = project.get('conversation')
    if not isinstance(c, dict) or not isinstance(c.get('title'), str) or not isinstance(c.get('turns'), list) or not c['turns']:
        raise ValueError('This project has no valid conversation.')
    if c.get('studies') is not None and (not isinstance(c['studies'], list) or not all(isinstance(r, dict) for r in c['studies'])):
        raise ValueError('This project contains invalid studies.')
    turns = []
    for t in c['turns']:
        if not isinstance(t, dict) or not isinstance(t.get('ev'), list) or (t.get('q') is not None and not isinstance(t['q'], str)):
            raise ValueError('This project contains an invalid turn.')
        turns.append({**_clean({k: t[k] for k in ('q', 'tag', 'mode', 'r') if k in t}),
                      'ev': [_clean(e) for e in t['ev'] if isinstance(e, dict) and e.get('type') in EVENTS]})
        for e in turns[-1]['ev']:
            kind = e['type']
            if kind == 'graph':
                g = e.get('graph')
                if not isinstance(g, dict) or not all(isinstance(g.get(k), list) and all(isinstance(x, dict) for x in g[k]) for k in ('nodes', 'edges')):
                    raise ValueError('This project contains an invalid graph.')
            if kind == 'scope' and not isinstance(e.get('scope'), dict):
                raise ValueError('This project contains an invalid scope.')
            if kind == 'recommendations':
                if not isinstance(e.get('picks'), list) or not all(isinstance(p, dict) for p in e['picks']):
                    raise ValueError('This project contains invalid datasets.')
                for p in e['picks']:
                    if not isinstance(p.get('fit'), dict):
                        p['fit'] = {'overall': 'unknown'}
            if kind == 'text' and not isinstance(e.get('delta'), str):
                raise ValueError('This project contains invalid text.')
    out = {'format': 'yfinder-project', 'version': 1,
           'saved_at': str(project.get('saved_at') or dt.datetime.now(dt.timezone.utc).isoformat())[:80],
           'app_version': str(project.get('app_version') or '')[:80],
           'conversation': {**_clean({k: c[k] for k in ('title', 'created', 'updated', 'studies', 'explore', 'had_uploads') if k in c}), 'turns': turns}}
    if len(json.dumps(out, ensure_ascii=False, allow_nan=False).encode()) > FILE_MAX:
        raise ValueError('This project is too large. The file limit is 2 MB.')
    return out


def notebook(project):
    from . import handbooks
    c = validate(project)['conversation']
    events = [e for t in c['turns'] for e in t['ev']]
    last = lambda kind, field, default: next((e.get(field, default) for e in reversed(events) if e['type'] == kind), default)
    scope = last('scope', 'scope', {})
    picks = last('recommendations', 'picks', [])
    question = last('graph', 'graph', {}).get('question') or next((t['q'] for t in c['turns'] if t.get('q')), c['title'])
    cells = []

    def cell(kind, source):
        d = {'cell_type': kind, 'metadata': {}, 'source': source.splitlines(keepends=True), 'id': f'cell-{len(cells)}'}
        if kind == 'code':
            d.update(execution_count=None, outputs=[])
        cells.append(d)

    bbox = scope.get('bbox')
    years = [scope.get('time_start'), scope.get('time_end')]
    years = [int(str(y)[:4]) if re.fullmatch(r'\d{4}', str(y)[:4]) else y for y in years]
    cell('markdown', f'# {question}\n\nCreated {dt.date.today().isoformat()}\n\n' + '\n'.join(
        f'- {label}: {scope.get(key, "Not stated")}' for label, key in (
            ('Place', 'extent_name'), ('Bounding box', 'bbox'), ('From', 'time_start'), ('To', 'time_end'),
            ('Detail (m)', 'spatial_resolution_m'), ('Unit', 'unit_of_analysis'))))
    cell('code', '# Install the packages used below in your own environment.\n# Get any required account credentials from the source.\n'
         f'BBOX = {bbox!r}\nYEARS = {years!r}\n')
    for p in picks:
        if p.get('role') not in ('core', 'supporting'):
            continue
        url = clean_url(p.get('url'))
        cell('markdown', f'## {p.get("title", "Dataset")}\n\nSource: {url}\n\nAccess: {p.get("access") or p.get("access_class", "Check source terms")}\n\nFit: {p.get("fit", {}).get("overall", "Not checked")}\n')
        hb = handbooks.get(str(p.get('ref') or ''))
        examples = re.findall(r'```python\s*\n(.*?)```', hb['markdown'], re.S) if hb else []
        fallback = f'Landing page: {url}\nAccess route: {p.get("access") or "Follow the source instructions."}'
        code = examples[0].strip() if examples else '\n'.join('# ' + line for line in fallback.splitlines())
        # Only replace obvious single-line literal parameters, not arbitrary example expressions.
        for name, value in (('bbox', bbox), ('years', years)):
            if value:
                code = re.sub(rf'(?m)^(\s*{name}\s*=\s*)\[[^\n]*?\]', lambda m: m[1] + repr(value), code, flags=re.I)
        # Handbooks are local examples, but an accidental literal credential must never be exported.
        code = re.sub(r'(?im)^.*(?:api_?key|access_?token|password|secret)\s*=\s*[\'"][^\'"\n]+[\'"].*$', '# Set credentials through environment variables.', code)
        code = re.sub(r'sk-[A-Za-z0-9_-]{16,}|AKIA[0-9A-Z]{16}', '[credential removed]', code)
        code = re.sub(r'(?i)([?&](?:api_?key|access_?token|token|key|signature|sig|credential|secret)=)[^&\s\'"<>]+', r'\1[credential removed]', code)
        if p.get('access_class') != 'open':
            code = '# This source may need an account or institutional access.\n' + code
        cell('code', code + '\n')
    return {'nbformat': 4, 'nbformat_minor': 5, 'metadata': {'kernelspec': {'display_name': 'Python 3', 'language': 'python', 'name': 'python3'}}, 'cells': cells}
