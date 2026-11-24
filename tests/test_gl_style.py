"""Map view styles sent to GeoLibre (Full GIS): the spec the browser writes, the style file GeoLibre reads, the endpoint."""
import base64
import json

import pytest

from yfinder import gl_style
from yfinder.app import create_app


def enc(spec) -> str:
    return base64.urlsafe_b64encode(json.dumps(spec).encode()).decode().rstrip("=")


def layer(doc, kind):
    return next(l for l in doc["layers"] if l["type"] == kind)


def test_one_colour_areas_keep_fill_opacity_and_an_outline_in_the_same_colour():
    doc = gl_style.build({"k": "polygon", "c": "#db2777", "o": 0.33, "w": 1.1, "lo": 0.9, "e": "#db2777"})
    assert doc["version"] == 8 and [l["type"] for l in doc["layers"]] == ["fill", "line"]
    assert layer(doc, "fill")["paint"] == {"fill-color": "#db2777", "fill-opacity": 0.33}
    assert layer(doc, "line")["paint"] == {"line-color": "#db2777", "line-width": 1.1, "line-opacity": 0.9}
    assert all("source" not in l for l in doc["layers"])  # GeoLibre applies layers without a source to its paired data


def test_graduated_and_categorized_colours_are_geolibres_step_and_match():
    g = gl_style.build({"k": "polygon", "c": "#08519c", "m": "graduated", "p": "median_income", "e": "#ffffff",
                        "s": [[90000, "#08519c"], [20000, "#eff3ff"], [55000, "#6baed6"], [55000, "#000000"], ["x", "#111111"],
                              [70000, "javascript:alert(1)"]]})
    assert layer(g, "fill")["paint"]["fill-color"] == ["step", ["to-number", ["get", "median_income"], 20000.0], "#eff3ff",
                                                       55000.0, "#6baed6", 90000.0, "#08519c"]  # sorted, first per bound kept, bad ones gone
    assert layer(g, "line")["paint"]["line-color"] == "#ffffff"
    c = gl_style.build({"k": "point", "c": "#4e79a7", "m": "categorized", "p": "fuel", "x": "#a3abb8",
                        "s": [["Gas", "#4e79a7"], ["Coal", "#f28e2b"], ["Gas", "#e15759"], [True, "#59a14f"]]})
    pts = layer(c, "circle")["paint"]
    assert pts["circle-color"] == ["match", ["to-string", ["get", "fuel"]], "Gas", "#4e79a7", "Coal", "#f28e2b", "#a3abb8"]
    assert pts["circle-stroke-color"] == "#ffffff" and pts["circle-opacity"] == 1  # points: white outline unless told
    one = gl_style.build({"k": "polygon", "c": "#2563eb", "m": "graduated", "p": "rate", "s": [[1, "#eff3ff"]]})
    assert layer(one, "fill")["paint"]["fill-color"] == "#2563eb"  # one class is not a graduated style


def test_lines_points_and_the_study_box():
    ln = gl_style.build({"k": "line", "c": "#059669", "o": 0.9, "w": 2.2})
    assert [l["type"] for l in ln["layers"]] == ["line"] and layer(ln, "line")["paint"]["line-width"] == 2.2
    pt = gl_style.build({"k": "point", "c": "#7c3aed", "r": 4.5, "ew": 1.3, "o": 0.8})
    assert layer(pt, "circle")["paint"] == {"circle-color": "#7c3aed", "circle-radius": 4.5, "circle-opacity": 0.8,
                                             "circle-stroke-color": "#ffffff", "circle-stroke-width": 1.3}
    mixed = gl_style.build({"k": "mixed", "c": "#ea580c", "r": 5})
    assert [l["type"] for l in mixed["layers"]] == ["fill", "line", "circle"]
    assert set(layer(mixed, "circle")["paint"]) == {"circle-color", "circle-radius"}  # would overwrite the area opacity
    box = gl_style.build({"k": "scope", "c": "#2b4f8a", "o": 0.04, "w": 2, "d": [2, 1.5]})
    assert layer(box, "line")["paint"]["line-dasharray"] == [2.0, 1.5]


def test_bad_values_fall_back_so_geolibre_still_opens_the_layer():
    doc = gl_style.build({"k": "hexagon", "c": "red; background:url(x)", "o": 7, "w": -3, "lo": float("nan"), "e": "#12",
                          "d": [1, 2, 3, 4, 5], "m": "graduated", "p": "x" * 200, "s": "not a list"})
    assert [l["type"] for l in doc["layers"]] == ["fill", "line"]  # an unknown kind draws as areas
    assert layer(doc, "fill")["paint"] == {"fill-color": "#2563eb", "fill-opacity": 1.0}
    assert layer(doc, "line")["paint"] == {"line-color": "#2563eb", "line-width": 0.0, "line-opacity": 0.9}
    assert gl_style.build({})["layers"]  # never an empty style: GeoLibre would drop the layer


@pytest.mark.parametrize("s", ["", "!!!", "a" * 7000, base64.urlsafe_b64encode(b"[1,2]").decode().rstrip("="),
                               base64.urlsafe_b64encode(b"\xff\xfe").decode().rstrip("="), enc("text"),
                               base64.urlsafe_b64encode(b"[" * 3000).decode().rstrip("=")])
def test_decode_refuses_anything_but_a_small_json_object(s):
    with pytest.raises(ValueError):
        gl_style.decode(s)


def test_endpoint_serves_the_style_to_any_site_and_refuses_garbage():
    c = create_app().test_client()  # the endpoint keeps nothing
    r = c.get("/api/gl_style.json?s=" + enc({"k": "polygon", "c": "#be123c", "o": 0.5}))
    assert r.status_code == 200 and r.headers["Access-Control-Allow-Origin"] == "*"
    assert r.get_json()["layers"][0]["paint"]["fill-color"] == "#be123c"
    bad = c.get("/api/gl_style.json?s=%%%")
    assert bad.status_code == 400 and "Access-Control-Allow-Origin" not in bad.headers
