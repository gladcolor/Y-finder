"""Session-scoped raster capabilities and bounded in-process COG rendering.

GDAL receives a Python range-file opener, never /vsicurl/ or an HTTP URL. All
network traffic is requests with redirects DISABLED; a redirect is refused.
"""
from __future__ import annotations

from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor, TimeoutError
import io
import secrets
import threading
import time
from urllib.parse import urlsplit

import requests

from . import services, session

MAX_READ_BYTES = 16 * 1024 * 1024
MAX_OUTPUT_BYTES = 1024 * 1024
RANGE_BLOCK_BYTES = 256 * 1024
TILE_SECONDS = 12
CACHE_BYTES = 32 * 1024 * 1024
FOLLOW_REDIRECTS = False  # GDAL has no network access; the Python transport refuses redirects.
SLOTS = threading.BoundedSemaphore(2)
_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix='cog')
_cache = OrderedDict()
_lock = threading.Lock()
_cache_bytes = 0
GDAL_SETTINGS = dict(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR', CPL_VSIL_CURL_ALLOWED_EXTENSIONS='.tif,.tiff',
                     GDAL_HTTP_CONNECTTIMEOUT='3', GDAL_HTTP_TIMEOUT='5', GDAL_HTTP_MAX_RETRY='0',
                     GDAL_CACHEMAX=8 * 1024 * 1024, VSI_CACHE=False, GDAL_NUM_THREADS='1',
                     GDAL_PAM_ENABLED='NO', GTIFF_NUM_THREADS='1', PROJ_NETWORK='OFF')


def needs_account(asset):
    href = asset.get('href') or ''
    host = (urlsplit(href).hostname or '').lower()
    return bool(asset.get('auth:refs') or asset.get('auth:schemes') or asset.get('requires_auth') or
                host.endswith(('download.dataspace.copernicus.eu', 'scihub.copernicus.eu')))


def validate_asset(asset):
    href = asset.get('href') or ''
    if needs_account(asset):
        raise ValueError('This asset needs an account')
    if not services.public_url(href, resolve=True):
        raise ValueError('COG assets must use public HTTPS')
    return href


def request_args_allowed(args):
    return not (set(args) - {'sid', 'key'})


def probe_asset(asset):
    """Refuse sign-in, redirects, non-TIFF files and missing range support before selection."""
    href = validate_asset(asset)
    with RangeFile(href, time.monotonic() + 5) as f:
        header = f.read(4)
    if header not in (b'II*\x00', b'MM\x00*', b'II+\x00', b'MM\x00+'):
        raise ValueError('Asset is not a TIFF raster')


def register(s, it, name):
    if s.stac_items.get(it.get('id')) is not it or not it.get('catalog_ref', '').startswith('stac:'):
        raise ValueError('Only scenes fetched from a harvested catalog in this session can be rendered')
    asset = it.get('assets', {}).get(name)
    if not isinstance(asset, dict):
        raise ValueError('Unknown scene asset')
    href = validate_asset(asset)
    with _lock:
        entries = getattr(s, 'cog_assets', None)
        if entries is None:
            entries = s.cog_assets = {}
        key = next((k for k, v in entries.items() if v['href'] == href), None)
        if key is None:
            if len(entries) >= 64:
                raise ValueError('Session COG asset limit reached')
            key = secrets.token_urlsafe(24)
            label = (name + ' ' + str(it.get('collection', '')) + ' ' + it.get('product_title', '')).lower()
            ramp = 'terrain' if any(w in label for w in ('dem', 'elev', 'dtm', 'dsm', 'height')) else 'viridis'
            bands = asset.get('raster:bands') or []
            stats = (bands[0].get('statistics') or {}) if bands else {}
            stretch = [stats.get('minimum'), stats.get('maximum')]
            if not all(isinstance(v, (int, float)) for v in stretch) and ramp == 'terrain':
                stretch = [0, 4000]  # stable metre-elevation scale across neighbouring tiles
            common = {b.get('common_name') for b in asset.get('eo:bands', [])}
            rgb = (name.lower() in ('visual', 'rgb', 'image', 'true_color') or 'visual' in asset.get('roles', [])
                   or {'red', 'green', 'blue'} <= common or any(w in label for w in ('aerial photo', 'swissimage', 'orthophoto')))
            entries[key] = dict(href=href, asset=asset, colormap=ramp, stretch=stretch, rgb=rgb)
    return dict(key=key, tiles=[f'api/cog/{{z}}/{{x}}/{{y}}.png?sid={s.sid}&key={key}'],
                bbox=it.get('bbox'), minzoom=0, maxzoom=20, preview_path='COG', colormap=entries[key]['colormap'],
                map_only=True, session_only=True)


def lookup(s, key):
    if not s or time.time() - s.last > session.SESSION_TTL:
        raise ValueError('Preview session expired')
    entry = getattr(s, 'cog_assets', {}).get(key)
    if not entry:
        raise ValueError('Unknown preview key')
    return entry


class RangeFile(io.RawIOBase):
    """Seekable public HTTPS range reads; strict byte/read/time budgets, no redirects."""
    def __init__(self, href, deadline=None):
        super().__init__()
        self.href, self.pos, self.size = href, 0, None
        self.deadline = deadline or time.monotonic() + TILE_SECONDS
        self.total = self.reads = 0
        self.blocks = OrderedDict()

    def readable(self): return True
    def seekable(self): return True
    def tell(self): return self.pos

    def seek(self, offset, whence=0):
        if whence == 2 and self.size is None:
            pos = self.pos
            self.read(1)
            self.pos = pos
        self.pos = offset + (self.pos if whence == 1 else self.size if whence == 2 else 0)
        if self.pos < 0:
            raise ValueError('Invalid raster offset')
        return self.pos

    def readinto(self, b):
        data = self.read(len(b)); b[:len(data)] = data; return len(data)

    def read(self, size=-1):
        if size < 0:
            size = self.size - self.pos if self.size is not None else MAX_READ_BYTES + 1
        if size > MAX_READ_BYTES or size < 0:
            raise ValueError('Raster read exceeds byte limit')
        if size == 0:
            return b''
        # GDAL probes many tiny adjacent TIFF fields. Coalescing those probes is
        # essential: issuing an HTTPS request for every two-byte read is unusable.
        chunks, left = [], size
        while left > 0 and (self.size is None or self.pos < self.size):
            if time.monotonic() > self.deadline:
                raise ValueError('Raster read exceeds time limit')
            block = self.pos // RANGE_BLOCK_BYTES
            data = self.blocks.get(block)
            if data is None:
                wanted_pos = self.pos
                self.pos = block * RANGE_BLOCK_BYTES
                data = self._range(RANGE_BLOCK_BYTES if self.size is None else min(RANGE_BLOCK_BYTES, self.size - self.pos))
                self.pos = wanted_pos
                self.blocks[block] = data
                while len(self.blocks) > 32:
                    self.blocks.popitem(last=False)
            else:
                self.blocks.move_to_end(block)
            offset = self.pos % RANGE_BLOCK_BYTES
            part = data[offset:offset + left]
            if not part:
                break
            chunks.append(part); left -= len(part); self.pos += len(part)
        return b''.join(chunks)

    def _range(self, size):
        left = self.deadline - time.monotonic()
        if size < 0:
            size = (self.size - self.pos) if self.size is not None else MAX_READ_BYTES + 1
        if size == 0 or (self.size is not None and self.pos >= self.size):
            return b''
        if size > MAX_READ_BYTES - self.total or self.reads >= 128 or left <= 0:
            raise ValueError('Raster read exceeds byte, request or time limit')
        if not services.public_url(self.href, resolve=True):
            raise ValueError('Raster host is not public HTTPS')
        r = requests.get(self.href, headers={'Range': f'bytes={self.pos}-{self.pos + size - 1}'},
                         stream=True, timeout=(min(3, left), min(3, left)), allow_redirects=FOLLOW_REDIRECTS)
        self.reads += 1
        try:
            if r.status_code in (401, 403):
                raise ValueError('This asset needs an account')
            if r.status_code != 206:
                raise ValueError('Raster must support byte ranges without redirects')
            cr = r.headers.get('Content-Range', '')
            import re
            match = re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)', cr)
            if not match or int(match[1]) != self.pos:
                raise ValueError('Invalid raster range response')
            self.size = int(match[3])
            chunks, count = [], 0
            for chunk in r.iter_content(65536):
                count += len(chunk)
                if count > size or self.total + count > MAX_READ_BYTES or time.monotonic() > self.deadline:
                    raise ValueError('Raster read exceeds size or time limit')
                chunks.append(chunk)
            data = b''.join(chunks)
            if len(data) != int(match[2]) - int(match[1]) + 1:
                raise ValueError('Truncated raster range response')
            self.pos += len(data); self.total += len(data)
            return data
        finally:
            r.close()


def _render(entry, z, x, y):
    import numpy as np
    import rasterio
    from rio_tiler.io import Reader
    from rio_tiler.colormap import cmap
    deadline = time.monotonic() + TILE_SECONDS
    remote = RangeFile(validate_asset(entry['asset']), deadline)
    # An innocuous virtual filename prevents GDAL from using a network driver. The
    # opener has only this single file; sibling listing and external overviews fail.
    def opener(path, mode='rb'):
        if str(path) != 'scene.tif' or mode != 'rb':
            raise FileNotFoundError(path)
        return remote
    with rasterio.Env(**GDAL_SETTINGS):
        with rasterio.open('scene.tif', opener=opener, driver='GTiff') as ds:
            if any(w * h * ds.count * np.dtype(ds.dtypes[0]).itemsize > MAX_READ_BYTES for h, w in ds.block_shapes):
                raise ValueError('Raster block exceeds decode size limit')
            indexes = (1, 2, 3) if entry['rgb'] and ds.count >= 3 else (1,)
            with Reader(None, dataset=ds) as reader:
                img = reader.tile(x, y, z, tilesize=256, indexes=indexes)
                if ds.dtypes[0] != 'uint8' or len(indexes) == 1:
                    lo, hi = entry['stretch']
                    if not isinstance(lo, (int, float)) or not isinstance(hi, (int, float)) or hi <= lo:
                        values = img.array.compressed()
                        lo, hi = np.percentile(values, [2, 98]) if values.size else (0, 1)
                        hi = max(hi, lo + 1)
                    img.rescale(in_range=((lo, hi),))
                raw = img.render(img_format='PNG', colormap=cmap.get(entry['colormap']) if len(indexes) == 1 else None)
    if time.monotonic() > deadline or len(raw) > MAX_OUTPUT_BYTES:
        raise ValueError('Tile exceeds time or size limit')
    return raw


def tile(s, key, z, x, y):
    global _cache_bytes
    entry = lookup(s, key)
    if not (0 <= z <= 20 and 0 <= x < 2 ** z and 0 <= y < 2 ** z):
        raise ValueError('Invalid tile coordinates')
    ck = (s.sid, key, z, x, y)
    with _lock:
        if ck in _cache:
            _cache.move_to_end(ck)
            return _cache[ck]
    started = time.monotonic()
    if not SLOTS.acquire(timeout=2):
        raise ValueError('Tile renderer busy; retry shortly')
    def work():
        try:
            return _render(entry, z, x, y)
        finally:
            SLOTS.release()
    future = _pool.submit(work)
    try:
        raw = future.result(timeout=max(0.001, TILE_SECONDS - (time.monotonic() - started)))
    except TimeoutError as e:
        # A timed-out worker retains its semaphore until it exits; another tile
        # cannot silently turn the two-worker limit into unbounded background work.
        raise ValueError('Tile rendering timed out') from e
    if len(raw) > MAX_OUTPUT_BYTES:
        raise ValueError('Tile exceeds output size limit')
    with _lock:
        old = _cache.pop(ck, b''); _cache_bytes -= len(old)
        _cache[ck] = raw; _cache_bytes += len(raw)
        while _cache_bytes > CACHE_BYTES:
            _, removed = _cache.popitem(last=False); _cache_bytes -= len(removed)
    return raw


def _cleanup(s):
    global _cache_bytes
    with _lock:
        getattr(s, 'cog_assets', {}).clear()
        for key in [k for k in _cache if k[0] == s.sid]:
            _cache_bytes -= len(_cache.pop(key))


session.END_HOOKS.append(_cleanup)
