# Source discovery, round 2

Verified on 2026-12-04 in the `discover` worktree. No commit, push, deployment, key-file access, sign-in, terms acceptance, embedding or language-model call was performed. Protected files and ranking constants were not edited.

## Changes

- `recommend_data` returns without waiting for public-link checks or disk writes. Four bounded background workers call the existing checker once, record positive 2xx evidence, and pass only those picks to Found storage. Redirects, blocked responses and timeouts cannot become learned cards. The existing allowlist, URL restrictions, catalog exclusion, storage locks and caps remain. A blocked fake check proves the recommendation returns before the check is released.
- CKAN uses a spatial `package_search` filter covering SHP, GeoJSON, KML/KMZ, GPKG, GeoTIFF/COG, WMS/WFS/WMTS, ArcGIS REST, spatial extras, and CSV with a declared latitude/longitude pair. The same response supplies the filtered portal count. Normalization still rejects records without spatial evidence.
- Socrata enumerates map assets and datasets, selects declared geometry/location schemas, and caches the selected inventory for one day. Its Discovery API has no geometry-column filter: local schema selection is explicit, rather than treating keyword hits or all tables as spatial. Discovery scans at most 10,000 assets per portal; a capped count is a lower bound. A partial count below 20 remains a candidate. Sample extents use bounded, cached `$select=extent(column) as extent` queries, including `Location::point` and declared parent datasets for maps. Failed aggregate queries leave extent unknown. [SODA extent documentation](https://dev.socrata.com/docs/functions/extent).
- CSW retains `numberOfRecordsMatched`; Records retains `numberMatched` when supplied. Known counts must establish at least 20 spatial records. Approval still requires three distinct usable records, 60% usable spatial records, and extent/format-or-service/license/recency gates of 50%/50%/50%/20%. WMS protocol declarations count as spatial-format evidence; generic labels such as “WMS” or “Visningstjänst (WMS)” do not become layer identifiers.
- Saturdays allow 300 probes and 2,700 seconds, using four concurrent probes through the existing safe, rate-limited transport. Oldest weekly cohorts rotate across families; national/regional labels and known spatial counts have priority within a cohort. Untested portals precede already covered families.
- Each harvest run scans at most 1,000 records per portal and 12,500 per family. Persisted page cursors and fair portal rotation advance later runs. Socrata harvests raw catalog offsets beyond the bounded discovery inventory and rejects nonspatial rows during normalization. Cursors commit after output settles; interrupted pages replay safely. Complete continuation sweeps retain earlier pages. CSW stops at its reported total even if its final `nextRecord` is nonzero.
- Explicit test/removal placeholders and catalog HTML pages masquerading as files are excluded. Recent, definitive 404/410 service evidence suppresses those exact URLs for seven days; blocked or timed-out responses are not negative proof.

## Before and after

| Measurement | Distinct portals checked | Approved | Rejected | Checked candidates | Approval among decided portals |
|---|---:|---:|---:|---:|---:|
| First round | 80 | 2 | 65 | 13 | 2/67 = 3.0% |
| Final audited round 2 | 300 | 25 | 210 | 65 | 25/235 = 10.6% |

The batches differ, so this is not a controlled rate comparison. The full current registry has 1,882 portals: 25 approved, 210 rejected and 1,647 candidates, including 1,582 unprobed entries.

| Family | Distinct checked | Approved | Rejected | Candidates / retry |
|---|---|---|---|---|
| socrata | 126 | 19 | 106 | 1 |
| ckan | 150 | 3 | 89 | 58 |
| csw | 17 | 3 | 11 | 3 |
| records | 7 | 0 | 4 | 3 |
| Total | 300 | 25 | 210 | 65 |

Discovery was resumed while fixes were made. The three measured stages took 711.91 seconds (11.87 minutes), below the 45-minute budget. There were 324 persisted probe decisions covering 300 distinct portals; a few interrupted in-flight probes are not included in that count. Twenty-four repeats exposed the family-rotation bug, which was fixed before completing distinct coverage. Additional approval audits refreshed metadata without adding to distinct coverage; their timings and changes are saved separately. Earlier exploratory runs are excluded from these measurements.

The first two measured stages used these commands, with the configured Python executable and `YFINDER_RUNTIME_DIR=runtime/discovery-round2-measured`:

```powershell
& '../codex_harvest/venv/Scripts/python.exe' scripts/discovery_check.py --seconds 2700 --probes 300 --harvest-seconds 1800
# Interrupted after 191 persisted decisions to load the paging fix, then resumed:
& '../codex_harvest/venv/Scripts/python.exe' scripts/discovery_check.py --seconds 2264 --probes 109 --harvest-seconds 1800
```

The remaining 24 distinct checks, approval audits, normal-cap continuation passes and corrections are reproducible from the saved runtime helper scripts `runtime/finalize_discovery.py` and `runtime/apply_card_audit.py`, with per-stage JSON evidence. Those helpers are validation artifacts, not scheduled production jobs.

## Harvested cards

| Family | First pass | After continuation passes and audit | With services |
|---|---|---|---|
| socrata | 4562 | 4800 | 2779 |
| ckan | 2040 | 4038 | 1619 |
| csw | 1450 | 4440 | 1412 |
| records | 0 | 0 | 0 |
| Total | 8052 | 13278 | 5810 |

There are **13,278 cards**, comfortably below 50,000, and **5,810 cards with `services`**. These are supported drawable metadata entries, not verified successful map renders. The first normal-cap pass retained 8,052 cards. A second pass advanced existing cursors; a later CSW pass harvested newly approved Norway and advanced Canada again. The final totals include deduplication and audit cleanup. No source limit was raised for these passes.

## Ten approved portals

Titles below are from the final refreshed approval samples, after junk exclusion.

| Approved portal | Family | Portal spatial count | Three sample titles |
|---|---|---|---|
| [Cycling Data Exchange (AU)](https://national-cycling-data-exchange.ncdap.org) | ckan | 40 | Bicycle routes - Melbourne; Traffic Signal Sites - Western Australia; OSM data: buildings, land use, points of interest, roads, transport facilities (all-in-one) |
| [Australia (CKAN)](https://data.gov.au/data) | ckan | 23831 | IMOS - Ships of Opportunity - Air-Sea Flux (ASF) Sub-Facility - Meteorological and SST Observations; Corrosion Environment Areas; Vegetation Cover 1988 (LGATE-402) |
| [Canada (CKAN)](https://open.canada.ca/data) | ckan | 18336 | Principal Mineral Areas, Producing Mines, and Oil and Gas Fields (900A); Cadastral Information for Orford Bay 4; Land Surface Evapotranspiration for Canada's Landmass |
| [Canada (CSW)](https://maps.canada.ca/geonetwork/srv/csw) | csw | 7747 | Souris Valley Structure Structure de Souris Valley; Elk Point Structure Structure d'Elk Point; Canadas Managed Forests 2017 Forêts aménagées du Canada 2017 |
| [Sweden (CSW)](https://www.geodata.se/geodataportalen/srv/eng/csw-inspire) | csw | 454 | SE.OF Oceanografiska observationer - Salthalt: Visningstjänst; SE.OF Oceanografiska observationer - Vågriktning, medelvärde: Visningstjänst; SE.OF Oceanografisk prognosmodell, NEMO-Nordic-NSBS01 - Historiska analysdata: Visningstjänst |
| [Bloomington](https://data.bloomington.in.gov) | socrata | 87 | Bloomington 2-Mile Fringe; Solar Facilities; Tax Increment Finance District |
| [Edmonton](https://data.edmonton.ca) | socrata | 593 | General Building Permits; Waste/Recycling Depot List (27pm-x74q); Park Envelopes |
| [Los Angeles](https://data.lacity.org) | socrata | 161 | Museums; Housing & Community Investment Service Locations; Immigration Workshops |
| [Nova Scotia](https://data.novascotia.ca) | socrata | 264 | Village Boundaries; Strengthening Fathers Program; Victim Services Offices |
| [Baton Rouge](https://data.brla.gov) | socrata | 399 | Gas Utility District; Census Block Group; Drainage_District |

The corresponding sample evidence makes the approval bar inspectable:

| Portal | Sampled | Usable spatial | Extent | Spatial format/service | License | Recent |
|---|---|---|---|---|---|---|
| Cycling Data Exchange (AU) | 20 | 20 | 20 | 20 | 20 | 20 |
| Australia (CKAN) | 20 | 19 | 12 | 19 | 17 | 19 |
| Canada (CKAN) | 20 | 20 | 20 | 14 | 20 | 10 |
| Canada (CSW) | 20 | 20 | 20 | 20 | 20 | 20 |
| Sweden (CSW) | 20 | 19 | 19 | 19 | 19 | 7 |
| Bloomington | 20 | 20 | 19 | 20 | 20 | 9 |
| Edmonton | 20 | 20 | 13 | 20 | 16 | 7 |
| Los Angeles | 20 | 20 | 15 | 20 | 17 | 6 |
| Nova Scotia | 20 | 20 | 12 | 20 | 20 | 9 |
| Baton Rouge | 20 | 20 | 16 | 20 | 20 | 14 |

Norway also passed the refreshed CSW sample: 19 usable of 20, 18 extents, 14 spatial formats/services, 19 licensed, 11 recent; the portal reported 3,028 matched records. Its first capped harvest is included above.

## Five rejected portals

| Rejected portal | Family | Reason |
|---|---|---|
| [Parker](https://parkeronline.data.socrata.com) | socrata | Portal has fewer than 20 geospatial records |
| [Oakland](https://data.oaklandca.gov) | socrata | extent below 50% |
| [Queensland](https://www.data.qld.gov.au) | ckan | extent below 50% |
| [Finland HTTP endpoint](http://www.paikkatietohakemisto.fi/geonetwork/srv/fi/csw) | csw | Unsafe portal host |
| [CubeWerx Records](https://test.cubewerx.com/cubewerx/cubeserv/default/ogcapi/catalogues/collections/cwtepcat2) | records | licensed below 50%; recent below 20% |

An unreachable portal stays a candidate. A rejection means its sampled metadata failed the stated evidence bar; it does not establish that the portal contains no useful geographic data.

## Inspection of 20 harvested cards

The sample was selected deterministically with seed `20261204`, interleaving shuffled CKAN, Socrata and CSW cards. I reviewed titles, descriptions, extents/geometry evidence, service metadata and actual public-link responses. All 20 dataset links returned HTTP 200. No plainly non-geographic table or placeholder remained in this sample. “Public Library - Holiday Closures” was retained because it has declared geometry and a working GeoJSON endpoint. Geological measurement tables were retained where the source published geographic extent; their asset contents were not downloaded.

| # | Family | Inspected title | Dataset HTTP | First service observation | Services after fixes |
|---|---|---|---|---|---|
| 1 | ckan | Fiber Asset Management Pty Ltd - Designated service areas - August 2020 | 200 | 404, removed | 0 |
| 2 | socrata | Riparian Management Zones Map | 200 | None advertised | 0 |
| 3 | csw | SE.OF Oceanografiska observationer - Vågperiod, medelvärde: Visningstjänst | 200 | 200; invalid layer labels removed | 0 |
| 4 | ckan | Speed zones - NSW | 200 | 200 HTML, removed | 0 |
| 5 | socrata | Public Library - Holiday Closures | 200 | 200 | 1 |
| 6 | csw | Rural Utilities Gas Franchise Areas Zones de franchise de gaz pour les services publics ruraux | 200 | 200 | 1 |
| 7 | ckan | Education_Primary_School_Priority_Enrolment_Areas_2018 | 200 | 200 | 3 |
| 8 | socrata | Crossing Inventory Data (Form 71) - Current | 200 | 200 | 1 |
| 9 | csw | Pacific Rim National Park Reserve: Total Ecosystem Forest Carbon Density Réserve de parc national de Pacific Rim : La densité totale de carbone des écosystèmes forestiers | 200 | None advertised | 0 |
| 10 | ckan | Regional Geochemical Surveys (RGS) | 200 | None advertised | 0 |
| 11 | socrata | Downtown DASH Stops | 200 | 200 | 1 |
| 12 | csw | Cow Lake, Alberta - Bathymetry (GIS data, line features) Cow Lake, Alberta - Bathymétrie (données SIG, caractéristiques linéaires) | 200 | None advertised | 0 |
| 13 | ckan | Off-street car parks with capacity and type | 200 | 200 | 3 |
| 14 | socrata | Senior Citizen Center | 200 | None advertised | 0 |
| 15 | csw | Costigan-Big Valley Isopach and Lithofacies (GIS data, polygon features) Isopach et lithofacies de la Costigan-Big Valley (données SIG, entités polygonales) | 200 | None advertised | 0 |
| 16 | ckan | Environmental Planning Instrument - Salinity | 200 | 200; invalid layer labels removed | 2 |
| 17 | socrata | Building Footprint | 200 | 200 | 1 |
| 18 | csw | Alberta Kimberlite Xenocryst Dataset Ensemble de données sur les xénocristaux de kimberlite de l'Alberta | 200 | None advertised | 0 |
| 19 | ckan | Federal Reserve Map (Managed Forest Code 31) | 200 | None advertised | 0 |
| 20 | socrata | All Public Facilities Available for Community Use | 200 | 200 | 1 |

Corrections from the broader title scan and the 20-card inspection:

- Removed `Test` and `test` from Montgomery County and `Physiographic Map of North and Central Eurasia (Sample record, please remove!)` from Australia. The normalizer now excludes these explicit placeholder/removal titles; legitimate water-quality testing data remains eligible.
- The Fiber Asset Management card's WMS, WFS and GeoJSON service URLs all returned 404. Removed all three services, retained its valid geographic dataset page and extent, and saved exact-URL negative evidence.
- “Speed zones - NSW” pointed to an HTML dataset page labelled GeoJSON. Removed that drawable entry and applied the same landing-page rule to other cards.
- Removed generic WMS/WFS display labels from layer IDs and made explicit query layer IDs take precedence. WMS format evidence remains available for approval, without claiming that an unresolved layer can be drawn.
- In total, corrected **1,867 service entries on 1,264 cards**. HTTP 200 capability documents and ArcGIS service HTML pages are not proof of successful rendering. Some WMS entries were removed despite a 200 capability response because their layer IDs were only display labels.
- Sweden had saved a cursor exactly at its published 454-record total because its server supplied a nonzero final `nextRecord`. The connector now stops at the total; the validation cursor was marked complete using that same published count. Raw earlier-run notes remain preserved.

## Verification

- Final clean suite: **463 passed**, with one pre-existing pyshp file-header warning. This includes the original 432 tests and 31 new cases. Three existing assertions were adapted for asynchronous completion or internally consistent CSW pagination; their privacy, dead-link and page-boundary safeguards remain covered.
- Final `scripts/mutation_check.py`: clean run passed and **all 36 mutants killed**, including `found_keeps_question` and `dead_links_trusted`.
- Saved fixtures cover the targeted CKAN response and SODA Polygon/MultiPolygon extents. `ckan_search_live.json` and `soda_extent_live.json` were captured from the actual filtered Cycling Data Exchange query and Edmonton aggregate query on 2026-12-04; the compact companion fixtures exercise deterministic boundaries.
- Regression cases cover nonblocking recommendation checks, positive-only reused link evidence, HTTP failures, legacy Location casts, parent-backed maps, partial/empty inventory counts, CSV coordinate declarations, family caps, fair continuation, page replay, offsets beyond 10,000, explicit junk, file landing pages, definitive/stale service health, layer labels, and CSW end cursors.
- `git diff --check` passed; changed source, tests, fixtures and documentation use LF. Protected files and ranking constants are unchanged.

## Evidence and open problems

The authoritative summary is `runtime/discovery-round2-measured/harvest/discovery-round2-results.json`; `discovery-check.json` reflects the audited final files. `portals.json` contains full decisions, counts and sample titles. Individual stage logs/counters, approval audits, first/second/extra harvest counts, card audits, removal manifests, service corrections and cursor repair evidence remain beside it. `*.progress.json` records the next harvest pages. The final mutation log is `runtime/mutation-round2-final-verified.log`.

- The public Socrata domain endpoint still returns 404. The maintained fallback derives domains from a bounded global 10,000-asset scan, so domain coverage remains partial. Discovery's per-portal schema inventory can also be partial; counts are labelled accordingly, while raw-offset harvesting can continue beyond that boundary.
- No Records portal passed the current metadata gates. Sixty-five checked portals remain candidates, mostly because of failed probes; one partial inventory could not establish the size threshold. These are not confirmed poor portals.
- Geographic metadata and a reachable endpoint do not guarantee that every asset or map layer works. Only the 20 sampled dataset pages and their first available services were checked live; three failing service URLs on one card were checked individually. Full rendering was not exercised. Generic layer names are withheld until a real identifier is available.
- Offset catalogs are mutable. URL/ID deduplication handles overlap, but a multi-run sweep is not a snapshot, and preserving earlier pages does not establish authoritative source deletions.
- Background Found learning is best effort and bounded to four workers. Dead-link flags update stored session picks after the response; an already-emitted recommendation event is not resent by this worker. This validation did not invoke the live model-driven conversational flow.
