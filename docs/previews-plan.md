# Catalog previews implementation plan

The supplied CODEX_TASK_PREVIEWS.md is the specification and execution authorization.
Work stays in this worktree; no commits, deployment, model calls, or key-file access.

1. Add fixture-backed API/static STAC search, preserving the Planetary Computer interface.
2. Add preview selection and session capability keys. Remote raster reads use a Python
   range reader, so GDAL never opens a network URL or follows redirects. Bound reads,
   bytes, wall time, concurrency, output size, and an LRU cache.
3. Add vector service normalization and style resolution, including vendored PMTiles.
4. Extend existing map layer lifecycle for image sources and vector styles. Keep these
   layers Map-only because the current GeoLibre handoff supports GeoJSON with styles.
5. Run fixture tests, full tests, mutation checks, UI smoke, real catalog/service probes,
   and inspect three screenshots. Record failures honestly alongside successes.

Review focus: untrusted redirects and relative links; expired sessions; identical scene
ids across catalogs; missing cloud metadata; mixed image/tile mosaics; huge raster reads;
style sources with relative TileJSON, glyphs and sprites; missing vector layer metadata.

Verified ruling: GeoLibre now documents direct PMTiles URL import. Pass those public URLs to Full GIS; retain Map-only labels for session COG tiles and composed vector styles.
