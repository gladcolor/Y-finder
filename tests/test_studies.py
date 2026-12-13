import json
from types import SimpleNamespace as Obj

import pytest

from yfinder import studies, websearch
from yfinder.session import Session
from tests.frontend_js import front_end_js


@pytest.fixture(autouse=True)
def public_hosts(monkeypatch):
    monkeypatch.setattr(websearch, 'public_page_url', lambda u: str(u).startswith('https://'))
    monkeypatch.setitem(studies._cooldown, 'until', 0.0)  # no cooldown carried over from another test


def work(title='Trees and heat', doi='10.1234/trees', abstract=None):
    return dict(id='https://openalex.org/W123', doi='https://doi.org/' + doi,
                display_name=title, publication_year=2020, cited_by_count=8,
                authorships=[dict(author=dict(display_name='A Researcher'))],
                primary_location=dict(source=dict(display_name='Journal')),
                open_access=dict(is_oa=True, oa_url='https://example.org/paper'),
                abstract_inverted_index=abstract or {'Landsat': [0], 'measured': [1], 'heat.': [2]})


def extraction(index=0, **kw):
    kw.setdefault('match', 'factor_and_outcome')
    kw.setdefault('shared', 'x')
    kw.setdefault('data', [dict(name='Landsat', canonical='Landsat', kind='dataset')])
    return dict(index=index,
                unit='not stated', place='not stated', years='not stated',
                methods='Measured heat.', why_similar='Shared heat outcome.', **kw)


def test_abstract_and_graph_queries():
    assert studies.abstract({'heat': [2], 'Trees': [0], 'reduce': [1]}) == 'Trees reduce heat'
    assert studies.abstract(None) == ''
    s = Session('test', graph=dict(question='Does canopy reduce heat?', outcome='h', nodes=[
        dict(id='h', label='Heat', core=True, observable='surface temperature'),
        dict(id='c', label='Canopy', core=True, observable='tree cover')]), scope=dict(extent_name='New Haven'))
    q = studies.queries(s.graph, s.scope)
    assert 2 <= len(q) <= 3
    assert 'New Haven' in ' '.join(q) and 'surface temperature' in ' '.join(q)
    assert 'tree cover' in ' '.join(q)


def test_merge_and_untrusted_model_fields():
    a = studies.record(work(), 'OpenAlex')
    b = studies.record(work(doi='10.1234/TREES'), 'web')
    merged = studies.merge([a, b, dict(a, doi='', title=' Trees AND heat! ')])
    assert len(merged) == 1 and set(merged[0]['found_on']) == {'OpenAlex', 'web'}
    raw = json.dumps(dict(studies=[extraction(url='https://evil.example/', title='Invented', doi='invented'),
                                 extraction(), extraction(-1), extraction(99), dict(methods='missing index')]))
    cards = studies.parse(raw, merged)
    assert len(cards) == 1
    assert cards[0]['url'] == a['url'] and cards[0]['title'] == a['title']
    assert cards[0]['doi'] == a['doi'] and 'evil' not in json.dumps(cards)
    assert cards[0]['unit'] == 'not stated'
    assert studies.group_data(cards) == [dict(name='Landsat', count=1, kind='dataset')]


def test_resolve_doi_title_and_refuse_loose_or_news(monkeypatch):
    calls = []
    def oa(params):
        calls.append(params)
        return [work()]
    monkeypatch.setattr(studies, 'openalex', oa)
    monkeypatch.setattr(websearch, 'public_page_url', lambda u: True)
    monkeypatch.setattr(websearch, '_read_page', lambda u: dict(title='Trees and heat', content='Abstract. Landsat measured heat. Methods and results. ' * 6))
    assert studies.resolve(dict(url='https://doi.org/10.1234/trees', title='Other'))['doi']
    assert 'doi:' in calls[0]['filter']
    assert studies.resolve(dict(url='https://example.org/paper', title='Trees and heat'))['doi']
    monkeypatch.setattr(websearch, '_read_page', lambda u: dict(title='Shopping and politics', content='Read the latest news and subscribe. ' * 8))
    assert studies.resolve(dict(url='https://example.org/news', title='Shopping and politics')) is None
    monkeypatch.setattr(studies, 'openalex', lambda p: [])
    monkeypatch.setattr(websearch, '_read_page', lambda u: dict(title='Trees and heat', content='Abstract. Landsat measured heat. Methods and results. ' * 6))
    r = studies.resolve(dict(url='https://example.org/study', title='Trees and heat'))
    assert r['evidence_kind'] == 'page' and r['found_on'] == ['web']


def test_studies_web_focus_only_sourced_urls(monkeypatch):
    seen = []
    response = Obj(output_text=json.dumps(dict(results=[
        dict(title='Study', url='https://example.org/study?utm_source=x'),
        dict(title='Invented', url='https://evil.example/paper')])), usage=None,
        output=[Obj(type='web_search_call', action=Obj(sources=[dict(url='https://example.org/study?utm_source=x')]))])
    def create(**kw):
        seen.append(kw)
        return response
    monkeypatch.setattr(websearch, 'client', lambda: Obj(responses=Obj(create=create)))
    monkeypatch.setattr(websearch, 'public_page_url', lambda u: True)
    rows = websearch._luna_search('trees', 15, focus='studies')
    assert len(rows) == 1 and rows[0]['url'] == 'https://example.org/study'
    assert 'peer-reviewed' in seen[0]['input'] and 'theses' in seen[0]['input']


def test_no_automatic_studies():
    from yfinder.config import STATIC_DIR
    js = front_end_js()
    # Only the function definition and the invitation's onclick binding may refer to the paid action.
    assert js.count('startStudies') == 2


def test_run_cost_cache_and_last_three(monkeypatch):
    s = Session('studiesrun', graph=dict(question='Trees and heat?', nodes=[dict(id='x', label='Trees', core=True)]))
    monkeypatch.setattr(studies, 'openalex', lambda p: [work()])
    monkeypatch.setattr(websearch, 'search', lambda *a, **kw: [])
    calls = []
    def create(**kw):
        calls.append(kw)
        return Obj(output_text=json.dumps(dict(studies=[extraction()])),
                   usage=Obj(input_tokens=1000, output_tokens=500, input_tokens_details=None))
    monkeypatch.setattr(websearch, 'client', lambda: Obj(responses=Obj(create=create)))
    for _ in range(4):
        result = list(studies.run(s))[-1]['result']
    assert len(s.studies) == 3 and len(result['studies']) == 1
    assert result['cost_usd'] > 0 and calls[0]['model'].endswith('luna')
    assert calls[0]['text']['format']['strict']
    assert s.public()['studies'] == s.studies
    restored = Session('restored')
    from yfinder import agent
    agent.restore(restored, dict(studies=s.studies))
    assert restored.studies == s.studies


def test_endpoint_limits_graph_lock_and_access(monkeypatch):
    from yfinder import app as module, session
    monkeypatch.setenv('YFINDER_WARM', '0')
    client = module.create_app().test_client()
    monkeypatch.setattr(module, 'ACCESS_CODE', 'secret')
    assert client.post('/api/studies', json=dict(sid='unknown')).status_code == 401
    monkeypatch.setattr(module, 'ACCESS_CODE', '')
    assert client.post('/api/studies', json=[]).status_code == 400
    assert client.post('/api/studies', json=dict(sid='unknown')).status_code == 400
    s = session.get(None)
    assert client.post('/api/studies', json=dict(sid=s.sid)).status_code == 400
    s.graph = dict(question='Heat?', nodes=[dict(id='h', label='Heat')])
    s.studies_lock.acquire()
    assert client.post('/api/studies', json=dict(sid=s.sid)).status_code == 409
    s.studies_lock.release()
    monkeypatch.setattr(module, 'STUDIES_RATE_PER_HOUR', 1)
    monkeypatch.setattr(module, '_studies_rate', module.defaultdict(module.deque))
    monkeypatch.setattr(module, '_studies_day', dict(date=module.time.strftime('%Y-%m-%d'), n=0))
    monkeypatch.setattr(studies, 'run', lambda s: iter([dict(type='status', text='Searching OpenAlex')]))
    assert client.post('/api/studies', json=dict(sid=s.sid)).status_code == 200
    assert not s.studies_lock.locked()
    assert client.post('/api/studies', json=dict(sid=s.sid)).status_code == 429
    monkeypatch.setattr(module, 'STUDIES_RATE_PER_HOUR', 100)
    monkeypatch.setattr(module, 'STUDIES_DAILY_CAP', 1)
    assert client.post('/api/studies', json=dict(sid=s.sid)).status_code == 429
    assert not s.studies_lock.locked()


def test_openalex_cache(monkeypatch):
    calls = []
    studies._cache.clear()
    def get(url, **kw):
        calls.append(kw)
        return Obj(status_code=200, json=lambda: dict(results=[work()]))
    monkeypatch.setattr(studies.requests, 'get', get)
    monkeypatch.setattr(studies, 'openalex_key', lambda: None)
    a = studies.openalex(dict(search='trees'))
    a.clear()
    assert len(studies.openalex(dict(search='trees'))) == 1 and len(calls) == 1
    assert calls[0]['params']['per-page'] == 25
    monkeypatch.setattr(studies.time, 'monotonic', lambda: 10**12)
    studies.openalex(dict(search='trees'))
    assert len(calls) == 2


def test_unsupported_data_name_dropped():
    c = studies.record(work(), 'OpenAlex')
    item = extraction()
    item['data'].append(dict(name='SafeGraph', canonical='SafeGraph'))
    assert studies.parse(json.dumps(dict(studies=[item])), [c])[0]['data'] == [dict(name='Landsat', canonical='Landsat', kind='dataset')]


def test_restore_rejects_malformed_nested_data():
    c = studies.record(work(), 'web')
    c['data'] = [None, 'bad', dict(name='Landsat', canonical=None), dict(name='Landsat', canonical='Landsat')]
    r = studies.restore([dict(studies=[c], warnings=123, usage='bad')])[0]
    assert r['groups'] == [dict(name='Landsat', count=1, kind='dataset')]
    assert len(r['studies'][0]['data']) == 1


def test_merge_learns_doi_after_title_match():
    a = studies.record(work(), 'web')
    a['doi'] = ''
    b = studies.record(work(), 'OpenAlex')
    c = studies.record(work(title='A revised title'), 'OpenAlex')
    assert len(studies.merge([a, b, c])) == 1


def test_interrupted_search_keeps_web_cost(monkeypatch):
    s = Session('interrupted', graph=dict(question='Trees?', nodes=[dict(id='t', label='Trees', core=True)]))
    monkeypatch.setattr(studies, 'openalex', lambda p: [])
    def search(*a, **kw):
        websearch._usage_sink.get().append(dict(cost_usd=.0123, input=20, output=10))
        return []
    monkeypatch.setattr(websearch, 'search', search)
    gen = studies.run(s)
    assert next(gen)['text'] == 'Choosing search words'
    assert next(gen)['text'] == 'Searching OpenAlex'
    assert next(gen)['text'] == 'Searching the web for studies'
    assert next(gen)['text'] == 'Checking studies found on the web'
    gen.close()
    assert s.studies[0]['cost_usd'] == .0123 and s.studies[0]['studies'] == []


def test_malformed_selection_keeps_both_costs(monkeypatch):
    s = Session('malformed', graph=dict(question='Trees?', nodes=[dict(id='t', label='Trees', core=True)]))
    monkeypatch.setattr(studies, 'openalex', lambda p: [work()])
    def search(*a, **kw):
        websearch._usage_sink.get().append(dict(cost_usd=.0123))
        return []
    monkeypatch.setattr(websearch, 'search', search)
    monkeypatch.setattr(websearch, 'client', lambda: Obj(responses=Obj(create=lambda **kw:
        Obj(output_text='bad json', usage=Obj(input_tokens=1000, output_tokens=100, input_tokens_details=None)))))
    result = list(studies.run(s))[-1]['result']
    assert result['cost_usd'] > .0123 and len(s.studies) == 1
    assert any('could not be read' in w for w in result['warnings'])


def test_unstated_country_and_year_are_not_inferred():
    item = extraction()
    item.update(place='United States', years='2019-2022')
    c = studies.record(work(), 'OpenAlex')
    result = studies.parse(json.dumps(dict(studies=[item])), [c])[0]
    assert result['place'] == 'not stated' and result['years'] == 'not stated'


def test_canonical_names_cannot_invent_another_source():
    c = studies.record(work(), 'OpenAlex')
    item = extraction()
    item['data'][0]['canonical'] = 'SafeGraph'
    r = studies.parse(json.dumps(dict(studies=[item])), [c])
    assert studies.group_data(r) == [dict(name='Landsat', count=1, kind='dataset')]
    assert studies.canonical_name('2007 Medical Expenditure Panel Survey data', 'MEPS') == 'MEPS'
    assert studies.canonical_name('2019 Census data', 'Census data') == 'Census data'


def test_studies_catalog_shortcut_never_embeds(monkeypatch):
    from yfinder import app as module, catalog
    monkeypatch.setenv('YFINDER_WARM', '0')
    client = module.create_app().test_client()
    monkeypatch.setattr(catalog, 'SEMANTIC', True)
    monkeypatch.setattr(catalog.vectors, 'shared', lambda: pytest.fail('The study shortcut must not request vectors or embeddings'))
    response = client.get('/api/catalog/search?q=Landsat&keywords_only=1')
    assert response.status_code == 200 and response.json['results']


def test_openalex_rate_limit_is_visible(monkeypatch):
    import requests
    s = Session('limitedoa', graph=dict(question='Trees?', nodes=[dict(id='t', label='Trees', core=True)]))
    def limited(params):
        response = requests.Response()
        response.status_code = 429
        raise requests.HTTPError(response=response)
    monkeypatch.setattr(studies, 'openalex', limited)
    monkeypatch.setattr(websearch, 'search', lambda *a, **kw: [])
    result = list(studies.run(s))[-1]['result']
    assert any('free daily allowance' in w for w in result['warnings'])
    assert result['studies'] == []


def test_openalex_key_is_sent_but_never_cached_or_in_errors(monkeypatch):
    calls = []
    studies._cache.clear()
    def get(url, **kw):
        calls.append(kw)
        return Obj(status_code=429 if len(calls) <= 2 else 200, headers={}, json=lambda: dict(results=[work()]))
    monkeypatch.setattr(studies.requests, 'get', get)
    monkeypatch.setattr(studies.time, 'sleep', lambda s: None)
    monkeypatch.setattr(studies, 'openalex_key', lambda: 'k-secret')
    try:
        studies.openalex(dict(search='trees'))
        raise AssertionError('429 should raise')
    except studies.requests.HTTPError as e:
        assert e.response.status_code == 429 and 'k-secret' not in str(e)
    assert calls[0]['params']['api_key'] == 'k-secret'
    studies._cooldown['until'] = 0.0  # the cooldown after a 429 is tested separately
    studies.openalex(dict(search='trees'))
    assert not any('k-secret' in k for k in studies._cache)


def test_selection_prompt_does_not_pad_with_weak_matches():
    text = studies.prompt({'question': 'q', 'nodes': []}, {}, [])
    assert 'fewer than 10 is fine' in text and 'never add weak matches' in text
    assert 'minItems' not in studies.SCHEMA['properties']['studies']


def test_model_written_terms_search_titles_and_abstracts(monkeypatch):
    s = Session('termsrun', graph=dict(question='Mobility and health?', outcome='o', nodes=[
        dict(id='o', label='Obesity, diabetes and depression', core=True),
        dict(id='m', label='Time spent away from home', core=True)]),
        scope=dict(place='Contiguous United States; Alaska and Hawaii require separate runs'))
    monkeypatch.setenv('YFINDER_STUDIES_TERMS', '1')
    seen, searched = [], []
    monkeypatch.setattr(studies, 'openalex', lambda p: seen.append(p) or [work()])
    monkeypatch.setattr(websearch, 'search', lambda q, *a, **kw: searched.append(q) or [])
    def create(**kw):
        if kw['text']['format']['name'] == 'study_searches':
            assert 'Alaska and Hawaii' in kw['input']  # given as data; the prompt says never to copy scope notes
            return Obj(output_text=json.dumps(dict(queries=['("human mobility" OR "time at home") AND (depression, OR obesity)'],
                       web_query='human mobility and obesity depression studies')),
                       usage=Obj(input_tokens=400, output_tokens=60, input_tokens_details=None))
        return Obj(output_text=json.dumps(dict(studies=[extraction()])),
                   usage=Obj(input_tokens=1000, output_tokens=500, input_tokens_details=None))
    monkeypatch.setattr(websearch, 'client', lambda: Obj(responses=Obj(create=create)))
    result = list(studies.run(s))[-1]['result']
    assert seen == [dict(filter='title_and_abstract.search:("human mobility" OR "time at home") AND (depression OR obesity),'
                                 'type:article,has_abstract:true,from_publication_date:2005-01-01')]
    assert searched == ['human mobility and obesity depression studies']
    assert result['usage']['terms_usage']['input'] == 400 and result['cost_usd'] > 0


def test_code_queries_drop_scope_notes():
    g = dict(question='q', nodes=[dict(id='o', label='Obesity', core=True)])
    q = studies.queries(g, dict(place='Contiguous United States; Alaska and Hawaii require separate runs'))
    assert not any('Alaska' in x for x in q)


def test_data_families_group_stated_names_only():
    cards = [dict(data=[dict(name='Landsat 8 and 9 Land Surface Temperature (LST) data', canonical='Landsat 8 and 9 Land Surface Temperature (LST) data')]),
             dict(data=[dict(name='Landsat OLI satellite data', canonical='Landsat OLI satellite data'), dict(name='aerial LiDAR data', canonical='')]),
             dict(data=[dict(name='county-level community mobility estimates from mobile apps', canonical='')]),
             dict(data=[dict(name='Patient Health Questionnaire', canonical='')])]
    groups = studies.group_data(cards)
    assert groups[0] == dict(name='Landsat', count=2, kind='dataset')
    names = {g['name'] for g in groups}
    assert {'LiDAR', 'Smartphone mobility data', 'Patient Health Questionnaire'} <= names
    assert studies.family('Medical Expenditure Panel Survey 2007') == 'MEPS' and studies.family('tree survey') == ''


def test_openalex_retries_one_429(monkeypatch):
    studies._cache.clear()
    codes = [429, 200]
    monkeypatch.setattr(studies.time, 'sleep', lambda s: None)
    monkeypatch.setattr(studies, 'openalex_key', lambda: None)
    monkeypatch.setattr(studies.requests, 'get', lambda url, **kw: Obj(status_code=codes.pop(0), headers={'Retry-After': '1'},
                        json=lambda: dict(results=[work()])))
    assert len(studies.openalex(dict(search='retry'))) == 1 and codes == []



# ---------------------------------------------------------------- precision, authors, instruments and OpenAlex cooldown
def test_every_author_is_kept_for_citations():
    w = work()
    w['authorships'] = [dict(author=dict(display_name=f'Author {i}')) for i in range(7)]
    c = dict(studies.record(w, 'OpenAlex'), data=[])
    assert c['authors'] == [f'Author {i}' for i in range(7)]
    assert studies.restore([dict(studies=[c])])[0]['studies'][0]['authors'] == c['authors']


GRAPH = dict(question='Does canopy cool streets?', outcome='h', nodes=[
    dict(id='h', label='Heat', role='outcome'), dict(id='c', label='Tree canopy')])


def test_only_clear_factor_outcome_or_design_matches_are_listed():
    cands = [studies.record(work(title=f'Paper {i}', doi=f'10.1234/p{i}'), 'OpenAlex') for i in range(5)]
    raw = json.dumps(dict(studies=[
        extraction(0, match='factor_and_outcome', shared='c'),
        extraction(1, match='topic_only', shared='c'),            # a broad topic is not enough
        extraction(2, match='factor_and_outcome', shared='h'),    # the outcome alone is not a factor match
        extraction(3, match='factor_and_outcome', shared='ghost'),  # a factor the question does not have
        extraction(4, match='same_design', shared='Heat')]))      # the same design for the outcome elsewhere
    cards = studies.parse(raw, cands, GRAPH)
    assert [c['title'] for c in cards] == ['Paper 0', 'Paper 4']
    assert cards[0]['match'] == 'factor_and_outcome' and cards[0]['shared'] == 'Tree canopy'
    assert cards[1]['match'] == 'same_design' and cards[1]['shared'] == 'Heat'
    assert studies.SCHEMA['properties']['studies']['items']['properties']['match']['enum'] == list(studies.MATCHES)


def test_instruments_are_labelled_apart_from_datasets():
    c = studies.record(work(abstract={'Landsat': [0], 'and': [1], 'the': [2], 'PHQ-9': [3], 'questionnaire': [4],
                                      'and,': [5], 'WRF': [6], 'model': [7], 'runs.': [8]}), 'OpenAlex')
    item = extraction(data=[dict(name='Landsat', canonical='Landsat', kind='dataset'),
                            dict(name='PHQ-9 questionnaire', canonical='PHQ-9', kind='dataset'),
                            dict(name='WRF model', canonical='WRF', kind='instrument')])
    card = studies.parse(json.dumps(dict(studies=[item])), [c])[0]
    assert {d['name']: d['kind'] for d in card['data']} == {'Landsat': 'dataset', 'PHQ-9 questionnaire': 'instrument', 'WRF model': 'instrument'}
    groups = {g['name']: g['kind'] for g in studies.group_data([card])}
    assert groups == {'Landsat': 'dataset', 'PHQ-9': 'instrument', 'WRF': 'instrument'}
    assert studies.data_kind('Landsat 8 imagery', 'instrument') == 'dataset'  # a named data family stays findable
    assert studies.data_kind('GPS loggers') == 'instrument'
    old = dict(card, data=[dict(name='Patient Health Questionnaire', canonical='')])  # saved before kinds existed
    assert studies.restore([dict(studies=[old])])[0]['groups'][0]['kind'] == 'instrument'


def test_openalex_cools_down_after_a_refusal(monkeypatch):
    studies._cache.clear()
    calls = []
    monkeypatch.setattr(studies.time, 'sleep', lambda s: None)
    monkeypatch.setattr(studies, 'openalex_key', lambda: None)
    monkeypatch.setattr(studies.requests, 'get', lambda url, **kw: calls.append(kw) or Obj(
        status_code=429, headers={'Retry-After': '120'}, json=lambda: {}))
    with pytest.raises(studies.requests.HTTPError):
        studies.openalex(dict(search='first'))
    assert len(calls) == 1  # a long Retry-After is not retried at once
    for q in ('second', 'third'):
        with pytest.raises(studies.Busy):
            studies.openalex(dict(search=q))
    assert len(calls) == 1  # no request is sent while cooling down
    assert studies._cooldown['until'] - studies.time.monotonic() > 100


def test_a_refused_search_stops_the_remaining_ones(monkeypatch):
    s = Session('cooldownrun', graph=dict(question='Trees and heat?', nodes=[
        dict(id='t', label='Trees', core=True, observable='canopy'), dict(id='h', label='Heat', core=True, observable='temperature')]))
    sent = []
    def oa(params):
        sent.append(params)
        response = studies.requests.Response()
        response.status_code = 429
        raise studies.requests.HTTPError(response=response)
    monkeypatch.setattr(studies, 'openalex', oa)
    monkeypatch.setattr(websearch, 'search', lambda *a, **kw: [])
    result = list(studies.run(s))[-1]['result']
    assert len(studies.queries(s.graph, s.scope)) > 1 and len(sent) == 1
    assert any('free daily allowance' in w for w in result['warnings'])
