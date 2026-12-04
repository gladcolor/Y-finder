# Fixture provenance

Captured from public metadata APIs on 2026-12-03/04 UTC. Each JSON file contains one real record, with response wrappers removed. No underlying dataset was downloaded.

- stac.json: STAC Index inventory, AerialDataset catalog collection links, https://aerialdataset.com/stac
- agol.json: https://www.arcgis.com/sharing/rest/search (public authoritative Feature Service)
- hub.json: https://hub.arcgis.com/api/search/v1/collections/dataset/items?type=Feature%20Service
- cmr.json: https://cmr.earthdata.nasa.gov/search/collections.umm_json
- cmr_information_only.json: a real CMR record with an information link and no granules/data link; excluded by the access rule.
- hdx.json: https://data.humdata.org/api/3/action/package_search
- ogm.json: OpenGeoMetadata/shared-repository archive via https://codeload.github.com/OpenGeoMetadata/shared-repository/zip/refs/heads/master
- aws.json: awslabs/open-data-registry datasets YAML, converted to JSON, via https://codeload.github.com/awslabs/open-data-registry/zip/refs/heads/main
