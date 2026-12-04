# Catalog previews verification

Worktree: `yf_previews`, branch `previews`. No commit, push, deployment, model call, sign-in, or terms acceptance was performed. The supplied live index was opened read-only.

## Catalog network checks

These are bounded searches, not assertions that an entire catalog lacks data. Exact bounding boxes, timestamps, item metadata, timings and selected descriptors are in `runtime/previews_check/catalogs.json`. New Zealand and Capella checks exercise static catalogs.

| Catalog | Place / bbox | Requested time | Scenes | Verified preview / reason |
|---|---|---|---:|---|
| data.geo.admin.ch | Bern / Oberwangen | 2020-01-01/2026-12-01 | 8 | COG |
| New Zealand Imagery | Tauranga | 2022-01-01/2022-12-31 | 8 | COG |
| New Zealand Elevation | Queenstown | 2016-01-01/2016-12-31 | 8 | COG |
| OpenTopography Raster DEM Data Catalog | Clearwater National Forest, Idaho | 2000-01-01/2026-12-01 | 0 | none: ValueError: No matching scenes within bounded search |
| WorldPop STAC API | Aruba | 2020-01-01/2025-12-31 | 8 | thumbnail |
| Capella Space Open Data | Abidjan | 2020-01-01/2026-12-01 | 6 | COG |
| Digital Earth Australia | Canberra | 2023-01-01/2023-12-31 | unknown | none: ReadTimeout: HTTPSConnectionPool(host='explorer.sandbox.dea.ga.gov.au', port=443): Read timed out. (read timeout=5) |
| FedEO Clearinghouse | Switzerland | 2020-01-01/2020-12-31 | unknown | none: HTTPError: 503 Server Error:  for url: https://fedeo.ceos.org/search |
| Copernicus Data Space Ecosystem | Switzerland | 2023-06-01/2023-06-10 | 8 | thumbnail; original bands need an account and were not requested |
| Earth Search | Switzerland | 2023-06-01/2023-06-10 | 8 | COG |
| Maxar Open Data Catalog (ARD format) | Bay of Bengal | 2023-05-01/2023-05-31 | 0 | none: ValueError: No matching scenes within bounded search |
| CBERS and Amazonia-1 on AWS | Brasilia | 2021-01-01/2023-12-31 | 0 | none: ValueError: No matching scenes within bounded search |

## Vector tile checks

First ten recognized harvested cards per available kind were checked. A successful byte fetch alone is not counted as drawing: the browser queried rendered features belonging to that entry.

| Kind | Recognized cards in supplied index | Checked | Drew in browser |
|---|---:|---:|---:|
| arcgis_vector | 1144 | 10 | 8 |
| ogc_vector | 0 | 0 | 0 |
| pmtiles | 112 | 10 | 10 |
| tilejson | 0 | 0 | 0 |

No harvested standalone TileJSON or OGC vector cards were present; those kinds have fixture tests, but their requested ten-card live samples could not be supplied without inventing cards.

| Card | Kind | Result |
|---|---|---|
| NZ Large River Catchments (`agol:28d23ad94c2a4846b7634f4cdbba178f`) | arcgis_vector | Drew |
| Sea_Level_Rise_Model_Current_Sea_Level (`agol:fcc181aa400e4057b2b30690f283d808`) | arcgis_vector | Drew |
| Sea_Level_Rise_Model_3_Feet (`agol:b6b1b99d12554197a9ab02ca24b1ca2e`) | arcgis_vector | Drew |
| Sea_Level_Rise_Model_6_Feet (`agol:be76051a0b88438c80a8b0ac053c2520`) | arcgis_vector | Drew |
| Sea_Level_Rise_Model_9_Feet (`agol:491dcee053054d7e927caab65366b76f`) | arcgis_vector | Drew |
| Sea_Level_Rise_Model_12_Feet (`agol:bc444d4cf5884bac93af6fc99c282e38`) | arcgis_vector | Drew |
| Vector Tile de caracterización del territorio. (`agol:4165e702f1524519bb1f7a39a76f66c1`) | arcgis_vector | ValueError: No nonempty vector tile at check coordinate |
| ParkServe_VectorTileParks (`agol:3e7bab77e9c547c0b7e4a267d8b60565`) | arcgis_vector | Drew |
| CoSBasemap (`agol:8516ae5a4e984e4281263e258d5eb4bb`) | arcgis_vector | Drew |
| County Outline Mask - Vector Tile - Black (`agol:ada886df472f438bb67f0c6df751dcf5`) | arcgis_vector | ValueError: No nonempty vector tile at check coordinate |
| Street Pavement [Illinois--Champaign] {2025} (`ogm:geobtaa/b1g_1ectFpAYHvI9`) | pmtiles | Drew |
| Address points [Illinois--Champaign] {2025} (`ogm:geobtaa/b1g_3PAMf6MhgCua`) | pmtiles | Drew |
| Building footprints [Illinois--Champaign] {2025} (`ogm:geobtaa/b1g_dPAT5PTMftQi`) | pmtiles | Drew |
| City owned trees [Illinois--Champaign] {2025} (`ogm:geobtaa/b1g_q4VciFpiMEmX`) | pmtiles | Drew |
| Zoning [Illinois--Champaign] {2025} (`ogm:geobtaa/b1g_t5IIq8GBewtB`) | pmtiles | Drew |
| Address points [Illinois--Evanston] {2025} (`ogm:geobtaa/b1g_K2tyozZioenf`) | pmtiles | Drew |
| Parks [Illinois--Evanston] {2025} (`ogm:geobtaa/b1g_LfJ2iQvvom0p`) | pmtiles | Drew |
| Municipal boundary (historical annexations) [Illinois--Evanston] {2025} (`ogm:geobtaa/b1g_MVgWpVJ7STCw`) | pmtiles | Drew |
| Building footprints [Illinois--Evanston] {2025} (`ogm:geobtaa/b1g_a1ojALNfAhgd`) | pmtiles | Drew |
| Trees [Illinois--Evanston] {2025} (`ogm:geobtaa/b1g_cdReE3RwQQGE`) | pmtiles | Drew |

## Screenshots inspected

* `runtime/previews_check/data.geo.admin.ch.map.png`: Swiss RGB orthophoto; 9/9 COG requests returned 200.
* `runtime/previews_check/New Zealand Elevation.map.png`: Queenstown DEM with terrain ramp and consistent 0?4000 metre fallback stretch; 20/20 COG requests returned 200.
* `runtime/previews_check/vector_tiles.map.png`: publisher-styled New Zealand river catchments.

All three were opened and visually inspected. The elevation screenshot was rerun after fixing request overload and per-tile stretch seams. Browser runs reported no page script errors.

## Safety and load

Only random session capability keys reach `/api/cog/<z>/<x>/<y>.png`; all other request arguments are rejected. Keys are registered only for an asset of the identical scene object fetched into that session from a harvested `stac:` catalog. Keys expire with the session; the rendered-tile LRU is cleared on session end.

GDAL receives a virtual filename through Rasterio's Python opener, never an HTTP URL. Every Python range request calls `services.public_url(..., resolve=True)` and uses `allow_redirects=False`. Every 3xx response is refused, including redirects to private hosts. Thus GDAL cannot follow an HTTP redirect. Range support, exact Content-Range, TIFF signatures, byte/read/time budgets, and authentication metadata are checked. Assets marked as requiring authentication are skipped, including thumbnails.

GDAL directory listing, sidecar reads, PAM, PROJ networking and multiple decoder threads are disabled. HTTP connect/read settings and a small GDAL cache are configured; the Python transport applies its own deadlines and timeouts. Each tile reads at most 16 MiB, caches at most 8 MiB of source ranges, decodes blocks at most 16 MiB, emits at most 1 MiB, and returns a 256px PNG. The process has two render slots, a 32 MiB rendered LRU, 12s request deadlines and a 240 tiles/minute/address limit using the existing client-address logic. The browser queues COG requests in two lanes.

Native GDAL work cannot be forcibly interrupted by a Python thread timeout. Timed-out work retains its slot until it exits, so concurrency never exceeds two. A stuck native decoder could occupy both slots; a killable process worker would be needed for a hard native execution cutoff, which would depart from the requested in-process design.

Measured standalone Windows renderer: 37.47 MiB before loading raster libraries and 100.7 MiB after one Swiss tile; cold tile CPU 1.016s and wall time 1.317s. Successful COG probes used about 0.23?1.0 CPU seconds and 0.7?6.1 seconds wall time. Budget roughly 150?200 MiB additional server headroom for loaded raster libraries, two active renders and a full cache, beyond the existing app/vector index. This is an estimate, not a Linux production benchmark.

Full GIS receives public PMTiles URLs through its documented `data` parameter, in GeoLibre's own colours. The browser handoff was checked in `runtime/previews_check/full-gis.json`; this checks the generated URL, not a live GeoLibre render. Session COG tile URLs and composed vector styles remain explicitly Map-only in the current handoff. GeoLibre itself supports more layer types through project/plugin APIs; a project bridge was not added. No cross-origin access to session COG URLs was added.

## Validation

Validation: 457 pytest tests pass; all 37 mutation faults are caught, including both new COG faults; UI smoke passes. Nineteen new fixture tests cover the preview additions. Final pytest, mutation and UI smoke outputs are in `runtime/final-tests.log`, `runtime/mutation-verified.log`, and `runtime/ui-previews-final.log`. An additional PMTiles browser check verified 5,885 rendered features, colour changes/reset, opacity/colour-only controls, visibility and complete removal of sources/layers (`runtime/previews_check/pmtiles-controls.json`); its screenshot was also inspected. The two added mutants are `cog_follows_redirects` and `cog_accepts_browser_url`. Fixtures cover API/static search, POST pagination, collection identity, 3xx/private/HTTP refusal, authentication, preview order/fallback, generated COG endpoint rendering, parallel native renders, concurrency/deadlines/size/LRU/session expiry, WMTS/TileJSON, vector kinds and relative styles.

## Open problems

* One unseeded full-suite run failed the existing `test_hybrid_search_finds_a_card_that_shares_no_word_with_the_query`, whose toy embedder uses Python's randomized `hash()`. Earlier unseeded runs passed. The final reproducible run uses `PYTHONHASHSEED=0`; ranking code and constants were not changed.

* The supplied older OpenTopography and Maxar cards can point at HTML or catalog roots. Safe bounded recovery did not locate the requested collections in these probes. New harvests preserve collection document URLs and roots; the live index was not rebuilt or edited.
* Bounded static traversal can miss scenes beyond its page/item/time budget. CBERS had no match within those limits.
* The final DEA query timed out; FedEO returned HTTP 503.
* Only Web Mercator vector tiles and WMTS matrices with numeric zoom identifiers are supported. OGC tilesets without source-layer metadata are refused with a reason.
* A COG passing the header/range probe can still fail deeper during rendering, for example due to unsupported georeferencing, excessive block size, or a later network failure.
* Native execution cancellation and unavailable live samples are described above.

## Files

New: `yfinder/stac.py`, `yfinder/cog.py`, `yfinder/vector_tiles.py`, `scripts/previews_check.py`, `tests/test_catalog_previews.py`, `tests/fixtures/preview_item.json`, `static/vendor/pmtiles.js`, `static/vendor/pmtiles.LICENSE`, `docs/previews-plan.md`, and this report.

Modified: `requirements.txt`, `yfinder/sources.py`, `yfinder/services.py`, `yfinder/harvest.py`, `yfinder/harvest_sources.py`, `yfinder/agent.py`, `yfinder/previews.py`, `yfinder/app.py`, `static/app.js`, `static/index.html`, `tests/conftest.py`, and `scripts/mutation_check.py`.

Implementation references: [Rasterio Python openers](https://rasterio.readthedocs.io/en/stable/api/rasterio.html), [PMTiles MapLibre integration](https://docs.protomaps.com/pmtiles/maplibre), [GeoLibre URL parameters](https://github.com/opengeos/GeoLibre/blob/main/docs/user-guide/embedding.md#url-parameters). PMTiles 4.3.0 is vendored locally with its license; the app does not load it from a CDN.
