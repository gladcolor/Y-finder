import json
from types import SimpleNamespace

import pytest

from yfinder import refine
from yfinder.session import Session
from tests.frontend_js import front_end_js


def version():
    return dict(question='How does tree canopy relate to summer temperature in Connecticut tracts in 2020?',
                direction='focused', change='One outcome and one exposure', why='A shared unit permits a fair comparison.',
                scope=dict(place='Connecticut', time_start='2020', time_end='2020', resolution_m=None, unit='tract'),
                needs=[dict(measure='tree canopy', query='tree canopy Connecticut'),
                       dict(measure='temperature', query='temperature Connecticut')])


def test_parse_and_validate():
    for direction in refine.DIRECTIONS:
        assert refine.validate('A question about trees?', direction)
    for q, d in [('short', 'fit'), ('x' * 601, 'fit'), ('valid question', 'bogus'), ([], 'fit')]:
        with pytest.raises(ValueError):
            refine.validate(q, d)
    assert len(refine.parse(json.dumps({'versions': [version()] * 3}))) == 3
    long, two = version(), version()
    long['question'] = 'word ' * 46
    two['question'] = 'Which tracts? Which years?'
    assert len(refine.parse(json.dumps({'versions': [long, version(), version()]}))) == 2  # a rambling version is dropped
    with pytest.raises(ValueError):
        refine.parse(json.dumps({'versions': [long, two, version()]}))  # fewer than two usable versions
    a_bit_long = version(); a_bit_long['question'] = 'word ' * 33 + '?'
    assert len(refine.parse(json.dumps({'versions': [a_bit_long, version()]}))) == 2


def test_readiness_and_relevance():
    good = {'found': True, 'best': {'fit': {'overall': 'good', **{k: {'label': 'good'} for k in ('extent', 'time', 'resolution')}}}}
    partial = {'found': True, 'best': {'fit': {'overall': 'partial'}}}
    missing = {'found': False, 'best': None}
    assert refine.readiness([good, good]) == 'ready'
    assert refine.readiness([good, missing]) == 'partial'
    assert refine.readiness([good, missing, missing]) == 'gaps'
    assert refine.readiness([partial, partial]) == 'partial'
    assert not refine.relevant('adult asthma prevalence', {'title': 'Connecticut tree canopy', 'description': ''})
    assert refine.relevant('tree canopy', {'title': 'Tree canopy cover'})
    assert not refine.relevant('motorized travel time to clinic', {'title': 'Accessibility to healthcare (Walking Only)', 'description': 'Walking travel time to clinic'})
    assert not refine.relevant('asthma prevalence', {'title': 'Asthma mortality'})
    assert not refine.relevant('onion yield', {'title': 'Cereal yield by country'})
    assert not refine.relevant('employment rate', {'title': 'GDP per person employed', 'description': 'employment'})
    assert not refine.relevant('tree canopy cover', {'title': 'Street tree inventory'})
    assert not refine.relevant('tree canopy cover', {'title': 'Street tree inventory', 'description': 'Tree points used for canopy management.'})
    assert not refine.relevant('tree canopy cover', {'title': 'Global Forest Canopy Height from GEDI'})
    assert not refine.relevant('tree cover', {'title': 'Global Canopy Height 2020'})
    assert not refine.relevant('vegetation cover percentage', {'title': 'MCD12Q2 Land Cover Dynamics Yearly Global'})
    assert not refine.relevant('population by age', {'title': 'Total Population Counts'})
    assert not refine.relevant('median household income', {'title': 'Poverty rate'})
    assert not refine.relevant('population density', {'title': 'Census centers of population'})
    assert not refine.relevant('gridded population', {'title': 'Accessibility to healthcare', 'description': 'Travel times for the population.'})
    assert not refine.relevant('modeled land-based travel time', {'title': 'Accessibility (Walking Only)', 'description': 'land-based travel time'})
    assert not refine.relevant('gridded population', {'title': 'Kenya - Subnational Population Statistics', 'unit': 'county'})
    assert refine.relevant('gridded population', {'title': 'WorldPop population counts', 'description': '100 m raster population counts', 'res_m': 100})


def test_context_and_trusted_hint(monkeypatch):
    s = Session('test-context')
    s.graph = dict(question='Original question?', nodes=[dict(id='a', label='Canopy', core=True, coverage='covered')], edges=[])
    s.scope = {'extent_name': 'Connecticut', 'bbox': [-74, 40, -71, 43]}
    s.picks = [dict(ref='cur:test', title='Trees', factors=['a'], fit={'overall': 'good'}, meta={'res_m': 30})]
    monkeypatch.setattr(refine.explore, 'brief', lambda s: 'Preview finding')
    ctx = refine.context(s, 'Original question?')
    assert ctx['graph']['nodes'][0]['coverage'] == 'covered'
    assert ctx['picks'][0]['ref'] == 'cur:test' and ctx['explore'] == 'Preview finding'
    assert 'graph' not in refine.context(s, 'Unrelated question?')
    assert not refine.chat_note(s, {'id': 'foreign', 'i': 0, 'question': 'ATTACK'})
    r = dict(id='owned', question='Original question?', direction='fit', versions=[version()], checks={})
    refine.remember(s, r)
    note = refine.chat_note(s, {'id': 'owned', 'i': 0, 'version': {'question': 'ATTACK'}})
    assert 'ATTACK' not in note and 'Connecticut' in note and 'Original question?' in note
    assert not refine.chat_note(Session('other'), {'id': 'owned', 'i': 0})
    for i in range(12):
        refine.remember(s, dict(r, id=str(i)))
    assert len(s.refines) == 10 and 'owned' not in s.refines


def test_scope_reuse_and_failed_geocode(monkeypatch):
    s = Session('scope-test'); s.scope = {'extent_name': 'Connecticut', 'bbox': [-74, 40, -71, 43]}
    monkeypatch.setattr(refine.sources, 'geocode', lambda p: pytest.fail('should reuse'))
    assert refine.study_scope(s, version()['scope'])['bbox'] == s.scope['bbox']
    s.scope['extent_name'] = 'Connecticut, United States'
    assert refine.study_scope(s, version()['scope'])['bbox'] == s.scope['bbox']
    monkeypatch.setattr(refine.sources, 'geocode', lambda p: None)
    assert refine.study_scope(Session('empty'), version()['scope'])['bbox'] is None


def test_stream_and_checks(monkeypatch):
    s = Session('events-test')
    meta = dict(id='cur:canopy', title='Tree canopy temperature', bbox=[-180, -90, 180, 90],
                t0=2010, t1=2025, unit='tract', access_class='open')
    cat = SimpleNamespace(search=lambda *a, **k: [meta], get=lambda ref: meta)
    monkeypatch.setattr(refine.catalog, 'load', lambda: cat)
    monkeypatch.setattr(refine.sources, 'geocode', lambda p: {'bbox': [-74, 40, -71, 43]})
    calls = []
    def create(**kw):
        calls.append(kw)
        return SimpleNamespace(output_text=json.dumps({'versions': [version()] * 3}),
                               usage=SimpleNamespace(input_tokens=100, output_tokens=200, input_tokens_details=None))
    monkeypatch.setattr(refine, 'model_client', lambda: SimpleNamespace(responses=SimpleNamespace(create=create)))
    monkeypatch.setattr(refine.models, 'current', lambda family='terra': 'gpt-6.1-terra' if family == 'terra' else 'gpt-6-luna')
    ev = list(refine.run(s, 'Does canopy cool Connecticut?', 'fit', True))
    assert ev[0]['type'] == 'refine_candidates' and ev[-1]['type'] == 'done'
    assert len([e for e in ev if e['type'] == 'refine_check']) == 3
    assert all(e['readiness'] == 'ready' for e in ev if e['type'] == 'refine_check')
    assert calls[0]['text']['format']['strict'] and 'tools' not in calls[0]
    assert len(calls) == 1 and len(s.refines) == 1


def test_endpoint_validation_limits_and_locks(monkeypatch):
    from yfinder import app, session
    client = app.create_app().test_client()
    for body in [[], {}, {'question': 'x' * 601}, {'question': 'Valid question?', 'direction': 'bad'}]:
        assert client.post('/api/refine', json=body).status_code == 400
    monkeypatch.setattr(app, 'ACCESS_CODE', 'secret')
    assert client.post('/api/refine', json={'question': 'Valid question?'}).status_code == 401
    monkeypatch.setattr(app, 'ACCESS_CODE', '')
    monkeypatch.setattr(app, 'REFINE_RATE_PER_HOUR', 1)
    monkeypatch.setattr(app, 'REFINE_DAILY_CAP', 2)
    app._refine_rate.clear(); app._refine_day.update(date=app.time.strftime('%Y-%m-%d'), n=0)
    monkeypatch.setattr(refine, 'run', lambda *a: iter([{'type': 'done', 'elapsed': 0}]))
    r = client.post('/api/refine', json={'sid': 'endpoint-test', 'question': 'Valid question?'})
    assert r.status_code == 200 and b'"type": "session"' in r.data
    assert not session.peek('endpoint-test').refine_lock.locked()
    assert client.post('/api/refine', json={'question': 'Valid question?'}).status_code == 429
    assert client.post('/api/refine', json={'question': 'Valid question?'}, headers={'X-Real-IP': 'other'}).status_code == 200
    assert client.post('/api/refine', json={'question': 'Valid question?'}, headers={'X-Real-IP': 'third'}).status_code == 429
    s = session.get('busy-refine'); s.refine_lock.acquire()
    try:
        assert client.post('/api/refine', json={'sid': s.sid, 'question': 'Valid question?'}).status_code == 409
    finally:
        s.refine_lock.release()


def test_catalog_partial_gap_unknown(monkeypatch):
    s = Session('catalog-fixture')
    meta = dict(id='cur:tree', title='Tree canopy', bbox=[-74, 40, -71, 43], t0=2010, t1=2025, unit='tract')
    monkeypatch.setattr(refine.catalog, 'load', lambda: SimpleNamespace(search=lambda *a, **k: [meta], get=lambda r: meta))
    monkeypatch.setattr(refine.sources, 'geocode', lambda p: None)
    c = refine.check_version(s, version(), refine.time.monotonic() + 12)
    assert c['readiness'] == 'partial'
    assert c['needs'][0]['found'] and not c['needs'][1]['found']
    assert c['needs'][0]['best']['fit']['extent']['label'] == 'unknown'
    monkeypatch.setattr(refine, 'relevant', lambda *a: False)
    assert refine.check_version(s, version(), refine.time.monotonic() + 12)['readiness'] == 'gaps'


@pytest.mark.parametrize('count,expected', [(2, 'ready'), (1, 'partial'), (0, 'gaps')])
def test_readiness_saved_catalog_fixture(monkeypatch, count, expected):
    from pathlib import Path
    items = json.loads((Path(__file__).parent / 'fixtures/refine_catalog.json').read_text(encoding='utf-8'))[:count]
    cat = SimpleNamespace(search=lambda *a, **k: items, get=lambda ref: next((m for m in items if m['id'] == ref), None))
    monkeypatch.setattr(refine.catalog, 'load', lambda: cat)
    s = Session('saved-fixture'); s.scope = dict(extent_name='Connecticut', bbox=[-74,40,-71,43])
    assert refine.check_version(s, version(), refine.time.monotonic() + 12)['readiness'] == expected


def test_refine_busy_session_not_evicted():
    from yfinder import session
    s = session.get('refine-busy-expiry'); s.last = 0; s.refine_lock.acquire()
    try:
        session.sweep()
        assert session.peek(s.sid) is s
    finally:
        s.refine_lock.release(); session.reset(s.sid)


def test_failed_refine_logs_usage_and_unlocks(monkeypatch, tmp_path):
    from yfinder import app, session
    monkeypatch.setattr(refine, 'LOG_TURNS', True)
    monkeypatch.setattr(refine, 'RUNTIME_DIR', tmp_path)
    monkeypatch.setattr(app, '_allow_refine', lambda: None)
    def fail(s, q, d, draft, usage):
        usage.update(input=12, output=8)
        raise ValueError('Malformed structured output')
        yield
    monkeypatch.setattr(refine, '_run', fail)
    r = app.create_app().test_client().post('/api/refine', json=dict(sid='failed-refine', question='Does this question work?'))
    assert b'"type": "error"' in r.data and b'Malformed structured output' not in r.data
    assert not session.peek('failed-refine').refine_lock.locked()
    record = json.loads(next((tmp_path / 'logs').glob('*.jsonl')).read_text())
    assert record['failed'] and record['usage']['output'] == 8


def test_deadline_and_model_failure(monkeypatch):
    import time
    def slow(*a):
        time.sleep(.06)
        return dict(readiness='ready', needs=[])
    monkeypatch.setattr(refine, 'CHECK_SECONDS', .01)
    monkeypatch.setattr(refine, 'check_version', slow)
    monkeypatch.setattr(refine.catalog, 'load', lambda: SimpleNamespace(search=lambda *a, **k: [], get=lambda r: None))
    monkeypatch.setattr(refine, 'model_client', lambda: SimpleNamespace(responses=SimpleNamespace(create=lambda **k:
        SimpleNamespace(output_text=json.dumps({'versions': [version()] * 3}), usage=None))))
    s = Session('timeout-test')
    ev = list(refine.run(s, 'A long enough question?', 'focused'))
    assert [e['type'] for e in ev] == ['refine_candidates', 'refine_check', 'refine_check', 'refine_check', 'done']
    assert all(e['readiness'] == 'unchecked' for e in ev if e['type'] == 'refine_check')  # out of time is not "gaps"
    time.sleep(.08)
    assert all(c['readiness'] == 'unchecked' for c in next(iter(s.refines.values()))['checks'].values())


def test_static_toggle_tour_and_history():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    js = front_end_js()
    html = (root / 'static/index.html').read_text(encoding='utf-8')
    assert "local.get('yf_refine') !== '0'" in js
    assert "local.get('yf_tour_seen')" in js and '!window.YF_TEST' in js and '!lastConv' in js and '!wtok' in js
    assert "if (t.r)" in js and 'handleRefine(ev, card)' in js
    assert '<dialog id="tour"' in html and 'id="tourRefine" type="checkbox"' in html


def test_leads_follow_the_graph_not_the_topic():
    """Catalog leads come from the question and, after a search, the graph's core factors in the study area;
    no topic words are special."""
    ctx = {'question': 'q', 'scope': {'extent_name': 'New Haven, Connecticut'}, 'graph': {'nodes': [
        {'id': 'canopy', 'label': 'Tree canopy', 'core': True, 'role': 'driver'},
        {'id': 'heat', 'label': 'Summer heat', 'core': True, 'role': 'outcome'},
        {'id': 'era', 'label': 'Era', 'core': False, 'role': 'context'}]}}
    assert refine.seed_queries(ctx) == ['Tree canopy New Haven', 'Summer heat New Haven']
    assert refine.seed_queries({'question': 'How is forest loss changing the Amazon?'}) == []


def test_version_in_another_direction_is_relabelled(monkeypatch):
    other = version(); other['direction'] = 'deeper'
    monkeypatch.setattr(refine, 'check_version', lambda *a: dict(readiness='ready', needs=[]))
    monkeypatch.setattr(refine.catalog, 'load', lambda: SimpleNamespace(search=lambda *a, **k: [], get=lambda r: None))
    monkeypatch.setattr(refine, 'model_client', lambda: SimpleNamespace(responses=SimpleNamespace(create=lambda **k:
        SimpleNamespace(output_text=json.dumps({'versions': [version(), other, version()]}), usage=None))))
    ev = list(refine.run(Session('relabel-test'), 'A long enough question?', 'focused'))
    assert [v['direction'] for v in ev[0]['versions']] == ['focused'] * 3


def test_ready_needs_only_what_the_version_set():
    good = {'label': 'good'}
    def f(time='good', res='good', extent='good'):
        return {'overall': 'good', 'extent': {'label': extent}, 'time': {'label': time}, 'resolution': {'label': res}}
    need = lambda fit: {'found': True, 'best': {'fit': fit}}
    tracts = {'time_start': '2020', 'time_end': '2020', 'spatial_resolution_m': None}
    assert refine.readiness([need(f(res='unknown')), need(f())], tracts) == 'ready'       # reporting units: no cell size
    assert refine.readiness([need(f(time='unknown')), need(f())], tracts) == 'partial'    # 2020 asked, dates not listed
    assert refine.readiness([need(f(res='unknown')), need(f())], {**tracts, 'spatial_resolution_m': 30}) == 'partial'
    assert refine.readiness([need(f(extent='unknown')), need(f())], tracts) == 'partial'  # the place must be confirmed
    assert good


def test_parks_and_green_space_match_parkland():
    assert refine.relevant('Parkland area', {'title': 'Parks and Open Space'})
    assert refine.relevant('green space access', {'title': "New York City's Green Spaces and Trees 2015"})
    assert not refine.relevant('Parkland area', {'title': 'NYC Citi Bike availability'})


def test_compound_place_falls_back_to_its_last_part(monkeypatch):
    asked = []
    def geocode(name):
        asked.append(name)
        return {'bbox': [33.9, -4.7, 41.9, 5.0]} if name == 'Kenya' else None
    monkeypatch.setattr(refine.sources, 'geocode', geocode)
    sc = refine.study_scope(Session('place-test'), dict(place='Nairobi and Turkana counties, Kenya', time_start='2020',
                                                         time_end='2020', resolution_m=None, unit='settlement'))
    assert asked == ['Nairobi and Turkana counties, Kenya', 'Nairobi and Turkana, Kenya', 'Kenya'] and sc['bbox'] == [33.9, -4.7, 41.9, 5.0]


def test_check_searches_side_by_side_and_reports_late_needs(monkeypatch):
    """All of a version's searches start together; a need whose search misses the deadline makes the version
    unchecked, never a gap."""
    import threading
    import time
    started, release = [], threading.Event()
    meta = dict(id='cur:tree', title='Tree canopy', bbox=[-74, 40, -71, 43], t0=2010, t1=2025, unit='tract')
    def search(q, **k):
        started.append(q)
        if 'temperature' in q.lower():
            release.wait(1)
        return [meta]
    monkeypatch.setattr(refine.catalog, 'load', lambda: SimpleNamespace(search=search, get=lambda r: meta))
    monkeypatch.setattr(refine.sources, 'geocode', lambda p: None)
    t = time.monotonic()
    c = refine.check_version(Session('side-by-side'), version(), time.monotonic() + .3)
    release.set()
    assert time.monotonic() - t < .9 and len(started) == 4   # four searches, none waiting for another
    assert c['readiness'] == 'unchecked'
    assert c['needs'][0]['found'] and c['needs'][1]['note'] == 'Check timed out'


def test_one_geocoder_request_per_place(monkeypatch):
    import threading
    import time
    calls, cache = [], {}
    def geocode(name):
        if name in cache:
            return cache[name]
        calls.append(name); time.sleep(.05)
        cache[name] = {'bbox': [-84.6, 33.6, -84.3, 33.9]}
        return cache[name]
    monkeypatch.setattr(refine.sources, 'geocode', geocode)
    scope = dict(place='Atlanta', time_start='2019', time_end='2019', resolution_m=None, unit='tract')
    out = []
    ts = [threading.Thread(target=lambda: out.append(refine.study_scope(Session('geo-once'), scope))) for _ in range(3)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert calls == ['Atlanta'] and all(o['bbox'] == [-84.6, 33.6, -84.3, 33.9] for o in out)


def test_place_without_unit_words():
    assert refine.plain_place('Atlanta-area counties') == 'Atlanta'
    assert refine.plain_place('Greater Boston neighborhoods, Massachusetts') == 'Boston, Massachusetts'
    assert refine.plain_place('Fulton County, Georgia') == 'Fulton County, Georgia'   # one county is a place
    assert refine.plain_place('New Haven census tracts') == 'New Haven'


def test_weather_is_not_a_health_outcome():
    weather = {'title': 'gridMET daily weather', 'description': 'Daily surface meteorological data: temperature, humidity'}
    assert not refine.relevant('Heat-related illness among older adults', weather)
    assert refine.relevant('Heat-wave days', weather)
    assert refine.relevant('Heat-related illness among older adults', {'title': 'Heat Health Census Tract Summaries'})
    assert refine.relevant('Current asthma', {'title': 'PLACES: local data for better health', 'description': 'asthma'})



def web_lead(**kw):
    return dict(dict(version=0, need=0, title='Canopy data', url='https://data.example.org/canopy',
                     publisher='City data', years='2020', note='Canopy by tract'), **kw)


def test_web_validation_and_dead_links(monkeypatch):
    monkeypatch.setenv('YFINDER_LINKCHECK', '1')
    monkeypatch.setattr(refine.sources, '_public_host', lambda h: h == 'data.example.org')
    from yfinder import verify
    opened = []
    def dead(url):
        opened.append(url)
        return url.endswith('/dead')
    monkeypatch.setattr(verify, '_link_dead', dead)
    leads = [web_lead(), web_lead(), web_lead(version=99), web_lead(need=-1), web_lead(version=True),
             web_lead(url='file:///etc/passwd'), web_lead(url='http://127.0.0.1/'),
             web_lead(url='https://data.example.org/dead'), web_lead(version=1)]
    out = refine.validate_web(leads, [version(), version()])
    assert len(out) == 2 and all(x['url'].endswith('/canopy') for x in out)
    assert sorted(opened) == ['https://data.example.org/canopy', 'https://data.example.org/dead']


def test_web_merge_never_ready_and_unchecked():
    check = dict(readiness='gaps', needs=[dict(measure='canopy', found=False, best=None)], scope={})
    out = refine.merge_web(check, [web_lead()], 0)
    assert out['readiness'] == 'partial' and out['needs'][0]['found']
    assert out['needs'][0]['best'] is None and out['needs'][0]['via'] == 'web'
    assert check['needs'][0]['found'] is False
    assert refine.readiness(out['needs']) == 'partial'
    assert refine.merge_web(dict(check, readiness='unchecked'), [web_lead()], 0)['readiness'] == 'unchecked'


@pytest.mark.parametrize('first', ['web', 'catalog', 'failure', 'timeout'])
def test_web_event_order_and_usage(monkeypatch, first):
    import threading
    import time
    monkeypatch.setenv('YFINDER_REFINE_WEB', '1')
    monkeypatch.setattr(refine.websearch, 'provider', lambda: 'openai')
    monkeypatch.setattr(refine.catalog, 'load', lambda: SimpleNamespace(search=lambda *a, **k: [], get=lambda r: None))
    monkeypatch.setattr(refine, 'model_client', lambda: SimpleNamespace(responses=SimpleNamespace(create=lambda **k:
        SimpleNamespace(output_text=json.dumps({'versions': [version(), version()]}), usage=None))))
    release = threading.Event()
    def web(versions, model, deadline, usage):
        if first == 'failure':
            raise ValueError('secret detail')
        if first == 'timeout':
            release.wait(.5)
        elif first == 'catalog':
            release.wait(1)
        usage.update(input=50, output=20, cached=10, web_search_calls=2, steps=1)
        return [web_lead()]
    def catalog(*a):
        if first == 'web':
            release.wait(1)
        return dict(readiness='gaps', needs=[dict(measure=n['measure'], found=False, best=None) for n in version()['needs']], scope={})
    monkeypatch.setattr(refine, 'search_web', web)
    monkeypatch.setattr(refine, 'check_version', catalog)
    monkeypatch.setattr(refine, 'WEB_SECONDS', .08 if first == 'timeout' else 2)
    s = Session('web-' + first)
    events = []
    for ev in refine.run(s, 'A long enough question?'):
        events.append(ev)
        if (first == 'web' and ev['type'] == 'refine_web') or (first == 'catalog' and sum(e['type'] == 'refine_check' for e in events) == 2):
            release.set()
    release.set()
    assert events[0]['type'] == 'refine_candidates' and events[-1]['type'] == 'done'
    webs = [e for e in events if e['type'] == 'refine_web']
    assert len(webs) == 1
    checks = [e for e in events if e['type'] == 'refine_check']
    if first in ('failure', 'timeout'):
        assert webs[0]['leads'] == [] and webs[0]['note'] == ('Web search failed' if first == 'failure' else 'Web search did not finish in time')
        assert len(checks) == 2
    else:
        assert len(checks) == (2 if first == 'web' else 3)
        assert [c for c in checks if c['i'] == 0][-1]['needs'][0]['web']
        if first == 'web':
            assert events.index(webs[0]) < next(i for i,e in enumerate(events) if e['type'] == 'refine_check')
        else:
            assert all(e['type'] == 'refine_check' for e in events[1:3])
        web = events[-1]['usage']['web']   # the web search's tokens are kept apart and priced at the search model's rates
        assert web['input'] == 50 and web['web_search_calls'] == 2 and web['model'] == refine.search_model()
        assert events[-1]['usage'].get('input', 0) == 0
        from yfinder.config import turn_cost
        assert events[-1]['cost_usd'] == round(turn_cost(web, refine.search_model()), 4)
        assert events[-1]['cost_usd'] >= .02   # two web search calls at $0.01 each
        note = refine.chat_note(s, dict(id=webs[0]['id'], i=0))
        assert 'web_leads' in note and 'Canopy data' in note and 'City data' in note
        assert s.refines[webs[0]['id']]['web'] == {k: v for k, v in webs[0].items() if k != 'type'}


def test_web_disabled_and_other_provider(monkeypatch):
    monkeypatch.setattr(refine.catalog, 'load', lambda: SimpleNamespace(search=lambda *a, **k: [], get=lambda r: None))
    monkeypatch.setattr(refine, 'model_client', lambda: SimpleNamespace(responses=SimpleNamespace(create=lambda **k:
        SimpleNamespace(output_text=json.dumps({'versions': [version(), version()]}), usage=None))))
    monkeypatch.setattr(refine, 'check_version', lambda *a: dict(readiness='gaps', needs=[]))
    monkeypatch.setattr(refine, 'search_web', lambda *a: pytest.fail('web disabled'))
    for switch, provider in [('0', 'openai'), ('1', 'deepseek')]:
        monkeypatch.setenv('YFINDER_REFINE_WEB', switch)
        monkeypatch.setattr(refine.websearch, 'provider', lambda: provider)
        assert not any(e['type'] == 'refine_web' for e in refine.run(Session('disabled'), 'A long enough question?'))



def test_web_response_schema_tokens_and_tool_fee(monkeypatch):
    import time
    from yfinder.config import turn_cost, WEB_SEARCH_CALL_USD
    calls, options = [], []
    def create(**kw):
        calls.append(kw)
        return SimpleNamespace(output_text=json.dumps({'leads': [web_lead()]}),
            output=[SimpleNamespace(type='web_search_call'), SimpleNamespace(type='message')],
            usage=SimpleNamespace(input_tokens=100, output_tokens=30, input_tokens_details=SimpleNamespace(cached_tokens=20)))
    client = SimpleNamespace(responses=SimpleNamespace(create=create))
    def with_options(**kw):
        options.append(kw)
        return client
    client.with_options = with_options
    monkeypatch.setattr(refine, 'model_client', lambda: client)
    monkeypatch.setattr(refine.sources, '_public_host', lambda h: True)
    u = {}
    assert refine.search_web([version()], 'gpt-6.1-terra', time.monotonic()+45, u) == [web_lead()]
    assert u == dict(input=100, output=30, cached=20, steps=1, web_search_calls=1)
    assert calls[0]['text']['format']['strict'] and calls[0]['tools'] == [{'type':'web_search'}]
    assert calls[0]['reasoning'] == {'effort':'low'} and calls[0]['max_tool_calls'] == 1
    assert 0 < options[0]['timeout'] <= 45 and options[0]['max_retries'] == 0
    assert turn_cost(u, 'gpt-6.1-terra') == round((80 + 20*.05 + 30*5)/1e6 + WEB_SEARCH_CALL_USD, 4)


def test_web_caps_and_text_validation(monkeypatch):
    monkeypatch.setattr(refine.sources, '_public_host', lambda h: h == 'data.example.org')
    many = [web_lead(version=i, need=j, url='http://data.example.org/' + str(k), note='word '*30)
            for i in range(4) for j in range(2) for k in range(3)]
    out = refine.validate_web([None, web_lead(title=None), web_lead(years=22), web_lead(url='https://u:p@data.example.org/')]+many, [version()]*4)
    assert len(out) == 12 and all(len(l['note'].split()) == 20 for l in out)
    from collections import Counter
    assert max(Counter((l['version'],l['need']) for l in out).values()) == 2


def test_web_completion_after_deadline_is_discarded(monkeypatch):
    import time
    from concurrent.futures import Future
    monkeypatch.setenv('YFINDER_REFINE_WEB', '1')
    monkeypatch.setattr(refine.websearch, 'provider', lambda: 'openai')
    monkeypatch.setattr(refine, 'WEB_SECONDS', .01)
    monkeypatch.setattr(refine.catalog, 'load', lambda: SimpleNamespace(search=lambda *a, **k: [], get=lambda r: None))
    monkeypatch.setattr(refine, 'model_client', lambda: SimpleNamespace(responses=SimpleNamespace(create=lambda **k:
        SimpleNamespace(output_text=json.dumps({'versions': [version(), version()]}), usage=None))))
    monkeypatch.setattr(refine, 'check_version', lambda *a: dict(readiness='gaps', needs=[]))
    monkeypatch.setattr(refine, 'search_web', lambda *a: [web_lead()])
    # A synchronous executor makes the finished-before-wait race deterministic.
    def submit(fn, *args):
        time.sleep(.02)
        f = Future()
        f.set_result(fn(*args))
        return f
    monkeypatch.setattr(refine, '_web_pool', SimpleNamespace(submit=submit))
    events = list(refine.run(Session('late-web-result'), 'A long enough question?'))
    web = next(e for e in events if e['type'] == 'refine_web')
    assert web['leads'] == [] and web['note'] == 'Web search did not finish in time'
    assert events[-1]['type'] == 'done'


# ---------------------------------------------------------------- readiness needs checked sources
CT = [-73.73, 40.98, -71.78, 42.05]


def _picks_session(**pick):
    s = Session('refine-picks-' + str(len(pick)))
    s.scope = dict(extent_name='Connecticut', bbox=CT)
    base = dict(bbox=CT, t0=2015, t1=2025, unit='tract', verified='catalog')
    s.picks = [dict(base, ref='p:canopy', title='Tree canopy cover', **pick),
               dict(base, ref='p:heat', title='Summer land surface temperature', **pick)]
    return s


@pytest.mark.parametrize('flag', [dict(verified='unverified'), dict(link_dead=True)])
def test_unverified_or_dead_picks_never_make_a_version_ready(monkeypatch, flag):
    monkeypatch.setattr(refine.catalog, 'load', lambda: SimpleNamespace(search=lambda *a, **k: [], get=lambda r: None))
    assert refine.check_version(_picks_session(), version(), refine.time.monotonic() + 12)['readiness'] == 'ready'
    c = refine.check_version(_picks_session(**flag), version(), refine.time.monotonic() + 12)
    assert c['readiness'] == 'gaps' and not any(n['found'] for n in c['needs'])


def test_named_reporting_unit_must_be_confirmed():
    f = {'overall': 'good', 'extent': {'label': 'good'}, 'time': {'label': 'good'}, 'resolution': {'label': 'unknown'}}
    years = {'time_start': '2020', 'time_end': '2020'}
    assert refine.solid(f, years)                                        # no unit and no cell size: detail open
    assert not refine.solid(f, {**years, 'unit_of_analysis': 'tract'})    # tracts asked: the unit must be stated
    assert refine.readiness([{'found': True, 'best': {'fit': f}}], {**years, 'unit_of_analysis': 'tract'}) == 'partial'


def test_each_uncertain_need_keeps_its_reason():
    scope = {'bbox': CT, 'time_start': '2020', 'time_end': '2020', 'unit_of_analysis': 'tract'}
    likely = {'overall': 'likely', 'overall_reason': 'Likely fit: time period not stated in the metadata',
              'extent': {'label': 'good'}, 'time': {'label': 'unknown', 'reason': 'Dates not listed'}, 'resolution': {'label': 'good'}}
    partial = {'overall': 'partial', 'extent': {'label': 'good'}, 'time': {'label': 'partial', 'reason': 'Covers 2020 to 2020'},
               'resolution': {'label': 'good'}}
    solid = {'overall': 'good', **{k: {'label': 'good'} for k in ('extent', 'time', 'resolution')}}
    assert refine.uncertain({'best': {'fit': likely}}, scope) == 'Likely fit: time period not stated in the metadata'
    assert refine.uncertain({'best': {'fit': partial}}, scope) == 'Time: Covers 2020 to 2020'
    assert refine.uncertain({'best': {'fit': solid}}, scope) == ''
    assert refine.uncertain({'best': None, 'via': 'web'}).startswith('Found only on the web')
    assert refine.uncertain({'best': None}) == 'No relevant source found'


def test_check_reports_why_a_measure_is_uncertain(monkeypatch):
    monkeypatch.setattr(refine.catalog, 'load', lambda: SimpleNamespace(search=lambda *a, **k: [], get=lambda r: None))
    s = _picks_session()
    for p in s.picks:
        p.pop('t0'), p.pop('t1')  # no dates listed: the 2020 window cannot be confirmed
    c = refine.check_version(s, version(), refine.time.monotonic() + 12)
    assert c['readiness'] == 'partial'
    assert all(n['found'] and n['best']['fit']['overall'] == 'likely' for n in c['needs'])
    assert all('time period not stated' in n['uncertain'] for n in c['needs'])
