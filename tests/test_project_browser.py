"""Run the real export/validation helpers in Chromium without network."""
import csv
import io
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

from tests.test_projects import project
from tests.frontend_js import front_end_js

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope='module')
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


def test_portable_import_strips_untrusted_layers(browser):
    page = browser.new_page()
    page.add_script_tag(content=(ROOT / 'static/projects.js').read_text(encoding='utf-8'))
    got = page.evaluate('p => YFProject.validate(p)', project())
    c = got['conversation']
    assert 'sid' not in c and 'model' not in c and 'rid' not in c
    assert not any(e['type'] == 'session' for e in c['turns'][0]['ev'])
    layer = next(e['layer'] for e in c['turns'][0]['ev'] if e['type'] == 'layer')
    assert set(layer) <= {'id', 'title', 'kind', 'source', 'style'}
    assert 'url' not in layer and 'data' not in layer
    page.close()


def test_csv_and_ris_exports(browser):
    page = browser.new_page()
    page.add_script_tag(content=(ROOT / 'static/projects.js').read_text(encoding='utf-8'))
    titles = ['=1+1', '+cmd', '-1', '@sum', '\ttab', '\rreturn', 'Trees, "heat"\nand shade']
    text = page.evaluate('titles => YFProject.csv(titles.map(title => ({title, role:"core", factors:["heat"], url:"javascript:alert(1)", fit:{extent:{reason:"area"}}})))', titles)
    assert text.startswith('\ufeff')
    rows = list(csv.reader(io.StringIO(text[1:])))
    assert len(rows[0]) == 16 and len(rows) == 8
    assert [r[0] for r in rows[1:]] == ["'" + t for t in titles[:6]] + titles[6:]
    assert rows[1][3] == '' and rows[0][6] == 'fit_note' and rows[1][7] == 'area'
    ris = page.evaluate('() => YFProject.ris({studies:[{title:"Trees\\nER  - hacked",authors:["A", "B"],year:2020,venue:"Journal",doi:"10.1/test",url:"https://example.org",data:[{name:"Landsat"}],methods:"Regression"}]})')
    assert ris.count('\nER  - ') == 1 and 'TY  - JOUR' in ris and 'AU  - A' in ris and 'AU  - B' in ris
    assert 'AB  - Data: Landsat; Methods: Regression' in ris and 'N1  - Found with Y-finder' in ris
    page.close()


def test_csv_words_the_fit_as_the_page_does(browser):
    page = browser.new_page()
    page.add_script_tag(content=(ROOT / 'static/projects.js').read_text(encoding='utf-8'))
    fit = {'overall': 'likely', 'overall_reason': 'Check the dates: the metadata do not say which years it covers.',
           'time': {'label': 'unknown', 'reason': 'Dates not listed', 'hint': 'Monthly values: one value spans your 6-day window.'}}
    text = page.evaluate('fit => YFProject.csv([{title: "Rain", fit}, {title: "Roads", fit: {overall: "good"}}])', fit)
    rows = list(csv.reader(io.StringIO(text[1:])))
    assert rows[1][5] == 'fits, needs a check' and rows[2][5] == 'fits'
    assert rows[1][6] == fit['overall_reason']
    assert rows[0][8] == 'time_reason' and rows[1][8] == 'Dates not listed Monthly values: one value spans your 6-day window.'
    page.close()


def test_menu_controls_exist():
    html = (ROOT / 'static/index.html').read_text(encoding='utf-8')
    assert 'aria-label="Save or share"' in html
    assert 'id="projectMenu"' in html and 'id="histOpenProject"' in html


def test_findings_from_an_earlier_scope_or_graph_are_stale(browser):
    page = browser.new_page()
    page.add_script_tag(content=(ROOT / 'static/projects.js').read_text(encoding='utf-8'))
    got = page.evaluate('''() => {
      const scope = {bbox: [0, 0, 1, 1], time_start: '2020', time_end: '2024', unit_of_analysis: 'tract', extent_name: 'Town'};
      const graph = {question: 'q', outcome: 'o', nodes: [{id: 'o', label: 'Outcome'}, {id: 'a', label: 'A'}], edges: [{source: 'a', target: 'o'}]};
      const x = {status: 'done', findings: [{id: 'f1', headline: 'h'}], basis: YFProject.exploreBasis(scope, graph)};
      const P = YFProject;
      return [P.exploreStale(x, scope, graph),
        P.exploreStale(x, {...scope, time_start: '2010'}, graph), P.exploreStale(x, {...scope, bbox: [0, 0, 2, 2]}, graph),
        P.exploreStale(x, {...scope, unit_of_analysis: 'county'}, graph), P.exploreStale(x, scope, {...graph, edges: []}),
        P.exploreStale(x, scope, {...graph, question: 'other'}), P.currentExplore(x, {...scope, time_end: '2025'}, graph),
        P.exploreStale(x, {...scope, extent_name: 'Same box', assumed: ['time']}, {...graph, nodes: graph.nodes.map(n => ({...n, data_coverage: 'covered'}))}),
        P.exploreStale({findings: [], outdated: true}, scope, graph), P.exploreStale({findings: []}, scope, graph),
        P.currentExplore(x, scope, graph) === x, P.validate({format: 'yfinder-project', version: 1, conversation: {title: 't', turns: [{q: 'q', ev: []}], explore: x}}).conversation.explore.basis === x.basis];
    }''')
    assert got == [False, True, True, True, True, True, None, False, True, False, True, True]
    page.close()


def test_guide_and_project_files_leave_stale_findings_out():
    js = front_end_js()
    # The guide and the project snapshot take findings only through currentExplore; the graph through xFindings.
    assert js.count('YFProject.currentExplore(state.explore') == 2
    assert 'xFindings().forEach' in js and "if ((st && st !== 'idle' && st !== 'stale') || xStale()) return;" in js
