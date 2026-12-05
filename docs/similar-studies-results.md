# Similar studies acceptance results

Checked on December 4, 2026. No commits, pushes, deployment or demo re-recordings.

## Implementation

- `yfinder/studies.py`: `queries`, `abstract`, `openalex`, `resolve`, `merge`, `parse`, `canonical_name`, `group_data`, `run` and bounded `restore`.
- `yfinder/websearch.py`: studies-specific Luna prompt, the existing source-only URL guard, one search operation per run, and a maximum tool-call setting. Actual billed search-call counts are retained.
- `yfinder/app.py`, `config.py`, `session.py`, `agent.py`: `POST /api/studies` streams status and result events. It requires a graph and honors the access code. A per-session lock permits one run at a time. Defaults: 10 runs per IP per hour and 100 globally per day; override `YFINDER_STUDIES_RATE_PER_HOUR` and `YFINDER_STUDIES_DAILY_CAP`.
- Three code-built OpenAlex queries use the graph, observables and place, with article/abstract/2005-onward filters and 25 records per query. Structured metadata is cached in memory for an hour, with at most 256 cache entries. Up to 50 merged candidates reach one structured Luna extraction call. Both source routes are retained before the cap.
- Server and browser retain the last three runs. A billed web-search checkpoint survives an interrupted stream; opening a saved conversation reconciles server studies and costs. `?session=<sid>` restores the shared live session without a model call; it expires with the existing six-hour session lifetime.
- `static/app.js`, `index.html`, `app.css`: a quiet row immediately beside the paid-data row in Data offers Find similar studies. It is present only with a graph. The Studies tab sits after Insights, stays hidden until the first click or restoration of an explicit prior run, and has a count badge. No study call runs on load, answer, restore or demo replay. Tabs scroll horizontally instead of shrinking text.
- Cards use source-owned titles, DOIs, URLs, authors and other bibliographic fields. Only validated candidate indexes are accepted. Named source labels must occur in evidence. Canonical names must be a supported shortening or acronym. Unstated country/year inferences are removed. Data groups are counted by code once per study.
- Find in Y-finder fills Catalog and uses `keywords_only=1`. `catalog.search(..., semantic=False)` prevents paid query embeddings for these shortcuts. The ordinary catalog default is unchanged.
- Download guide includes a Similar studies section. `record_demos.py` accepts explicit studies steps and preserves final results; replay uses those events. No static demo file was changed.

## Validation

- Full pytest: 606 passed, four pre-existing third-party warnings (verified in `runtime-pytest-studies-final.log`).
- Full mutation script: clean baseline passed; all 48 mutants caught, including `studies_model_links_trusted` and `studies_run_without_click`. The clean baseline at the beginning of that longer run had 597 tests. Subsequent focused regressions and the final full suite cover fixes made while mutants ran.
- Full browser smoke: PASS, including hidden tab, click-only request, data grouping, cost, reload, server-checkpoint reconciliation, shared link, guide export, keyword-only catalog shortcut, recorded-step replay and phone overflow.
- Independent review found interrupted cost persistence, malformed nested restore data, DOI alias merging and untrusted canonical grouping issues. All were fixed and regression-tested.

## Live endpoint checks

Each row below used `/api/demo/<id>/load` followed by the streamed `/api/studies` endpoint. Costs include the web search and extraction tokens at configured list prices; OpenAlex has no charge. These are estimates, not billing invoices.

| Question | Seconds | Cost USD | OpenAlex candidates | Web results / verified candidates | Merged candidates | Studies | Web-only studies | Named data claims supported |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| mobility_health | 25.6 | $0.023818 | 57 | 7 / 7 | 50 | 15 | 7 | 12/12 |
| yale_trees | 23.7 | $0.022668 | 25 | 6 / 3 | 28 | 10 | 3 | 4/4 |
| beijing_olympics | 30.9 | $0.021779 | 0 | 5 / 1 | 1 | 1 | 1 | 0/0 |
| beijing_olympics, earlier successful check | 32.2 | $0.024348 | 52 | 14 / 12 | 50 | 12 | 8 | 0/0 |

The final Beijing run is degraded. A separate direct diagnostic confirmed HTTP 429, Rate limit exceeded, for each of its three OpenAlex queries. It is not a successful 10-to-20-study acceptance run. Earlier runs returned 10, 12 and 15 studies before anonymous access became rate limited. The UI now gives a specific rate-limit warning and permits a partial result instead of inventing replacements.

The final mobility and tree runs returned 15 and 10 studies. All 16 displayed data-source labels were present in the exact clipped abstract or page supplied to the extractor. This verifies label grounding, not complete extraction: the model omitted sources such as the Oxford stringency index from some summaries. A source label can describe original observations or instruments, not only a downloadable named dataset. SOPARC, accelerometers and GPS devices were stated collection approaches, not catalog products.

Quality remains mixed. Strong matches are near the top; some later mobility papers share health outcomes but not the home-away design. Several tree papers are broader reviews or microclimate experiments rather than planting-priority studies. Full-text reading, concept-pair queries and better ranking would improve specificity; do not claim the current ordering is a systematic review. Named data coverage is sparse in many abstracts. Keeping not stated is preferable to filling it from knowledge.

For availability, a follow-up should respect OpenAlex Retry-After responses and retain a short-lived successful candidate cache across workers/restarts, while continuing to expose source failures. Do not run extra paid web searches automatically. The current one-hour metadata cache is process-local.

OpenAlex Boolean search syntax was checked against its [official search documentation](https://help.openalex.org/api/searching/).

## Per-card evidence audit

Every final card was compared with its stored clipped evidence. All displayed methods are supported summaries of that evidence; fields not stated remain not stated. Place checks are intentionally conservative and can suppress a country implied by an institution. The source text was not assumed to contain all methods or data from the full paper. The table lists every final card; blank data means the card says not stated.

| Case / card | Study | Evidence | Data labels checked | Outcome |
|---|---|---|---|---|
| mobility_health / 1 | [Community Mobility and Depressive Symptoms During the COVID-19 Pandemic in the United States](https://doi.org/10.1001/jamanetworkopen.2023.34945) | abstract | not stated | Supported; no unsupported data label |
| mobility_health / 2 | [Social Distancing as a Health Behavior: County-Level Movement in the United States During the COVID-19 Pandemic Is Associated with Conventional Health Behaviors](https://doi.org/10.1093/abm/kaaa049) | abstract | GPS-derived movement behavior | Supported; no unsupported data label |
| mobility_health / 3 | [Identification of Factors Associated With Variation in US County-Level Obesity Prevalence Rates Using Epidemiologic vs Machine Learning Models](https://doi.org/10.1001/jamanetworkopen.2019.2884) | abstract | 2018 Robert Wood Johnson Foundation County Health Rankings; US Census data | Supported; no unsupported data label |
| mobility_health / 4 | [Changes in diagnosed diabetes, obesity, and physical inactivity prevalence in US counties, 2004-2012](https://doi.org/10.1371/journal.pone.0173428) | abstract | publicly available county estimates of the age-adjusted prevalence of diagnosed diabetes, obesity, and leisure-time physical inactivity, which were generated by | Supported; no unsupported data label |
| mobility_health / 5 | [Prevalence of Self-Reported Diagnosed Diabetes Among Adults, by County Metropolitan Status and Region, United States, 2019–2022](https://doi.org/10.5888/pcd21.240221) | abstract | 2019-2022 National Health Interview Survey | Supported; no unsupported data label |
| mobility_health / 6 | [COVID‐19 pandemic and stay‐at‐home mandates promote weight gain in US adults](https://doi.org/10.1002/oby.23293) | abstract | not stated | Supported; no unsupported data label |
| mobility_health / 7 | [Neighborhoods, Obesity, and Diabetes — A Randomized Social Experiment](https://doi.org/10.1056/nejmsa1103216) | abstract | not stated | Supported; no unsupported data label |
| mobility_health / 8 | [Association of Geographic Differences in Prevalence of Uncontrolled Chronic Conditions With Changes in Individuals’ Likelihood of Uncontrolled Chronic Conditions](https://doi.org/10.1001/jama.2020.14381) | abstract | Electronic health records from the Veterans Health Administration | Supported; no unsupported data label |
| mobility_health / 9 | [Excess risk of chronic physical conditions associated with depression and anxiety](https://doi.org/10.1186/1471-244x-14-10) | abstract | 2007 and 2009 Medical Expenditure Panel Survey | Supported; no unsupported data label |
| mobility_health / 10 | [Disease burden of adverse childhood experiences across 14 states](https://doi.org/10.1371/journal.pone.0226134) | abstract | Behavioral Risk Factor Surveillance System | Supported; no unsupported data label |
| mobility_health / 11 | [Economic and humanistic burden associated with noncommunicable diseases among adults with depression and anxiety in the United States](https://doi.org/10.1080/13696998.2020.1776297) | abstract | Medical Expenditure Panel Survey | Supported; no unsupported data label |
| mobility_health / 12 | [Maternal Depression in the United States: A Geographic Comparison Between Geographic Regions and Rurality](https://doi.org/10.26076/2580-d2bc) | abstract | NESARC-III data | Supported; no unsupported data label |
| mobility_health / 13 | [Higher depression rates and similar cardiovascular comorbidity in psoriatic arthritis compared with rheumatoid arthritis and diabetes mellitus](https://doi.org/10.1177/1759720x20976975) | abstract | not stated | Supported; no unsupported data label |
| mobility_health / 14 | [Impact of diabetes on hospital admission and length of stay among a general population aged 45 year or more: a record linkage study](https://doi.org/10.1186/s12913-014-0666-2) | abstract | 45 and Up Study; linked records of hospital admissions | Supported; no unsupported data label |
| mobility_health / 15 | [Associations between physical activity, physical fitness, and body composition in adults living in Germany: A cross-sectional study](https://doi.org/10.1371/journal.pone.0293555) | abstract | not stated | Supported; no unsupported data label |
| yale_trees / 1 | ["Heat Stress in Urban Environments: A Case Study of Heat Vulnerability" by Logan M. Howard](https://elischolar.library.yale.edu/library_map_prize/9/) | page | 2019 Census data | Supported; no unsupported data label |
| yale_trees / 2 | [Variation the in relationship between urban tree canopy and air temperature reduction under a range of daily weather conditions - PMC](https://pmc.ncbi.nlm.nih.gov/articles/PMC10862499/) | page | not stated | Supported; no unsupported data label |
| yale_trees / 3 | [More extremely hot days, more heat exposure and fewer cooling options for people of color in Connecticut, U.S. / npj Urban Sustainability](https://www.nature.com/articles/s42949-024-00186-5) | page | not stated | Supported; no unsupported data label |
| yale_trees / 4 | [Soil surface temperatures reveal moderation of the urban heat island effect by trees and shrubs](https://doi.org/10.1038/srep33708) | abstract | not stated | Supported; no unsupported data label |
| yale_trees / 5 | [Street Orientation and Side of the Street Greatly Influence the Microclimatic Benefits Street Trees Can Provide in Summer](https://doi.org/10.2134/jeq2015.01.0039) | abstract | not stated | Supported; no unsupported data label |
| yale_trees / 6 | [The influence of trees and grass on outdoor thermal comfort in a hot‐arid environment](https://doi.org/10.1002/joc.2177) | abstract | not stated | Supported; no unsupported data label |
| yale_trees / 7 | [Effects of trees, gardens, and nature trails on heat index and child health: design and methods of the Green Schoolyards Project](https://doi.org/10.1186/s12889-020-10128-2) | abstract | System for Observing Play and Recreation in Communities (SOPARC); accelerometers; Global Positioning System devices | Supported; no unsupported data label |
| yale_trees / 8 | [Greater local cooling effects of trees across globally distributed urban green spaces](https://doi.org/10.1016/j.scitotenv.2023.168494) | abstract | not stated | Supported; no unsupported data label |
| yale_trees / 9 | [Forests and trees for social adaptation to climate variability and change](https://doi.org/10.1002/wcc.195) | abstract | not stated | Supported; no unsupported data label |
| yale_trees / 10 | [Trees, forests and water: Cool insights for a hot world](https://doi.org/10.1016/j.gloenvcha.2017.01.002) | abstract | not stated | Supported; no unsupported data label |
| beijing_olympics / 1 | [Olympic Transportation Infrastructures, Nationalism and Historical Destructions: A Case Study of the 2008 Olympics in Beijing, China · Barnard College-Columbia University Urban Studies Senior Theses](https://theses.omeka.net/items/show/765) | page | not stated | Supported; no unsupported data label |

The earlier successful Beijing check was also read card by card: its 12 summaries named no specific data sources, so all cards correctly kept data as not stated. Its empirical approaches included aerial-image comparison, economic-indicator trends, interviews, questionnaires and conceptual analysis. The absence of a data name is not evidence that a paper used no data.

## Web-only provenance audit

All final web-only entries are real scholarly papers, a student research paper or a thesis. Web-only means found by the web search rather than an OpenAlex keyword query; an entry can still be resolved to an OpenAlex record.

- mobility_health: [Community Mobility and Depressive Symptoms During the COVID-19 Pandemic in the United States](https://doi.org/10.1001/jamanetworkopen.2023.34945). Scholarly article; resolved to OpenAlex.
- mobility_health: [Social Distancing as a Health Behavior: County-Level Movement in the United States During the COVID-19 Pandemic Is Associated with Conventional Health Behaviors](https://doi.org/10.1093/abm/kaaa049). Scholarly article; resolved to OpenAlex.
- mobility_health: [Identification of Factors Associated With Variation in US County-Level Obesity Prevalence Rates Using Epidemiologic vs Machine Learning Models](https://doi.org/10.1001/jamanetworkopen.2019.2884). Scholarly article; resolved to OpenAlex.
- mobility_health: [Changes in diagnosed diabetes, obesity, and physical inactivity prevalence in US counties, 2004-2012](https://doi.org/10.1371/journal.pone.0173428). Scholarly article; resolved to OpenAlex.
- mobility_health: [Prevalence of Self-Reported Diagnosed Diabetes Among Adults, by County Metropolitan Status and Region, United States, 2019–2022](https://doi.org/10.5888/pcd21.240221). Scholarly article; resolved to OpenAlex.
- mobility_health: [COVID‐19 pandemic and stay‐at‐home mandates promote weight gain in US adults](https://doi.org/10.1002/oby.23293). Scholarly article; resolved to OpenAlex.
- mobility_health: [Association of Geographic Differences in Prevalence of Uncontrolled Chronic Conditions With Changes in Individuals’ Likelihood of Uncontrolled Chronic Conditions](https://doi.org/10.1001/jama.2020.14381). Scholarly article; resolved to OpenAlex.
- yale_trees: ["Heat Stress in Urban Environments: A Case Study of Heat Vulnerability" by Logan M. Howard](https://elischolar.library.yale.edu/library_map_prize/9/). Student research paper in Yale institutional repository; page read.
- yale_trees: [Variation the in relationship between urban tree canopy and air temperature reduction under a range of daily weather conditions - PMC](https://pmc.ncbi.nlm.nih.gov/articles/PMC10862499/). Scholarly Heliyon article in PMC; page read.
- yale_trees: [More extremely hot days, more heat exposure and fewer cooling options for people of color in Connecticut, U.S. | npj Urban Sustainability](https://www.nature.com/articles/s42949-024-00186-5). Scholarly npj Urban Sustainability article; page read.
- beijing_olympics: [Olympic Transportation Infrastructures, Nationalism and Historical Destructions: A Case Study of the 2008 Olympics in Beijing, China · Barnard College-Columbia University Urban Studies Senior Theses](https://theses.omeka.net/items/show/765). Barnard/Columbia senior thesis by Joseph Matuk, 2009; page read.

## Screenshots and evidence files

Screenshots were saved by the smoke test using an explicitly faked endpoint; they demonstrate layout and interaction, not the live study counts. Desktop: 1440 x 950. Phone: 390 x 844. All four were visually inspected.

- `C:/Users/N/AppData/Local/Temp/claude/s/688252602710/scratchpad/shots_studies/studies-data-desktop.png`
- `C:/Users/N/AppData/Local/Temp/claude/s/688252602710/scratchpad/shots_studies/studies-desktop.png`
- `C:/Users/N/AppData/Local/Temp/claude/s/688252602710/scratchpad/shots_studies/studies-data-phone.png`
- `C:/Users/N/AppData/Local/Temp/claude/s/688252602710/scratchpad/shots_studies/studies-phone.png`

Full live result evidence, clipped abstracts/pages, token usage and claim checks: `runtime/studies-live/*.json`. Earlier successful evidence: `runtime/studies-live-first/*.json` and `runtime/studies-live-second/*.json`. These runtime artifacts are git-ignored.

Validation logs: `runtime-pytest-studies-final.log`, `runtime-mutations-studies.log`, `runtime-ui-studies-acceptance.log`, `runtime-studies-live-final.log`, and the final focused screenshot check `runtime-studies-layout-final.log`. The application used its own key loader; no credentials were printed or placed on a command line. The copied OpenAI key was removed at cleanup and its absence was verified.
