# Refine web live checks

Run on 2026-12-04 using `scripts/check_refine_web.py`, direction `fit`, draft `True`, and the requested live catalog and vector directory. The app used its own key loader. All times are seconds from the start of `refine.run`; parentheses show time since candidates.

| Question | Candidates | Catalog checks | Web leads | Done | Cost (USD) | Leads |
| --- | ---: | --- | ---: | ---: | ---: | ---: |
| Do heat waves hurt older people more in poor neighborhoods of Atlanta? | 12.58 | 17.62 to 18.52 (5.05 to 5.94) | 26.03 (13.45) | 26.03 | $0.0384 | 6 |
| Are clinics too far from people in Kenya? | 11.50 | 16.83 to 20.47 (5.33 to 8.97) | 27.61 (16.11) | 27.61 | $0.0395 | 9 |
| Does green space make people healthier? | 7.48 | 10.05 to 10.77 (2.56 to 3.28) | 29.97 (22.48) | 29.97 | $0.0377 | 6 |

All three calls accepted strict `json_schema` with the built-in `web_search` tool. A separate live probe also succeeded and returned Census DHC and ACS age-table API pages. Each refine made one web Responses call and one billed web tool call. The first prompt produced data pages, so a JSON fallback or prompt revision was unnecessary.

The call is capped at one built-in tool invocation to bound time and fees. This is an additional discovery pass and cannot guarantee finding every dataset. Pricing: $10 per 1,000 web tool calls plus tokens, from [OpenAI pricing](https://developers.openai.com/api/docs/pricing#built-in-tools). Turn cost includes suggestion tokens, web tokens, and the $0.01 tool fee. Catalog embeddings remain outside turn usage, as before.

## Every returned lead

Version and need indices are zero-based. The same page can serve several versions. Every distinct URL was opened once by the app. The review below checked data access using publisher pages and resource listings; it does not establish all requested measures, dates, units, or geographic fit.

### Do heat waves hurt older people more in poor neighborhoods of Atlanta?

Version 0: In summer 2020, did heat-related illness rates among older residents differ between poorer and wealthier Atlanta census tracts during heat waves?

Version 1: Across Atlanta census tracts with high poverty in summer 2020, were more heat-wave days associated with higher heat-related illness rates among older residents?

Version 2: In summer 2020, did the difference in older residents’ heat-related illness rates between heat-wave and other days vary with poverty across Atlanta census tracts?

| Version | Need | Title and URL | Publisher | Reported years | Real data page and limits |
| ---: | --- | --- | --- | --- | --- |
| 0 | 0: Heat-wave days | [Daily Summaries](https://www.ncei.noaa.gov/access/search/datasets/daily-summaries/) | NOAA National Centers for Environmental Information | 2020 | Yes. NOAA station-data access page. A heat-wave definition is needed, and stations do not establish tract-level exposure. |
| 0 | 2: Neighborhood poverty | [2020 ACS 5-Year Estimates API](https://api.census.gov/data/2020/acs/acs5) | U.S. Census Bureau | 2016–2020 | Yes. Official Census API base. Its dataset directory and B17001 documentation support tract poverty data; query parameters are required to return observations. |
| 1 | 0: Number of heat-wave days | [Daily Summaries](https://www.ncei.noaa.gov/access/search/datasets/daily-summaries/) | NOAA National Centers for Environmental Information | 2020 | Yes. NOAA station-data access page. A heat-wave definition is needed, and stations do not establish tract-level exposure. |
| 1 | 2: Neighborhood poverty | [2020 ACS 5-Year Estimates API](https://api.census.gov/data/2020/acs/acs5) | U.S. Census Bureau | 2016–2020 | Yes. Official Census API base. Its dataset directory and B17001 documentation support tract poverty data; query parameters are required to return observations. |
| 2 | 0: Heat-wave days | [Daily Summaries](https://www.ncei.noaa.gov/access/search/datasets/daily-summaries/) | NOAA National Centers for Environmental Information | 2020 | Yes. NOAA station-data access page. A heat-wave definition is needed, and stations do not establish tract-level exposure. |
| 2 | 2: Neighborhood poverty | [2020 ACS 5-Year Estimates API](https://api.census.gov/data/2020/acs/acs5) | U.S. Census Bureau | 2016–2020 | Yes. Official Census API base. Its dataset directory and B17001 documentation support tract poverty data; query parameters are required to return observations. |

Final readiness: version 0: partial, version 1: partial, version 2: partial.
Usage: `{"input": 16064, "output": 1305, "cached": 4395, "steps": 2, "tools": 0, "web_search_calls": 2}`.

### Are clinics too far from people in Kenya?

Version 0: In 2026, what share of Kenya’s population lived more than five kilometres’ walking distance from the nearest clinic?

Version 1: How did average walking distance to the nearest clinic compare across Kenya’s counties in 2026?

Version 2: Which populated places in Kilifi County were farthest by walking route from the nearest clinic in 2026?

| Version | Need | Title and URL | Publisher | Reported years | Real data page and limits |
| ---: | --- | --- | --- | --- | --- |
| 0 | 0: Clinic locations | [Kenya Places, Health Facilities, Schools and Markets](https://gisgeeks.com/datasets/kenya-osm-places-and-facilities) | GISGeeks | 2026 | Yes. GeoPackage, GeoParquet and GeoJSON downloads with facility and place layers. This is a third-party OSM extract; completeness and licensing need verification. |
| 0 | 1: Population distribution | [WorldPop Population Counts](https://hub.worldpop.org/project/categories?id=3) | WorldPop | 2015–2030 | Yes. WorldPop portal links country GeoTIFFs at 100 m and 1 km for 2015 to 2030. The Kenya file still needs selecting. |
| 0 | 2: Walkable routes | [OpenStreetMap data for Kenya](https://download.geofabrik.de/africa/kenya/) | Geofabrik | 2026 | Yes. Official Kenya OSM extract downloads. Walking networks require filtering and analysis. |
| 1 | 0: Clinic locations | [Kenya Places, Health Facilities, Schools and Markets](https://gisgeeks.com/datasets/kenya-osm-places-and-facilities) | GISGeeks | 2026 | Yes. GeoPackage, GeoParquet and GeoJSON downloads with facility and place layers. This is a third-party OSM extract; completeness and licensing need verification. |
| 1 | 1: Population distribution | [WorldPop Population Counts](https://hub.worldpop.org/project/categories?id=3) | WorldPop | 2015–2030 | Yes. WorldPop portal links country GeoTIFFs at 100 m and 1 km for 2015 to 2030. The Kenya file still needs selecting. |
| 1 | 2: Walkable routes | [OpenStreetMap data for Kenya](https://download.geofabrik.de/africa/kenya/) | Geofabrik | 2026 | Yes. Official Kenya OSM extract downloads. Walking networks require filtering and analysis. |
| 2 | 0: Clinic locations | [Kenya Places, Health Facilities, Schools and Markets](https://gisgeeks.com/datasets/kenya-osm-places-and-facilities) | GISGeeks | 2026 | Yes. GeoPackage, GeoParquet and GeoJSON downloads with facility and place layers. This is a third-party OSM extract; completeness and licensing need verification. |
| 2 | 1: Populated place locations | [Kenya Places, Health Facilities, Schools and Markets](https://gisgeeks.com/datasets/kenya-osm-places-and-facilities) | GISGeeks | 2026 | Yes. GeoPackage, GeoParquet and GeoJSON downloads with facility and place layers. This is a third-party OSM extract; completeness and licensing need verification. |
| 2 | 2: Walkable routes | [OpenStreetMap data for Kenya](https://download.geofabrik.de/africa/kenya/) | Geofabrik | 2026 | Yes. Official Kenya OSM extract downloads. Walking networks require filtering and analysis. |

Final readiness: version 0: partial, version 1: partial, version 2: partial.
Usage: `{"input": 16066, "output": 1529, "cached": 4395, "steps": 2, "tools": 0, "web_search_calls": 2}`.

### Does green space make people healthier?

Version 0: In 2015, did New York City census tracts with more park space have lower diabetes prevalence?

Version 1: In 2015, how did adult asthma prevalence vary with street tree density across New York City census tracts?

Version 2: In 2015, was park space associated with poor mental health among adults across New York City census tracts?

| Version | Need | Title and URL | Publisher | Reported years | Real data page and limits |
| ---: | --- | --- | --- | --- | --- |
| 0 | 0: Park space area | [Parks Properties](https://nycopendata.socrata.com/Recreation/Parks-Properties/enfh-gkve) | NYC Department of Parks and Recreation | Not listed | Yes. NYC Socrata parks dataset; metadata API confirms its title, acreage and geometry columns. Historical 2015 suitability is unverified. |
| 0 | 1: Diabetes prevalence | [500 Cities: Local Data for Better Health, 2017 release](https://catalog.data.gov/dataset/500-cities-local-data-for-better-health-2017-release) | Centers for Disease Control and Prevention | 2014–2015 | Yes. Official Data.gov record offers CSV, JSON and XML resources for 2014 and 2015 health estimates. Check the year of each measure. |
| 1 | 0: Street tree density | [2015 Street Tree Census - Tree Data](https://data.cityofnewyork.us/Environment/2015-Street-Tree-Census-Tree-Data/uvpi-gqnh) | NYC Department of Parks and Recreation | 2015–2016 | Yes. NYC tree observations; metadata API confirms the title, tree IDs and location columns. Points support tree counts, not canopy coverage alone. |
| 1 | 1: Adult asthma prevalence | [500 Cities: Local Data for Better Health, 2017 release](https://catalog.data.gov/dataset/500-cities-local-data-for-better-health-2017-release) | Centers for Disease Control and Prevention | 2014–2015 | Yes. Official Data.gov record offers CSV, JSON and XML resources for 2014 and 2015 health estimates. Check the year of each measure. |
| 2 | 0: Park space area | [Parks Properties](https://nycopendata.socrata.com/Recreation/Parks-Properties/enfh-gkve) | NYC Department of Parks and Recreation | Not listed | Yes. NYC Socrata parks dataset; metadata API confirms its title, acreage and geometry columns. Historical 2015 suitability is unverified. |
| 2 | 1: Adult poor mental health prevalence | [500 Cities: Local Data for Better Health, 2017 release](https://catalog.data.gov/dataset/500-cities-local-data-for-better-health-2017-release) | Centers for Disease Control and Prevention | 2014–2015 | Yes. Official Data.gov record offers CSV, JSON and XML resources for 2014 and 2015 health estimates. Check the year of each measure. |

Final readiness: version 0: partial, version 1: partial, version 2: partial.
Usage: `{"input": 15978, "output": 1171, "cached": 4395, "steps": 2, "tools": 0, "web_search_calls": 2}`.

## Interpretation and limits

21 lead assignments across 8 distinct URLs were data-access pages. No news, papers, finding-only reports, or blogs were returned. Atlanta had no lead for the older-person health outcome; temperature was not substituted for health. Kenya extracts need clipping or selecting the relevant area. Green-space health estimates are observational small-area estimates and do not establish a causal effect.

A dead-link check rules out definitive failures. The existing checker treats blocked, slow and redirected responses as inconclusive and does not follow redirects. The real-page review went beyond that check to publisher content and download listings. NYC metadata APIs confirmed the dataset titles and columns.

If a web response times out before returning usage, OpenAI may still bill work whose final tokens are unavailable to the app. The displayed estimate includes known usage only. SDK timeouts, zero retries and bounded worker slots limit lingering calls. Late workers cannot change stored checks after the stream closes. Raw events are in `runtime/refine_web_live/{atlanta,kenya,green}.json` (git-ignored).
