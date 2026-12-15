# Licensed cards

Cards for **paid, licensed and restricted** datasets (source "Licensed", ids `lic:...`). A card is
metadata only: what the data are, where, when, how detailed, and how to get access. Y-finder never buys, downloads or
stores the data, and a card never shows a price.

## Rules (short form of CARD_SPEC)

- One card per product, not per vendor, version or year. Fields, in this order: `id`, `kind` ("dataset"), `title`,
  `provider`, `distributor`, `description`, `keywords`, `access`, `access_class`, `url`, `region`, `time`, `t0`, `t1`,
  `unit`, `res_m`, `type`, `license`, `license_url`, `pricing_url`, `sample_url`, `yale_note`, `checked_on`,
  `provenance`. Unknown facts are `null`, never guessed.
- `id` is unique and starts `lic:` (a-z, 0-9, `_`). `access_class` is `paid`, `request` or `yale` (`yale` only when a
  Yale page confirms the subscription, and then `yale_note` says how to get it).
- The description is the collector's own words, plain English, at most 350 characters, no superlatives. `access` is at
  most 250 characters. `license` is "proprietary" or "restricted-use" (or an SPDX/STAC value).
- All links are https. `checked_on` is the day the sources were read. `provenance` is
  `{"method": "public page read" | "search results and third-party pages", "from": [urls]}`.
- **No prices.** No currency symbol or code next to a number, no "per month" or "per year" with a number, no discounts.
  Store `pricing_url` instead.
- **Blocked domains are never requested** (their robots rules or terms forbid automated reading): `datarade.ai`,
  `costar.com`, `placer.ai`, `aws.amazon.com`, `advanresearch.com`, `veraset.com`, `cuebiq.com`, `spectus.ai`,
  `azira.com`, `inrix.com`, `data-axle.com`, `capellaspace.com`, `umbra.space`, `app.snowflake.com`. A card may link to
  such a site (its `url`, `pricing_url`). A card whose `provenance.method` is "public page read" may not name one in
  `provenance.from`; a card built from search results may, because it only cites where a snippet came from. The list is `NO_FETCH_DOMAINS` in
  `yfinder/licensed.py`, the only place it is written.
- No duplicates: no repeated id, no identical title plus provider, and no `url` shared with a different provider or with
  an existing catalog card. Two products of one vendor may share its product page, and sibling products with almost the
  same title (NLSY79 and NLSY97) are allowed; both give warnings only.

## How the app treats them

- They live in `catalog.json` like curated cards, so keyword search, the vectors (the nightly `scripts/harvest.py
  --embed` run embeds every card of the catalog) and the Catalog chips (Paid, Yale access, Request) see them.
- Ranking: no curated boost; no version grouping. With access "any" a list holds at most two licensed cards, each below
  the best open card and only if it scores at least `MIN_ANY` of that card, so a stray word match does not bring one in
  (`MAX_ANY`, `licensed.cap_any`, `licensed.settle_any`). With access paid, yale or request, or the
  source "Licensed", they rank like any card (the chat's paid-data mode asks with those filters).
- A pick that comes from a licensed card is verified by the catalog; no link is opened for it. Every request made through
  the `requests` library refuses a blocked domain (`licensed.install_guard`, installed when `yfinder` is imported), and
  the link checks, the assistant's page reader, the browser and the build skip them explicitly.
- Display: cards show the source "Licensed", small links "Pricing", "Terms" and "Sample" when the card has them, and
  "checked <date>". The full research guide lists the pricing and terms links.

## Adding cards

1. Write the cards into a file `{"cards": [...]}` (the collectors' files are in `E:/tmp/yf_paid/`).
2. Validate: `python scripts/check_licensed.py file1.json file2.json`. Fix every ERROR (warnings are advice). Duplicates
   among files are found when you pass all the files in one call.
3. Review the cards by eye, then copy them into `yfinder/data/licensed.json` (`{"cards": [...]}`; it is the only file
   you edit by hand). Validate it too: `python scripts/check_licensed.py yfinder/data/licensed.json`.
4. Merge into the catalog without a rebuild: `python scripts/merge_licensed.py` (`--dry-run` first if you like). It
   validates, drops every `lic:` card in `yfinder/data/catalog.json`, adds the current ones after the curated cards and
   updates `meta.counts` (`licensed`, `total`). Nothing else changes. A full `scripts/build_catalog.py` run does the same.
5. Run the tests, commit `licensed.json` and `catalog.json`, deploy. The next nightly run embeds the new cards.

## The first collection (December 14, 2026)

134 cards, collected by AI agents from public pages and reviewed by sample, not one by one. 96 come from pages that were
read; 38 come from search results and third-party pages, because the vendor's site does not allow automated
reading or did not answer (`provenance.method` says which). Which of the Dewey products Yale's subscription covers could
not be confirmed, so all of them are marked paid. Not collected: Datarade, AWS Marketplace and Snowflake listings.

## Dewey's product list (December 15, 2026)

Dewey publishes one page per product, listed in https://www.deweydata.io/sitemap.xml under `/doi/` (239 pages: 199 current
products, 35 withdrawn, 4 replaced, 1 empty; each page says so). To refresh, read those pages slowly, skip products with a
"no longer" notice, and compare. Cards link to the product's DOI where the product has one; Cotality, Data Axle, GapMaps
and Lightcast have none, and neither do Construction Monitor's permits and the Serif Health card, which covers four
products. Added then: 14 products with a place (148 cards in all). Left out: products without one (bond prices, analyst
estimates, web traffic, IP registries) and the many breakouts of one panel.
