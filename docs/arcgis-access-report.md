# ArcGIS access repair

Implemented in the `arcgis-access` working tree. No commit, push or deployment. The external local harvest and `runtime/live` were not modified. The access overlay, audit metadata, measurement outputs and scratch index are under this working tree's `runtime/arcgis_audit/`. UI smoke screenshots are under `runtime/basemaps/`.

## Behavior and files

- `yfinder/arcgis_access.py`: `labels` reads explicit access keywords from AGOL items and Hub `properties`. `Requires Subscription` maps to `request`; `Requires Credits` maps to `paid`, with premium taking precedence. Both retain `access_evidence` and explain organizational account requirements. Ordinary items keep their prior labels. `Overlay` matches item IDs, Hub layer IDs, service URLs, and numbered children of restricted service roots. `refresh` publishes complete snapshots atomically.
- `yfinder/harvest.py`, `normalize`: applies the shared labels to newly harvested AGOL and Hub cards.
- `yfinder/catalog_index.py`, `build_index`: loads `arcgis_access.json` beside input harvest files and applies corrections before writing payloads and access filter columns. An explicit `access_overlay` path supports read-only external inputs and scratch builds. The overlay extension is JSON, so card, vector and news JSONL readers do not ingest it as a dataset.
- `scripts/harvest.py`, `main`: `--daily` bootstraps a missing overlay and refreshes it after seven days, before rebuilding the index. `--refresh-arcgis-access` forces a refresh; combine it with `--build-index` to publish the repaired index. No re-harvest of all cards is required.
- `yfinder/services.py`, `available`: restricted ArcGIS cards expose no anonymous drawing services. `choose` and `catalog.drawable_service` inherit this guard.
- `yfinder/catalog.py`, `card`: retains access evidence and check dates, suppresses Map, and includes an account explanation in `map_note`.
- `yfinder/previews.py`, `build` and `_arcgis`: stops restricted previews before drawing or downloading. A web item page fetched during preview is checked for access keywords before following its service URL.
- `tests/test_arcgis_access.py`, five real metadata fixtures and their source note: 22 offline regression cases. `tests/conftest.py` and `scripts/mutation_check.py` register `agol_public_means_open`, which removes keywords only at normalization.

## Live evidence

Fetched on 2026-12-05 UTC, 2026-12-04 in New York. Requests were anonymous, with a clear Y-finder user agent. No sign-in, model calls or API key setup.

Exact observed spellings:

- `Requires Subscription`: [Terrain - Slope Map](https://www.arcgis.com/sharing/rest/content/items/a1ba14d09df14f42ad6ca3c4bcebf3b4?f=json) and [USA NAIP Imagery: Natural Color](https://www.arcgis.com/sharing/rest/content/items/3f8d2d3828f24c00ae279db4af26d566?f=json).
- `Requires Credits`: [2021 USA Tapestry Segmentation](https://www.arcgis.com/sharing/rest/content/items/7cd2f596f0df45ffb55511ab308ee17b?f=json).
- A malformed individual keyword `u'Requires Credits'` occurs in [2013 USA Alcoholic Beverages Spending](https://www.arcgis.com/sharing/rest/content/items/b417519a9c7742ad925e64d21a16fa5c?f=json). Classification accepts this observed serialization without treating arbitrary text containing "premium" as a restriction.
- [World Imagery](https://www.arcgis.com/sharing/rest/content/items/10df2279f9684e4a9f6a7f08febac2a9?f=json) has neither marker and keeps its existing label.

[Esri's content explanation](https://doc.esri.com/en/arcgis-enterprise/latest/administer/configure-living-atlas-content.html) establishes that subscriber services require organizational access and premium services also consume credits. Public item sharing does not establish anonymous data access.

Portal discovery resolved Living Atlas to LAW Search group `47dd57c9a59d458c86d3d6b978560088`. The scoped search used public access, `contentstatus:public_authoritative OR group:<id>`, and the harvest's four types: Feature Service, Map Service, Image Service, Vector Tile Service.

| Search scope | Subscription matches | Credits matches |
|---|---:|---:|
| AGOL authoritative or Living Atlas, four service types | 1,182 | 0 |
| All public owners, same service types, for Hub service matching | 3,069 | 338 |
| All public item types, diagnostic sample counts only | 4,035 | 1,065 |

Counts came from anonymous [ArcGIS search](https://www.arcgis.com/sharing/rest/search?f=json&q=access%3Apublic%20AND%20typekeywords%3A%22Requires%20Subscription%22&num=1). Scope queries and full responses are retained in `runtime/arcgis_audit/`. The completed overlay contains **3,407 unique items: 3,069 request and 338 paid**. Its complete collection used **37 requests**, including group discovery. Diagnostic metadata probes were additional modest requests.

## Hub findings

Hub's [dataset API](https://hub.arcgis.com/api/search/v1/collections/dataset/items?limit=1&filter=access%20%3D%20%27public%27) places `typeKeywords` inside `properties`.

Two live checks confirmed that keywords alone are insufficient for old Hub aliases:

- [Hub Terrain: Slope Map](https://hub.arcgis.com/api/search/v1/collections/dataset/items/68e3a93be2db4d9a96ea07b44de2e75a) lacks the subscription marker but points to `https://elevation.arcgis.com/arcgis/rest/services/WorldElevation/Terrain/ImageServer`, a restricted Esri service represented in the overlay.
- [Hub USA_Landcover_GAP](https://hub.arcgis.com/api/search/v1/collections/dataset/items/b6de8791c42e4f0ca0a66f33fce73a97) likewise omits the marker but points to `https://landscape3.arcgis.com/arcgis/rest/services/USA_Landcover_GAP/ImageServer`.

The overlay repairs both through shared service URLs. In all, **208 local Hub cards** match subscriber evidence. **No local Hub card matched premium evidence** in this snapshot. This is a local measurement, not a claim that premium services never appear in Hub.

## Local measurement

Read-only input: `F:/OneDrive_Emory/OneDrive - Emory/Research_doc/Y-finder/runtime/harvest/*.jsonl`.

Output: `runtime/arcgis_audit/catalog_index.sqlite`. Fresh index: **602,191 cards**. ArcGIS input: **56,891 AGOL + 268,238 Hub = 325,129 cards**. The fresh total includes 12 Found on the web cards, explaining its difference from the older 602,179-card reconnaissance snapshot.

| Source | Open to Request | Open to Paid |
|---|---:|---:|
| ArcGIS Online | 1,115 | 0 |
| ArcGIS Hub | 208 | 0 |
| Other sources | 0 | 0 |
| Total | 1,323 | 0 |

All 1,323 changes were read back from SQLite and verified against expected classes. SQL access filter columns and payloads agree. `measurement.json` contains the full source counts and verification counts. Inputs were never rewritten; only the scratch target and its temporary build file were written.

Fifteen examples:

| ID | Title | Old | New |
|---|---|---|---|
| `agol:7785e79005554a22b454e934d1f04ed2` | Découpage administratif de la France métropolitaine 2019 | open | request |
| `agol:69e444524c114607a2552fd4250f417a` | US Vessel Traffic 2020 October | open | request |
| `agol:19227d6c57d2416c8ad8b14ab259fd98` | US Vessel Traffic 2020 September | open | request |
| `agol:912d8a9d915c4c72b0288cf38df0418f` | US Vessel Traffic 2020 July | open | request |
| `agol:da1a3383cf2847ea9209105b713e0036` | US Vessel Traffic 2020 December | open | request |
| `hub:b6de8791c42e4f0ca0a66f33fce73a97` | USA_Landcover_GAP | open | request |
| `hub:68e3a93be2db4d9a96ea07b44de2e75a` | Terrain: Slope Map | open | request |
| `hub:cbb6232bfdb24e6380a7fdba224d7494` | World Distance to Surface Water | open | request |
| `hub:ba0c1231ecd44130b94ac0cc4f593787` | World_Local_Relief | open | request |
| `hub:b10771c0d48f4310861938824f683683` | Belize Exclusive Economic Zone Boundaries_Sovereign Country | open | request |
| `hub:df073cae509d40d1a4897ad47b18c5f1` | Belize Exclusive Economic Zone Boundaries_Boundaries | open | request |
| `hub:324fbedcba0f4d73b45fd7593c038d25` | Terrain | open | request |
| `hub:7cb760d3e77243d8bcd727c475087078` | Terrain | open | request |
| `hub:e0117759c6e44b10b6059b41b76e510d` | Seafloor Bathymetry (meters) - Slope | open | request |
| `hub:8108b19972274fcc80ae08b637f3e1ca` | Seafloor Bathymetry (meters) - Transparent | open | request |

## Refresh and failure behavior

The seven-day schedule fits the nightly upkeep plan while avoiding a full catalog re-harvest. The first nightly run bootstraps the overlay. Missing or week-old overlays are fetched; a failed refresh is retried on subsequent nights. The search covers the four service types across all public owners because Hub accepts all owners. AGOL's smaller scope is recorded in the snapshot.

There is one request at a time, a 0.35-second pause between requests, a 30-second request timeout, and a default cap of 100 requests. Searches are paged at 100 items and split by modification date if the 10,000-result search ceiling is reached. API errors, changing totals, short pagination, loops, missing evidence and request-cap exhaustion prevent replacement. Completed JSON is written to a temporary file and atomically replaced. On failure the last overlay remains byte-for-byte intact; nightly indexing can still use it, and the CLI reports an incomplete access refresh.

Normal builds automatically load an overlay beside their input files. For this audit, `build_index(paths, scratch_target, access_overlay=scratch_overlay)` avoids writing to the external source folder. A freshly harvested paid label is never downgraded by an older subscriber overlay.

## Map behavior and protected agent file

Subscriber and premium cards no longer advertise Map through `catalog.card` or `drawable_service`. The shared service guard returns no service; `previews.build` shows the organizational-account explanation and makes no draw request. Fetched ArcGIS web item metadata is also checked before drawing.

`yfinder/agent.py` was intentionally not edited. Its current `mappable` function calls `catalog.drawable_service` for harvested cards, so `h_map_catalog_layer` already rejects the repaired cards; the offline test exercises that handler. Its existing direct-call error is generic. The follow-up change for its owner is to import `blocked_reason`, check it immediately after resolving `it` and before `mappable`, and raise `ToolError(blocked_reason(it))`. The same check belongs at the start of `_map_public_service` and `mappable` for a consistent account-specific message and to cover any future legacy singular `service` or GeoLibre bypass. Current repaired AGOL/Hub cards use `services`/`service_url` and are blocked by the shared guard.

## Validation

- Full `python -m pytest -q`: **609 passed**, four existing third-party warnings (rio-tiler matrix operator deprecation and a shapefile fixture header warning).
- New offline tests: **22 passed**. Red phase reproduced Open instead of Request/Paid before implementation.
- Direct new-mutant check: **caught**, subscriber case returned Open instead of Request.
- Full `python scripts/mutation_check.py`: **47/47 mutants caught**, no survivors, exit code 0. Its clean baseline also passed all 609 tests. Log: `runtime/arcgis_audit/mutation.log`.
- `python scripts/ui_smoke.py`: **PASS**, no script errors. Log: `runtime/arcgis_audit/ui_smoke.log`.
- `git diff --check`: passed. Changed source and fixture files use LF.

## Remaining limits

The generated overlay is deliberately in the scratch working tree, not the external read-only harvest folder. It has not been installed into the live runtime. Production upkeep will generate its own overlay with the new refresh option or its next daily run. The protected agent file's more specific direct-call message remains for its concurrent editor as described above. The repair uses explicit metadata and exact service identity; it does not claim to detect every licensing condition, authenticate services, or establish institutional entitlement.
