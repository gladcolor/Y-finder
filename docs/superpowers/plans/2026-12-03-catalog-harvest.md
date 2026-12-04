# Catalog harvest implementation plan

Goal: extend the existing catalog with public metadata, normalized JSONL and an optional SQLite FTS5 index.

Spec: CODEX_TASK.md supplied in the task scratch directory. Execute in the supplied repository, without commits or deployment.

Architecture: source adapters produce validated cards, an atomic index builder stores them on disk, and Catalog merges bounded FTS candidates with its existing BM25 candidates before fit reranking. JSONL checkpoints support interrupted harvests. Existing cards retain a ranking preference. No dataset downloads or model calls.

Alternatives: expanding in-memory BM25 would exceed the small server's memory budget; replacing it entirely would change existing ranking unnecessarily. The requested hybrid preserves current behavior without an index.

1. Add failing safety, normalizer, indexing, merging and app fallback tests. Save trimmed live API fixtures for all available sources.
2. Implement `yfinder/harvest.py` normalization and polite bounded HTTP transport; implement source adapters and resumable CLI in `scripts/harvest.py`.
3. Implement `yfinder/catalog_index.py` atomic FTS5 build, filterable search, browsing and id lookup. Integrate Catalog, app filters/counts and service URL propagation. Correct Earth Engine account text.
4. Run the complete test suite and unsafe URL mutant. Run every harvester with a one-hour source deadline, build the index and compare 20 demo-derived searches. Record counts, errors, omissions, samples, timings and rankings in runtime/harvest/REPORT.md.

Review focus: unsafe redirects and embedded URLs; malformed geometry/years; pagination caps and interruption checkpoints; unavailable index; duplicate records and curated ranking.

Completed: source adapters and resumable CLI, normalized JSONL, atomic FTS5 index, Catalog/API/agent integration, source buttons/counts and Earth Engine account text. Final corpus: 600,880 harvested cards plus 3,126 base cards. Validation: 341 passing tests, 31 mutation faults caught, browser smoke and all seven populated source filters checked. The full 20-query comparison, source counts, timings, samples and omissions are in `runtime/harvest/REPORT.md`.

Limits honored: Hub stopped at its one-hour aggregate budget with a saved checkpoint; four OGM archives exceeded 100 MiB; STAC endpoints and static traversal limits are recorded; Source Cooperative was skipped after public listing discovery failed. No commits, push or deployment.
