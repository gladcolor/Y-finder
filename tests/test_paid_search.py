import json
from types import SimpleNamespace as Obj

import pytest
from yfinder import agent, agent_tools, websearch, sources
from yfinder.session import Session
from yfinder.app import create_app
from yfinder.personas import check


@pytest.mark.parametrize('mode', ['paid', None, 'free', {}, ['paid']])
def test_api_paid_mode_validation(monkeypatch, mode):
    used = []
    def turn(s, text, **kw):
        used.append(kw.get('mode'))
        yield {'type': 'done'}
    monkeypatch.setattr(agent, 'run_turn', turn)
    r = create_app().test_client().post('/api/chat', json={'message': 'Search', 'mode': mode})
    assert r.status_code == 200 and r.data
    assert used == ['paid' if mode == 'paid' else None]


def test_paid_instructions_are_turn_only(monkeypatch):
    calls = []
    def create(**kw):
        calls.append(kw)
        return iter([Obj(type='response.completed', response=Obj(id='r', usage=None))])
    monkeypatch.setattr(agent, 'client', lambda: Obj(responses=Obj(create=create)))
    s = Session('paid-isolation', graph={'question': 'Mobility?', 'nodes': [], 'edges': [], 'outcome': 'visits'})
    for mode in ('paid', None, 'free'):
        events = list(agent.run_turn(s, 'Search', mode=mode))
        if mode == 'paid':
            assert 'Paid data cost money' in ''.join(e.get('delta', '') for e in events)
    assert 'PAID DATA SEARCH' in calls[0]['instructions']
    assert all('PAID DATA SEARCH' not in c['instructions'] for c in calls[1:])
    for word in ('search_catalog', 'paid', 'yale', 'request', 'focus', 'recommend_data', 'price', 'Keep the open picks'):
        assert word in calls[0]['instructions']


def test_paid_without_graph_never_calls_model_or_search(monkeypatch):
    monkeypatch.setattr(agent, 'client', lambda: pytest.fail('No model call expected'))
    monkeypatch.setattr(websearch, 'search', lambda *a, **k: pytest.fail('No search expected'))
    events = list(agent.run_turn(Session('paid-empty'), 'Search', mode='paid'))
    assert 'research question' in ''.join(e.get('delta', '') for e in events)
    assert events[-1]['type'] == 'done' and events[-1]['cost_usd'] == 0


def test_paid_focus_prompt_keeps_only_sourced_urls(monkeypatch):
    calls = []
    def create(**kw):
        calls.append(kw)
        return Obj(output_text=json.dumps({'results': [
            {'title': 'Product', 'url': 'https://data.example/product?utm_source=x'},
            {'title': 'Invented', 'url': 'https://data.example/invented'}]}), usage=None,
            output=[Obj(type='web_search_call', action=Obj(sources=[Obj(url='https://data.example/product?utm_source=x')]))])
    monkeypatch.setattr(websearch, 'client', lambda: Obj(responses=Obj(create=create)))
    monkeypatch.setattr(sources, '_public_host', lambda h: h == 'data.example')
    monkeypatch.setenv('YFINDER_WEB_SEARCH', 'luna')
    result, pages = websearch.run_tool('web_search', {'query': 'mobility', 'focus': 'paid'})
    assert [p['url'] for p in pages] == ['https://data.example/product']
    assert 'commercial data products' in calls[0]['input']
    websearch.search('mobility')
    assert 'commercial data products' not in calls[1]['input']


def test_pick_access_check():
    rec = {'picks': [{'access_class': 'paid'}]}
    assert check(rec, 'picks_access_any', ['paid', 'yale', 'request'])[0]
    assert not check({'picks': [{'access_class': 'open'}]}, 'picks_access_any', ['paid', 'yale', 'request'])[0]


def test_web_pick_keeps_access_route_without_overwriting_catalog(monkeypatch):
    monkeypatch.setattr(agent_tools, '_start_link_checks', lambda *a: None)
    s = Session('paid-access')
    s.citations = {'https://data.example/product'}
    s.web_titles = {'https://data.example/product': 'Product'}
    pick = dict(ref='https://data.example/product', title='Product', factors=[], role='alternative',
                access='paid', access_route='Academic license; contact sales. Price not published.')
    agent.h_recommend_data(s, {'picks': [pick]})
    assert s.picks[0]['access_class'] == 'paid'
    assert s.picks[0]['access'] == pick['access_route']
    pick.update(ref='cur:dewey', access='open', access_route='Free')
    agent.h_recommend_data(s, {'picks': [pick]})
    assert s.picks[-1]['access_class'] == 'yale'
    assert s.picks[-1]['access'] != 'Free'


def test_web_focus_schema_and_default(monkeypatch):
    spec = next(t for t in websearch.FUNCTION_TOOLS if t['name'] == 'web_search')
    assert set(spec['parameters']['properties']['focus']['enum']) == {'open', 'paid', None}
    calls = []
    monkeypatch.setattr(websearch, '_luna_search', lambda *a, **kw: calls.append(kw) or [])
    monkeypatch.setenv('YFINDER_WEB_SEARCH', 'luna')
    for focus in (None, 'free', {}, 'paid'):
        websearch.run_tool('web_search', {'query': 'visits', 'focus': focus})
    assert [c['focus'] for c in calls] == ['open', 'open', 'open', 'paid']


def test_recorder_passes_paid_mode(monkeypatch, tmp_path):
    from scripts import record_demos
    calls = []
    def turn(s, message, **kw):
        calls.append(kw)
        yield {'type': 'done', 'usage': {}, 'elapsed': 0}
    monkeypatch.setattr(record_demos.agent, 'run_turn', turn)
    monkeypatch.setattr(record_demos, 'OUT', str(tmp_path))
    case = dict(id='paid_test', title='Paid test', field='Health', who='Researcher', shows=[], checks={},
                steps=[dict(type='turn', message='Search', mode='paid')])
    record_demos.record(case, 'gpt-6.1-terra')
    assert calls[0]['mode'] == 'paid'
    saved = json.loads((tmp_path / 'paid_test.json').read_text())
    assert saved['steps'][0]['mode'] == 'paid'


def test_paid_addition_retains_open_picks_at_capacity(monkeypatch):
    monkeypatch.setattr(agent_tools, '_start_link_checks', lambda *a: None)
    s = Session('paid-cap')
    agent.h_recommend_data(s, {'picks': [dict(ref='cur:acs', title='ACS')]})
    seed = s.picks[0]
    s.picks = [dict(seed, ref='open-' + str(i)) for i in range(25)]
    agent.h_recommend_data(s, {'picks': [dict(ref='cur:dewey', title='Dewey')]}, keep_open=True)
    assert {p['ref'] for p in s.picks} == {'cur:dewey'} | {'open-' + str(i) for i in range(25)}
