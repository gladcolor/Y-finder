# Paid and licensed data search: live results

Measured on 2026-12-04 with the live catalog index and vector directory specified in the task. Conversation model: gpt-6.1-terra. Web-search model: gpt-6-luna. Costs are list-price estimates from the existing app billing code, including Luna tokens and web-tool fees. They are not dataset license prices. Each paid turn followed its normal turn in the same session.

| Question | Normal cost | Normal seconds | Paid cost | Paid seconds |
|---|---:|---:|---:|---:|
| How did foot traffic in downtown New Haven recover after COVID, from 2019 to 2023? | $0.0609 | 73.7 | $0.1069 | 73.5 |
| Where do the snowbirds visiting Arizona come from? | $0.0983 | 76.2 | $0.1144 | 74.9 |
| How does time spent away from home relate to obesity across US counties, 2019 to 2022? | $0.0458 | 68.5 | $0.1348 | 94.2 |

Paid mean: $0.1187. Paid median: $0.1144. Observed paid range: $0.1069 to $0.1348. Tooltip: about $0.12 in the three live checks, $0.23 in the longer final demo, with dataset fees separate. Three questions are a small sample; longer conversations and additional searches can cost more.

## Sources from the paid turns

Every URL below was opened again with the app page reader after the run. A successful page read confirms page identity, not entitlement, a purchase, access to data, or complete fit. Catalog subscription portals are access routes, not dataset pages.

### Question 1

| Source and provider | Access route | Published price | Real page about this dataset? |
|---|---|---|---|
| [Dewey Data (Yale subscription)](https://app.deweydata.io) (Dewey Data) | Yale subscription (register with Yale email) | Not stated on this page; ask for a quote or confirm subscription inclusion. | No. Real sign-in portal; Yale access route comes from cur:dewey, not a product entitlement. |
| [Advan Weekly Patterns Plus through Dewey](https://www.deweydata.io/data-partners/advan) (Advan Research via Dewey) | Dewey academic marketplace; Yale subscription covers a subset, so verify this dataset's entitlement. | Not stated on this page; ask for a quote or confirm subscription inclusion. | Yes. Vendor page names Weekly and Neighborhood Patterns Plus, their variables and historical coverage. |
| [Placer.ai Foot Traffic Data Feeds](https://www.placer.ai/lp/foot-traffic-data-feeds) (Placer.ai) | Contact sales for a customized subscription quote and location-specific demo. | Not stated on this page; ask for a quote or confirm subscription inclusion. | Yes. Product page states US place-level feeds, seven years of history and quote-based access. |
| [Unacast Visitations Places](https://docs.unacast.com/datasets/locations/points_of_interest/) (Unacast / Pine59) | Request pricing from Unacast for US foot traffic datasets. | Not stated on this page; ask for a quote or confirm subscription inclusion. | Yes. Visitations Places technical documentation. Banner says documentation moved to Pine59. |

### Question 2

| Source and provider | Access route | Published price | Real page about this dataset? |
|---|---|---|---|
| [Dewey Data (Yale subscription)](https://app.deweydata.io) (Dewey Data) | Yale subscription (register with Yale email) | Not stated on this page; ask for a quote or confirm subscription inclusion. | No. Real sign-in portal; Yale access route comes from cur:dewey, not a product entitlement. |
| [Veraset mobility data on Dewey](https://www.deweydata.io/data-partners/veraset) (Veraset via Dewey) | Commercial data on Dewey; Yale subscribers should confirm that this particular dataset is included. | Not stated on this page; ask for a quote or confirm subscription inclusion. | Yes. Product-family page describes US device-level mobility and home/work inference; dates require confirmation. |
| [Arrivalist TripInsights](https://www.arrivalist.com/trip-insights) (Arrivalist) | Contact Arrivalist for product access and a quote. | Not stated on this page; ask for a quote or confirm subscription inclusion. | Yes. TripInsights product page. Current page describes card transactions and history from January 2024. |

### Question 3

| Source and provider | Access route | Published price | Real page about this dataset? |
|---|---|---|---|
| [Dewey Data (Yale subscription)](https://app.deweydata.io) (Dewey Data) | Yale subscription (register with Yale email) | Not stated on this page; ask for a quote or confirm subscription inclusion. | No. Real sign-in portal; Yale access route comes from cur:dewey, not a product entitlement. |
| [Advan Weekly and Neighborhood Patterns Plus](https://www.deweydata.io/data-partners/advan) (Advan Research via Dewey) | Dewey subscription; Yale users can check institutional inclusion via Yale email registration. | Not stated on this page; ask for a quote or confirm subscription inclusion. | Yes. Vendor page names Weekly and Neighborhood Patterns Plus, their variables and historical coverage. |
| [Veraset device-level mobility via Dewey](https://www.deweydata.io/data-for-research/mobility-data-for-transportation-research) (Dewey Data) | Dewey lists Veraset as institutional-only; confirm Yale inclusion or contact Dewey. | Not stated on this page; ask for a quote or confirm subscription inclusion. | No specific product listing. Real transportation research overview naming Veraset and other suppliers; weaker evidence. |

Dewey separately publishes general academic plan pricing: $99 for a 30-day evaluation and $3,600/year for Researcher; institution pricing is by contact. These are platform plans, not confirmed prices or entitlements for Advan or Veraset. Free browsing and samples do not make licensed datasets free. [Published Dewey plans](https://www.deweydata.io/pricing). Unacast directs buyers to request pricing on its [pricing page](https://www.unacast.com/pricing).

## Quality and limits

- New Haven: focused search added real Advan, Placer.ai and Unacast product pages next to the open local counts. Vendor visit estimates are not physical pedestrian counts. The exact downtown locations, history and Yale entitlement still require checks.
- Arizona: Veraset offers a plausible origin-inference route, but the page does not prove winter residency or snowbird status. Current Arrivalist TripInsights is based on card transactions and starts in January 2024. The answer correctly marked it partial for the assumed November 2023 to March 2024 winter. Canadian origins and identification of long-stay snowbirds remain unconfirmed.
- County health: results are partial. Advan venue dwell time is not total time away from home. The Veraset recommendation linked a research overview rather than a dataset page, and full 2019 to 2022 coverage was unconfirmed. Paid search did not solve this research design by itself.
- Fix applied after these comparison runs: paid instructions and the Luna focus prompt now explicitly reject research-theme articles, vendor roundups and general FAQs as dataset recommendations. They direct the agent to find a product listing or technical documentation. The final demo is re-recorded with this stronger prompt. The comparison table reports the original measurements and is not presented as a new benchmark of that prompt refinement.
- All six comparison turns completed without terminal errors. Individual connector errors and fit gaps remain visible in the recorded tool traces. Open recommendations were retained.

## Implementation and entry points

- `yfinder/app.py:chat` forwards only mode="paid"; invalid modes are ignored.
- `yfinder/agent.py:run_turn` adds turn-only instructions and a plain cost/open-first sentence. No graph means a research-question request with zero model or search calls. `h_recommend_data` accepts web access metadata without replacing catalog terms. Paid turns protect existing open picks from the usual 25-pick cap.
- `yfinder/websearch.py` adds nullable focus to the strict function schema, defaulting to open. Paid focus changes the Luna prompt. Source-only URL filtering, URL cleanup, public-host guards and deduplication are unchanged. OpenAI built-in search follows the paid turn instructions.
- `static/app.js:searchPaid` is the shared sender. `renderData` places the quiet row after cards and before Methods only with a graph and at least one pick. The button changes to Search paid data again after a successful paid turn for that question. `paidNote` offers one invitation per graph question only if a core factor lacks a verified good/partial pick. It skips paid and failed answers. Saves and replays retain mode and the Paid data search tag.
- `scripts/record_demos.py`, `yfinder/personas.py`, the mobility_health case, and test/mutation/smoke scripts cover paid demo steps and licensed access checks. Only mobility_health is re-recorded; its index metadata and aggregate results table are refreshed.
- `scripts/paid_live_check.py` reproduces the three paired checks through the app clients. Raw events, tool arguments, usage, page-reader evidence and screenshots are in `runtime/paid_checks` locally.

## Final demo and verification


The final mobility_health recording has three turns and passes 7/7 case checks. Only this case was re-recorded. All events and tool traces were inspected; no terminal error occurred. An invalid wrapped US scope was rejected and recovered on the second turn, and one attempted page read returned 404. Those connector errors remain in the recording.

The paid demo turn took 112.0 seconds and cost $0.2295; the whole case took 221 seconds. The longer three-turn context and stronger product-page search cost more than the three two-turn comparison checks.

| Recorded licensed pick | Access route | Page identity and remaining limits |
|---|---|---|
| [Dewey Data (Yale subscription)](https://app.deweydata.io) | Yale subscription (register with Yale email) | Subscription portal only. cur:dewey supplies the Yale route; entitlement to Veraset remains unconfirmed. |
| [Veraset Visits (historical version)](https://www.deweydata.io/doi/10-82551-tp7e-va02) | Dewey institutional subscription required for Veraset; confirm inclusion with Yale. Snowflake or Bulk API. | Verified dataset listing. The page marks this as an older version and explicitly describes home/work visits in 2019 to 2022, split into separate datasets in 2022. It is kept for the historical question; a complete away-time duration measure and full 2022 coverage are unconfirmed. |
| [MarketScan Commercial Database](https://www.merative.com/real-world-evidence/real-world-data-analytics) | Yale researchers may request the Yale institutional copy through its MarketScan portal using Yale VPN and NetID; contact datamed@yale.edu. | Verified MarketScan database page. Official Yale announcement confirms a 2016 to 2022 institutional copy and the VPN/NetID request route. County identifiers, permitted use and representativeness need confirmation. |
| [National Health Interview Survey restricted-use data](https://www.cdc.gov/rdc/restricted-nchs-variables/nhis.html) | Apply for approval through NCHS Research Data Center; fees may apply. | Verified NHIS-specific restricted-data page. The page requires RDC approval and links 2019-onward codebooks. County sample sizes, available geography and any fees need checking. |

No dataset-specific numeric price is published on these recorded source pages. The [official Yale MarketScan access announcement](https://medicine.yale.edu/news-article/marketscan-data-now-available-for-yale-researchers/) supports its Yale badge. No access was requested and no source was purchased.

The case description now names the actual home-dwell source and the missing-year gap, rather than implying that a trip index measures hours. Its paid step is retained in the replay with the Paid data search tag. Open picks remain available.

Two review findings were fixed and checked: unverified sources cannot hide a core gap, and a paid addition cannot evict existing open picks at the 25-pick boundary. No further blocking review findings remain.

## Verification outcome

- Full `pytest -q`: 583 passed, 4 warnings. Warnings are three rio-tiler pending deprecations and the existing shapefile fixture header-size warning.
- `scripts/mutation_check.py`: clean run passed; all 46 mutants caught; exit code 0. This includes paid_mode_always_on and paid_focus_keeps_unsourced_urls.
- `scripts/ui_smoke.py`: 187 checks passed, no script errors; exit code 0. It exercises both entry points, tag persistence, repeat label, once-per-question gaps, a fully covered recorded answer, failed answers and unverified sources.
- The final mobility_health demo passes 7/7 case checks. No other case recording changed.
- Independent review reported no remaining blocking issues after the two edge-case fixes. Desktop screenshots of both entry points were inspected.
- `git diff --check` passed. Changed text files use LF. README.md, static/design.html and handoff.md were not edited. No commit, push or deployment was performed.

The unresolved items are data availability, exact variables, historical completeness, permitted use, and institution-specific entitlements. This feature finds and distinguishes access routes; it does not establish that buying a product answers the research question.
