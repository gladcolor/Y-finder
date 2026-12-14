"""What a search list holds: one place per product with its versions listed under it, distinct products apart, the
study place's own strong layers past the harvested cap, and questions in any script."""
import json
import re

import numpy as np

from yfinder import vectors
from yfinder.catalog import Catalog, series_key
from yfinder.catalog_index import build_index

S5P = 'European Union/ESA/Copernicus, Google Earth Engine'
GASES = [('NO2', 'Nitrogen Dioxide'), ('CO', 'Carbon Monoxide'), ('SO2', 'Sulfur Dioxide'), ('O3', 'Ozone')]


def s5p_cards():
    out = []
    for code, name in GASES:
        for stream, words in (('NRTI', 'Near Real-Time'), ('OFFL', 'Offline')):
            out.append(dict(id=f'gee:COPERNICUS/S5P/{stream}/L3_{code}', kind='dataset', source='Earth Engine',
                            title=f'Sentinel-5P {stream} {code}: {words} {name}', provider=S5P,
                            description=f'Sentinel-5P TROPOMI {name.lower()} {code}', time='2018 to present',
                            url=f'https://example.com/s5p/{stream}/{code}', access_class='open'))
    return out


def harvested(i, title, provider, bbox, **kw):
    c = dict(id=f'hub:{i}', kind='dataset', title=title, provider=provider, source='ArcGIS Hub', keywords=[],
             description=title, url=f'https://example.com/item/{i}', access_class='open', bbox=bbox)
    c.update(kw)
    return c


def index(tmp_path, monkeypatch, cards):
    p = tmp_path / 'cards.jsonl'
    p.write_text('\n'.join(map(json.dumps, cards)), encoding='utf-8')
    db = tmp_path / 'index.sqlite'
    build_index([p], db)
    monkeypatch.setenv('YFINDER_CATALOG_INDEX', str(db))


def test_series_key_tells_versions_from_products():
    key = lambda title, provider='P': series_key({'title': title, 'provider': provider})
    assert key('Sentinel-5P NRTI NO2: Near Real-Time Nitrogen Dioxide') == key('Sentinel-5P OFFL NO2: Offline Nitrogen Dioxide')
    assert key('Sentinel-5P OFFL NO2: Offline Nitrogen Dioxide') != key('Sentinel-5P OFFL SO2: Offline Sulfur Dioxide')
    assert key('Tree Canopy 2016') == key('Tree Canopy 2021') != key('Tree Canopy Change')
    assert key('ESA WorldCover 10m v100') == key('ESA WorldCover 10m v200')
    assert key('MOD11A1.006 Terra Land Surface Temperature') == key('MOD11A1.061 Terra Land Surface Temperature')
    assert key('GHSL: Degree of Urbanization 1975-2030 V2-0 (P2023A)') == key('GHSL: Degree of Urbanization 1975-2030 (P2019)')
    assert key('TIGER: US Census Counties 2016') != key('TIGER: US Census States 2016')
    assert key('Net bilateral aid flows from DAC donors, Austria') != key('Net bilateral aid flows from DAC donors, Belgium')
    assert key('Secondary education, teachers, female') != key('Secondary education, teachers (% female)')
    assert key('Terras Indígenas') != key('Terras Indianas')  # accented letters are part of the word
    assert key('Tree Canopy 2016', 'City A') != key('Tree Canopy 2016', 'City B')
    assert key('USGS Landsat 8 Level 2, Collection 2, Tier 1') == key('USGS Landsat 8 Level 2, Collection 2, Tier 2')
    assert key('USGS Landsat 8 Level 2, Collection 2, Tier 1') != key('USGS Landsat 9 Level 2, Collection 2, Tier 1')
    assert key('Water extent in Sindh, Pakistan, as of 31 August 2022') == key('Water extent in Sindh, Pakistan, as of 6 Aug. 2022')
    assert key('Harvey Flooding 8/31/2017') == key('Harvey Flooding 9/2/2017')
    assert key('Monterey County Ranchos_3_WFL1') == key('Monterey County Ranchos_2_WFL1') == key('Monterey County Ranchos')
    assert key('Brazil indigenous lands (1)') == key('Brazil indigenous lands - copy for class')
    assert key('Copy of parcels') != key('Copy of zoning')  # a title that is all copy mark keeps its words


def test_the_newest_version_stands_for_its_product():
    """SMAP soil moisture .005 ended in 2023 and .006 goes on: the current one takes the place unless the question
    asks for the older one (its year scores clearly higher)."""
    from yfinder.catalog import recency
    smap = lambda n, t0, t1, time: dict(id=f'gee:SPL3SMP_E/{n}', kind='dataset', source='Earth Engine', provider='NASA',
                                       title=f'SPL3SMP_E.{n} SMAP L3 Radiometer Global Daily 9 km Soil Moisture',
                                       description='Soil moisture', t0=t0, t1=t1, time=time,
                                       url=f'https://example.com/{n}', access_class='open')
    old, new = smap('005', 2015, 2023, '2015 to 2023'), smap('006', 2023, None, '2023 to present')
    assert recency(new) > recency(old)
    assert recency({'title': 'Tree Canopy 2021'}) > recency({'title': 'Tree Canopy 2016'})
    assert recency({'title': 'X Tier 1'}) == recency({'title': 'X Tier 2'})  # a quality tier is not newer
    assert recency({'title': 'X v3'}) > recency({'title': 'X v2'})
    assert recency({'title': 'Layer v2 (deprecated)'}) < recency({'title': 'Layer v1'})
    gsmap = lambda v, t0: {'title': f'GSMaP Operational - V{v}', 't0': t0, 'time': f'{t0} to present'}
    assert recency(gsmap(8, 1998)) > recency(gsmap(7, 2014))  # a new version that reaches further back is still newer
    for cards in ([old, new], [new, old]):
        out = Catalog(cards).search('smap soil moisture', limit=5)
        assert [r['id'] for r in out] == ['gee:SPL3SMP_E/006'] and [v['id'] for v in out[0]['versions']] == ['gee:SPL3SMP_E/005']
    canopy = [dict(id=f'c:{y}', kind='dataset', source='Earth Engine', provider='City', title=f'Tree Canopy {y}',
                   description='Tree canopy', url=f'https://example.com/c{y}', access_class='open') for y in (2016, 2021)]
    assert [r['id'] for r in Catalog(canopy).search('tree canopy', limit=5)] == ['c:2021']
    assert [r['id'] for r in Catalog(canopy).search('tree canopy 2016', limit=5)] == ['c:2016']  # asked for


def test_sentinel_5p_gases_stay_apart_and_their_streams_are_grouped():
    """Ten Sentinel-5P products once shared one series ("sentinel 5p nrti"): each gas is its own product, and the
    near real-time and offline streams of one gas are versions of it."""
    out = Catalog(s5p_cards()).search('sentinel-5p nitrogen dioxide carbon monoxide sulfur dioxide ozone', limit=10)
    gases = {r['id'].rsplit('_', 1)[1] for r in out}
    assert gases == {'NO2', 'CO', 'SO2', 'O3'} and len(out) == 4
    for r in out:
        assert len(r['versions']) == 1
        v = r['versions'][0]
        assert v['id'].rsplit('_', 1)[1] == r['id'].rsplit('_', 1)[1] and v['id'] != r['id']
        assert v['title'].startswith('Sentinel-5P') and v['url'].startswith('https://example.com/s5p/')
        assert v['years'] == '2018 to present' and v['source'] == 'Earth Engine'


def test_years_of_one_layer_are_versions_and_copies_join_them(tmp_path, monkeypatch):
    """A city's tree canopy for 2016 and 2021 is one product in two years; the same layer posted again by another
    publisher over the same area is a copy. Both are listed under the best one, with their years; a layer with the
    same title elsewhere, and another product of the same city, keep their own places."""
    city = [-73.0, 41.24, -72.85, 41.36]
    cards = [
        harvested(1, 'Tree Canopy 2021', 'City of New Haven', city),
        harvested(2, 'Tree Canopy 2016', 'City of New Haven', city),
        harvested(3, 'Tree Canopy 2021', 'Yale Urban Forestry', [-73.0, 41.24, -72.851, 41.36]),
        harvested(4, 'Tree Canopy 2021', 'City of Hartford', [-72.72, 41.72, -72.65, 41.81]),
        harvested(5, 'Tree Canopy Change', 'City of New Haven', city),
    ]
    index(tmp_path, monkeypatch, cards)
    out = Catalog([]).search('tree canopy', limit=8)
    ids = [r['id'] for r in out]
    group = [r for r in out if r['id'] in ('hub:1', 'hub:2', 'hub:3')]
    assert len(out) == 3 and len(group) == 1 and 'hub:4' in ids and 'hub:5' in ids, ids
    years = {'hub:1': '2021', 'hub:2': '2016', 'hub:3': '2021'}
    assert sorted((v['id'], v['years']) for v in group[0]['versions']) == \
        sorted((i, y) for i, y in years.items() if i != group[0]['id'])
    assert {v['url'] for v in group[0]['versions']} == {f'https://example.com/item/{i[4:]}' for i in years if i != group[0]['id']}
    assert all('versions' not in r for r in out if r is not group[0])  # no empty versions key
    browse = Catalog([]).search('tree canopy', limit=8, source='ArcGIS Hub')  # browsing one source lists them all
    assert len(browse) == 5 and all('versions' not in r for r in browse)


def test_a_global_short_title_is_not_a_copy(tmp_path, monkeypatch):
    """Two publishers' "Land Cover" over the whole globe are two datasets; a long shared title is one."""
    world = [-180, -90, 180, 90]
    cards = [harvested(1, 'Land Cover', 'Agency A', world), harvested(2, 'Land Cover', 'Agency B', world),
             harvested(3, 'Global built-up surface grid 1975-2030', 'Agency A', world),
             harvested(4, 'Global built-up surface grid 1975-2030', 'Mirror B', world)]
    index(tmp_path, monkeypatch, cards)
    land = Catalog([]).search('land cover', limit=8)
    assert {r['id'] for r in land if r['id'] in ('hub:1', 'hub:2')} == {'hub:1', 'hub:2'}
    built = Catalog([]).search('global built-up surface grid', limit=8)
    shown = [r for r in built if r['id'] in ('hub:3', 'hub:4')]
    assert len(shown) == 1 and [v['id'] for v in shown[0]['versions']] == [({'hub:3', 'hub:4'} - {shown[0]['id']}).pop()]


KENYA = {'bbox': [33.9, -4.7, 41.9, 5.0], 'extent_name': 'Kenya'}


def test_of_the_place():
    from yfinder.catalog import of_the_place
    assert of_the_place({'bbox': [34.0, -4.0, 41.0, 4.5]}, KENYA)  # the country's own layer
    assert of_the_place({'bbox': [36.6, -1.45, 37.1, -1.1]}, KENYA)  # a city inside it
    assert of_the_place({'bbox': [29.0, -12.0, 52.0, 15.0]}, KENYA)  # East Africa: about three times as wide
    assert not of_the_place({'bbox': [-180, -90, 180, 90]}, KENYA)  # the globe
    assert not of_the_place({'bbox': [88.0, 20.6, 92.7, 26.6]}, KENYA)  # Bangladesh
    assert not of_the_place({'bbox': [29.5, -1.5, 35.0, 4.2]}, KENYA)  # Uganda: a neighbour whose box overlaps
    assert of_the_place({'bbox': [36.8, -1.3, 36.8, -1.3]}, KENYA)  # a point
    assert of_the_place({'region': 'Kenya'}, KENYA) and not of_the_place({'region': 'Global'}, KENYA)
    assert not of_the_place({'region': 'Uganda'}, KENYA) and not of_the_place({'region': 'Kenya'}, None)
    wellington = {'bbox': [174.6, -41.4, 175.0, -41.1], 'extent_name': 'Wellington, New Zealand'}
    assert not of_the_place({'region': 'New Zealand'}, wellington)  # a nation's layer for a city: the outline decides
    assert of_the_place({'region': 'Wellington'}, wellington)  # no outline: the name decides
    assert of_the_place({'region': 'Pakistan'}, {'bbox': [66.6, 23.6, 71.2, 28.6], 'extent_name': 'Sindh, Pakistan'})
    city = {'bbox': [-73.0, 41.24, -72.85, 41.36], 'extent_name': 'New Haven, Connecticut'}
    assert of_the_place({'bbox': [-73.73, 40.98, -71.79, 42.05]}, city)  # the state's layer for a city
    assert not of_the_place({'bbox': [-125.0, 24.0, -66.9, 49.4]}, city)  # the whole country


def test_strong_cards_of_the_study_place_pass_the_harvested_cap(tmp_path, monkeypatch):
    """Three worldwide layers fill the harvested places; the country's own facility layer, nearly as strong, still
    ranks above the long-standing cards that only mention the country. A layer of another place does not, and
    neither does a weak one of the place."""
    world = [-180, -90, 180, 90]
    cards = [harvested(i, f'Health facilities {name} worldwide', f'Global {name}', world)
             for i, name in enumerate(['Alpha', 'Beta', 'Gamma', 'Delta'])]
    cards += [harvested(10, 'Health facilities Kenya', 'Ministry of Health', [34.0, -4.6, 41.8, 4.9]),
              harvested(11, 'Health facilities Uganda', 'Uganda Bureau', [29.5, -1.5, 35.0, 4.2]),
              harvested(12, 'Kenya roads with a note on health', 'Roads Board', [34.0, -4.6, 41.8, 4.9],
                        description='Roads')]
    index(tmp_path, monkeypatch, cards)
    topics = ['Hospital beds', 'Physicians', 'Nurses', 'Clinics', 'Pharmacies', 'Health spending', 'Vaccination',
              'Midwives']
    core = [dict(id=f'wb:{i}', kind='dataset', source='World Bank WDI', title=f'{name} indicator',
                 description='Health facilities statistics by country, Kenya and others', provider='World Bank',
                 region='Global', url=f'https://example.com/wb/{i}', access_class='open') for i, name in enumerate(topics)]
    out = Catalog(core).search('health facilities', limit=8, scope=KENYA)
    ids = [r['id'] for r in out]
    assert 'hub:10' in ids and ids.index('hub:10') < max(ids.index(c) for c in ids if c.startswith('wb:')), ids
    assert 'hub:11' not in ids and 'hub:12' not in ids, ids
    assert sum(i.startswith('hub:') and i not in ('hub:10',) for i in ids) == 3, ids


def test_one_link_is_listed_once_past_the_harvested_cap(tmp_path, monkeypatch):
    """Cards waiting behind the three harvested places are still checked against each other: two catalogs that
    list one link give it one place."""
    cards = [harvested(i, f'Flood depth grid {name}', f'Agency {i}', None) for i, name in enumerate('ABC')]
    hdx = harvested(7, 'Kenya flood extents', 'OCHA', None, url='https://data.example.org/dataset/ken-floods')
    mirror = dict(hdx, id='ogm:ken-floods', provider='Humanitarian Data Exchange', source='OpenGeoMetadata')
    for c in cards + [hdx, mirror]:
        c.pop('bbox')
    index(tmp_path, monkeypatch, cards + [hdx, mirror])
    out = Catalog([]).search('flood', limit=8)
    assert sum(r.get('url') == 'https://data.example.org/dataset/ken-floods' for r in out) == 1


def narnia_embed(texts, client=None):
    """Every text points one way, except those that say "unrelated"."""
    out = np.zeros((len(texts), vectors.DIMS), dtype=np.float32)
    for i, t in enumerate(texts):
        out[i, 1 if 'unrelated' in t.lower() else 0] = 1.0
    return out


def test_a_listed_card_takes_the_place_of_a_waiting_copy(tmp_path, monkeypatch):
    """A catalog's mirror of an Earth Engine dataset can score above the original and then wait behind the three
    harvested places. The original, listed on its own merit, stands for the dataset with the mirror as its version,
    instead of being folded under the waiting mirror and pushed down the list with it."""
    monkeypatch.setenv('YFINDER_VECTOR_DIR', str(tmp_path / 'vec'))
    monkeypatch.setattr(vectors, 'embed', narnia_embed)
    vectors._query_cache.clear()
    cards = [harvested(i, f'{name} Narnia rainfall stations', f'Agency {name}', None, region='Narnia')
             for i, name in enumerate(['Alpha', 'Beta', 'Gamma'])]
    mirror = harvested(9, 'Rainfall stations of Narnia', 'Mirror', None, region='Narnia')
    for c in cards + [mirror]:
        c.pop('bbox')
    index(tmp_path, monkeypatch, cards + [mirror])
    original = dict(id='gee:NARNIA/RAIN', kind='dataset', source='Earth Engine', title='Rainfall stations of Narnia',
                    provider='Narnia Met Office', region='Narnia', description='unrelated words',
                    url='https://example.com/gee/narnia-rain', access_class='open')
    others = [dict(id=f'gee:other/{i}', kind='dataset', source='Earth Engine', title=f'Topic {i}', provider='P',
                   description='', url=f'https://example.com/gee/{i}', access_class='open') for i in range(20)]
    vectors.update([original] + cards + [mirror], tmp_path / 'vec', embedder=narnia_embed, log=lambda *_: None)
    out = Catalog([original] + others).search('narnia rainfall stations', limit=8)
    ids = [r['id'] for r in out]
    assert 'gee:NARNIA/RAIN' in ids and 'hub:9' not in ids, ids
    assert [v['id'] for v in out[ids.index('gee:NARNIA/RAIN')]['versions']] == ['hub:9']


# A toy embedder in which a Chinese word and its English counterpart share a dimension.
CONCEPT = {'人口': 0, 'population': 0, '土地': 1, 'land': 1}


def bilingual_embed(texts, client=None):
    out = np.zeros((len(texts), vectors.DIMS), dtype=np.float32)
    for i, t in enumerate(texts):
        for w, d in CONCEPT.items():
            out[i, d] += float(w in t.lower())
        for w in re.findall(r'[a-z]+', t.lower()):
            if w not in CONCEPT:
                out[i, 10 + sum(map(ord, w)) % 200] += 0.3
    return out / np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-9)


def test_a_question_in_chinese_is_searched_by_meaning(tmp_path, monkeypatch):
    """Keywords are Latin-letter words, so a question written only in Chinese (or Arabic, or Russian) found nothing
    at all; it is now searched by meaning alone. A question of stop words still finds nothing."""
    monkeypatch.setenv('YFINDER_VECTOR_DIR', str(tmp_path / 'vec'))
    monkeypatch.setattr(vectors, 'embed', bilingual_embed)
    vectors._query_cache.clear()
    cards = [harvested(1, 'Beijing population grid', 'Beijing Statistics', [115.4, 39.4, 117.5, 41.1]),
             harvested(2, 'Zoning districts', 'City of Beijing', [115.4, 39.4, 117.5, 41.1])]
    index(tmp_path, monkeypatch, cards)
    core = [dict(id='cur:pop', kind='dataset', source='Curated', title='Gridded population of the world', provider='P',
                 description='', url='https://example.com/pop', access_class='open'),
            dict(id='cur:lc', kind='dataset', source='Curated', title='Land cover map', provider='P',
                 description='', url='https://example.com/lc', access_class='open')]
    vectors.update(core + cards, tmp_path / 'vec', embedder=bilingual_embed, log=lambda *_: None)
    ids = [r['id'] for r in Catalog(core).search('北京人口分布', limit=5)]
    assert set(ids) == {'cur:pop', 'hub:1'}, ids
    assert [r['id'] for r in Catalog(core).search('土地覆盖', limit=5)] == ['cur:lc']
    assert Catalog(core).search('北京人口分布', limit=5, semantic=False) == []  # typing in the search box: keywords only
    assert Catalog(core).search('the data', limit=5) == []


def test_versions_reach_the_assistant_and_the_page():
    from yfinder import agent_tools
    from tests.frontend_js import front_end_js
    row = {'ref': 'gee:X/006', 'title': 'Soil moisture', 'versions': [{'id': 'gee:X/005', 'years': '2015 to 2020'}, {'id': 'gee:X/004'}]}
    out = agent_tools._compact_results([row], {})
    assert out[0]['other_versions'] == '2 (2015 to 2020)'
    assert 'other_versions' not in agent_tools._compact_results([{'ref': 'a', 'title': 'A'}], {})[0]
    js = front_end_js()
    assert 'function catVersions(c)' in js and '${catVersions(c)}' in js


def test_accents_are_folded_wherever_words_are_compared(tmp_path, monkeypatch):
    """"Indígenas" and "Indigenas" are one word in the question, in curated and harvested card text, in series keys,
    duplicate checks and place names; scripts without such accents (Chinese, Hindi) are left as they are."""
    from yfinder import countries
    from yfinder.catalog import place_weight, tokens
    from yfinder.catalog_index import dedup_keys
    from yfinder.geo import fold
    assert tokens('Terras Indígenas') == tokens('TERRAS INDIGENAS') == ['terra', 'indigena']
    assert fold('Ñandú, Łódź, Straße, Ελλάδα') == 'nandu, lodz, strasse, ελλαδα'
    assert fold('北京人口分布') == '北京人口分布' and fold('हिन्दी') == 'हिन्दी'
    assert series_key({'provider': 'IBGE', 'title': 'Terras Indígenas 2020'}) == \
        series_key({'provider': 'IBGE', 'title': 'Terras Indigenas 2022'})
    assert dedup_keys({'title': 'Población', 'provider': 'INE'})[1] == dedup_keys({'title': 'Poblacion', 'provider': 'INE'})[1]
    assert countries.region_countries("Côte d'Ivoire")[1] == countries.region_countries("Cote d'Ivoire")[1] == ('CIV',)
    bogota = {'bbox': [-74.3, 4.4, -73.9, 4.85], 'extent_name': 'Bogota, Colombia'}
    assert place_weight({'region': 'Bogotá'}, bogota) == 1.0
    core = [dict(id='cur:ti', kind='dataset', source='Curated', title='Terras Indígenas do Brasil', provider='FUNAI',
                 description='Limites das terras indígenas', url='https://example.com/ti', access_class='open')]
    cards = [harvested(1, 'Territórios indígenas e quilombolas', 'IBGE', [-60.0, -15.0, -45.0, -5.0]),
             harvested(2, 'Zoneamento urbano', 'IBGE', [-60.0, -15.0, -45.0, -5.0])]
    index(tmp_path, monkeypatch, cards)
    for q in ('terras indigenas', 'Terras Indígenas', 'TERRITÓRIOS INDÍGENAS', 'territorios indigenas'):
        ids = [r['id'] for r in Catalog(core).search(q, limit=5)]
        assert {'cur:ti', 'hub:1'} <= set(ids) and 'hub:2' not in ids, (q, ids)
