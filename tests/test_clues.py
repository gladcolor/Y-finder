"""Facts taken from a card's own words (yfinder/clues.py) and from its map service (yfinder/facts.py)."""
import json

import pytest

from yfinder import clues, facts, fit, services

KENYA = [33.9, -4.7, 41.9, 5.5]
CT = [-73.73, 40.95, -71.78, 42.06]


@pytest.mark.parametrize("title, want", [
    ("2010 Census Blocks - New York City", ("2010", "2010")),
    ("Rainfall accumulation for RIFT20220729_18z", ("2022-07-29", "2022-07-29")),
    ("br_terras_indigenas_funai_2020", ("2020", "2020")),
    ("Housing permits by town, 1990-2022", ("1990", "2022")),
    ("School enrollment 2020-21", ("2020", "2021")),
    ("Burned area since 1985", ("1985", None)), ("Night lights 2014 to present", ("2014", None)),
    ("NAD 1983 control points", None), ("Public Act 2021 findings", None), ("Zoning, updated 2023", None),
    ("Vision 2050", None), ("Roads of the 1800s", None), ("Peaks above 2000 m", None), ("Parcels", None), (None, None)])
def test_years_in_a_title(title, want):
    assert clues.years(title) == want


@pytest.mark.parametrize("title, want", [
    ("Aerosol Optical Depth (3km, MODIS, Aqua)", 3000), ("SOUTHERN MURRAY 2014 ELEVATION 1M DEM", 1), ("Global 30 m Wetland Map", 30),
    ("ERA5 2m temperature", None), ("10 m wind speed grid", None), ("Population within 500 m of rail", None), ("Trails 5 km", None),
    ("Land cover 1:24000", None)])
def test_cell_size_in_a_title(title, want):
    assert clues.cell_m(title) == want


@pytest.mark.parametrize("title, want", [
    ("Heat Related Deaths by Census Tract", "tract"), ("Counties of Kenya", "county"), ("Kenya Admin 0 to 2 (2019)", "county"),
    ("Population Change by Neighborhood", "town"), ("2010 Census Blocks", "block"), ("Block Group Boundaries", "block group"),
    ("Maricopa County Surface Temperature", None), ("Population of the United States", None), ("City of Austin Trees", None)])
def test_unit_in_a_title(title, want):
    assert clues.unit(title) == want


def test_descriptions_count_only_when_plain():
    d = clues.described
    assert d("The files are Geotiffs at 100m and 1km resolution.") == {"res_m": 100}
    assert d("Resolution of approximately 3 km.") == {"res_m": 3000}
    assert d("Walkability for every Census block group in the U.S.") == {"unit": "block group"}
    assert d("As of June 30th 2017, the extent of glaciers") == {"t0": "2017", "t1": "2017"}
    assert d("Homes within 30 m of a road, for each county health department; founded in 1998.") == {}
    assert d(None) == {}


def test_fill_leaves_what_the_card_says():
    m = {"title": "Index 2026 (30 m land cover)", "time": "2026 release (data mostly to 2024)", "res_m": 10}
    assert clues.fill(m) is m
    m = {"title": "Land cover 2019, 30 m"}
    f = clues.fill(m)
    assert (f["t0"], f["t1"], f["res_m"]) == ("2019", "2019", 30) and f["said"] == {"t0": "title", "t1": "title", "res_m": "title"}
    assert "t0" not in m and clues.period(f) == "2019"
    assert clues.period({"t0": 2019, "t1": 2020}) == ""   # the card's own dates are shown as the card words them


def test_fit_says_where_a_fact_came_from_and_a_title_is_never_a_poor_fit():
    scope = {"bbox": CT, "time_start": "2021", "time_end": "2022", "unit_of_analysis": "census tract"}
    f = fit.assess({"title": "Deaths by Census Tract 2018-2022", "bbox": CT}, scope)
    assert f["overall"] == "good" and "from its title" in f["time"]["reason"] and "from its title" in f["resolution"]["reason"]
    old = fit.assess({"title": "Deaths by Census Tract 2010", "bbox": CT}, scope)
    assert old["time"]["label"] == "partial"   # a listed 2010 would be poor
    assert fit.assess({"title": "Deaths", "t0": 2010, "t1": 2010, "bbox": CT}, scope)["time"]["label"] == "poor"
    service = {"title": "Deaths", "t0": "2010-01-01", "t1": "2010-12-31", "said": {"t0": "map service", "t1": "map service"}, "bbox": CT}
    f = fit.assess(service, scope)["time"]
    assert f["label"] == "poor" and "from its map service" in f["reason"]
    column = dict(service, said={"t0": "date column", "t1": "date column"})
    assert fit.assess(column, scope)["time"]["label"] == "partial"


def test_a_country_card_without_an_extent():
    scope = {"bbox": [36.5, -1.5, 37.2, -1.0], "time_start": "2019", "time_end": "2019"}
    e = lambda title, region="Kenya": fit.check_extent({"title": title, "region": region}, scope)
    assert e("Kenya - Subnational Population Statistics")["label"] == "good"
    camps = e("Refugee camps in Kakuma, Kenya")
    assert camps["label"] == "unknown" and "Kenya" in camps["check"]
    assert e("Health sites")["label"] == "unknown"
    assert e("Pakistan - Population", "Pakistan")["label"] == "poor"
    f = fit.assess({"title": "Health sites", "region": "Kenya", "t0": 2019, "t1": 2019}, scope)
    assert f["overall"] == "likely" and f["overall_reason"] == camps["check"]


def test_grid_cells_against_the_study_unit():
    r = lambda m, unit: fit.check_resolution({"title": "x", "res_m": m}, {"unit_of_analysis": unit})
    assert r(30, "census tract")["label"] == "good" and "finer than a census tract" in r(30, "census tract")["reason"]
    assert r(5500, "street block")["label"] == "partial"
    assert r(1000, "census tract")["label"] == "unknown"     # in between: the reader decides
    assert r(30, "individual tree")["label"] == "unknown"
    assert r(30, "forest ownership tract")["label"] == "unknown"
    assert r(250, "town-year")["label"] == "good"


def test_one_record_per_study_unit():
    r = lambda card, unit: fit.check_resolution({"title": "x", "unit": card}, {"unit_of_analysis": unit})
    assert r("Plant", "large steel plant")["label"] == "good"
    assert r("Polygon", "farm field polygon")["label"] == "unknown"


def test_a_current_map_fits_a_recent_window_only():
    import datetime as dt
    y = dt.date.today().year
    t = lambda a, b, **k: fit.check_time({"id": "cur:x", "time": "Current", **k}, {"time_start": str(a), "time_end": str(b)})
    assert t(y - 1, y)["label"] == "good"
    old = t(1990, 2000)
    assert old["label"] == "unknown" and "1990 to 2000" in old["check"]
    assert t(y - 1, y, id="hub:x")["label"] == "unknown"     # only our own cards use the word this way


# ---------------------------------------------------------------- the map service
class FakeResponse:
    def __init__(self, body, status=200):
        self.body, self.status_code = json.dumps(body).encode(), status
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def iter_content(self, n):
        yield self.body


@pytest.fixture
def web(monkeypatch):
    pages, asked = {}, []
    def get(url, params=None, **k):
        assert k["allow_redirects"] is False
        asked.append((url, params or {}))
        body = pages.get(url + ("?stats" if "outStatistics" in (params or {}) else ""))
        return FakeResponse(body if body is not None else {}, 200 if body is not None else 404)
    monkeypatch.setattr(facts.requests, "get", get)
    monkeypatch.setattr(services, "public_url", lambda u, resolve=True: str(u).startswith("https://") and "private" not in u)
    monkeypatch.setenv("YFINDER_SERVICE_FACTS", "1")
    from yfinder import sources
    monkeypatch.setattr(sources, "_cache", {})
    return pages, asked


BASE = "https://services.example.org/arcgis/rest/services/"


def test_image_service_cell_size(web):
    web[0][BASE + "rain/ImageServer"] = {"meanPixelSize": 2971.25, "spatialReference": {"wkid": 4326}}
    assert facts.read(BASE + "rain/ImageServer") == {"res_m": 2971.25}
    web[0][BASE + "ft/ImageServer"] = {"pixelSizeX": 5, "spatialReference": {"wkid": 102763}}   # feet: not guessed
    assert facts.read(BASE + "ft/ImageServer") == {}


def test_feature_service_unit_and_dates(web):
    pages, asked = web
    pages[BASE + "walk/FeatureServer"] = {"layers": [{"id": 3}]}
    pages[BASE + "walk/FeatureServer/3"] = {"geometryType": "esriGeometryPolygon", "fields": [
        {"name": "GEOID10"}, {"name": "TRACTCE"}, {"name": "BLKGRPCE"}, {"name": "last_edited_date", "type": "esriFieldTypeDate"},
        {"name": "Survey_Date", "type": "esriFieldTypeDate"}]}
    pages[BASE + "walk/FeatureServer/3/query?stats"] = {"features": [{"attributes": {"D_A": 1546300800000, "D_B": 1577750400000}}]}
    assert facts.read(BASE + "walk/FeatureServer") == {"unit": "block group", "t0": "2019-01-01", "t1": "2019-12-31", "dates_from": "date column"}
    assert "Survey_Date" in asked[-1][1]["outStatistics"]
    pages[BASE + "hvi/MapServer/0"] = {"geometryType": "esriGeometryPolygon", "fields": [{"name": "GEOID"}]}
    pages[BASE + "hvi/MapServer/0/query"] = {"features": [{"attributes": {"GEOID": "04013010101"}}]}
    assert facts.read(BASE + "hvi/MapServer/0") == {"unit": "tract"}
    pages[BASE + "many/MapServer"] = {"layers": [{"id": 0}, {"id": 1}]}
    assert facts.read(BASE + "many/MapServer") == {}          # which layer the card means is not known


def test_fill_settles_a_check_and_asks_nothing_when_there_is_none(web):
    pages, asked = web
    scope = {"bbox": CT, "time_start": "2019", "time_end": "2019", "unit_of_analysis": "census tract"}
    pages["https://www.arcgis.com/sharing/rest/content/items/" + "a" * 32] = {"url": "http://services.example.org/arcgis/rest/services/hvi/MapServer/0"}
    pages[BASE + "hvi/MapServer/0"] = {"geometryType": "esriGeometryPolygon", "fields": [{"name": "TRACTCE20"}],
                                       "timeInfo": {"timeExtent": [1546300800000, 1577750400000]}}
    m = {"title": "Heat index", "url": "https://www.arcgis.com/home/item.html?id=" + "a" * 32, "bbox": CT}
    done = {"title": "Deaths by Census Tract 2019", "url": m["url"], "bbox": CT}
    far = {"title": "Heat index", "url": m["url"], "bbox": KENYA}
    facts.fill([done, far], scope)
    assert not asked and "said" not in done
    facts.fill([m], scope)
    f = fit.assess(m, scope)
    assert f["overall"] == "good" and "from its map service" in f["time"]["reason"] and "from its map service" in f["resolution"]["reason"]
    n = len(asked)
    facts.fill([{"title": "Heat index", "url": m["url"], "bbox": CT}], scope)
    assert len(asked) <= n + 1                                 # the service itself is read once a day


def test_private_addresses_and_the_switch(web, monkeypatch):
    pages, asked = web
    assert facts.read("https://private.example/arcgis/rest/services/x/ImageServer") == {} and not asked
    monkeypatch.setenv("YFINDER_SERVICE_FACTS", "0")
    m = {"title": "x", "service_url": BASE + "rain/ImageServer", "bbox": CT}
    facts.fill([m], {"bbox": CT, "time_start": "2019"})
    assert not asked


def test_a_restored_conversation_keeps_what_the_service_said():
    from yfinder import agent, session
    s = session.get(None)
    pick = {"ref": "https://x.example/d", "title": "Heat index", "url": "https://x.example/d", "verified": "search", "bbox": CT,
            "t0": "2019-01-01", "t1": "2019-12-31", "unit": "tract", "said": {"t0": "date column", "t1": "date column", "unit": "map service", "why": "x"}}
    agent.restore(s, {"scope": {"bbox": CT, "time_start": "2019", "time_end": "2019", "unit_of_analysis": "census tract"}, "picks": [pick]})
    f = s.picks[0]["fit"]
    assert f["overall"] == "good" and "from its date column" in f["time"]["reason"] and "from its map service" in f["resolution"]["reason"]
    assert set(s.picks[0]["meta"]["said"]) == {"t0", "t1", "unit"}
