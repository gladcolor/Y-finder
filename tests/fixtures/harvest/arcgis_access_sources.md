# ArcGIS access fixtures

Fetched anonymously with a Y-finder user agent on 2026-12-05 UTC (2026-12-04 in New York). JSON fixtures retain only the item fields used by normalization. Original full responses and search counts are in `runtime/arcgis_audit/`.

- `arcgis_subscriber.json`: https://www.arcgis.com/sharing/rest/content/items/a1ba14d09df14f42ad6ca3c4bcebf3b4?f=json
- `arcgis_naip.json`: https://www.arcgis.com/sharing/rest/content/items/3f8d2d3828f24c00ae279db4af26d566?f=json
- `arcgis_ordinary.json`: https://www.arcgis.com/sharing/rest/content/items/10df2279f9684e4a9f6a7f08febac2a9?f=json
- `arcgis_premium_clean.json`: https://www.arcgis.com/sharing/rest/content/items/7cd2f596f0df45ffb55511ab308ee17b?f=json
- `arcgis_premium.json`: https://www.arcgis.com/sharing/rest/content/items/b417519a9c7742ad925e64d21a16fa5c?f=json

The last item contains the malformed individual keyword `u'Requires Credits'`. The subscriber keyword is exactly `Requires Subscription`; the premium keyword is exactly `Requires Credits`. A generic occurrence of "premium" is not access evidence.

Hub's anonymous dataset response stores `typeKeywords` in `properties`, alongside `url`, `extent`, and `type`: https://hub.arcgis.com/api/search/v1/collections/dataset/items?limit=1&filter=access%20%3D%20%27public%27 . Tests wrap the real item fields in that observed Hub shape.

Subscriber and premium semantics: https://doc.esri.com/en/arcgis-enterprise/latest/administer/configure-living-atlas-content.html . Subscriber access requires an organizational subscription. Premium access additionally consumes credits.
