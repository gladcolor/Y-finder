# Paid data search

Use the existing chat turn, catalog filters, recommendation cards and Luna search. No separate pipeline or new toolbar is needed.

1. Test paid mode validation, turn isolation, the no-graph guard and paid search provenance with mocked clients.
2. Add turn-only instructions and optional web focus without changing URL checks.
3. Add the Data row and once-per-question chat gap note. Preserve mode and tags in saves and demos.
4. Extend demo access checks and record only mobility_health against the live index.
5. Measure three normal/paid pairs, inspect product links and document costs and limitations.
6. Run full pytest, all mutation checks and browser smoke checks.

Review focus: paid instructions must not leak to later turns; model-written unsourced URLs must stay excluded; failed turns must not show invitations; open picks and existing access routes must survive.
