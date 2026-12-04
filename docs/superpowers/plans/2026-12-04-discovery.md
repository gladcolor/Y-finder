# Source Discovery Implementation Plan

**Goal:** Implement CODEX_TASK_DISCOVER.md in the discover worktree, without commits or deployment.

**Architecture:** Reuse the bounded Harvester transport and refresh merging. Keep portal normalization and pagination in `portal_sources.py`, discovery and scoring in `portal_discovery.py`, private-data-free learning in `found.py`, and rolling inventory news in `catalog_news.py`.

**Spec:** `../codex_harvest/CODEX_TASK_DISCOVER.md`.

**Constraints:** Metadata only; safe public URLs; HTTPS drawable services; no keys or model calls; LF; protected files untouched. Execute inline using the supplied task as authorization.

## Tasks

- [x] Saved fixtures and failing tests for registries, connectors, quality gates, learned-card privacy, news and scheduling.
- [x] Generic paged Socrata, CKAN, CSW and Records connectors; bounded samples and per-portal limits. Failed or capped refreshes retain old records.
- [x] Weekly registry discovery; persistent candidates and quality measurements; require at least three distinct usable geospatial sample records, >=60% geospatial, >=50% extent, >=50% licensed, >=20% updated within two years, and >=50% spatial format or drawable service.
- [x] Learn only accepted live/web datasets with a positively checked link. Allowlist metadata, bounded atomic deduplicated storage with thread/process locking.
- [x] Persist incremental inventory differences and portal transitions; rolling day/week news, HTTP endpoint and conditional Catalog line.
- [x] Saturday discovery, Sunday portal harvesting, nightly found indexing; existing harvest lock and unit comments.
- [x] Time-limited live run, full tests and mutation check; record results in `docs/discovery-results.md`.

## Review focus

Private and redirect URLs; pagination cycles; malformed registry rows; empty samples and stale/unknown metadata; failed or capped refreshes; concurrent learned-card writers; expired news and multiple runs on one day. Tests must prove these behaviors.

## Decisions

Use live maintained upstream inventories: Socrata Discovery, CKAN Ecosystem Insights plus Datashades, QGIS MetaSearch national CSW/Records connections, and OGC Records implementations. Report unavailable registries explicitly. Fairly rotate bounded probes across families and oldest checked candidates. Scoring failures retain candidates for retry rather than rejecting on transient network errors.

Ruling: Keep the existing Sunday STAC/OGM/GIBS group and add a separate portal group, preserving the existing schedule regression test and per-family budgets. Keep first-of-month full refreshes, including discovery and found.

Ruling: Request ISO 19139 before Dublin Core for CSW, because live DC responses omit dates and distribution links. Prefer fileIdentifier over citation identifiers. Metadata self-links do not count as data formats or drawable services.

Ruling: Baseline the existing inventory before the first upkeep run so existing cards are not announced as today's additions. Learning has its own process/thread lock because web workers run while the harvest lock is held by upkeep.
