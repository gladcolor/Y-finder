# Question refinement

The implementation follows CODEX_TASK_REFINE.md. Researchers can improve a draft before searching, or refine the restated graph question after a successful graph-changing turn. Eight directions share a streaming assistant card, with catalog checks shown separately from the model's advice.

## Architecture and plan

- [x] Add `yfinder/refine.py`: strict structured candidates, session context, bounded concurrent catalog checks, readiness rules, server-owned hints and logging. Test validation, trust boundaries, fit and streaming with fakes first.
- [x] Connect the SSE endpoint, independent limits, session result retention and the chat hint. Preserve existing chat behavior when no valid hint exists.
- [x] Add cards, branches, history replay, the preference toggle, rough examples and a four-step accessible tour using the existing UI styles. Test with browser fakes at desktop and phone sizes.
- [x] Extend recording and playback for a refinement demo. Run live candidate and follow-through checks against the read-only live catalog; select four varied starters from six candidates.
- [x] Run the complete tests, mutation checks and browser smoke checks. Inspect every requested screenshot and document measurements and unresolved limits.

## Design choices

A separate refinement module keeps the single structured model call independent of the chat tool loop. Reusing the chat loop would add latency and let model decisions replace the required deterministic checks. The existing catalog and `fit.assess` remain authoritative, with an additional measure-relevance gate so a place-name match alone cannot count as data. No catalog ranking constants change.

Results live in `Session.refines`, capped at ten, and carry opaque IDs. A browser can submit an ID and index only; proposed scope and sources are read exclusively from that session's stored result. Reloaded cards remain actionable as text even after a server session expires; an expired hint is ignored rather than trusted from browser storage.

The data check has a twelve-second shared budget and a bounded worker pool. Timed-out needs stay explicitly unchecked and cannot become ready. Unknown extent is reported as unknown. Ready requires all needs found with good fit in area, time and detail; partial includes incomplete coverage or unknown metadata dimensions. This conservative interpretation avoids calling an unspecified geographic unit ready. Access is displayed separately and never silently equated with open data.

Cards preserve their original version indices while sorting checked versions by readiness. Earlier cards stay usable; only the newest post-answer direction row stays active. Preference-off hides entry points but preserves cards and branches. Tour state and preference use separate `yf_` localStorage keys.

## Constraints and review focus

Work stays in this worktree. No commits, deployments, key-file reads, edits to handoff/README/design.html, or changes to existing demos. Use the supplied Python interpreter. Review malformed input, cross-session hints, incomplete model output, failed/slow geocodes, catalog false positives, interrupted streams, expired sessions, reloads and narrow layouts.

## Interfaces as built

`POST /api/refine` accepts `sid`, an 8 to 600 character `question`, one of eight `direction` keys and a boolean `draft`. It applies the existing access-code check. Configurable defaults are 80 refinements per IP per hour (`YFINDER_REFINE_RATE_PER_HOUR`) and 1,200 daily (`YFINDER_REFINE_DAILY_CAP`); chat counters remain separate. A dedicated session lock rejects overlapping refinements with 409 and protects active sessions from eviction. SSE begins with `session`, then `refine_candidates`, one `refine_check` for each original index, then `done`. Failed streams emit an error and release the lock; failed model calls are logged with available usage.

The model uses `models.current()`, low effort, strict JSON Schema, no tools and a 3,400 output-token cap. A local structural validator enforces the schema without a new dependency and checks word limits. Catalog leads, enriched with dates and detail, ground draft suggestions; topic-specific supplementary queries prevent the first lexical hits from dominating the question. The existing `sources.geocode` cache and lock retain Nominatim's one-request-per-second behavior. Same-place scope boxes are reused. Eight shared workers and sixteen queued slots bound checks across requests. The twelve-second check budget begins after candidates are emitted; unfinished checks become explicit gaps and late workers cannot mutate the saved result.

`POST /api/chat` accepts only a refinement ID and version index as a hint. `run_turn` resolves that pair in the session and appends the stored direction, parent question, proposed scope and checked source refs/fit. The sources must still be verified by the full search. A browser-supplied scope, version or source list never supplies the note. Trusted demo files can restore their stored refinements; ordinary browser restore does not.

History uses `{r: {question, direction, draft}, ev: [...]}` for cards. Normal chat turns optionally carry a display tag. Cards keep original indices while sorting by readiness. Used answer rows are invalidated during live sends and history replay, including failed and non-graph turns. Local keys are `yf_refine` (default on) and `yf_tour_seen`. A first-visit tour is suppressed for restores, demo/watch URLs and `window.YF_TEST` or `?test`; Escape marks it seen. The last step's checkbox shares the real preference and its demo button plays `refine_student`.

## Verification and artifacts

The live audit tests six candidates in four directions and two searched questions in two directions, with retained raw streams for three prompt rounds. The final report is `docs/refine_results.md`. Two full searches from ready versions retained the proposed area, years and unit and at least one checked source. The recorded Kenya student demo chooses a partial version, retains both checked source leads, and refines again after searching. The other cases and recordings remain unchanged.

Browser smoke checks exercise first visit/Skip/reload, all tour steps and its checkbox, card sorting, Edit, branching, reloaded Search, trusted ID/index requests, direction tags, toggle visibility, failed/non-graph row suppression, history invalidation and actual demo playback. Existing map, style, history, feedback and phone checks also run. Screenshots are in `runtime/refine_check/`: `{desktop,wide,phone}-tour-{1,2,3,4}.png`, `{desktop,wide,phone}-card.png`, and `{desktop,wide,phone}-row.png`. All eighteen were visually inspected. Phone cards scroll within the sheet; no new controls overlap or extend horizontally. An initial phone test accidentally retained desktop history; it was corrected before final capture.

Saved catalog fixtures cover ready, partial and gaps. Further tests cover validation, rates/access/locks, context coverage and exploration, schema parsing, deadline fallbacks, retention limits, geocode reuse/failure, cross-session hints and logging failures. Two added mutants force missing data to ready and trust browser version contents; both are killed. Independent review found measure-qualifier and history-replay defects, now covered by regressions.

Final verification: `python -m pytest -q` passed 454 tests (one pre-existing shapefile fixture header warning); `scripts/mutation_check.py` killed all 37 mutants; `scripts/ui_smoke.py` passed the new and existing checks with no script errors; `git diff --check` passed. No commit, push or deployment was performed.

## Remaining limits

Catalog metadata can omit dates, spatial detail or specific variables; this keeps a candidate partial or a need missing rather than promising a result. Measure relevance is conservative rules over metadata, not inspection of every underlying file. A full search remains necessary for bands, licensed access and year-specific products. Timed-out network workers may finish in the background but occupy bounded slots and cannot revise emitted checks. An expired or evicted refinement ID provides no chat hint, while its displayed question remains searchable. Recorded scope and sources are leads for analysis, not evidence of a causal effect.
