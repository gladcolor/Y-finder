# Y-finder

**A conversational geospatial data guide.** Describe a research question. Y-finder maps the factors behind it, agrees a study scope with you, finds datasets, tools and methods, and labels how well each one fits that scope.

- **Try it:** https://researcharchitect.ai/y (opens https://app.researcharchitect.ai/y-finder/). Free to use. Start with one of the recorded demo cases, or ask your own question.
- **Design notes:** https://app.researcharchitect.ai/y-finder/design explains how it was built and tested, what a consult costs, and how to run your own copy.
- **Decision log:** [handoff.md](handoff.md) lists every decision in order, with what was done.

![Y-finder: the conversation on the left, the recommended data on the map](docs/screenshot.jpg)

Y-finder is an open research prototype by [Huan Ning](https://www.huanning.me/), free for anyone to use. It is not an official service of any institution. It extends [LLM-Find](https://github.com/gladcolor/llm-find) and follows the tri-projection of [Research Architect](https://app.researcharchitect.ai/): real world, influence graph, scope, data.

## A consult in four steps

1. **Frame.** The agent turns the question into an influence graph: the outcome, the factors that drive, mediate or confound it, and something measurable for each. A short *Reading the graph* box under it, written by code (no model cost), names the outcome and the hub, says in plain words what the previews showed for each tested link, and counts which factors have data, with one button to search for the outcome or a core factor that has none.
2. **Scope.** Place, years, the detail needed and the unit of analysis. Defaults are marked and can be edited; every fit label is recomputed at once, without a model call.
3. **Data.** Catalog and live searches, maps and tables. Rules, not the model, label each dataset for area, time, detail and access.
4. **Review.** Previews on the map, findings computed from them, and one data guide to print or send.

![The Data tab: every dataset checked against the scope](docs/screenshot_data.jpg)

## What it does

- **Tri-projection:** real world -> influence graph -> scope -> data. Shown as a graph, an editable scope card and check marks on the tabs.
- **Honest fit labels:** every dataset is checked by rules (not by the AI) for area, time window, detail and access, with plain reasons. Example: 10 m satellite imagery is a poor fit for small mosquito habitats.
- **Real catalogs:** about 1.46 million cards (1,457,124 on December 14, 2026). 3,277 are hand-curated or built from Microsoft Planetary Computer, Google Earth Engine and its community catalog, the layers collected in GeoLibre and World Bank indicators. About 1.45 million more were collected ahead of time from public catalogs: ArcGIS Hub open data (about 1.07 million, many of them local layers such as a city's parcels or trails), 54 university map libraries (OpenGeoMetadata, about 202,000), ArcGIS Online (authoritative and Living Atlas layers, about 57,000), NASA Earthdata (about 35,000) and NASA GIBS imagery, HDX (about 28,000), 153 STAC catalogs listed on STAC Index, open data portals (Socrata, CKAN, CSW) and AWS Open Data. Every card can be found by keyword and by meaning (each has an embedding); 95% have a bounding box, so they also come up for a study area. Only their metadata is kept, in a SQLite full-text and spatial index (`scripts/harvest.py`), updated every night. Search uses keywords and meaning together: every card is embedded with OpenAI's text-embedding-3-small (256 dimensions), so "urban heat islands" also finds land surface temperature (`yfinder/vectors.py`). ArcGIS subscriber and premium layers are labelled Request or Paid from Esri's own markers ("Requires Subscription", "Requires Credits"), refreshed weekly, and get no Map button because they need an organizational account (`yfinder/arcgis_access.py`). Other cards that point to a map service or a data file have a Map button that draws them on Y-finder's map: ArcGIS feature and image services, WMS, WFS, OGC API Features, NASA GIBS imagery by date, and GeoJSON, shapefile, KML and CSV downloads (`yfinder/services.py`). Plus live search of Yale and Harvard Dataverse, Yale Library GeoBlacklight, ArcGIS Online, Data.gov, US open data portals (Socrata, including Connecticut Open Data), Planetary Computer STAC and the web (OpenAI's web search on the low-cost Luna model). Cards for paid, licensed and restricted datasets (source "Licensed", `yfinder/data/licensed.json`, rules in `docs/licensed-cards.md`) show where a dataset exists and how to get it, with links to its pricing, terms and sample pages and the date it was checked, never a price; at most two appear among open results, and the Paid, Yale access and Request chips list them all. In the Catalog tab, a filter chip lists its cards before a word is typed, 30 at a time as the list scrolls, and the Harvard Dataverse chip lists the repository's newest datasets with map files or searches it live.
- **Refine the question:** a rough question can be sharpened before the search (*Refine first* in the ask box) or after it (a row of directions under the answer): match the data, why and how, narrow the focus, a broader extent, finer detail, make it measurable, a study design, or a case study. Y-finder offers two to four versions, each with what changed and why it is a better research question, and checks every version against the catalog by rules: Ready, Partial or Gaps, with the best source for each thing it needs. At the same time one web search looks for sources the catalog lacks; web leads are shown under each need with a Web badge, dead links are dropped, and a need covered only from the web counts as Partial, never Ready. Click *Search data for this* to continue, *Refine further*, or *Edit*. A short tour on the first visit shows how; the *Refine* switch beside Attach turns the suggestions off (`yfinder/refine.py`, `POST /api/refine`).
- **Paid and licensed data:** open data come first, but some factors are measured well only by commercial or restricted data (foot traffic, device mobility, very sharp imagery). A normal answer already recommends a licensed card next to the best open source when it measures a core factor more directly or in finer detail, such as Advan's foot traffic through Dewey Data, which Yale subscribes to. A wider search for paid data is started by the user, because it costs more (about 12 cents a turn): *Search paid data* in the Data tab, or a one-line offer under an answer when open data leave a core factor uncovered, once per question. That turn searches the catalog's paid, Yale-access and request cards first, then the web for vendors, data marketplaces and restricted archives. Each source says what it measures, the coverage its page states and how to get it (a Yale subscription, an academic license, a data request or a sales quote); a price is shown only when the vendor publishes one. Paid data are never presented as free.
- **Similar studies (on click):** *Find similar studies* (in the Studies tab, shown once there is a graph, and at the top of the Data tab) searches OpenAlex (three title-and-abstract searches the cheap model writes from the graph) and the web (one search for papers), and the cheap model picks up to 20 of the closest studies and reads from each abstract which data it used, at which unit, place and years, and how it analysed them. Links and bibliographic details come from the records, never from the model; anything the abstract does not state stays "not stated". The Studies tab lists the data used most often across the studies, each with *Find in Y-finder*, then one card per study. About 2 cents and 25 seconds a run (`yfinder/studies.py`, `POST /api/studies`).
- **Maps and tables:** factors measured by statistics, surveys or records get tables, marked with a Table badge; tables with place codes or town names are joined to boundaries.
- **Previews:** every recommended dataset is drawn from its online service, or a small slice for the study area is downloaded (up to 100 MB, kept for the session only) and shown on the map or as a table preview with a trend line and CSV. Sources that need a person to download are tried by Y-finder's own headless browser, which never signs in, fills forms, accepts terms or passes robot checks.
- **Insights while you look:** once previews are on the map, Y-finder explores them in the background, following the graph: the outcome's data first (spread, highest and lowest places, clustering by Moran's I; for points, where they concentrate, which records match the question, and whether the preview is an even sample over time), then each link into the outcome where both ends have data (Spearman rank correlation after a map join), then the other core factors. Findings appear one by one in the Insights tab with a small chart and Show on map; tested links are labelled in the graph; the AI model reads the findings against the question at the end. Pause and Stop sit on the map and in the tab.
- **Map first:** study area, imagery previews, OpenStreetMap features, Census boundaries and dataset coverage on a Google-Maps-like map with a legend; six keyless basemaps (Streets, Satellite, Hybrid, Colour, Topographic, Dark); change any layer's style (a colour, or classes by a field, opacity, widths) and open the same layers, in the same style, in GeoLibre for full GIS. A removed layer can come back: Undo, the Removed layers list, or Add back on its data card. *Past images (Google Earth)* in the Scope card and the Layers panel opens the study area or the map view in Google Earth on the web, where Historical imagery and Timelapse compare the years; a question about change over several years gets the same link under the answer, once. It is only a link: nothing from Google loads in Y-finder.
- **Access handbooks:** Agent-Skill style `SKILL.md` per source (endpoint, Python example, pitfalls), exportable to LLM-Find's TOML handbooks.
- **People in the loop:** quick replies, scope editing, a consultation summary to take to a data consultant, opt-in follow-up searches.
- **The data guide:** *Download guide* on the Data tab makes one document (scope, factors and their coverage, every dataset with its fit, access and limits, methods, next steps, what the previews showed, sources read) to print, save as a PDF or copy as Markdown.
- **Save and share, no account:** a small icon beside *New conversation* opens one menu. *Save to file* writes the conversation to a `.yfinder.json` file (questions, answers, the graph and scope with your edits, the datasets found and their fit, studies, insights; typically 60 to 90 KB) and *Open a saved file* brings it back in any browser. *Copy link* keeps the same record on the server for 90 days as a small compressed file; anyone with the link opens their own copy, and *Delete link* removes it. No data files are saved anywhere, neither in a file nor in a link: an opened project zooms the map to its study area and draws the study-area box, and *Load map layers* (one click) draws every recommended dataset again from its source; uploads must be attached again. The same menu exports the datasets as CSV, the studies as RIS (for Zotero or EndNote), a starter Python notebook built from the access handbooks, and the graph as GraphML (`static/projects.js`, `yfinder/projects.py`, `yfinder/shares.py`).
- **Models:** the conversation, the insights reading and refine's versions use the newest Terra model; every web search runs on the newest Luna model, about a tenth of the price, and keeps only pages the search itself returned (`yfinder/models.py`, `yfinder/websearch.py`). Y-finder picks the newest model of each family by itself.
- **Cost and feedback:** every answer shows its time, tokens and an estimated cost at the model's list prices, web searches included (`config.PRICES`, override with `YFINDER_PRICES`); a Yes or No under each answer goes to `runtime/feedback/feedback.jsonl` with the question's first 300 characters only.
- **Demo cases:** 54 recorded cases: 38 grounded in real research programs at Yale (Urban Resources Initiative, New Haven Digital Atlas, Map of Life, the Humanitarian Research Lab, the Grammatical Diversity Project, the Economic Growth Center, the Peabody herbarium, the Dura-Europos archive and more), eleven built on the public catalogs, four broad questions asked plainly (the 2008 Olympics and Beijing, where Arizona's snowbirds come from, daily mobility and health, what triggered the 2022 Kentucky landslides) and one that shows a student refining a rough question twice; recorded from real runs and continued live. The welcome screen shows six; the rest are grouped by theme with a search box. The people in them are fictional; the programs and sources are real.

## What keeps it honest

- Every recommended dataset must come from a search result in the same conversation. Anything else is marked "Not verified" and does not count as coverage.
- Fit labels come from metadata and rules in `yfinder/fit.py`. The model never grades a dataset. "Fits" means the metadata confirm the area, years and detail the study asks for; when they leave one out the dataset "Fits, needs a check", and a sentence says what to check and how (for mapped points or polygons with no stated precision: they can be summed by the study's unit, but confirm how precisely they are placed). When the metadata say how often the data have a value and that clearly does not suit the study (monthly values for a six-day window, a one-time snapshot for change over years), a time hint says so; it never changes the label. Country and US data are checked against the study area's country. Words are compared without accents, so "Indígenas" and "Indigenas" match.
- Web links are opened once; dead links are flagged and the model is told to replace them.
- A preview shows the variable the question asks for, and says when a measure is a stand-in or a sample is uneven over time.
- Findings are computed by code (`yfinder/explore.py`). The model only picks matching categories, checked against the real values, and writes a short reading of the computed numbers.

## Evidence

| What | Result | Where |
|---|---|---|
| Unit and API tests, no model calls | 850 pass | `tests/` |
| Injected faults ("test the tests") | 96 of 96 caught | `scripts/mutation_check.py` |
| Broken text in the demos ("undefined", NaN, null shown as a value, dead link targets) | 54 of 54 demos clean, every tab, card details and Layers opened | `scripts/demo_text_check.py` |
| Demo cases from real research programs | 54 cases: 38 based on Yale programs, 11 whose best data come from the public catalogs (asked as plain questions; Y-finder finds the catalog data itself), 4 broad questions asked plainly and 1 that refines a rough question. Each recording read and its previews and findings inspected; every check passes | `docs/demo_case_results.md`, `docs/demo_batch3_review.md`, `docs/demo_data_audit.md`, `docs/demo_catalog_review.md` |
| Fictional users (10 personas) | 190 of 195 checks across three models in the first run; 64 of 64 on the default model after the fixes | `docs/persona_results.md` |
| Search benchmark (67 judged questions: local US, international, historical, non-English, methods, broad) | relevant results in the top 10: 4.24 -> 4.60; duplicates 3.1% -> 0.9%; needs met 84% -> 90%; a relevant result in the top 5 for 94% | `docs/search_benchmark.md`, `scripts/search_benchmark.py` |
| Independent code review (Codex CLI) | 15 findings, all fixed with regression tests | `handoff.md` |
| The page in a real browser | welcome, a demo replay, votes, the data guide, a reload, a phone screen, a saved file and a shared link opened in a fresh browser | `scripts/ui_smoke.py` |

## Run locally

```bash
pip install -r requirements.txt
# put your OpenAI key in OpenAI_key.txt (git-ignored) or set OPENAI_API_KEY;
# web search: a Luna model with OpenAI's web search tool (default); YFINDER_WEB_SEARCH=openai runs the built-in tool on the
# conversation model; YFINDER_MODEL / YFINDER_SEARCH_MODEL pin the Terra and Luna models
python -m yfinder.app            # http://127.0.0.1:8770
```

Model: the newest GPT Terra model the key can use, looked up once a day and adopted only after a test call works
(`yfinder/models.py`; `YFINDER_MODEL` pins one). There is no model picker. The recorded demo cases replay without a key.

Local model: set `YFINDER_LOCAL_MODEL` (the model name) and `YFINDER_LOCAL_BASE_URL` (an OpenAI-compatible server with
the Responses API, e.g. `http://127.0.0.1:8003/v1`) and the conversation runs on that model. Such servers keep no
response chain, so the agent keeps the conversation in the session and sends it in full. Web search, embeddings and the
other model calls still use OpenAI. With Qwen4-35B-A3B on one RTX 3090 the ten personas passed 61-63 of 64 checks
(gpt-6.1-terra: 61 of 64 on the same day).

On a server: `deploy/deploy.sh` installs the systemd units; [docs/operations.md](docs/operations.md) covers the one-line
health check, phone alerts, swap, daily caps and the weekly off-server backup with its restore steps.

## Project layout

```
yfinder/        app.py (Flask API), agent.py (prompt, tools, loop), catalog.py (search), fit.py (scope-fit rules),
                sources.py (live connectors), session.py, handbooks.py, watch.py, personas.py (evaluation),
                previews.py (map previews), tables.py (table joins), downloads.py, janitor.py, websearch.py, geolibre.py,
                browser.py (Y-finder's own browser), explore.py (exploring the previews)
yfinder/data/   curated.json, licensed.json, catalog.json (built), demo_cases.json
static/         index.html, app.css, app.js, design.html (design notes), demos/ (recorded demo cases)
handbooks/      <source>/SKILL.md access handbooks
scripts/        build_catalog.py, write_handbooks.py, record_demos.py, run_personas.py, mutation_check.py, run_watches.py,
                ui_smoke.py, harvest.py, health.py, backup_harvest.ps1 + backup_pack.sh (weekly off-server backup)
tests/          pytest suite, personas.json
deploy/         systemd units (web service, nightly update, watches, health check), nginx snippet, deploy.sh
docs/           operations.md (health line, alerts, caps, backup and restore), design.md, literature_review.md, persona_results.md, demo_case_results.md, demo_data_audit.md, demo_batch3_review.md
```

## Tests

```bash
python -m pytest -q                    # unit, API and demo-file tests (no model calls)
python scripts/mutation_check.py       # tests the tests: every injected fault must be caught
python scripts/ui_smoke.py             # the page in headless Chromium (needs: python -m playwright install chromium)
python scripts/run_personas.py         # live: 10 fictional users x 3 models -> docs/persona_results.md
python scripts/record_demos.py         # live: re-record demo cases, scored by their checks
```

## How it was built

Huan Ning designed Y-finder and directed AI coding agents through each decision in [handoff.md](handoff.md): Claude Code wrote most of the code, and Codex CLI gave an independent review. Every demo recording was read in full before it was kept, its previews and findings were inspected, and problems were fixed in Y-finder, not in the demo. The mutation check confirms that the tests catch each injected fault.

See `handoff.md` for deployment, decisions and next steps, and `docs/design.md` for the first design.
