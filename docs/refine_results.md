# Live refinement results

Generated with the app client and the read-only 600,880-card live index. Final model streams: `runtime/refine_check/reviewed/`. Earlier prompt rounds remain in `runtime/refine_check/` and `runtime/refine_check/final/` for comparison.

## Advisor review and decisions

Six candidates were each tested in fit, focused, specific and method directions. Two full prior searches (Connecticut canopy/heat and Dhaka individual hospital admissions) were refined in fit and specific directions. All versions and checks are below.

The first prompt let incidental search results redirect clinic access toward forest-proximate populations. The revised prompt preserves the original population and outcome, adds relevant catalog leads with dates and detail, asks for distinct substantive comparisons, and names travel modes. A further review found walking-only data used for motorized journeys, mortality for prevalence, canopy height or street-tree inventories for canopy cover, GDP for employment rates, and incidental population mentions for population counts. Deterministic relevance gates now reject those substitutions, including county totals for a gridded-population need. Regression tests pin the observed errors. The final streams were rechecked after these rule fixes without another model call.

Ready is deliberately conservative: all indispensable measures need good area, time and detail checks. Unknown metadata stays partial, even when fit.assess has an overall good label from its known dimensions. Found counts include relevant partial or unknown fits, but those do not establish readiness. Expanding a need exposes all fit dimensions and access.

Selected welcome examples:

- Does green space make people healthier? It teaches the distinction between a broad health claim and a measurable area-level association; some focused versions have complete checks.
- Why does flooding affect some places more than others in Bangladesh? Event-specific exposure and vulnerability comparisons are useful; missing detail remains visible.
- Are clinics too far from people in Kenya? It supports travel-mode and population-weighted access questions, and makes incomplete population metadata explicit.
- How is forest loss changing the Amazon? It offers temporal, driver and fire comparisons in South America, with honest gaps for unsupported baseline measures.

London transport/employment was rejected because local employment and travel-time measures were weak; national economic series are not neighborhood employment data. India drought/yield was rejected because the drought and crop-specific records rarely align in period and district detail. The four retained examples cover health, hazards, service access and forest change across North America, Africa, South Asia and South America.

Strong sample: the ready Cook County tract comparison of tree canopy and estimated adult obesity in 2022 narrows the outcome, uses a shared unit and avoids a causal claim. The full search kept the area, period and unit and retained a checked source.

Weak sample: comparing London neighborhood employment near Underground stations still lacks a reliable local employment measure. It is retained in the audit as partial/gaps, not offered as a preferred starter. Another limitation is a generic Bangladesh vulnerability measure: a full search must inspect which vulnerability indicators the source actually contains.

## Timing and cost

28 final model calls: 9.2–20.8 seconds, median 11.9; $0.0044–$0.0120 each, mean $0.0066, total $0.1846. Costs use the app list-price estimate. Rechecks add no model cost. Individual timing and cost appear under every case.

Full-search follow-through: In 2022, did Cook County census tracts with more tree canopy have different estimated obesity rates than tracts with less canopy? Checks: `{'years': True, 'unit': True, 'area': True, 'source': True}`. Retained: `cur:places, gee:projects/gtac-data-publish/assets/TCC/Product_Version/2025-6`.

Full-search follow-through: In 2020, how did estimated adult mental distress prevalence differ between Connecticut census tracts in the highest and lowest tree canopy coverage groups? Checks: `{'years': True, 'unit': True, 'area': True, 'source': True}`. Retained: `cur:places`.

## Practical limits

Catalog checks verify metadata and measure relevance, not row-level variable availability or licensing completion. A source may be a collection whose relevant band or year needs a full search. Unknown geocodes remain unknown; there is no invented study box. Missing metadata can keep a usable question partial. Old browser cards remain searchable after session expiry, but the expired server hint is ignored. Suggestions are advisory and observational comparisons do not establish causation.

## draft-0-fit

Does green space make people healthier? (fit)

16.3 s; $0.00800; gpt-6.1-terra

- **ready**: Across New York City census tracts in 2020, how did adult obesity estimates differ between tracts with more and less tree canopy cover?
  - Specify canopy cover, obesity, and census tracts.. Tract-level estimates support an area comparison, although local coverage and the shared year should be checked.
  - Tree canopy cover: USFS Tree Canopy Cover v2025-6 (CONUS and OCONUS) (`gee:projects/gtac-data-publish/assets/TCC/Product_Version/2025-6`); good; open; found=True
  - Adult obesity prevalence: CDC PLACES local health estimates (`cur:places`); good; open; found=True
- **ready**: Across New Haven census tracts in 2020, was tree canopy cover associated with estimated adult mental distress?
  - Focus on canopy cover and mental distress.. This isolates one health outcome; local coverage and the shared year should be checked.
  - Tree canopy cover: CT ECO (UConn): orthophotos, lidar, land cover (`cur:cteco`); good; open; found=True
  - Adult mental distress prevalence: CDC PLACES local health estimates (`cur:places`); good; open; found=True
- **partial**: In 2020, how did the association between tree canopy cover and estimated adult asthma prevalence across census tracts compare between New York City and New Haven?
  - Compare canopy and asthma associations across two cities.. A shared year and tract-level measures make the city comparison more consistent, subject to coverage checks.
  - Tree canopy cover: CT ECO (UConn): orthophotos, lidar, land cover (`cur:cteco`); good; open; found=True
  - Adult asthma prevalence: CDC PLACES local health estimates (`cur:places`); good; open; found=True

## draft-0-focused

Does green space make people healthier? (focused)

18.4 s; $0.00830; gpt-6.1-terra

- **ready**: In 2020, did New York City census tracts with more tree canopy have different estimated rates of frequent mental distress than tracts with less canopy?
  - Focus on tree canopy and mental distress.. This compares a specific green-space measure with an area-level mental health estimate; local coverage should be checked.
  - Tree canopy cover: USFS Tree Canopy Cover v2025-6 (CONUS and OCONUS) (`gee:projects/gtac-data-publish/assets/TCC/Product_Version/2025-6`); good; open; found=True
  - Frequent mental distress prevalence: CDC PLACES local health estimates (`cur:places`); good; open; found=True
- **ready**: In 2018, did New Haven census tracts with more tree canopy have different estimated asthma rates than tracts with less canopy?
  - Focus on tree canopy and asthma.. Asthma offers a distinct physical health comparison, although local coverage for the proposed year needs checking.
  - Tree canopy cover: CT ECO (UConn): orthophotos, lidar, land cover (`cur:cteco`); good; open; found=True
  - Asthma prevalence: CDC PLACES local health estimates (`cur:places`); good; open; found=True
- **ready**: In 2022, did Cook County census tracts with more tree canopy have different estimated obesity rates than tracts with less canopy?
  - Focus on tree canopy and obesity.. Obesity provides another measurable health comparison across areas, subject to checking coverage for the proposed year.
  - Tree canopy cover: USFS Tree Canopy Cover v2025-6 (CONUS and OCONUS) (`gee:projects/gtac-data-publish/assets/TCC/Product_Version/2025-6`); good; open; found=True
  - Obesity prevalence: CDC PLACES local health estimates (`cur:places`); good; open; found=True

## draft-0-method

Does green space make people healthier? (method)

9.9 s; $0.00780; gpt-6.1-terra

- **ready**: In 2020, did New York City census tracts with more tree canopy have lower estimated adult asthma prevalence, comparing tracts by canopy coverage?
  - Compare asthma across canopy coverage levels.. A tract-level comparison can reveal an association without attributing asthma differences to trees.
  - Tree canopy cover: USFS Tree Canopy Cover v2025-6 (CONUS and OCONUS) (`gee:projects/gtac-data-publish/assets/TCC/Product_Version/2025-6`); good; open; found=True
  - Adult asthma prevalence: CDC PLACES local health estimates (`cur:places`); good; open; found=True
- **ready**: In 2020, how strongly were tree canopy coverage and estimated adult obesity prevalence correlated across New Haven census tracts?
  - Measure the correlation with obesity.. Correlation summarizes the tract-level relationship, though it cannot establish whether canopy affects obesity.
  - Tree canopy cover: CT ECO (UConn): orthophotos, lidar, land cover (`cur:cteco`); good; open; found=True
  - Adult obesity prevalence: CDC PLACES local health estimates (`cur:places`); good; open; found=True
- **ready**: In 2020, how did estimated adult mental distress prevalence differ between Connecticut census tracts in the highest and lowest tree canopy coverage groups?
  - Compare mental distress between canopy extremes.. Comparing canopy extremes offers a clear area-level contrast using estimated health measures.
  - Tree canopy cover: CT ECO (UConn): orthophotos, lidar, land cover (`cur:cteco`); good; open; found=True
  - Adult mental distress prevalence: CDC PLACES local health estimates (`cur:places`); good; open; found=True

## draft-0-specific

Does green space make people healthier? (specific)

18.8 s; $0.00880; gpt-6.1-terra

- **ready**: In 2020, did New York City census tracts with more tree canopy have different estimated adult mental distress rates than tracts with less canopy?
  - Compare canopy cover with mental distress.. Tract-level estimates support an area comparison, though coverage and matching years need verification.
  - Tree canopy cover: USFS Tree Canopy Cover v2025-6 (CONUS and OCONUS) (`gee:projects/gtac-data-publish/assets/TCC/Product_Version/2025-6`); good; open; found=True
  - Adult mental distress prevalence: CDC PLACES local health estimates (`cur:places`); good; open; found=True
- **ready**: In 2019, how did estimated adult asthma rates compare across Cook County census tracts with different proportions of tree canopy?
  - Compare canopy cover with asthma.. This tests an area-level respiratory health comparison using catalog leads, subject to year and coverage checks.
  - Tree canopy cover: USFS Tree Canopy Cover v2025-6 (CONUS and OCONUS) (`gee:projects/gtac-data-publish/assets/TCC/Product_Version/2025-6`); good; open; found=True
  - Adult asthma prevalence: CDC PLACES local health estimates (`cur:places`); good; open; found=True
- **ready**: In 2018, did New Haven census tracts with more tree canopy have different estimated adult obesity rates than tracts with less canopy?
  - Compare canopy cover with obesity.. A smaller-city comparison examines a different health outcome; matching-year availability still needs verification.
  - Tree canopy cover: CT ECO (UConn): orthophotos, lidar, land cover (`cur:cteco`); good; open; found=True
  - Adult obesity prevalence: CDC PLACES local health estimates (`cur:places`); good; open; found=True

## draft-1-fit

Why does flooding affect some places more than others in Bangladesh? (fit)

13.9 s; $0.00490; gpt-6.1-terra

- **partial**: In August 2017, how did flood levels differ between more and less vulnerable places in Bangladesh?
  - Compare flood levels by vulnerability.. This examines whether flooding overlapped with vulnerability, though the vulnerability measure needs verification.
  - Flood level: Bangladesh Floods - August 2017 - Flooding levels & Vulnerability (`hdx:bangladesh-floods-august-2017-vulnerability-population-density`); good; open; found=True
  - Vulnerability: Bangladesh Floods - August 2017 - Flooding levels & Vulnerability (`hdx:bangladesh-floods-august-2017-vulnerability-population-density`); good; open; found=True
- **partial**: In August 2017, how did flood levels vary with population density across places in Bangladesh?
  - Compare flood levels with population density.. This tests whether more densely populated places experienced different flood levels without assuming density caused flooding.
  - Flood level: Bangladesh Floods - August 2017 - Flooding levels & Vulnerability (`hdx:bangladesh-floods-august-2017-vulnerability-population-density`); good; open; found=True
  - Population density: Bangladesh - Population Density (`hdx:worldpop-population-density-for-bangladesh`); good; open; found=True
- **partial**: Which Bangladesh districts had the highest proportion of residents potentially exposed to flooding between 12 and 21 July 2020?
  - Compare district shares of potentially exposed residents.. Comparing shares rather than counts helps account for differences in district population size.
  - Potentially flood-exposed population: Population potentially exposed to floods between 12&21 July 2020 in Bangladesh (`hdx:population-potentially-exposed-to-floods-between-12-21-july-2020-in-bangladesh`); good; open; found=True
  - Total population: Population potentially exposed to floods between 12&21 July 2020 in Bangladesh (`hdx:population-potentially-exposed-to-floods-between-12-21-july-2020-in-bangladesh`); good; open; found=True

## draft-1-focused

Why does flooding affect some places more than others in Bangladesh? (focused)

16.2 s; $0.00490; gpt-6.1-terra

- **partial**: How did flooding levels vary with population density across places in Bangladesh in August 2017?
  - Focus on flooding levels and population density.. This tests an area-level association; the reporting units and measures need verification.
  - Flooding level: Bangladesh Floods - August 2017 - Flooding levels & Vulnerability (`hdx:bangladesh-floods-august-2017-vulnerability-population-density`); good; open; found=True
  - Population density: Bangladesh - Population Density (`hdx:worldpop-population-density-for-bangladesh`); good; open; found=True
- **partial**: How did the share of people potentially exposed to flooding differ across Bangladesh’s districts from July 12 to 21, 2020?
  - Compare district shares of potentially exposed populations.. Shares allow a fairer comparison across districts of different sizes, if district population totals are available.
  - Potentially exposed population: Population potentially exposed to floods between 12&21 July 2020 in Bangladesh (`hdx:population-potentially-exposed-to-floods-between-12-21-july-2020-in-bangladesh`); good; open; found=True
  - Total population: Population potentially exposed to floods between 12&21 July 2020 in Bangladesh (`hdx:population-potentially-exposed-to-floods-between-12-21-july-2020-in-bangladesh`); good; open; found=True
- **gaps**: How did the proportion of likely flooded land differ between neighboring areas of Bangladesh in July 2019?
  - Compare likely flooded land between neighboring areas.. The flood proxy map supports a spatial comparison, though its coverage and classification should be checked.
  - Likely flooded grid cells: not found
  - Total mapped land grid cells: not found

## draft-1-method

Why does flooding affect some places more than others in Bangladesh? (method)

11.0 s; $0.00500; gpt-6.1-terra

- **partial**: Across Bangladesh, how did flood levels compare with population density in August 2017?
  - Compare flood levels with population density.. This comparison can identify whether more densely populated places experienced higher flood levels without implying causation.
  - Flood level: Bangladesh Floods - August 2017 - Flooding levels & Vulnerability (`hdx:bangladesh-floods-august-2017-vulnerability-population-density`); good; open; found=True
  - Population density: Bangladesh - Population Density (`hdx:worldpop-population-density-for-bangladesh`); good; open; found=True
- **partial**: Across Bangladesh, how did flood levels vary with vulnerability in August 2017?
  - Compare flood levels with vulnerability.. This comparison can show whether more vulnerable places experienced higher flood levels, subject to checking how vulnerability was measured.
  - Flood level: Bangladesh Floods - August 2017 - Flooding levels & Vulnerability (`hdx:bangladesh-floods-august-2017-vulnerability-population-density`); good; open; found=True
  - Vulnerability: Bangladesh Floods - August 2017 - Flooding levels & Vulnerability (`hdx:bangladesh-floods-august-2017-vulnerability-population-density`); good; open; found=True
- **partial**: How did the estimated share of people potentially exposed to flooding compare across Bangladesh districts between July 12 and 21, 2020?
  - Compare district shares of potentially exposed people.. Shares allow a fairer comparison between districts of different population sizes, provided compatible district population totals are available.
  - Population potentially exposed to flooding: Population potentially exposed to floods between 12&21 July 2020 in Bangladesh (`hdx:population-potentially-exposed-to-floods-between-12-21-july-2020-in-bangladesh`); good; open; found=True
  - Total population: Population potentially exposed to floods between 12&21 July 2020 in Bangladesh (`hdx:population-potentially-exposed-to-floods-between-12-21-july-2020-in-bangladesh`); good; open; found=True

## draft-1-specific

Why does flooding affect some places more than others in Bangladesh? (specific)

12.0 s; $0.00510; gpt-6.1-terra

- **partial**: How did flooding levels vary with population density across places in Bangladesh during the August 2017 floods?
  - Compare flooding levels with population density.. This tests whether more densely populated places experienced different flooding levels without assuming a cause.
  - Flooding level: Bangladesh Floods - August 2017 - Flooding levels & Vulnerability (`hdx:bangladesh-floods-august-2017-vulnerability-population-density`); good; open; found=True
  - Population density: Bangladesh - Population Density (`hdx:worldpop-population-density-for-bangladesh`); good; open; found=True
- **partial**: What percentage of each Bangladesh district's population was potentially exposed to flooding between July 12 and 21, 2020?
  - Compare potentially exposed population shares across districts.. Population shares allow a fairer comparison of exposure across districts of different sizes.
  - Potentially flood-exposed population: Population potentially exposed to floods between 12&21 July 2020 in Bangladesh (`hdx:population-potentially-exposed-to-floods-between-12-21-july-2020-in-bangladesh`); good; open; found=True
  - Total population: Population potentially exposed to floods between 12&21 July 2020 in Bangladesh (`hdx:population-potentially-exposed-to-floods-between-12-21-july-2020-in-bangladesh`); good; open; found=True
- **partial**: How did the percentage of land mapped as likely flooded vary across mapped Bangladesh districts in July 2019?
  - Compare likely flooded land shares across districts.. Land shares compare the geographic extent of likely flooding while accounting for district size.
  - Likely flooded land area: India Bangladesh Floods: Flood Proxy Map, Jul 2019 (`hdx:eos-rs-india-bangladesh-floods-jul-2019`); good; open; found=True
  - District land area: Bangladesh District Shape Files (`hub:1e3f1f818df44655b661d596155859a1`); unknown; open; found=True

## draft-2-fit

Are clinics too far from people in Kenya? (fit)

14.4 s; $0.00800; gpt-6.1-terra

- **partial**: In 2019, what share of Kenya’s population lived in areas with a modeled journey over one hour to the nearest hospital or clinic?
  - Define a measurable travel-time threshold.. A one-hour threshold makes the question testable, though it does not establish whether travel is acceptable.
  - Modeled travel time to nearest hospital or clinic: Malaria Atlas Project Accessibility to Healthcare 2019 (Walking Only) (`gee:projects/malariaatlasproject/assets/accessibility/accessibility_to_healthcare/2019_walking_only`); good; open; found=True
  - Estimated residential population: Kenya - Population Counts (`hdx:worldpop-population-counts-for-kenya`); good; open; found=True
- **partial**: In 2019, how did Kenyan counties compare in their estimated shares of residents living over one hour from the nearest hospital or clinic?
  - Compare access across Kenyan counties.. County comparisons can reveal geographic differences in modeled access using a common threshold.
  - Modeled travel time to nearest hospital or clinic: Malaria Atlas Project Accessibility to Healthcare 2019 (Walking Only) (`gee:projects/malariaatlasproject/assets/accessibility/accessibility_to_healthcare/2019_walking_only`); good; open; found=True
  - Estimated residential population: Kenya - Population Counts (`hdx:worldpop-population-counts-for-kenya`); good; open; found=True
- **partial**: In 2019, how did the estimated population over one hour from a hospital or clinic in Kenya compare under walking-only and land-based travel models?
  - Compare two modeled travel scenarios.. Comparing travel scenarios shows how estimates depend on assumed transport, rather than observed journeys.
  - Modeled walking-only travel time to nearest hospital or clinic: Malaria Atlas Project Accessibility to Healthcare 2019 (Walking Only) (`gee:projects/malariaatlasproject/assets/accessibility/accessibility_to_healthcare/2019_walking_only`); good; open; found=True
  - Modeled land-based travel time to nearest hospital or clinic: Accessibility to Healthcare 2019 [deprecated] (`stac:google-earth-engine-openeo/Oxford/MAP/accessibility_to_healthcare_2019`); good; open; found=True
  - Estimated residential population: Kenya - Population Counts (`hdx:worldpop-population-counts-for-kenya`); good; open; found=True

## draft-2-focused

Are clinics too far from people in Kenya? (focused)

10.7 s; $0.00780; gpt-6.1-terra

- **partial**: In 2019, which Kenyan counties had the highest estimated shares of residents living more than one hour from the nearest hospital or clinic?
  - Compare counties using a one-hour travel threshold.. County comparisons can highlight geographic disparities, though travel times and population are estimates.
  - Estimated population: Kenya - Population Counts (`hdx:worldpop-population-counts-for-kenya`); good; open; found=True
  - Modeled travel time to nearest hospital or clinic: Malaria Atlas Project Accessibility to Healthcare 2019 (Walking Only) (`gee:projects/malariaatlasproject/assets/accessibility/accessibility_to_healthcare/2019_walking_only`); good; open; found=True
- **partial**: In 2019, how did Kenya’s estimated population more than one hour from a hospital or clinic differ between walking-only and modeled land-based travel?
  - Compare walking-only and land-based travel estimates.. The comparison shows how estimated access varies by travel mode, not actual journeys.
  - Estimated population: Kenya - Population Counts (`hdx:worldpop-population-counts-for-kenya`); good; open; found=True
  - Modeled walking-only travel time to nearest hospital or clinic: Malaria Atlas Project Accessibility to Healthcare 2019 (Walking Only) (`gee:projects/malariaatlasproject/assets/accessibility/accessibility_to_healthcare/2019_walking_only`); good; open; found=True
  - Modeled land-based travel time to nearest hospital or clinic: Accessibility to Healthcare 2019 [deprecated] (`stac:google-earth-engine-openeo/Oxford/MAP/accessibility_to_healthcare_2019`); good; open; found=True
- **partial**: In 2019, how many people in Kenya were estimated to live within 30 minutes of a hospital or clinic, compared with over two hours away?
  - Compare populations at near and distant travel times.. Contrasting travel-time ranges clarifies the scale of estimated access gaps without assuming a universal standard.
  - Estimated population: Kenya - Population Counts (`hdx:worldpop-population-counts-for-kenya`); good; open; found=True
  - Modeled travel time to nearest hospital or clinic: Malaria Atlas Project Accessibility to Healthcare 2019 (Walking Only) (`gee:projects/malariaatlasproject/assets/accessibility/accessibility_to_healthcare/2019_walking_only`); good; open; found=True

## draft-2-method

Are clinics too far from people in Kenya? (method)

12.2 s; $0.00780; gpt-6.1-terra

- **partial**: In Kenya in 2019, what share of the estimated population lived in grid cells with modeled travel times over 60 minutes to the nearest hospital or clinic?
  - Estimate the population share beyond a travel-time threshold.. A threshold makes the access question measurable, though 60 minutes is a suggested benchmark.
  - Estimated population: Kenya - Population Counts (`hdx:worldpop-population-counts-for-kenya`); good; open; found=True
  - Modeled travel time to hospital or clinic: Malaria Atlas Project Accessibility to Healthcare 2019 (Walking Only) (`gee:projects/malariaatlasproject/assets/accessibility/accessibility_to_healthcare/2019_walking_only`); good; open; found=True
- **partial**: In 2019, which Kenyan counties had the highest population-weighted modeled travel times to the nearest hospital or clinic?
  - Compare population-weighted travel times across counties.. County comparisons can identify areas where estimated access is poorest, subject to the model’s limitations.
  - Estimated population: Kenya - Population Counts (`hdx:worldpop-population-counts-for-kenya`); good; open; found=True
  - Modeled travel time to hospital or clinic: Malaria Atlas Project Accessibility to Healthcare 2019 (Walking Only) (`gee:projects/malariaatlasproject/assets/accessibility/accessibility_to_healthcare/2019_walking_only`); good; open; found=True
- **partial**: In Kenya in 2019, how did population-weighted walking-only travel times to the nearest hospital or clinic compare with modeled travel times using available transport?
  - Compare walking-only and available-transport travel times.. The comparison shows how estimated access differs by transport assumption, not actual journeys.
  - Estimated population: Kenya - Population Counts (`hdx:worldpop-population-counts-for-kenya`); good; open; found=True
  - Walking-only travel time to hospital or clinic: Malaria Atlas Project Accessibility to Healthcare 2019 (Walking Only) (`gee:projects/malariaatlasproject/assets/accessibility/accessibility_to_healthcare/2019_walking_only`); good; open; found=True
  - Modeled travel time using available transport: Kenya Motorised Travel Time (in seconds) to nearest health centre (`ogm:org.humdata/hdx-946c4b91-e99d-4e49-b2a4-c0e855f66af0`); poor; open; found=False

## draft-2-specific

Are clinics too far from people in Kenya? (specific)

10.3 s; $0.00790; gpt-6.1-terra

- **partial**: In 2019, how did Kenyan counties compare in the estimated share of residents living more than 60 minutes from the nearest hospital or clinic?
  - Compare county population shares above a travel-time threshold.. A common threshold makes geographic differences in modeled access easier to compare.
  - Estimated residential population: Kenya - Population Counts (`hdx:worldpop-population-counts-for-kenya`); good; open; found=True
  - Modeled travel time to nearest hospital or clinic: Malaria Atlas Project Accessibility to Healthcare 2019 (Walking Only) (`gee:projects/malariaatlasproject/assets/accessibility/accessibility_to_healthcare/2019_walking_only`); good; open; found=True
- **partial**: In Kenya in 2019, how did the estimated population over 60 minutes from a hospital or clinic differ between walking-only and combined travel modes?
  - Compare walking-only and combined-mode travel times.. The comparison shows how modeled access varies by travel mode, not actual journeys.
  - Estimated residential population: Kenya - Population Counts (`hdx:worldpop-population-counts-for-kenya`); good; open; found=True
  - Modeled walking-only travel time to nearest hospital or clinic: Malaria Atlas Project Accessibility to Healthcare 2019 (Walking Only) (`gee:projects/malariaatlasproject/assets/accessibility/accessibility_to_healthcare/2019_walking_only`); good; open; found=True
  - Modeled combined-mode travel time to nearest hospital or clinic: Malaria Atlas Project Accessibility to Healthcare 2019 (Walking Only) (`gee:projects/malariaatlasproject/assets/accessibility/accessibility_to_healthcare/2019_walking_only`); good; open; found=True
- **partial**: In 2026, which Kenyan counties had the largest estimated populations more than five kilometers in straight-line distance from a mapped clinic?
  - Compare county populations beyond a straight-line distance threshold.. This identifies potentially underserved areas, though mapped clinics may be incomplete and straight-line distance is not travel distance.
  - Estimated residential population: Kenya - Spatial Distribution of Population (2015-2030) (`hdx:worldpop-population-counts-2015-2030-ken`); good; open; found=True
  - Mapped clinic locations: Health Facilities of Kenya (`ogm:org.humdata/hdx-5c4269c9-1c94-4f37-a415-1d443e8873f9`); good; open; found=True

## draft-3-fit

How is forest loss changing the Amazon? (fit)

20.6 s; $0.00670; gpt-6.1-terra

- **partial**: How did annual tree-cover loss differ between Rondônia and Acre, Brazil, from 2001 to 2024, relative to their tree cover in 2000?
  - Compare forest loss across two Amazon states.. Comparing loss relative to initial tree cover accounts for differences in the states’ forested area.
  - Annual tree-cover loss: Amazon deforestation frontier (`gl:amazon-deforestation-frontier-rondonia`); good; open; found=True
  - Tree cover in 2000: not found
- **partial**: In Rondônia, Brazil, how did burned area differ between places with and without tree-cover loss during 2001–2024?
  - Examine the relationship between fire and tree-cover loss.. The comparison explores whether fire and tree-cover loss occur in the same places without assuming either causes the other.
  - Annual tree-cover loss: Amazon deforestation frontier (`gl:amazon-deforestation-frontier-rondonia`); good; open; found=True
  - Burned area: MapBiomas Fire (Fogo): burned area in Brazil since 1985 (`cur:mapbiomas_fire`); good; open; found=True
- **partial**: In Rondônia, Brazil, how did tree-cover loss from 2001 to 2023 vary across areas classified by their dominant driver of forest loss?
  - Compare loss by mapped driver category.. Mapped driver categories allow a testable comparison, though they are modeled classifications rather than direct proof of causes.
  - Annual tree-cover loss: Amazon deforestation frontier (`gl:amazon-deforestation-frontier-rondonia`); good; open; found=True
  - Dominant forest-loss driver: WRI/Google DeepMind Global Drivers of Forest Loss 2001-2023 v1.1 (`gee:projects/landandcarbon/assets/wri_gdm_drivers_forest_loss_1km/v1_1_2001_2023`); good; open; found=True

## draft-3-focused

How is forest loss changing the Amazon? (focused)

20.2 s; $0.00650; gpt-6.1-terra

- **partial**: How did annual tree-cover loss in Rondônia compare between 2001–2012 and 2013–2024?
  - Focus on changes in annual tree-cover loss.. Comparing periods shows whether the pace of loss changed.
  - Tree-cover loss year: Amazon deforestation frontier (`gl:amazon-deforestation-frontier-rondonia`); good; open; found=True
  - Baseline tree-cover density: not found
- **partial**: How did tree-cover loss differ between burned and unburned areas of Rondônia during 2001–2024?
  - Compare loss in burned and unburned areas.. The comparison examines the spatial overlap of fire and tree-cover loss without assuming that fire caused it.
  - Tree-cover loss year: Amazon deforestation frontier (`gl:amazon-deforestation-frontier-rondonia`); good; open; found=True
  - Annual burned area: MapBiomas Fire (Fogo): burned area in Brazil since 1985 (`cur:mapbiomas_fire`); good; open; found=True
- **partial**: Which mapped drivers were associated with the most tree-cover loss in Rondônia during 2001–2023?
  - Compare loss across mapped driver categories.. This comparison identifies prominent modeled driver categories, though their local accuracy should be checked.
  - Dominant forest-loss driver: WRI/Google DeepMind Global Drivers of Forest Loss 2001-2023 v1.1 (`gee:projects/landandcarbon/assets/wri_gdm_drivers_forest_loss_1km/v1_1_2001_2023`); good; open; found=True
  - Tree-cover loss year: Amazon deforestation frontier (`gl:amazon-deforestation-frontier-rondonia`); good; open; found=True

## draft-3-method

How is forest loss changing the Amazon? (method)

11.6 s; $0.00610; gpt-6.1-terra

- **partial**: How did annual tree-cover loss in Rondônia, in the Brazilian Amazon, change from 2001 to 2024 when comparing the first and second halves of the period?
  - Compare annual loss across two periods.. Comparing periods reveals whether the pace of tree-cover loss changed over time.
  - Annual tree-cover loss: Amazon deforestation frontier (`gl:amazon-deforestation-frontier-rondonia`); good; open; found=True
  - Baseline tree cover: not found
- **partial**: In Rondônia, how did the amount of tree-cover loss on land burned in the same year compare with loss on unburned land from 2001 to 2024?
  - Compare loss on burned and unburned land.. Overlaying annual loss and burned-area maps describes their spatial overlap without assuming fire caused the loss.
  - Annual tree-cover loss: Amazon deforestation frontier (`gl:amazon-deforestation-frontier-rondonia`); good; open; found=True
  - Annual burned area: MapBiomas Fire (Fogo): burned area in Brazil since 1985 (`cur:mapbiomas_fire`); good; open; found=True
- **partial**: How did the mapped area of tree-cover loss in Rondônia differ by dominant loss driver during 2001–2023?
  - Compare mapped loss by dominant driver.. Grouping loss by mapped driver distinguishes reported patterns while recognizing that driver classifications are modeled.
  - Tree-cover loss area: Amazon deforestation frontier (`gl:amazon-deforestation-frontier-rondonia`); good; open; found=True
  - Dominant tree-cover loss driver: WRI/Google DeepMind Global Drivers of Forest Loss 2001-2023 v1.1 (`gee:projects/landandcarbon/assets/wri_gdm_drivers_forest_loss_1km/v1_1_2001_2023`); good; open; found=True

## draft-3-specific

How is forest loss changing the Amazon? (specific)

19.9 s; $0.00630; gpt-6.1-terra

- **partial**: How did annual tree-cover loss in Rondônia, in the Brazilian Amazon, compare between 2001–2012 and 2013–2024?
  - Compare annual loss across two periods.. This comparison makes changes in the pace of tree-cover loss measurable.
  - Year of tree-cover loss: Amazon deforestation frontier (`gl:amazon-deforestation-frontier-rondonia`); good; open; found=True
  - Baseline tree cover: not found
- **partial**: How did tree-cover loss in Rondônia, in the Brazilian Amazon, differ between areas that burned and did not burn during 2001–2024?
  - Compare loss in burned and unburned areas.. The comparison describes where loss and fire overlap without assuming that fire caused the loss.
  - Tree-cover loss: Amazon deforestation frontier (`gl:amazon-deforestation-frontier-rondonia`); good; open; found=True
  - Burned area: MapBiomas Fire (Fogo): burned area in Brazil since 1985 (`cur:mapbiomas_fire`); good; open; found=True
- **partial**: How did tree-cover loss in Rondônia, in the Brazilian Amazon, vary among mapped dominant loss drivers during 2001–2023?
  - Compare loss across mapped driver categories.. Mapped driver categories offer a testable comparison, though their classifications are model estimates.
  - Tree-cover loss: Amazon deforestation frontier (`gl:amazon-deforestation-frontier-rondonia`); good; open; found=True
  - Dominant forest loss driver: WRI/Google DeepMind Global Drivers of Forest Loss 2001-2022 v1.0 (`gee:projects/landandcarbon/assets/wri_gdm_drivers_forest_loss_1km/v1_2001_2022`); good; open; found=True

## draft-4-fit

Does public transport help people find jobs in London? (fit)

13.2 s; $0.00470; gpt-6.1-terra

- **partial**: In 2021, did London neighbourhoods closer to Underground stations have higher employment rates than neighbourhoods farther away?
  - Focus on station proximity and employment rates.. This tests an area-level association, but neighbourhood employment data and matching station coverage must be verified.
  - Employment rate: not found
  - Underground station locations: London Underground lines and stations (`gl:london-underground-lines-and-stations`); partial; open; found=True
- **gaps**: In 2021, did London neighbourhoods within 30 minutes of a Jobcentre by public transport have lower unemployment rates than those outside that reach?
  - Compare Jobcentre reachability and neighbourhood unemployment.. Jobcentre reachability offers a transport comparison relevant to job seeking, but matching unemployment data and coverage need verification.
  - Unemployment rate: EU regional unemployment (`gl:eu-regional-unemployment`); poor; open; found=False
  - Public transport reachability to Jobcentres: not found
- **partial**: In 2021, did neighbourhood employment rates vary with Underground station proximity within London boroughs?
  - Compare neighbourhoods within boroughs.. Within-borough comparisons may reduce differences between boroughs, but employment data and matching station coverage must be verified.
  - Employment rate: not found
  - Underground station locations: London Underground lines and stations (`gl:london-underground-lines-and-stations`); partial; open; found=True

## draft-4-focused

Does public transport help people find jobs in London? (focused)

10.1 s; $0.00440; gpt-6.1-terra

- **partial**: Do London neighbourhoods nearer Underground stations have higher employment rates than those farther away?
  - Focus on station proximity and employment rates.. This compares area-level employment, but a matching employment dataset is still needed.
  - Underground station locations: London Underground lines and stations (`gl:london-underground-lines-and-stations`); partial; open; found=True
  - Employment rate: not found
- **partial**: Are unemployment rates lower in London neighbourhoods within a 30-minute public transport journey of a Jobcentre Plus than in those outside?
  - Compare Jobcentre access and neighbourhood unemployment.. Jobcentre access is a relevant comparison, but matching unemployment data and dates need verification.
  - Public transport reachability of Jobcentre Plus: GB Jobcentre Plus_WFL1 (`hub:5a28fb0795324595bbcf6a12582bb1f3`); good; open; found=True
  - Unemployment rate: EU regional unemployment (`gl:eu-regional-unemployment`); good; open; found=True
- **partial**: Are there more advertised job vacancies near London Underground stations than farther away?
  - Focus on vacancies near Underground stations.. Vacancies address opportunities rather than employment status, but suitable vacancy data and matching dates are needed.
  - Underground station locations: London Underground lines and stations (`gl:london-underground-lines-and-stations`); partial; open; found=True
  - Advertised job vacancies: not found

## draft-4-method

Does public transport help people find jobs in London? (method)

11.8 s; $0.00530; gpt-6.1-terra

- **partial**: Across London boroughs in the same period, how do employment rates compare by distance from each borough centre to the nearest Underground station?
  - Compare borough employment rates by station proximity.. This tests an area-level association, but borough employment data and matching dates are not supplied in the catalog leads.
  - Employment rate: not found
  - Underground station locations: London Underground lines and stations (`gl:london-underground-lines-and-stations`); partial; open; found=True
- **partial**: Across London boroughs in the same period, how do unemployment rates compare by the share of each borough within a 30-minute public transport reach of a Jobcentre?
  - Compare unemployment by Jobcentre transport reach.. This examines access to job-search services, but borough unemployment data and the reach-area dates need verification.
  - Unemployment rate: EU regional unemployment (`gl:eu-regional-unemployment`); good; open; found=True
  - Jobcentre public transport reach: GB Jobcentre Plus_WFL1 (`hub:5a28fb0795324595bbcf6a12582bb1f3`); good; open; found=True
- **partial**: Across London boroughs in the same period, how do employment rates compare between boroughs with more and less rail network per square kilometre?
  - Compare employment rates by rail network density.. This offers a network-wide comparison, but employment data and matching network dates are not established by the catalog leads.
  - Employment rate: not found
  - Rail network length: jdatalondon20002016allraw8am (`hub:f87b62ba56a14be3b825e67527a0b872`); good; open; found=True

## draft-4-specific

Does public transport help people find jobs in London? (specific)

11.6 s; $0.00480; gpt-6.1-terra

- **partial**: In London, do employment rates differ between neighbourhoods closer to and farther from Underground stations in the same year?
  - Compare employment rates by station proximity.. Employment rates preserve the jobs focus, but neighbourhood-level data and matching station dates need verification.
  - Employment rate: not found
  - Underground station locations: London Underground lines and stations (`gl:london-underground-lines-and-stations`); partial; open; found=True
- **gaps**: In London, do job-finding rates differ between neighbourhoods within and beyond a 30-minute public transport journey to a Jobcentre in the same year?
  - Compare job-finding rates by Jobcentre accessibility.. Jobcentre accessibility is a relevant lead, but neighbourhood job-finding rates and matching dates require verification.
  - Job-finding rate: not found
  - Public transport reachability to Jobcentres: not found
- **partial**: In London, do unemployment rates differ between neighbourhoods near stations served by multiple Underground lines and those near stations served by one line?
  - Compare unemployment by Underground line connections.. Line connections offer a distinct transport comparison, but neighbourhood unemployment data and matching dates need verification.
  - Unemployment rate: EU regional unemployment (`gl:eu-regional-unemployment`); good; open; found=True
  - Underground stations and serving lines: London Underground lines and stations (`gl:london-underground-lines-and-stations`); partial; open; found=True

## draft-5-fit

Does drought reduce crop yields in India? (fit)

11.8 s; $0.00560; gpt-6.1-terra

- **partial**: How did cereal yields differ between drought and non-drought years in India from 2014 to 2021?
  - Focus on national cereal yields across years.. Country-level cereal yields are available, but an India drought measure must be identified.
  - Cereal yield: Cereal yield (kg per hectare) (`wb:AG.YLD.CREL.KG`); good; open; found=True
  - Drought: KBDI: Keetch-Byram Drought Index (`gee:UTOKYO/WTLAB/KBDI/v1`); good; open; found=True
- **partial**: How did maize yield per hectare vary with drought severity across Indian districts in 2022–23?
  - Specify district maize yields and drought severity.. District maize yields are listed for this period, but a comparable district drought measure remains to be identified.
  - Maize yield: India Index Numbers of Yield of Principal Crops (`agol:c9b38933ee4743e8954f759660c3f01d`); good; open; found=True
  - Drought severity: not found
- **partial**: In 2022–23, did Indian districts with greater drought severity have lower onion yields when districts were compared?
  - Compare drought severity and onion yields across districts.. The same-period comparison uses listed district onion yields, though district drought data must be located.
  - Onion yield: Onion Production:India Agriculture Statistics at District Level (`agol:8f360fd5a3c94286b458636b9594d962`); partial; open; found=True
  - Drought severity: not found

## draft-5-focused

Does drought reduce crop yields in India? (focused)

10.3 s; $0.00470; gpt-6.1-terra

- **partial**: In India, did maize yields differ between drought-affected and other districts in 2022–23?
  - Focus on district maize yields.. District maize yields are listed, but district drought data for the same period still need verification.
  - Maize yield: India Index Numbers of Yield of Principal Crops (`agol:c9b38933ee4743e8954f759660c3f01d`); good; open; found=True
  - Drought conditions: not found
- **partial**: In India, did onion yields differ between drought-affected and other districts in 2022–23?
  - Focus on district onion yields.. District onion yields are listed, but matching district drought data remain a gap.
  - Onion yield: Onion Production:India Agriculture Statistics at District Level (`agol:8f360fd5a3c94286b458636b9594d962`); partial; open; found=True
  - Drought conditions: not found
- **partial**: In India, were cereal yields lower in drought years than in other years from 2014 to 2021?
  - Focus on national cereal yields over time.. Country-year cereal yield data are listed, but a matching national drought measure needs verification.
  - Cereal yield: Cereal yield by country (`gl:cereal-yield-by-country`); good; open; found=True
  - Drought conditions: not found

## draft-5-method

Does drought reduce crop yields in India? (method)

9.2 s; $0.00480; gpt-6.1-terra

- **partial**: Across Indian districts in 2022–23, how did maize yields compare between drought-affected and other districts?
  - Compare maize yields across districts by drought status.. The comparison uses district maize yields, but a matching Indian district drought measure must be located.
  - Maize yield: India Index Numbers of Yield of Principal Crops (`agol:c9b38933ee4743e8954f759660c3f01d`); good; open; found=True
  - Drought status: not found
- **partial**: Across Indian districts in 2022–23, was drought severity associated with onion yield?
  - Examine the district-level drought severity and onion yield relationship.. This tests a graded association, although a matching district drought severity measure is not identified in the catalog leads.
  - Onion yield: Onion Production:India Agriculture Statistics at District Level (`agol:8f360fd5a3c94286b458636b9594d962`); partial; open; found=True
  - Drought severity: not found
- **partial**: In India from 2014 to 2021, how did national crop yield indices compare between drought years and other years?
  - Compare national yield indices across drought and other years.. A national year-by-year comparison is feasible if matching drought data and yield-index coverage can be confirmed.
  - Crop yield indices: India Index Numbers of Yield of Principal Crops (`agol:c9b38933ee4743e8954f759660c3f01d`); good; open; found=True
  - Drought status: not found

## draft-5-specific

Does drought reduce crop yields in India? (specific)

10.5 s; $0.00490; gpt-6.1-terra

- **partial**: Across Indian districts, were maize yields lower in drier financial years from 2022–23 to 2024–25?
  - Compare district maize yields across wetter and drier years.. District maize yields are listed, but a matching drought measure must be found and coverage verified.
  - Maize yield: India Index Numbers of Yield of Principal Crops (`agol:c9b38933ee4743e8954f759660c3f01d`); good; open; found=True
  - Drought severity: not found
- **partial**: In 2022–23, did Indian districts experiencing more severe drought have lower onion yields than other districts?
  - Compare onion yields across districts in one year.. The onion yield lead supports a district comparison, but matching drought data must be found.
  - Onion yield: Onion Production:India Agriculture Statistics at District Level (`agol:8f360fd5a3c94286b458636b9594d962`); partial; open; found=True
  - Drought severity: not found
- **partial**: From 2014 to 2021, were India's national cereal yields lower in years with more severe drought?
  - Compare national cereal yields across drought years.. Country-level cereal yields are listed, but a comparable national drought measure and annual coverage need verification.
  - Cereal yield: Cereal yield (kg per hectare) (`wb:AG.YLD.CREL.KG`); good; open; found=True
  - Drought severity: not found

## after-gap-fit

Did neighborhood green space reduce individual hospital admissions in Dhaka in 2020? (fit)

20.8 s; $0.01200; gpt-6.1-terra

- **gaps**: In 2020, did hospital admission rates differ between Dhaka neighborhoods with more and less vegetation cover?
  - Compare neighborhood rates rather than individual admissions.. This avoids individual-level and causal claims, but neighborhood admission data are not identified in the catalog.
  - Vegetation cover: not found
  - Hospital admissions: not found
  - Population: Bangladesh - Population Counts (`hdx:worldpop-population-counts-for-bangladesh`); good; open; found=True
- **gaps**: In 2020, how did respiratory hospital admission rates vary with the percentage of vegetation cover across Dhaka neighborhoods?
  - Specify respiratory admissions and percentage vegetation cover.. A defined diagnosis group and exposure measure make the comparison testable, though neighborhood diagnosis data are not identified.
  - Vegetation cover percentage: not found
  - Respiratory hospital admissions: not found
  - Population: Bangladesh - Population Counts (`hdx:worldpop-population-counts-for-bangladesh`); good; open; found=True
- **gaps**: In 2020, did the relationship between neighborhood vegetation cover and hospital admission rates differ between children and older adults in Dhaka?
  - Compare children and older adults.. The comparison examines potentially affected age groups, but age-specific neighborhood admissions and population counts need verification.
  - Vegetation cover: not found
  - Hospital admissions by age: not found
  - Population by age: Bangladesh - Age and Gender Structures (2015-2030) (`ogm:org.humdata/hdx-15af697d-75b5-4f68-8883-1868f05e70c9`); good; open; found=True

## after-gap-specific

Did neighborhood green space reduce individual hospital admissions in Dhaka in 2020? (specific)

18.3 s; $0.01090; gpt-6.1-terra

- **partial**: In Dhaka in 2020, were neighborhood hospital admission rates associated with the percentage of land covered by trees?
  - Compare admission rates with neighborhood tree cover.. Tree cover is measurable, but neighborhood-level admission data were not identified.
  - Hospital admissions: not found
  - Population: Bangladesh - Population Counts (`hdx:worldpop-population-counts-for-bangladesh`); good; open; found=True
  - Tree cover: Global 30m Landsat Tree Canopy Cover v4 (`geec:global-tcc`); partial; open; found=True
- **partial**: In Dhaka in 2020, were neighborhood respiratory hospital admission rates associated with the percentage of land covered by vegetation?
  - Focus on respiratory admissions and vegetation cover.. This tests a specific health outcome, but diagnosis-specific neighborhood admission data were not identified.
  - Respiratory hospital admissions: not found
  - Population: Bangladesh - Population Counts (`hdx:worldpop-population-counts-for-bangladesh`); good; open; found=True
  - Vegetation cover: ESA WorldCover Sentinel-2 yearly NDVI percentiles composite 2020, 10 meter COG format (`stac:terrascope/esa-worldcover-ndvi-10m-2020-v1`); good; open; found=True
- **partial**: In Dhaka in 2020, were neighborhood cardiovascular hospital admission rates associated with the percentage of land covered by trees?
  - Compare cardiovascular admissions with tree cover.. This examines a different health outcome, but diagnosis-specific neighborhood admission data were not identified.
  - Cardiovascular hospital admissions: not found
  - Population: Bangladesh - Population Counts (`hdx:worldpop-population-counts-for-bangladesh`); good; open; found=True
  - Tree cover: Global 30m Landsat Tree Canopy Cover v4 (`geec:global-tcc`); partial; open; found=True

## after-rich-fit

How was tree canopy related to summer surface temperature across Connecticut census tracts in 2020? (fit)

10.6 s; $0.00630; gpt-6.1-terra

- **ready**: How did average summer surface temperature vary with tree canopy percentage across Connecticut census tracts in 2020?
  - Focus on canopy and surface temperature.. A two-measure comparison directly addresses the original question without relying on poorly covered factors.
  - Tree canopy cover percentage: USFS Tree Canopy Cover v2025-6 (CONUS and OCONUS) (`gee:projects/gtac-data-publish/assets/TCC/Product_Version/2025-6`); good; open; found=True
  - Summer land surface temperature: Landsat Collection 2 Level-2 (`pc:landsat-c2-l2`); good; open; found=True
- **ready**: Did the relationship between tree canopy percentage and summer surface temperature differ between Connecticut census tracts with high and low social vulnerability in 2020?
  - Compare the relationship across social vulnerability levels.. The comparison examines whether the tract-level relationship varies across communities with different vulnerability levels.
  - Tree canopy cover percentage: USFS Tree Canopy Cover v2025-6 (CONUS and OCONUS) (`gee:projects/gtac-data-publish/assets/TCC/Product_Version/2025-6`); good; open; found=True
  - Summer land surface temperature: Landsat Collection 2 Level-2 (`pc:landsat-c2-l2`); good; open; found=True
  - Social vulnerability index: CDC/ATSDR Social Vulnerability Index (`cur:svi`); good; open; found=True
- **ready**: Across Connecticut census tracts in summer 2020, how did the relationship between tree canopy percentage and average surface temperature vary with impervious surface percentage?
  - Compare canopy-temperature relationships by impervious surface percentage.. This tests whether the association differs across levels of a measurable land-cover characteristic; 2020 impervious coverage should be verified.
  - Tree canopy cover percentage: USFS Tree Canopy Cover v2025-6 (CONUS and OCONUS) (`gee:projects/gtac-data-publish/assets/TCC/Product_Version/2025-6`); good; open; found=True
  - Summer land surface temperature: Landsat Collection 2 Level-2 (`pc:landsat-c2-l2`); good; open; found=True
  - Impervious surface percentage: CT ECO (UConn): orthophotos, lidar, land cover (`cur:cteco`); good; open; found=True

## after-rich-specific

How was tree canopy related to summer surface temperature across Connecticut census tracts in 2020? (specific)

10.9 s; $0.00630; gpt-6.1-terra

- **ready**: How did mean June–August 2020 surface temperature differ between Connecticut census tracts in the highest and lowest quarters of 2020 tree canopy cover?
  - Compare highest and lowest canopy quarters.. A contrast between canopy groups makes the temperature difference directly measurable.
  - Tree canopy cover percentage: USFS Tree Canopy Cover v2025-6 (CONUS and OCONUS) (`gee:projects/gtac-data-publish/assets/TCC/Product_Version/2025-6`); good; open; found=True
  - Land surface temperature: Landsat Collection 2 Level-2 (`pc:landsat-c2-l2`); good; open; found=True
- **ready**: Across Connecticut census tracts in summer 2020, how did mean surface temperature vary with tree canopy percentage among tracts with similar impervious surface percentages?
  - Compare canopy within similar impervious-cover levels.. Accounting for impervious cover makes comparisons between differently wooded tracts more informative, though 2020 coverage needs verification.
  - Tree canopy cover percentage: USFS Tree Canopy Cover v2025-6 (CONUS and OCONUS) (`gee:projects/gtac-data-publish/assets/TCC/Product_Version/2025-6`); good; open; found=True
  - Land surface temperature: Landsat Collection 2 Level-2 (`pc:landsat-c2-l2`); good; open; found=True
  - Impervious surface percentage: CT ECO (UConn): orthophotos, lidar, land cover (`cur:cteco`); good; open; found=True
- **ready**: Did the difference in mean summer 2020 surface temperature between higher- and lower-canopy Connecticut census tracts vary by tract water-cover percentage?
  - Compare canopy-temperature differences across water-cover levels.. Water can have a distinct surface temperature, so stratifying by its coverage supports a fairer comparison; 2020 coverage needs verification.
  - Tree canopy cover percentage: USFS Tree Canopy Cover v2025-6 (CONUS and OCONUS) (`gee:projects/gtac-data-publish/assets/TCC/Product_Version/2025-6`); good; open; found=True
  - Land surface temperature: Landsat Collection 2 Level-2 (`pc:landsat-c2-l2`); good; open; found=True
  - Surface water cover percentage: CT ECO (UConn): orthophotos, lidar, land cover (`cur:cteco`); good; open; found=True
