#!/usr/bin/env bash
# Run on the server. Downloads every input the builds read:
#   the warming-level stores, from Woodwell's Google bucket  -> ~/work/pf-downscaled-data/warming_levels_aggregates/
#   the ERA5 files, from S3 (put there by server.sh upload-era5) -> ~/work/pf-downscaled-data/era5/
#   the live v3 map exports, from S3                         -> data/mapbox/mts/old-geojson/
#
#   ./download-data.sh                  all of it
#   ./download-data.sh wettest-day ...  only these indicators' stores, nothing from S3
#
# Safe to re-run: files already on disk are skipped, so an interrupted download picks up where it
# stopped, and a re-run after Woodwell adds a model fetches only the new stores.
# Guide: docs/cloud-server.md
set -euo pipefail

GCS="gs://clim_data_reg_useast1/cmip6_downscaled_woodwell/warming_levels_aggregates"
S3="s3://global-pf-data-engineering"
S3_REGION="us-west-2"
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DATA="${PF_DOWNSCALED_DATA:-$HOME/work/pf-downscaled-data}"
MTS="${PF_MTS_DIR:-$REPO/data/mapbox/mts}"

# Every indicator folder in the bucket. aridity-index is not in the hires-maps registry yet, so the
# builds skip it (see docs/commands.md, "Known blockers and traps").
SLUGS=(
  aridity-index
  average-daytime-temperature
  average-nighttime-temperature
  average-temperature
  average-water-balance
  average-winter-temperature
  days-above-26c-wbmax
  days-above-28c-wbmax
  days-above-30c-wbmax
  days-above-32c-wbmax
  days-above-32c
  days-above-35c
  days-above-38c
  days-above-45c
  days-above-50c
  freezing-days
  frost-nights
  nights-above-20c
  nights-above-25c
  probability-of-drought
  probability-of-extreme-drought
  snowy-days
  ten-hottest-days
  ten-hottest-nights
  ten-hottest-wbmax-days
  total-annual-precipitation
  wettest-90-days
  wettest-day
  wildfire-danger-days
)

if (($#)); then slugs=("$@"); else slugs=("${SLUGS[@]}"); fi

echo "== stores: ${#slugs[@]} indicator(s) from the Google bucket"
mkdir -p "$DATA/warming_levels_aggregates"
cd "$DATA/warming_levels_aggregates"
gcloud storage cp --recursive --no-clobber "${slugs[@]/#/$GCS/}" .

if (($# == 0)); then
  echo "== live v3 exports from S3"
  aws --region "$S3_REGION" s3 sync "$S3/downscaled-datasets/old-geojson/" "$MTS/old-geojson/"

  echo "== ERA5 files from S3"
  aws --region "$S3_REGION" s3 sync "$S3/pf-downscaled-data/era5/" "$DATA/era5/"
  if ! compgen -G "$DATA/era5/*.nc" >/dev/null; then
    echo "warning: no ERA5 files in S3 yet, so the era5 families will not build." >&2
    echo "         Run 'server.sh upload-era5' on your laptop, then this script again." >&2
  fi
fi

echo "== on disk"
du -sh "$DATA"/* "$MTS/old-geojson" 2>/dev/null || true
echo "Check what can be built with: hires-maps coverage"
