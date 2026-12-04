"""Count harvested service cards and probe ten deterministic samples of each kind, without model calls.

Run after scripts/harvest.py --sources ogm,hdx,gibs --build-index.
Results include unsuccessful and empty responses; metadata alone cannot establish availability.
"""
from __future__ import annotations

import concurrent.futures as cf
from collections import Counter, defaultdict
import datetime as dt
import hashlib
import json
import math
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from yfinder import downloads, services, sources, vector
from yfinder.config import RUNTIME_DIR
from yfinder.geo import valid_bbox


def entries(card):
    """Include compatible service_url cards from the unchanged AGOL/Hub harvests."""
    out = list(card.get('services') or [])
    url = str(card.get('service_url') or '')
    if url.startswith('https://'):
        kind = ('arcgis_feature' if sources.arcgis_layer_url(url) else
                'arcgis_image' if '/imageserver' in url.lower() else
                'file' if url.split('?')[0].lower().endswith(('.kml', '.kmz')) else None)
        if kind and not any(s.get('kind') == kind and s.get('url') == url for s in out):
            out.append(dict(kind=kind, url=url))
    return out


def area(card):
    b = card.get('bbox')
    b = b if valid_bbox(b) else [-74, 40, -72, 42]
    x, y = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    return [max(-180, x - .05), max(-85, min(84.9, y - .05)),
            min(180, x + .05), max(-84.9, min(85, y + .05))]


def tile_url(template, box, maxzoom):
    z = min(4, maxzoom)
    lon, lat = (box[0] + box[2]) / 2, max(-85, min(85, (box[1] + box[3]) / 2))
    n = 2 ** z
    x = max(0, min(n - 1, int((lon + 180) / 360 * n)))
    y = max(0, min(n - 1, int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)))
    half = 20037508.342789244
    width = half * 2 / n
    bbox = ','.join(str(v) for v in (-half + x * width, half - (y + 1) * width,
                                     -half + (x + 1) * width, half - y * width))
    return (template.replace('{z}', str(z)).replace('{x}', str(x)).replace('{y}', str(y))
            .replace('{bbox-epsg-3857}', bbox))


def probe(pair):
    card, sv = pair
    kind = sv['kind']
    result = dict(id=card['id'], source=card.get('source'), title=card.get('title'), kind=kind, url=sv['url'])
    try:
        if not services.usable(sv):
            raise ValueError('Service URL or required metadata is no longer usable')
        box = area(card)
        result['bbox'] = box
        if kind in services.RASTER:
            t = services.raster(sv)
            url = tile_url(t['tiles'][0], box, t['maxzoom'])
            result.update(request=url, date=t.get('date'))
            with tempfile.TemporaryDirectory(prefix='yf-tile-') as d:
                p = Path(d) / 'tile'
                info = downloads.fetch(url, p, max_bytes=4 * 1024 * 1024)
                raw = p.read_bytes()
            image = raw.startswith((b'\x89PNG\r\n\x1a\n', b'\xff\xd8\xff', b'GIF8')) or raw[:4] == b'RIFF'
            result.update(ok=image, bytes=info['bytes'], content_type=info['content_type'],
                          result='Image tile' if image else raw[:240].decode('utf-8', errors='replace'))
        elif kind == 'file':
            with tempfile.TemporaryDirectory(prefix='yf-file-') as d:
                p = Path(d) / 'data'
                info = downloads.fetch(sv['url'], p)
                fmt = downloads.sniff(info['name'], info['content_type'], p.read_bytes()[:4096])
                parts = downloads.read_layers(p, fmt, info['name'])
                n = sum(len((vector.slim(feats, box)[0] or {}).get('features', [])) for _, feats in parts[:5])
            result.update(ok=n > 0, features=n, bytes=info['bytes'], format=fmt,
                          result='Readable spatial file' if n else 'No drawable features')
        else:
            fc = (sources.arcgis_query(sv['url'], box, max_features=10) if kind == 'arcgis_feature' else
                  services.fetch_features(sv, box, max_features=10))
            n = len(fc['features'])
            result.update(ok=True, features=n, result='GeoJSON features' if n else 'Valid empty GeoJSON for sampled area')
    except Exception as e:
        result.update(ok=False, result=type(e).__name__ + ': ' + str(e)[:350])
    print(f"{kind}: {result['id']}: {result['result']}", flush=True)
    return result


def main():
    counts, published, cards, sample = {}, defaultdict(Counter), {}, defaultdict(list)
    for path in sorted((RUNTIME_DIR / 'harvest').glob('*.jsonl')):
        counts[path.stem] = Counter()
        cards[path.stem] = 0
        with path.open(encoding='utf-8') as f:
            for line in f:
                card = json.loads(line)
                cards[path.stem] += 1
                svs = entries(card)
                for kind in {sv['kind'] for sv in svs}:
                    counts[path.stem][kind] += 1
                    published[card.get('source', '')][kind] += 1
                    sv = next(sv for sv in svs if sv['kind'] == kind)
                    rank = hashlib.sha256(card['id'].encode()).hexdigest()
                    sample[kind].append((rank, card, sv))
                    sample[kind].sort(key=lambda r: r[0])
                    del sample[kind][10:]
    print(json.dumps(dict(cards=cards, service_cards=counts), indent=2), flush=True)
    pairs = [(card, sv) for kind in sorted(sample) for _, card, sv in sample[kind]]
    with cf.ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(probe, pairs))
    summary = {kind: dict(tested=sum(r['kind'] == kind for r in results),
                          ok=sum(r['kind'] == kind and r['ok'] for r in results),
                          nonempty=sum(r['kind'] == kind and r['ok'] and r.get('features', 1) > 0 for r in results))
               for kind in sorted(services.KINDS)}
    report = dict(checked_at=dt.datetime.now(dt.timezone.utc).isoformat(),
                  cards=cards, service_cards=counts, published_sources=published, summary=summary, samples=results,
                  note='AGOL/Hub were not harvested again; counts include compatible existing service_url links. '
                       'Empty GeoJSON proves a working request, not that a visible feature was drawn. '
                       'Kinds with zero samples have no harvested examples in this catalog.')
    target = RUNTIME_DIR / 'services-check.json'
    target.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8', newline='\n')
    print(json.dumps(summary, indent=2), flush=True)
    print(str(target), flush=True)


if __name__ == '__main__':
    main()
