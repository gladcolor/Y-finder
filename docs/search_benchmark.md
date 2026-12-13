# Search benchmark

`scripts/search_benchmark.py` asks the catalog search 67 real questions and judges its first ten results against
rules written by reading the results: does a useful answer come first, how many useful answers are on the first page,
and how much of the page repeats itself. The questions and judgments are in `docs/search_benchmark.json`.

## Questions

| group | n | what they ask |
|---|---|---|
| local_us | 14 | a city, county or tract in the United States (New Haven zoning, Maricopa heat, eastern Kentucky landslides, Los Angeles vending) |
| international | 17 | Africa, Latin America, Asia, Europe, Oceania (Kenya health access, Sindh 2022 floods, Lagos growth, Wellington tsunami) |
| historical | 9 | decades-old census, past events and old maps (1940 tracts, redlining, Sanborn New Haven, Harvey 2017, CORONA) |
| non_english | 9 | Spanish, Portuguese, French and Chinese questions |
| method | 8 | how to do something (georeferencing, accessibility, areal interpolation, street view) |
| broad | 10 | a topic with no place (air quality, land cover, population, flood, urban heat islands, Sentinel-5P) |

Each question lists its **needs** (what a good answer holds). A need is met by any of its rules; a rule names an id,
or a source, provider, region, title, URL or text pattern, and can require that the layer is of the study area
(`in_scope`: its extent crosses the study box and is at most three times as wide, or its region names the place).
**avoid** rules name results that must not reach the first five (a World Bank table that shares one word, a layer of
another country). **same** groups name one dataset published as several cards. Every judgment carries a one-line
reason. The seeds were the demo cases' picks (`yfinder/data/demo_cases.json`) and `docs/demo_catalog_review.md`;
the rest was judged by reading the actual results (titles, descriptions, sources) of the Dec 13 index.

## Metrics

- **hit@5**: share of questions with a relevant result in the first five.
- **rel@10**: relevant results in the first ten (mean). A result that repeats an earlier one does not count again.
- **dup@10**: share of the first ten that repeat an earlier result: the same dataset under another title, URL or catalog.
- **ver@10**: share of the first ten that are another version (year, v2, near real-time or offline stream) of an
  earlier result's product.
- **needs**: for questions with several needs, the share of needs met in the first ten (number of such questions).
- **avoid**: questions with a must-not result in the first five.
- **MRR**: mean reciprocal rank of the first relevant result.

## Running it

```
YFINDER_CATALOG_INDEX=.../catalog_index.sqlite YFINDER_VECTOR_DIR=.../vectors \
python scripts/search_benchmark.py --cache runtime/bench_cache [--offline] [--save run.json] [--md] [--timing]
python scripts/search_benchmark.py --demos --save demos.json      # every search_catalog query in static/demos
python scripts/search_benchmark.py --diff before.json after.json  # what changed in the first ten, per question
python scripts/search_benchmark.py --rejudge run.json            # judge saved results again (after editing rules)
python scripts/search_benchmark.py --set PLACE_NEAR=0.7          # try another value of a catalog.py constant
python scripts/search_timing.py --cache runtime/bench_cache       # where one search spends its time
```

Query embeddings are cached in the `--cache` folder: only a new question text is embedded (about ten tokens), so a
rerun makes no API calls, and `--offline` never calls the service. The 67 questions and the 252 demo searches cost
about 2,700 tokens to embed once (under $0.0001).

## Baseline (Dec 13 index, search before batch D1)

| group | n | hit@5 | rel@10 | dup@10 | ver@10 | needs | avoid | MRR |
|---|---|---|---|---|---|---|---|---|
| local_us | 14 | 100% | 4.21 | 0.7% | 0.7% | 71% (7) | 6 | 0.91 |
| international | 17 | 100% | 4.18 | 3.5% | 0.0% | 93% (5) | 5 | 0.85 |
| historical | 9 | 100% | 3.89 | 2.2% | 3.3% | - | 1 | 1.00 |
| non_english | 9 | 67% | 3.11 | 5.6% | 0.0% | - | 3 | 0.61 |
| method | 8 | 100% | 2.50 | 0.0% | 0.0% | 100% (5) | 3 | 0.90 |
| broad | 10 | 90% | 7.10 | 7.0% | 0.0% | 50% (1) | 0 | 0.84 |
| **all** | 67 | 94% | 4.24 | 3.1% | 0.6% | 84% (18) | 18 | 0.86 |

## Now

| group | n | hit@5 | rel@10 | dup@10 | ver@10 | needs | avoid | MRR |
|---|---|---|---|---|---|---|---|---|
| local_us | 14 | 100% | 4.36 | 0.0% | 0.0% | 86% (7) | 6 | 0.91 |
| international | 17 | 94% | 4.53 | 1.8% | 0.0% | 90% (5) | 3 | 0.85 |
| historical | 9 | 100% | 4.22 | 1.1% | 0.0% | - | 1 | 1.00 |
| non_english | 9 | 78% | 3.89 | 0.0% | 0.0% | - | 3 | 0.65 |
| method | 8 | 100% | 2.50 | 0.0% | 0.0% | 100% (5) | 3 | 0.90 |
| broad | 10 | 90% | 7.70 | 2.0% | 0.0% | 75% (1) | 0 | 0.84 |
| **all** | 67 | 94% | 4.60 | 0.9% | 0.0% | 90% (18) | 16 | 0.86 |

## What changed, step by step

| step | hit@5 | rel@10 | dup@10 | ver@10 | needs | avoid |
|---|---|---|---|---|---|---|
| baseline | 94% | 4.24 | 3.1% | 0.6% | 84% | 18 |
| + versions grouped, products kept apart; a question in Chinese searched by meaning | 94% | 4.45 | 0.9% | 0.0% | 83% | 18 |
| + strong layers of the study place past the harvested cap | 94% | 4.60 | 0.9% | 0.0% | 90% | 16 |

**Versions and products** (`series_key`, `product_words`, `recency`, `copy_of` in `yfinder/catalog.py`). The old
series key, provider plus the first three title words, hid every Sentinel-5P NRTI product behind one ("sentinel 5p
nrti"), all GLW3 livestock species behind one, and TIGER counties behind states. The new key is the provider plus the
title's product words: the title without its version marks (dates, years and year ranges, v2, Version 3, .061, P2023A,
Tier 2, NRTI/OFFL, "deprecated") and without copy marks (`_WFL1`, `_2`, `(1)`, "- copy"). Cards of one product are
one result whose `versions` list holds the others (id, title, url, years, source); the same product title over the
same area from another publisher or catalog (an openEO mirror of an Earth Engine dataset) joins it as a copy; the
newest version stands for the product when it scores at least 0.9 of the best one; and a card listed on its own merit
takes the place of a copy that waits behind the harvested places. Effect: duplicates in the first ten fell from 3.1%
to 0.9% and versions from 0.6% to 0; the freed places went to useful results (Portuguese indigenous lands 7 to 9
relevant, urban heat islands 3 to 7, Sentinel-5P 3 to 5). One question lost: "NSW wetlands Murray", where the UQ
"Murray Global Intertidal" classification and its QA layer (an author's name, not the river) are now two products.

**Questions without Latin letters.** Keywords are Latin-letter words, so a question written only in Chinese found
nothing. It is now searched by meaning alone (only when the semantic search is on). "中国土地覆盖数据" now finds land
cover (3 relevant, first at rank 3); "北京人口分布" returns Chinese population layers, none of them for Beijing.

**The harvested cap** (`of_the_place`, `PLACE_NEAR`, `MAX_PLACE_EXTRA`). Harvested cards take at most three places
while good long-standing cards remain. Past them, up to three more harvested cards still take a place when they are of
the study place itself (the extent crosses the study box, is at most four times as wide, and covers half of the card
or half of the study box; without an extent, the region names the place or is the country whose outline contains it)
and score at least 0.6 of the best result. Effect: rel@10 4.45 to 4.60, needs 83% to 90%, two fewer must-not results
in the first five; Kenya travel time to health care 2 to 5 relevant, Los Angeles vending and Connecticut elections now
meet both needs. Two questions lost one relevant card each to a local layer of the place: eastern Kentucky landslides
(6 to 4) and Xingu territories (6 to 5).

### Variants tried and not kept

| variant | hit@5 | rel@10 | needs | note |
|---|---|---|---|---|
| place cards at 0.7 of the best (kept: 0.6) | 94% | 4.57 | 85% | fewer Kenya and Sindh layers |
| place cards at 0.5 * | 91% | 4.49 | 90% | lost two international first-five hits |
| place cards at 0.8 * | 93% | 4.45 | 85% | |
| two place cards instead of three * | 93% | 4.45 | 88% | |
| sibling products (same first three title words) at most 2, then wait | 96% | 4.51 | 93% | fixed the livestock and Landsat lists, but pushed relevant siblings (YCEO urban heat island products, 2022 Pakistan flood extents, MAP accessibility) behind unrelated cards |
| the same, unless the sibling scores 0.7 / 0.8 / 0.9 of its family's best | 94% | 4.55 / 4.54 / 4.52 | 90% | still lost 2022 Pakistan flood extents and MAP accessibility to cities |

\* measured before the last refinements of the version grouping; rejudged with the final rules.

## The demo searches

Every `search_catalog` query recorded in `static/demos` (252 unique searches with their scope and filters) was run
before and after. 159 changed their first ten: 77 better, 74 same, 8 worse (91 of the cards that left are now listed
as versions of a result that stayed). The worse ones:

- Sibling products that the old key hid now take places: Sentinel-5P O3, SO2 and CO in an NO2 question (India steel),
  five GLW3 livestock species in a cattle question (Uganda), Surface Ownership Parcels variants in a forest-ownership
  question, ACS housing layers in an owner-occupancy question, the two UQ Murray intertidal layers.
- A local layer of the place passed the cap and pushed out a better general card: Arizona county race and age layers
  instead of NHGIS for migration flows; a downtown housing survey instead of a pedestrian-count form in New Haven.
- Sindh displacement: two numbered student copies of one flood map ("... 1_WFL1", "... 5_WFL1") came in.

## Timing

Measured on the Dec 13 index copy with cached embeddings, the code before batch D1 and now run alternately:

- Per question, best of six runs (two alternating rounds of three): the 65 questions in Latin letters take 42.9 s
  before and 43.5 s now (+1.5%); the median question 368 ms before and 375 ms now; per question the median change is
  +3% and the largest +14% (a fast broad question, 117 to 133 ms: the list is now scanned to its end to collect
  versions). The two Chinese questions now take about 150 ms (before, they returned nothing at once).
- `scripts/search_timing.py`, hybrid search: 154, 268, 181 ms and 161, 241, 168 ms before; 158, 274, 168 ms and
  163, 278, 164 ms now.

## Known limits

- The judge is one reader's rules; a relevant card that no rule names counts as irrelevant (the Beijing question is
  judged a miss although China-wide population layers come back).
- The best-scoring copy stands for a dataset even when it is a mirror (the openEO copy of CHIRPS daily stands with the
  Earth Engine card as its version); four demo searches show this.
- Sibling products crowding a list (above) is the main remaining cost of keeping products apart; a family cap did not
  pay off on the benchmark.
- Student copies with a name suffix ("Urban heat islands factors_Berdahl") or a number before the export mark are not
  recognized as copies.
- Accents are not folded: "Terras Indígenas" and "Terras Indigenas" are different words for the index and the key.
