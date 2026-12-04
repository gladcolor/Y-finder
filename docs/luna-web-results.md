# Luna web search results

Implementation and live comparison, 2026-12-04 (local date).

Conversation and writing use Terra. Web searches now default to Luna. Six live turns completed against the requested catalog with no top-level turn errors. No commit, push or deployment was made.

## Implementation

- `yfinder/models.py`: `current(family="terra")`, `refresh(..., family="terra")`, independent family caches, daily background lookups, test calls before switching, and `model.json` / `model_luna.json`. Terra fallback: `gpt-6.1-terra`; Luna fallback: `gpt-6-luna`. `YFINDER_MODEL` pins Terra and `YFINDER_SEARCH_MODEL` pins Luna. `YFINDER_MODEL_CHECK=0` disables automatic lookup for both. Existing Terra fallback/default environment aliases remain supported.
- `yfinder/websearch.py`: `provider`, `tool_specs`, `search`, `_luna_search`, `fetch`, `_read_page`, `capture_usage`, and `respond`. An unset provider selects `luna`; `openai` explicitly retains built-in search on the conversation model. `deepseek` retains its API and switches to Luna if its key is absent or it is paused after HTTP 402. The existing retry window is preserved.
- Luna searches use a single Responses request with the built-in web search tool and source inclusion. Results must match a URL returned in that response's search sources or URL citations, pass the shared DNS/IP safety guard, and use public HTTP(S). URLs are then cleaned and deduplicated; count and 60-word summary limits apply. Model-written unsourced URLs are dropped.
- Local page reading checks the public host before the initial request and every redirect, tries validated public IPs within its timeout budget while retaining the original Host header and verified TLS hostname, follows at most six hops with automatic redirects disabled, caps the response at 2 MiB, and applies a 25-second read budget with bounded request timeouts. Script/style text is removed; at most 8,000 readable characters are returned. Fetch errors give an actionable short message.
- `yfinder/agent.py`: `run_turn` chooses the current Terra unless explicitly passed a model (watches retain their Luna default), uses the existing function-tool handlers for Luna, records returned pages for verification, keeps tool labels, and emits citations from found links. Side usage is collected separately for each handler and retained even when result parsing fails.
- `yfinder/config.py`: `token_cost` prices token usage without premature rounding; `turn_cost` adds `side_cost_usd`. Luna tokens are charged at Luna rates, including cached tokens, and each built-in web search call adds $0.01. The same call fee is now counted for the explicit OpenAI provider. `usage.search_usage` records the model, tokens, actual search calls and side cost; the existing browser usage fields remain intact.
- Handbooks use the existing `websearch.respond` function-tool loop with Luna. `handbooks.py`, `explore.py` and refine already call `models.current()` for Terra, so those files needed no changes. `watch.py` retains its existing Luna default.
- `tests/test_luna_web.py` and updated `tests/test_websearch.py` cover routing, model families/pins/state, source provenance, safety, bounds, failures, handbook tool use, isolated usage and cost. `tests/conftest.py` and `scripts/mutation_check.py` add the two requested mutants.
- `requirements.txt` explicitly requires urllib3 2.x or newer for the pinned page transport.
- `scripts/compare_luna_web.py` reproduces the live comparison, uses `config.openai_key()` through app clients, and saves evidence after each turn. No credential contents are copied, printed or logged.

Published search fee: [OpenAI API pricing](https://developers.openai.com/api/docs/pricing), verified during this task: $10 per 1,000 calls plus search content tokens at the model rate. The citation is also in `config.py`.

## Verification

- Full `python -m pytest -q`: **553 passed**, four dependency warnings (rio-tiler matrix multiplication deprecation and the deliberately oversized DBF fixture).
- `python scripts/ui_smoke.py`: **PASS**, including desktop, wide and phone flows, cost line, restoration, map controls and no script errors.
- `python scripts/mutation_check.py`: **PASS, all 42 mutants caught** on the final code, including `luna_keeps_unsourced_urls` and `read_page_follows_private_redirect`; exit code 0. [Complete mutation evidence](luna-web-mutation-check.txt).
- The first nine new regression cases failed before implementation. Targeted family/search/cost tests then passed. A full run caught an accidental Windows character conversion in two unrelated title separators; those characters were restored and the full suite passed.
- Independent review identified a DNS check/connection gap in the shared URL-guard pattern. The new page transport now pins a validated public IP and keeps TLS hostname verification. Three regression cases cover pinning, rebinding and fallback to another validated address. The final reader successfully fetched URI, Georgia OASIS and Sentinel Asia; evidence is in [page checks](luna-web-page-checks.json).
- All three live Luna turn logs contain `usage.search_usage`, including Luna model IDs, cached/input/output tokens and per-call costs.
- `README.md`, `static/design.html`, `handoff.md`, `yfinder/refine.py`, `static/app.js`, and `static/app.css` were not edited.

## Live method

Exact requested questions, fresh sessions, `web=True`, normal agent tool selection, Terra `gpt-6.1-terra` in both arms and search model `gpt-6-luna` for Luna. Automatic family refresh confirmed those choices. The two providers ran in separate processes with the same live index and vector folder:

```text
YFINDER_CATALOG_INDEX=F:\OneDrive_Emory\OneDrive - Emory\Research_doc\Y-finder\runtime\live\catalog_index.sqlite
YFINDER_VECTOR_DIR=F:\OneDrive_Emory\OneDrive - Emory\Research_doc\Y-finder\runtime\live
```

Local runtime folders were separate. Background previews, browser enrichment, exploration and janitor were disabled for measurement; normal tool calls, link checks, catalog searches, semantic embeddings and page reads remained enabled. Model selection setup calls occur before turn timing/cost. Displayed costs are app list-price estimates for the turn, including web search fees; they do not include model discovery/setup or separate catalog embedding calls. These are not invoice totals. The six chat measurements preceded the final IP-pinning hardening; the three supplemental page reads above verify the final transport without further paid model calls. End-to-end timings may change with that transport. Shared external and catalog caches, provider latency, nondeterministic tool choice and one trial per question limit causal claims.

| Question | Provider | Cost USD | Seconds | Built-in search calls | Unique source URLs recorded | Picks |
|---|---|---:|---:|---:|---:|---:|
| New Haven trees | openai | $0.0192 | 42.36 | 0 | 0 | 2 |
| New Haven trees | luna | $0.0284 | 36.53 | 1 | 5 | 2 |
| Georgia heat ED visits | openai | $0.0521 | 75.83 | 2 | 44 | 2 |
| Georgia heat ED visits | luna | $0.0308 | 43.61 | 1 | 5 | 3 |
| Bangladesh 2022 floods | openai | $0.0298 | 32.84 | 1 | 19 | 2 |
| Bangladesh 2022 floods | luna | $0.0362 | 60.70 | 1 | 3 | 5 |
| Total | openai | $0.1011 | 151.03 | 3 | 63 | 6 |
| Total | luna | $0.0954 | 140.84 | 3 | 13 | 10 |

Luna cost **5.6% less overall** in this sample ($0.0954 versus $0.1011), with **6.7% less elapsed time**. That is a small aggregate difference, not a guaranteed saving. New Haven and Bangladesh cost more with Luna; Georgia cost less. The search fee floor was $0.03 for both arms. The three Luna search requests themselves cost $0.033963 including tokens and fees.

## Quality and limitations

- **New Haven:** both arms recommended the same Yale URI inventory and public ArcGIS layer, with partial coverage/date cautions. The old arm needed no web search, so it recorded zero web pages. Luna additionally found and read URI and the Vermont FEMC inventory pages; this added a search fee while taking less elapsed time. This is useful source validation, but not evidence of a cheaper equivalent search.
- **Georgia:** both arms identified OASIS and CDC, and both said heat-specific county coverage was unconfirmed. Luna read the official OASIS and CDC pages and recommended three routes; the old arm made two built-in searches and recommended two routes. The old answer explicitly distinguishes CDC regional syndromic rates from county data; Luna leaves coverage verification open. No confirmed Georgia county heat-ED extract was obtained in either arm. The old arm also encountered a Data.gov connector failure.
- **Bangladesh:** both found relevant UNOSAT/HDX dated flood-water datasets. Luna added two more dated catalog layers and supporting JRC/Sentinel-1 products, and found/read the Sentinel Asia event page. The old arm found a broader source list including the UNOSAT assessment PDF and July coverage. Luna therefore had narrower web-source breadth, especially for July, although it returned more useful catalog picks. Both hit the existing 50 MB preview cap on a 337 MB file; Luna retried that large preview and had one page-read error, taking longer.
- Luna is **not clearly worse overall on these three tasks**, but this is too small a sample to establish equal recall. It returns a deliberately bounded set of selected pages, whereas the old arm records the built-in search's broader source list. Page counts do not measure relevance. These turns did not systematically validate dataset contents or coverage beyond the app's existing fit checks and successful previews.
- If July/full-year recall matters, the focused fix is to ask Terra for a second, date-specific Luna query when the first results cover only one part of the requested time window. Avoid duplicate preview requests after an explicit size-cap error. If savings matter more, avoid redundant web search when the catalog already answers the question. These are follow-up proposals, not changes made in this task.

## Source and pick evidence

Complete per-turn usage, tool traces, source URLs, picks, answers and event streams are in [old provider evidence](luna-web-openai.json) and [Luna evidence](luna-web-luna.json). Exact questions and reproduction commands are in `scripts/compare_luna_web.py`.

### New Haven trees

**openai picks**

- [New Haven street tree inventory (Yale Urban Resources Initiative)](https://uri.yale.edu/maps/street-tree-inventory-map) (catalog)
- [New_Haven_Street_Trees_02](https://www.arcgis.com/home/item.html?id=ac8d16bb874c41118c0550f2daff87dd) (catalog)

<details>
<summary>openai web pages recorded (0)</summary>

No web search was used; the answer relied on catalog/live-connector results.

</details>

**luna picks**

- [New Haven street tree inventory (Yale Urban Resources Initiative)](https://uri.yale.edu/maps/street-tree-inventory-map) (catalog)
- [New_Haven_Street_Trees_02](https://www.arcgis.com/home/item.html?id=ac8d16bb874c41118c0550f2daff87dd) (catalog)

<details>
<summary>luna web pages recorded (5)</summary>

- https://doi.org/10.5281/zenodo.15609836
- https://services1.arcgis.com/7uJv7I3kgh2y7Pe0/arcgis/rest/services/New_Haven_Street_Trees_02/FeatureServer
- https://uri.yale.edu/maps/street-tree-inventory-map
- https://www.uvm.edu/femc/data/archive/project/new_haven_connecticut_street_tree_inventory/dataset
- https://www.uvm.edu/femc/data/archive/project/new_haven_connecticut_street_tree_inventory/dataset/new-haven-connecticut-street-tree-inventory-2

</details>

### Georgia heat ED visits

**openai picks**

- [CDC Heat and Health Tracker](https://ephtracking.cdc.gov/Applications/heatTracker/) (catalog)
- [Georgia OASIS Emergency Room Visit Statistics](https://oasis.state.ga.us/dtt/er) (web)

<details>
<summary>openai web pages recorded (44)</summary>

- https://apnews.com/article/7125ad9a5289625bd9ca312945996399
- https://apnews.com/article/77bd2c850ce9faf642cac38a96530af0
- https://apnews.com/article/953578b55defcf6445e7ebf0ef8b8281
- https://catalog.data.gov/dataset/syndromic-heat-related-illness-data-hri
- https://dch.georgia.gov/document/document/health-georgia-data-resources-and-information-available-department-public-health/download#page=7
- https://dhhs.ne.gov/Documents/SHIP-Resources-Inventory.pdf#page=72
- https://dph.georgia.gov/about-dph/health-data-and-statistics
- https://dph.georgia.gov/document/document/boh-meeting-presentation-3142023/download#page=32
- https://dph.georgia.gov/sites/dph.georgia.gov/files/OASIS%20in%2020%20minutes%202015%202.pdf#page=13
- https://e1.nmcdn.io/assets/aspenglob/wp-content/uploads/imported-files/2025/08/24s4_11_13_1000_Rathke_TWH-Approaches-to-Climate-Workforce.pdf#page=6
- https://en.wikipedia.org/wiki/2021_Western_North_America_heat_wave
- https://ephtracking.cdc.gov/Applications/heatTracker/
- https://ephtracking.cdc.gov/Applications/heatTracker/?lv=true
- https://gaspsdata.dbhdd.ga.gov/node/776
- https://georgiacivicdata.org/api/datasets
- https://georgiacivicdata.org/api/datasets/health/er_visits_by_cause
- https://nchh.org/resources-hc/temperature/
- https://oasis.state.ga.us/dtt/er
- https://oasis.state.ga.us/gis/TrendableMaps/agsERTrend.aspx
- https://oasis.state.ga.us/oasis/
- https://oasis.state.ga.us/oasis/webquery/qryMortality.aspx
- https://oasis.state.ga.us/oasisFiles/OASIS-overview-6.4b.pdf#page=16
- https://oasis.state.ga.us/oasisFiles/OASIS-overview-6.4b.pdf#page=17
- https://oasis.state.ga.us/oasisFiles/WhatIsOASIS5.2.pdf#page=1
- https://pmc.ncbi.nlm.nih.gov/articles/PMC13512812/
- https://pmc.ncbi.nlm.nih.gov/articles/PMC9345528/
- https://portugues.cdc.gov/environmental-health-tracking/php/data-research/heat-heat-related-illness.html
- https://services.arcgis.com/iFBq2AW9XO0jYYF7/ArcGIS/rest/services/ecc_heat_ED_rate_2024/FeatureServer
- https://stacks.cdc.gov/view/cdc/119973/cdc_119973_DS1.pdf#page=3
- https://time.com/6198630/extreme-heat-local-solutions/
- https://www.axios.com/local/austin/2024/08/26/austin-heat-illness-calls-climb
- https://www.axios.com/local/nw-arkansas/2024/08/29/heat-illnesses-rise-arkansas
- https://www.axios.com/local/san-antonio/2024/06/10/heat-illness-dashboard-san-antonio
- https://www.axios.com/local/san-antonio/2026/05/15/san-antonio-metro-health-tracking-heat-deaths
- https://www.cdc.gov/environmental-health-tracking/php/data-research/heat-heat-related-illness.html
- https://www.cdc.gov/environmental-health-tracking/php/data-research/tracking-heat-events.html
- https://www.cdc.gov/mmwr/volumes/75/wr/pdfs/mm7536a2-H.pdf#page=1
- https://www.cdc.gov/mmwr/volumes/75/wr/pdfs/mm7536a2-H.pdf#page=2
- https://www.cdc.gov/nssp/php/data-research/dashboards/index.html
- https://www.in.gov/health/files/clinicians-4-26-24.pdf#page=56
- https://www.oasis.state.ga.us/
- https://www.reddit.com/r/climate/comments/1u1dk98/woefully_unprepared_extreme_heat_will_double_us/
- https://www.reddit.com/r/preppers/comments/1upodba/cdc_online_tools/
- https://www.reddit.com/r/publichealth/comments/176d2x9

</details>

**luna picks**

- [Georgia OASIS emergency room visit mapping tool](https://oasis.state.ga.us/gis/TrendableMaps/agsERTrend.aspx) (web)
- [CDC Tracking heat-related illness data](https://www.cdc.gov/environmental-health-tracking/php/data-research/heat-heat-related-illness.html) (web)
- [CDC Heat and Health Tracker](https://ephtracking.cdc.gov/Applications/heatTracker/) (catalog)

<details>
<summary>luna web pages recorded (5)</summary>

- https://ephtracking.cdc.gov/Applications/heatTracker/?lv=true
- https://oasis.state.ga.us/gis/TrendableMaps/agsERTrend.aspx
- https://stacks.cdc.gov/view/cdc/119973/cdc_119973_DS1.pdf#page=3
- https://www.cdc.gov/environmental-health-tracking/php/communications-resources/tracking-data-dashboards.html
- https://www.cdc.gov/environmental-health-tracking/php/data-research/heat-heat-related-illness.html

</details>

### Bangladesh 2022 floods

**openai picks**

- [Satellite detected water extent over Sylhet, Mymensingh, Dhaka, and Chattogram Divisions, Bangladesh as of 19 June 2022.](https://data.humdata.org/dataset/water-extent-over-sylhet-mymensingh-dhaka-and-chattogram-divisions-bangladesh-as-of-19-jun) (catalog)
- [Satellite detected water extent and impact over Sylhet and Sunamganj Districts, Sylhet Division, Bangladesh as of 18 Jun](https://data.humdata.org/dataset/water-extent-and-impact-over-sylhet-and-sunamganj-districts-sylhet-division-bangladesh-as-) (catalog)

<details>
<summary>openai web pages recorded (19)</summary>

- https://bangladesh.un.org/sites/default/files/2022-06/situation_overview_2_flash_flood_draft_draft_22_june_2022.pdf#page=1
- https://doi.org/10.1109/jstars.2025.3647843
- https://doi.org/10.3390%2Fearth6030090
- https://en.wikipedia.org/wiki/2022_India%E2%80%93Bangladesh_floods
- https://github.com/Sh-Ifti/bangladesh-flood-mapping
- https://sentinel-asia.org/EO/2022/article20220618BD.html
- https://splbdgroup.com/atlas/
- https://unosat-geodrr.cern.ch/data/rest/services/SDC/LAO_SDC_Hazard/MapServer
- https://unosat-geodrr.cern.ch/data/rest/services/SDC/LAO_SDC_Hazard/MapServer/layers
- https://unosat-rm.cern.ch/FloodAI/apps/BGD/
- https://unosat-rm.cern.ch/FloodAI/apps/MMR/
- https://unosat.org/static/unosat_filesystem/3302/UNOSAT_A3_Natural_Landscape_FL20220525BGD_NE_Bangladesh_19Jun2022_V2.pdf#page=1
- https://unosat.org/static/unosat_filesystem/3318/UNOSAT_Assessment_Report_FL20220525BGD_Bangladesh_22072029.pdf#page=3
- https://unosat.org/static/unosat_filesystem/3318/UNOSAT_Assessment_Report_FL20220525BGD_Bangladesh_22072029.pdf#page=4
- https://unosat.org/static/unosat_filesystem/3318/UNOSAT_Assessment_Report_FL20220525BGD_Bangladesh_22072029.pdf#page=5
- https://unosat.org/static/unosat_filesystem/3318/UNOSAT_Assessment_Report_FL20220525BGD_Bangladesh_22072029.pdf#page=6
- https://web.adrc.asia/view_disaster_en.php?Key=2533&Lang=en
- https://www.researchgate.net/publication/399797051_Quantifying_flash_flood_inundation_and_assessing_damage_using_satellite_earth_observations_the_case_of_2022_flash_flood_in_Bangladesh
- https://www.tandfonline.com/doi/10.1080/19475705.2026.2614729

</details>

**luna picks**

- [Satellite detected water extent over Sylhet, Mymensingh, Dhaka, and Chattogram Divisions, Bangladesh as of 19 June 2022.](https://data.humdata.org/dataset/water-extent-over-sylhet-mymensingh-dhaka-and-chattogram-divisions-bangladesh-as-of-19-jun) (catalog)
- [Satellite detected water extent over Rajshahi, Rangpur, Mymensingh and Khulna Divisions, Bangladesh as of 21 June 2022](https://data.humdata.org/dataset/water-extent-over-rajshahi-rangpur-mymensingh-and-khulna-divisions-bangladesh-as-of-21-jun) (catalog)
- [Satellite detected water extent over Sylhet, Mymensingh, Dhaka, and Chattogram Divisions, Bangladesh as of 26 May 2022](https://data.humdata.org/dataset/water-extent-over-sylhet-mymensingh-dhaka-and-chattogram-divisions-bangladesh-as-of-26-may) (catalog)
- [JRC Monthly Water History, v1.4](https://developers.google.com/earth-engine/datasets/catalog/JRC_GSW1_4_MonthlyHistory) (catalog)
- [Sentinel-1 SAR GRD: C-band Synthetic Aperture Radar Ground Range Detected, log scaling](https://developers.google.com/earth-engine/datasets/catalog/COPERNICUS_S1_GRD) (catalog)

<details>
<summary>luna web pages recorded (3)</summary>

- https://sentinel-asia.org/EO/2022/article20220618BD.html
- https://sentinels.copernicus.eu/web/success-stories/-/copernicus-sentinel-1-reveals-impact-of-bangladesh-floods
- https://web.adrc.asia/view_disaster_en.php?Key=2533&Lang=en

</details>
