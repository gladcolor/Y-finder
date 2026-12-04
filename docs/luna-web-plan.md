# Luna web implementation plan

The supplied task is the implementation specification. No commits, deployment, model picker, or edits to the excluded files.

1. Add regression tests for separate Terra/Luna selection, source-only search results, public page reads including redirects, provider routing, and side costs. Run them before implementation.
2. Extend models.current(family="terra") and refresh with independent state, pins and background lookup; retain existing Terra interfaces for compatibility.
3. Add Luna Responses searches and bounded local HTML reads to websearch.py. Reuse sources._public_host for both http and https. Preserve DeepSeek and the explicit openai provider.
4. Collect Luna usage within each tool execution, including failures after billing, and merge it into run_turn usage/logs without charging Luna tokens at Terra rates. Count built-in search calls for both providers.
5. Add two safeguard mutants; run the full suite, mutation checker and UI smoke.
6. Run the six requested live chat turns against the specified catalog. Save reproducible evidence and an assessment in docs/luna-web-results.md.

Review focus: malformed JSON after a billed search; private redirect targets; cited but unsourced invented URLs; concurrent turn cost isolation; preserving explicit watch models and Terra callers.
