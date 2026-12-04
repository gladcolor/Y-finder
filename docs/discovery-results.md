# Source discovery and learning

Implementation and local validation, 2026-12-04. Work is restricted to the `discover` worktree. No commit, push, deployment, key-file access, sign-in or language-model call was performed.

## Files

New production modules:

- `yfinder/portal_sources.py`: Socrata, CKAN, CSW (ISO and Dublin Core), and OGC API Records metadata normalization and bounded pagination.
- `yfinder/portal_discovery.py`: maintained registry adapters, persisted portal decisions, sampling and quality gates.
- `yfinder/found.py`: accepted-dataset learning, positive public-link checks, privacy allowlist and bounded atomic storage.
- `yfinder/catalog_news.py`: SQLite inventory diffs, portal transitions and rolling day/week news.

Integration changes: `yfinder/harvest.py`, `yfinder/harvest_sources.py`, `yfinder/agent.py`, `yfinder/app.py`, `scripts/harvest.py`, `static/app.js`, `static/index.html`, `deploy/yfinder-harvest.service`.

Checks: `scripts/discovery_check.py`, `tests/test_discovery.py`, the saved fixtures under `tests/fixtures/discovery/`, `tests/conftest.py`, and `scripts/mutation_check.py`. The implementation plan is in `docs/superpowers/plans/2026-12-04-discovery.md`.

The fixtures are small representative saved wire-format examples. Live registry responses, actual portal decisions and harvested card metadata are separately recorded under the git-ignored runtime path below.

## Behavior and limits

Portal decisions are in `RUNTIME_DIR/harvest/portals.json`, including family, endpoint, originating registry, counts, reason, discovery time and last check. Each ordinary Saturday run probes up to 80 portals, oldest checked first and interleaved across families. New candidates beyond that batch remain queued. Up to 10,000 portals are retained.

A sample scans at most 20 metadata records. Approval requires a safe HTTPS endpoint, at least three distinct usable geospatial records, at least 60% geospatial records in the sample, and these fractions among usable geospatial records: 50% with extent, 50% with a spatial format or drawable service, 50% with a stated license, and 20% updated within two years. Unknown metadata stays unknown. Unreachable portals remain candidates for retry. Valid samples that fail the bar are rejected with the failed gates. HTTP endpoints are not approved because `sources.safe_url` requires HTTPS.

Metadata-only connectors use the existing safe transport, redirect validation, response-byte limits, retry/backoff and request spacing. Normal operation scans at most 1,000 records per approved portal per run. Failed or capped family refreshes merge old cards rather than deleting them. Records pagination cannot escape the named collection and pagination cycles stop the connector. Only supported HTTPS drawable endpoints enter `services`; a Records API's own metadata GeoJSON is excluded.

Accepted live-search and web datasets are learned only after a positive public HTTP response. Catalog cards and unverified/dead links are excluded. Only title, provider, URL, validated services, declared extent and years are copied, along with fixed catalog bookkeeping fields. Questions, factors, session data, explanations and user identifiers are never copied. Queries are limited to public dataset identifier parameters; arbitrary search queries and token-bearing URLs are excluded. `found.jsonl` uses a thread lock, a cross-process advisory lock, atomic replacement, URL deduplication, a 10,000-card cap and a 20 MiB cap. It is an ordinary input to the nightly index rebuild.

Saturday discovery and Sunday approved-family harvesting are under the harvest lock. Found cards are included nightly. The existing first-of-month full group also includes discovery and all new families. No embedding was performed during local checks.

News uses ID differences between settled files, with an initial baseline of pre-existing cards. It preserves rolling events across multiple runs, counts additions/removals per family and portal decisions with reasons, and expires them after a week. `GET /api/catalog/news` recomputes rolling windows on read, so stale news disappears even without a new run. The Catalog tab shows one short line only when there are changes.

## Live results

Command, using the task's Python executable:

```powershell
$env:YFINDER_RUNTIME_DIR = Join-Path (Get-Location) 'runtime/discovery-verified'
& '../codex_harvest/venv/Scripts/python.exe' scripts/discovery_check.py --seconds 240 --probes 80
```

Discovery completed in 150.52 seconds, below its 240-second budget. The CSW harvest completed in 12.17 seconds. This exercise imposed a stricter 100-record cap per portal and 2,000-card cap per family, far below 50,000 cards overall. Each family had a 60-second budget. The runner never embeds or invokes a model.

| Registry tried | Result | Newly registered portals |
|---|---|---:|
| [Socrata domains](https://api.us.socrata.com/api/catalog/v1/domains) | HTTP 404, recorded as unavailable | 0 |
| [Socrata catalog fallback](https://api.us.socrata.com/api/catalog/v1) | Scanned 10,000 metadata entries and derived 126 domains | 126 |
| [CKAN Ecosystem Insights](https://raw.githubusercontent.com/dathere/pose-ckanext-metadata/main/dashboard-data/dashboard.json) | 1,319 active portal URLs after deduplication/filtering | 1,319 |
| [Datashades portal API](https://datashades.info/api/portal/list) | 937 distinct portal URLs; 524 overlapped the CKAN inventory | 413 |
| [QGIS MetaSearch connections](https://github.com/qgis/QGIS/blob/master/python/plugins/MetaSearch/resources/connections-default.xml) | 17 national/international CSW catalogs and one Records collection | 18 |
| [OGC Records implementation inventory](https://github.com/opengeospatial/ogcapi-records/blob/master/implementations.md) | Six named Records collections | 6 |
| **Total** | **1,882 registered portals** | **1,882** |

80 portals were checked: 28 Socrata, 28 CKAN, 17 CSW and 7 Records. 59 yielded samples that were normalized and scored. Nine failed the safe URL requirement before probing; 12 API probes failed and remained candidates. Final registry status: **2 approved, 65 rejected, 1,815 candidates**. The candidate count includes 1,802 unprobed portals, 12 failed probes, and one insufficiently sized sample.

Approved portals:

| Portal | Sample | Extents | Spatial format/services | Licensed | Updated within two years |
|---|---:|---:|---:|---:|---:|
| [Sweden National CSW](https://www.geodata.se/geodataportalen/srv/eng/csw-inspire) | 19 usable / 20 | 19 | 19 | 19 | 7 |
| [Canada Federal Geospatial Platform](https://maps.canada.ca/geonetwork/srv/csw) | 20 usable / 20 | 20 | 20 | 20 | 20 |

Rejection reasons, grouping combined failed gates exactly as recorded:

| Reason | Portals |
|---|---:|
| Fewer than three distinct usable geospatial records | 28 |
| Unsafe or non-HTTPS portal URL | 9 |
| Spatial format/service fraction alone below 50% | 7 |
| Geospatial, extent, license and recency fractions all below their gates | 4 |
| Extent fraction alone below 50% | 3 |
| Geospatial and extent fractions below their gates | 3 |
| Spatial format/service and recency fractions below their gates | 2 |
| Geospatial, extent and recency fractions below their gates | 2 |
| Geospatial, extent and license fractions below their gates | 2 |
| Geospatial fraction alone below 60% | 1 |
| License and recency fractions below their gates | 1 |
| Spatial format/service and license fractions below their gates | 1 |
| Recency fraction alone below 20% | 1 |
| Extent, license and recency fractions below their gates | 1 |

Harvested cards:

| Family | Cards retained |
|---|---:|
| Socrata | 0 |
| CKAN | 0 |
| CSW | **198** |
| Records | 0 |

CSW scanned 200 records, retained 198, and skipped two ineligible records. Both approved portals reached the deliberate 100-record test cap, so the family is marked incomplete and uses the preserving merge. Other families had no approved portals in this batch; they made no portal harvest requests. There were no learned user cards in this isolated live exercise.

The 198 cards were rebuilt into an isolated SQLite index and a stored card was retrieved successfully. 169 cards expose supported drawable services. Their service entries include 138 WMS, 78 ArcGIS feature, 21 ArcGIS image, 16 WFS and 3 files; a card can have several entries. These are metadata eligibility counts, not verified render successes.

Full per-portal scores, rejection reasons and failed-probe errors: `runtime/discovery-verified/harvest/portals.json` and `discovery-check.json`. Harvested cards: `csw.jsonl`. News: `whats_new.json`, which reports 198 new cards and 1,882 newly found portals for this isolated run. These runtime artifacts are git-ignored. Earlier exploratory runs are separate and were not combined with these final counts.

## Validation

- Full clean suite: **432 passed** (the original 408 plus 24 discovery tests). One existing pyshp file-header warning remains in `test_nonspatial.py`.
- Fixture tests cover all five registry adapters plus the Socrata fallback path through integration, all four connector wire formats and page limits, safe URLs, quality gates and duplicate samples, ISO record identity, capped refresh preservation, pagination cycles/collection containment, learned-card privacy/deduplication/threading/cap/link checks/recommendation hook, news counters/expiry/baseline/endpoint/portal transitions, and the new schedule days.
- Chromium compiled the complete application JavaScript and exercised the actual news-rendering function: additions show the expected line, empty news hides it, and an endpoint error hides it.
- `scripts/mutation_check.py` completed with exit code 0: **all 36 mutants killed**, including `found_keeps_question`. Its clean run passed 431 tests; the subsequently added saved-fixture Socrata fallback test passed in the final 432-test clean suite. Production code did not change after the mutation run started.
- Changed source files and fixtures have LF line endings. `git diff --check` is part of the final verification.

## Operational limits

- Socrata's documented domain inventory endpoint currently returns 404. Discovery falls back to a bounded 10,000-record catalog scan, deriving domains from returned metadata. This is explicitly reported as a partial domain inventory.
- Portal approval deliberately requires published metadata evidence. A useful portal can be rejected when the sampled metadata lacks extents, licenses, usable distribution links or recent updates.
- The per-portal cap bounds work and preserves old cards; it does not claim an exhaustive mirror or authoritative deletions when the family is incomplete.
- Public services can be stale or unavailable when later drawn. Metadata eligibility is not a successful map-render test.
- Only metadata was exercised live. Unit tests cover the recommendation hook without calling a model; the complete live conversational flow was not run.
