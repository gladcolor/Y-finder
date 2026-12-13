"""Batch C: sharing that asks before it updates, deletes that reach the shared copy, the Catalog search while typing,
and the privacy-safe daily visit counts. Front-end functions run in Chromium on a page served from a route (no network)."""
import json
import re
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

from tests.test_projects import project

ROOT = Path(__file__).resolve().parent.parent
BROWSER_UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36'}
NAMES = {'landing', 'example_opened', 'question_asked', 'first_recommendation', 'source_opened', 'guide_saved',
         'share_created', 'return_visit'}


def app_function(name):
    """The source of one function of static/app.js (they sit two spaces in, inside the page script)."""
    js = (ROOT / 'static' / 'app.js').read_text(encoding='utf-8')
    m = re.search(rf'\n  (?:async )?function {name}\(', js)
    assert m, name
    return js[m.start() + 1:js.index('\n  }\n', m.start()) + 4]


@pytest.fixture(scope='module')
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def page(browser):
    page = browser.new_page()
    page.route('http://yf.test/**', lambda r: r.fulfill(body='<!doctype html><title>t</title>', content_type='text/html'))
    page.goto('http://yf.test/')
    page.add_script_tag(content=(ROOT / 'static' / 'projects.js').read_text(encoding='utf-8'))
    yield page
    page.close()


# ---------------------------------------------------------------- Copy link: copy, ask, or share for the first time
def test_fingerprint_and_share_step(page):
    got = page.evaluate('''p => {
      const a = YFProject.validate(p), later = JSON.parse(JSON.stringify(a)), more = JSON.parse(JSON.stringify(a));
      later.saved_at = '2027-01-01'; later.conversation.updated = 99; later.conversation.created = 98;
      more.conversation.turns.push({q: 'And in winter?', ev: [{type: 'text', delta: 'Winter too.'}]});
      const print = YFProject.fingerprint(a), soon = new Date(Date.now() + 864e5).toISOString();
      const own = {id: 'abc', token: 'tok', expires: soon, print};
      return {sameWhenOnlyTimesChange: print === YFProject.fingerprint(later), changes: print !== YFProject.fingerprint(more),
        unchanged: YFProject.shareStep(own, YFProject.fingerprint(later)), changed: YFProject.shareStep(own, YFProject.fingerprint(more)),
        unknownPrint: YFProject.shareStep({...own, print: undefined}, print), none: YFProject.shareStep(undefined, print),
        expired: YFProject.shareStep({...own, expires: '2000-01-01T00:00:00Z'}, print), noToken: YFProject.shareStep({...own, token: ''}, print)};
    }''', project())
    assert got == {'sameWhenOnlyTimesChange': True, 'changes': True, 'unchanged': 'copy', 'changed': 'ask',
                   'unknownPrint': 'ask', 'none': 'new', 'expired': 'new', 'noToken': 'new'}


RUN_COPY = '''async ([src, hasOwn, same, choice]) => {
  const log = [];
  const state = {conv: {id: 'c1'}};
  const projectSnapshot = () => ({format: 'yfinder-project', version: 1, conversation: {title: 'Trees', turns: [{q: 'Trees?', ev: []}]}});
  const own = hasOwn ? {id: 'abc', token: 'tok0', expires: '2999-01-01T00:00:00Z', url: '?p=abc',
    print: same ? YFProject.fingerprint(projectSnapshot()) : 'earlier'} : null;
  const ownLinks = () => (own ? {c1: own} : {});
  const shareConsent = async () => { log.push('consent'); return true; };
  const shareAsk = async () => { log.push('ask'); return choice; };
  const copyLink = async (link, note) => { log.push('copy ' + link.split('?')[1] + ' ' + note); };
  const headers = () => ({});
  const fetch = async (url, o) => {
    log.push(o.method + ' ' + url + ' ' + (o.headers['X-Delete-Token'] || ''));
    const id = own ? own.id : 'new1';
    return {ok: true, status: 200, json: async () => ({id, delete_token: 'tok1', expires: '2999-01-01T00:00:00Z', url: '?p=' + id})};
  };
  const rememberLink = (v) => log.push('remember ' + (!!v && v.print === YFProject.fingerprint(projectSnapshot())));
  const countStep = (n) => log.push('count ' + n);
  const toast = (t) => log.push('toast ' + t);
  const run = new Function('state', 'ownLinks', 'projectSnapshot', 'shareConsent', 'shareAsk', 'copyLink', 'headers', 'fetch',
    'rememberLink', 'countStep', 'toast', src + '\\nreturn copyProjectLink();');
  await run(state, ownLinks, projectSnapshot, shareConsent, shareAsk, copyLink, headers, fetch, rememberLink, countStep, toast);
  return log;
}'''


@pytest.mark.parametrize('has_own, same, choice, expected', [
    (False, False, None, ['consent', 'POST api/share ', 'remember true', 'count share_created', 'copy p=new1 Link copied.']),
    (True, True, None, ['copy p=abc Link copied.']),
    (True, False, None, ['ask']),
    (True, False, 'old', ['ask', 'copy p=abc Link copied.']),
    (True, False, 'update', ['ask', 'PUT api/share/abc tok0', 'remember true', 'copy p=abc Link copied and updated.']),
])
def test_copy_link_updates_the_shared_copy_only_after_the_click(page, has_own, same, choice, expected):
    assert page.evaluate(RUN_COPY, [app_function('copyProjectLink'), has_own, same, choice]) == expected


def test_share_question_has_three_plain_choices():
    ask = app_function('shareAsk')
    assert "'Update the shared copy with your new messages?'" in ask
    assert re.search(r'>Update and copy<.*>Copy the earlier version<.*>Cancel<', ask)


# ---------------------------------------------------------------- deleting a conversation deletes its shared copy
RUN_DELETE = '''async ([src, owners, failing]) => {
  const log = [];
  window.__links = window.__links || {c1: {id: 'a', token: 'ta', expires: '2999-01-01T00:00:00Z'},
    c2: {id: 'b', token: 'tb', expires: '2999-01-01T00:00:00Z'}, c3: {id: 'c', token: 'tc', expires: '2000-01-01T00:00:00Z'},
    keep: {id: 'k', token: 'tk', expires: '2999-01-01T00:00:00Z'}};
  const ownLinks = () => JSON.parse(JSON.stringify(window.__links));
  const local = {set: (k, v) => { log.push('store ' + k); window.__links = JSON.parse(v); return true; }};
  const fetch = async (url, o) => {
    log.push(o.method + ' ' + url + ' ' + o.headers['X-Delete-Token']);
    const bad = failing.some((id) => url.endsWith('/' + id));
    return {ok: !bad, status: bad ? 503 : 200};
  };
  const headers = () => ({});
  const renderHistShares = () => {};
  const toast = (t) => log.push('toast');
  const deleteShares = new Function('ownLinks', 'local', 'fetch', 'headers', 'renderHistShares', 'toast', 'YFProject',
    src + '\\nreturn deleteShares;')(ownLinks, local, fetch, headers, renderHistShares, toast, YFProject);
  const ok = await deleteShares(owners);
  return {ok, log, links: window.__links};
}'''


def test_deleting_conversations_deletes_their_shared_copies(page):
    src = app_function('deleteShares')
    first = page.evaluate(RUN_DELETE, [src, ['c1', 'c2', 'c3'], ['b']])
    assert first['ok'] is False
    assert first['log'] == ['DELETE api/share/a ta', 'DELETE api/share/b tb', 'store yf_share_links_v1', 'toast']
    assert set(first['links']) == {'c2', 'keep'} and first['links']['c2']['pending'] is True
    assert first['links']['c2']['token'] == 'tb'   # kept, so the person can try again
    again = page.evaluate(RUN_DELETE, [src, ['c2'], []])
    assert again['ok'] is True and again['log'] == ['DELETE api/share/b tb', 'store yf_share_links_v1'] and set(again['links']) == {'keep'}
    every = page.evaluate(RUN_DELETE, [src, None, []])
    assert every['ok'] is True and every['links'] == {} and every['log'][0] == 'DELETE api/share/k tk'


def test_links_for_owners(page):
    got = page.evaluate('''() => YFProject.linksFor({c1: {id: 'a', token: 't', expires: 'x', print: 'p'}, c2: {id: 'b'}, bad: 'x', none: {token: 't'}}, ['c1', 'none'])''')
    assert got == [{'owner': 'c1', 'id': 'a', 'token': 't', 'expires': 'x'}]
    assert len(page.evaluate("() => YFProject.linksFor({c1: {id: 'a'}, c2: {id: 'b'}}, null)")) == 2


def test_delete_confirmations_name_the_shared_link():
    assert 'deleteShares([id])' in app_function('deleteConv') and 'its shared link will stop working' in app_function('deleteConv')
    js = (ROOT / 'static' / 'app.js').read_text(encoding='utf-8')
    clear = js[js.index("$('#histClear').onclick"):]
    clear = clear[:clear.index('\n  };\n')]
    assert 'deleteShares(null)' in clear and 'their shared links will stop working' in clear


# ---------------------------------------------------------------- the Studies tab shares like everything else
def test_studies_share_through_the_conversation_and_the_session_link_is_retired():
    js = (ROOT / 'static' / 'app.js').read_text(encoding='utf-8')
    assert '>Session link<' not in js and 'openStudiesSession' not in js and '?session=' not in js
    studies = app_function('renderStudies')
    assert 'data-share' in studies and 'shareNow' in studies
    assert 'copyProjectLink()' in app_function('shareNow')


def test_ris_writes_every_author(page):
    authors = [f'Author {i}' for i in range(1, 13)]
    p = project()
    p['conversation']['studies'] = [{'question': 'Trees?', 'studies': [{'title': 'Many hands', 'authors': authors, 'year': 2021}]}]
    ris = page.evaluate('p => YFProject.ris(YFProject.validate(p).conversation.studies[0])', p)
    assert re.findall(r'^AU  - (.+?)\r$', ris, re.M) == authors


def test_server_keeps_every_author_and_instrument_marks():
    from yfinder import projects
    p = project()
    p['conversation']['studies'] = [{'question': 'Trees?', 'studies': [{'title': 'Many hands', 'authors': [f'A{i}' for i in range(12)],
                                     'data': [{'name': 'PHQ-9', 'kind': 'instrument'}, {'name': 'Landsat', 'kind': 'dataset', 'x': 1}]}]}]
    study = projects.validate(p)['conversation']['studies'][0]['studies'][0]
    assert study['authors'] == [f'A{i}' for i in range(12)]
    assert study['data'] == [{'name': 'PHQ-9', 'kind': 'instrument'}, {'name': 'Landsat'}]


# ---------------------------------------------------------------- Catalog: keywords while typing, meaning on a pause
RUN_TYPING = '''async ([src]) => {
  const calls = [], sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const t = new Function(src + '\\nreturn catTyping;')()((meaning) => calls.push(meaning), [50, 900]);
  t.input(); await sleep(15); t.input(); await sleep(15); t.input();
  await sleep(300);
  const typing = calls.slice();
  await sleep(900);
  const paused = calls.slice(typing.length);
  t.input(); await sleep(10); t.enter();
  await sleep(600);
  return {typing, paused, entered: calls.slice(typing.length + paused.length)};
}'''


def test_catalog_typing_runs_keywords_then_meaning(page):
    got = page.evaluate(RUN_TYPING, [app_function('catTyping')])
    assert got == {'typing': [False], 'paused': [True], 'entered': [True]}


def test_catalog_search_by_meaning_only_when_asked():
    search = app_function('catSearch')
    assert "!meaning || q === state.studyCatalogName ? '&keywords_only=1'" in search
    assert 'if (live && !meaning) return;' in search
    js = (ROOT / 'static' / 'app.js').read_text(encoding='utf-8')
    assert "$('#catQ').oninput = () => catType.input();" in js and 'catType.enter()' in js


def test_catalog_search_stays_semantic_for_other_callers(monkeypatch):
    from yfinder import app as module, catalog
    monkeypatch.setenv('YFINDER_WARM', '0')
    client = module.create_app().test_client()
    seen = []
    monkeypatch.setattr(type(catalog.load()), 'search', lambda self, q, **kw: seen.append(kw.get('semantic', True)) or [])
    assert client.get('/api/catalog/search?q=land+cover').status_code == 200
    assert client.get('/api/catalog/search?q=land+cover&keywords_only=1').status_code == 200
    assert seen == [True, False]


# ---------------------------------------------------------------- daily visit counts
@pytest.fixture
def events(monkeypatch, tmp_path):
    from yfinder import app as module, usage
    monkeypatch.setenv('YFINDER_WARM', '0')
    monkeypatch.setattr(usage, 'DIR', tmp_path / 'usage')
    monkeypatch.setattr(module, '_ev_rate', {})
    client = module.create_app().test_client()

    def post(body, **headers):
        data = body if isinstance(body, (str, bytes)) else json.dumps(body)
        return client.post('/api/event', data=data, content_type='text/plain;charset=UTF-8',
                           headers={**BROWSER_UA, 'X-Real-IP': '203.0.113.7', **headers})
    return post


def test_event_names_are_the_agreed_steps():
    from yfinder import app as module
    assert module.EVENT_NAMES == NAMES
    js = (ROOT / 'static' / 'app.js').read_text(encoding='utf-8')
    assert set(re.findall(r"countStep\('([a-z_]+)'\)", js)) == NAMES
    assert "JSON.stringify({ e: name })" in app_function('countStep') and 'keepalive: true' in app_function('countStep')


def test_events_count_each_step_per_day_with_no_cost(events):
    from yfinder import usage
    for name in sorted(NAMES):
        assert events({'e': name}).status_code == 204
    d = usage.day()
    assert {k: v for k, v in d.items() if not k.endswith('_usd')} == {'ev_' + n: 1 for n in NAMES}
    assert all(v == 0 for k, v in d.items() if k.endswith('_usd'))


@pytest.mark.parametrize('body', [{'e': 'page_view'}, {'e': ['landing']}, {'e': {'landing': 1}}, ['landing'], 'landing', '',
                                  {'name': 'landing'}, {'e': 'LANDING'}, b'\xff\xfe'])
def test_events_refuse_other_names(events, body):
    from yfinder import usage
    assert events(body).status_code == 400
    assert usage.day() == {}


def test_events_refuse_large_bodies(events):
    from yfinder import usage
    assert events(b'{"e": "landing", "x": "' + b'a' * 300 + b'"}').status_code == 413
    assert usage.day() == {}


def test_events_keep_no_text_link_or_address(events, tmp_path):
    from yfinder import app as module
    r = events({'e': 'landing', 'url': 'https://example.org/private', 'q': 'my secret question'}, **{'X-Real-IP': '198.51.100.23'})
    assert r.status_code == 204
    files = list((tmp_path / 'usage').glob('*'))
    stored = ''.join(f.read_text(encoding='utf-8') for f in files)
    assert len(files) == 1 and json.loads(stored) == {'ev_landing': 1, 'ev_landing_usd': 0.0}
    held = json.dumps(list(module._ev_rate))
    assert len(module._ev_rate) == 1 and '198.51.100.23' not in held


def test_events_are_rate_limited_per_address(events, monkeypatch):
    from yfinder import app as module, usage
    monkeypatch.setattr(module, 'EVENT_RATE_PER_HOUR', 3)
    assert [events({'e': 'landing'}).status_code for _ in range(5)] == [204, 204, 204, 429, 429]
    assert events({'e': 'landing'}, **{'X-Real-IP': '203.0.113.8'}).status_code == 204
    assert usage.day()['ev_landing'] == 4


@pytest.mark.parametrize('headers', [{'User-Agent': 'Mozilla/5.0 (compatible; Googlebot/2.1)'}, {'User-Agent': 'python-requests/2.32'},
                                     {'User-Agent': 'Mozilla/5.0 HeadlessChrome/140.0'}, {'User-Agent': 'curl/8.4'},
                                     {'User-Agent': ''}, {'DNT': '1'}, {'Sec-GPC': '1'}])
def test_events_skip_robots_and_do_not_track(events, headers):
    from yfinder import usage
    assert events({'e': 'landing'}, **headers).status_code == 204
    assert usage.day() == {}


def test_page_counts_nothing_for_robots_or_do_not_track():
    head = app_function('countStep')
    js = (ROOT / 'static' / 'app.js').read_text(encoding='utf-8')
    rule = js[js.index('const NO_COUNT'):js.index('function countStep')]
    for word in ('navigator.webdriver', 'headless', 'bot', "doNotTrack === '1'", 'globalPrivacyControl === true'):
        assert word in rule, word
    assert 'NO_COUNT || COUNTED.has(name)' in head and 'COUNTED.add(name)' in head
    visit = js[js.index("if (!NO_COUNT) {"):js.index('window.YF = {')]
    assert "toLocaleDateString('en-CA')" in visit and "local.set('yf_last_visit', today)" in visit and "countStep('return_visit')" in visit


def test_health_line_shows_visit_counts():
    from yfinder import health
    u = {'chat': 2, 'ev_landing': 14, 'ev_landing_usd': 0.0, 'ev_return_visit': 3, 'ev_example_opened': 3,
         'ev_question_asked': 5, 'ev_first_recommendation': 4, 'ev_source_opened': 2, 'ev_guide_saved': 1}
    _, line = health.summary({'usage_today': u})
    assert 'visits 14 (3 returning), examples 3, asked 5, data shown 4, sources opened 2, guides 1, shares 0' in line
    _, line = health.summary({'usage_today': {'ev_landing': 'x'}})
    assert 'visits 0 (0 returning)' in line
    assert 'visits' not in health.summary({})[1]
