# Discovery round 2 implementation plan

Goal: target geospatial metadata, keep learning off the answer path, and advance bounded harvests across runs.

Spec: CODEX_TASK_DISCOVER2.md in the adjacent codex_harvest directory.

Constraints: work in this worktree; task Python only; LF; no commits, deployment, keys, models or protected-file edits.

- [x] Add failing tests for asynchronous recommendation checks, positive-only learning and privacy.
- [x] Reuse positive link evidence in a bounded background worker, preserving dead-link marking.
- [x] Add fixture tests for CKAN spatial filters/counts and Socrata geometry queries/SODA extent caching.
- [x] Target samples and harvesting, retain protocol totals and sample titles, require at least 20 records when totals exist.
- [x] Add tests for persistent page cursors, partial-page failures and per-family caps; implement fair resumable harvesting.
- [x] Set Saturday discovery to 300 probes and 2700 seconds; prioritize national/regional and known spatial counts while retaining rotation.
- [x] Run network discovery and normal-cap harvesting, inspect 20 cards, document honest approval/rejection evidence.
- [x] Run complete suite and mutation checks; review diff and LF; update discovery-results.md.

Review focus: blocked/redirected links must not become learned cards; schema names must be validated before SODA; page failures must replay safely; later portals must not starve; unknown totals must remain unknown.

Ruling: existing synchronous link tests must wait explicitly for the new worker; their dead-link and privacy assertions remain intact.

Execution evidence: 300 distinct portals; 25 approved; 13,278 audited cards; 20-card manual inspection; 463 tests passed; all 36 mutants killed. Full findings and operational limits are in docs/discovery-results.md.
