"""Run the real export/validation helpers in Chromium without network."""
import csv
import io
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

from tests.test_projects import project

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
    assert len(rows[0]) == 15 and len(rows) == 8
    assert [r[0] for r in rows[1:]] == ["'" + t for t in titles[:6]] + titles[6:]
    assert rows[1][3] == '' and rows[1][6] == 'area'
    ris = page.evaluate('() => YFProject.ris({studies:[{title:"Trees\\nER  - hacked",authors:["A", "B"],year:2020,venue:"Journal",doi:"10.1/test",url:"https://example.org",data:[{name:"Landsat"}],methods:"Regression"}]})')
    assert ris.count('\nER  - ') == 1 and 'TY  - JOUR' in ris and 'AU  - A' in ris and 'AU  - B' in ris
    assert 'AB  - Data: Landsat; Methods: Regression' in ris and 'N1  - Found with Y-finder' in ris
    page.close()


def test_menu_controls_exist():
    html = (ROOT / 'static/index.html').read_text(encoding='utf-8')
    assert 'aria-label="Save or share"' in html
    assert 'id="projectMenu"' in html and 'id="histOpenProject"' in html
