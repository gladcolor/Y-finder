"""The Map view style of a layer, written for GeoLibre (Full GIS), so both views draw a layer the same way.

GeoLibre opens each `?data=` layer with the `?style=` URL at the same position: a MapLibre style document whose
fill, line and circle paint it reads into its own layer style (one colour, a graduated `step`, a categorized `match`,
opacity, outline colour and width, point size). The browser sends the style it draws in Map view as a small spec in
the `s` parameter (base64url JSON); build() checks every value and writes the document. Nothing is stored: the spec
is the whole state. A style GeoLibre cannot read makes it drop the layer, so every document has a fill, line or
circle layer, and bad values fall back to defaults instead of failing.

Spec keys: k kind (polygon, boundary, scope, line, point, mixed), c colour, m mode (graduated | categorized),
p property, s stops [[value, colour], ...] (graduated: class lower bounds), x colour for other values, o opacity of
the main mark, e outline colour, w outline width (lines: line width), lo outline opacity, r point radius,
ew point outline width, d dash pattern.
"""
from __future__ import annotations

import base64
import json
import math
import re

HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
KINDS = ("polygon", "boundary", "scope", "line", "point", "mixed")
MAX_SPEC = 6000      # characters of the encoded spec; GeoLibre's host refuses very long addresses anyway
MAX_STOPS = 40
B64URL = re.compile(r"^[A-Za-z0-9_-]+$")


def decode(s: str) -> dict:
    """The spec from the `s` parameter. Raises ValueError for anything that is not a small base64url JSON object."""
    if not isinstance(s, str) or not s or len(s) > MAX_SPEC or not B64URL.fullmatch(s):
        raise ValueError("Not a Y-finder style")
    try:
        spec = json.loads(base64.urlsafe_b64decode(s + "=" * (-len(s) % 4)).decode("utf-8"))
    except RecursionError as e:
        raise ValueError("Not a Y-finder style") from e
    if not isinstance(spec, dict):
        raise ValueError("Not a Y-finder style")
    return spec


def _hex(v, default: str) -> str:
    return v if isinstance(v, str) and HEX.match(v) else default


def _num(v, lo: float, hi: float, default: float) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return default
    return round(max(lo, min(hi, float(v))), 3)


def color_expr(spec: dict):
    """One colour, or GeoLibre's graduated `step` / categorized `match` over a property (as in its exporter)."""
    base = _hex(spec.get("c"), "#2563eb")
    mode, prop = spec.get("m"), spec.get("p")
    if mode not in ("graduated", "categorized") or not isinstance(prop, str) or not 0 < len(prop) <= 80:
        return base
    stops = [st for st in (spec.get("s") if isinstance(spec.get("s"), list) else [])[:MAX_STOPS]
             if isinstance(st, list) and len(st) == 2 and isinstance(st[1], str) and HEX.match(st[1])]
    if mode == "graduated":
        vals = sorted(((float(v), c) for v, c in stops
                       if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)), key=lambda x: x[0])
        st = [x for i, x in enumerate(vals) if i == 0 or x[0] > vals[i - 1][0]]
        if len(st) < 2:
            return base
        return ["step", ["to-number", ["get", prop], st[0][0]], st[0][1], *[y for v, c in st[1:] for y in (v, c)]]
    seen, arms = set(), []
    for v, c in stops:
        if isinstance(v, bool) or not isinstance(v, (str, int, float)):
            continue
        key = str(v)[:80]
        if key not in seen:
            seen.add(key)
            arms += [key, c]
    if not arms:
        return base
    return ["match", ["to-string", ["get", prop]], *arms, _hex(spec.get("x"), base)]


def build(spec: dict) -> dict:
    """The MapLibre style document GeoLibre imports for one layer."""
    kind = spec.get("k") if spec.get("k") in KINDS else "polygon"
    color = color_expr(spec)
    base = _hex(spec.get("c"), "#2563eb")
    edge = _hex(spec.get("e"), "#ffffff" if kind == "point" or not isinstance(color, str) else base)
    width = _num(spec.get("w"), 0, 8, 2.2 if kind == "line" else 1.1)
    layers = []
    if kind in ("polygon", "boundary", "scope", "mixed"):
        layers.append({"id": "fill", "type": "fill", "paint": {"fill-color": color, "fill-opacity": _num(spec.get("o"), 0, 1, 0.33)}})
        line = {"line-color": edge, "line-width": width, "line-opacity": _num(spec.get("lo"), 0, 1, 0.9)}
        d = spec.get("d")
        if isinstance(d, list) and 2 <= len(d) <= 4 and all(isinstance(x, (int, float)) and not isinstance(x, bool)
                                                            and math.isfinite(x) and 0 <= x <= 10 for x in d):
            line["line-dasharray"] = [float(x) for x in d]
        layers.append({"id": "outline", "type": "line", "paint": line})
    elif kind == "line":
        layers.append({"id": "line", "type": "line", "paint": {"line-color": color, "line-width": width,
                                                               "line-opacity": _num(spec.get("o"), 0, 1, 0.9)}})
    if kind in ("point", "mixed"):
        circle = {"circle-color": color, "circle-radius": _num(spec.get("r"), 1, 20, 4.5)}
        if kind == "point":  # in a mixed layer these would overwrite the area opacity and outline GeoLibre keeps once per layer
            circle.update({"circle-opacity": _num(spec.get("o"), 0, 1, 1), "circle-stroke-color": edge,
                           "circle-stroke-width": _num(spec.get("ew"), 0, 6, 1.3)})
        layers.append({"id": "points", "type": "circle", "paint": circle})
    return {"version": 8, "name": "Y-finder Map view style", "sources": {}, "layers": layers}
