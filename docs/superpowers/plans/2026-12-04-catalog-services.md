# Catalog services implementation plan

Goal: implement CODEX_TASK_SERVICES.md using existing map events and session downloads.

Architecture: normalized services feed one shared adapter for validation, service preference,
dated raster templates and bounded GeoJSON requests. Existing GeoLibre presets remain compatible.

Constraints: HTTPS public hosts; validate redirects; six services per card; bounded downloads,
feature counts and request duration; LF files; no commits, deployment, keys or model calls.

- [x] Add failing normalization and GIBS fixture tests, implement harvest metadata and Sunday schedule.
- [x] Add failing adapter tests for templates, dates, HTTPS, redirects, bbox and feature/byte caps;
      implement yfinder/services.py and catalog.drawable_service integration.
- [x] Test and implement agent service preference, raster events, session vector storage and previews.
- [x] Harvest ogm, hdx, gibs locally, rebuild index, record per-source counts and ten live samples per kind.
- [x] Run full pytest, browser smoke where available, new HTTP-acceptance mutant and mutation suite.

Review focus: endpoint query strings; private redirects; ignored server limits; static GIBS layers;
previews whose card metadata comes directly from a recommendation.

Verification: 400 tests passed (one existing fixture warning); 33 mutants killed; browser smoke PASS.
Local index rebuilt: 602,179 cards. Live results: runtime/services-check.json.
