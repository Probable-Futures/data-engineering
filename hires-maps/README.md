# `hires-maps/` — build map data from the warming-level Zarr

Builds the experimental Probable Futures map data — the new **downscaled, warming-level** data
(v4, from the MPI model and a second model, GFDL), comparisons against the live maps (v3), and the
ERA5 observations — as `.geojsonld` files the
`vector-tiles` uploader publishes. No netCDF import and no database on the way to the map.

| Doc | Read it for |
|---|---|
| [`../docs/hi-res-map-pipeline.md`](../docs/hi-res-map-pipeline.md) | how every build works and why: the pyramid, change maps, comparisons, ERA5 |
| [`../docs/commands.md`](../docs/commands.md) | every build and publish command, and the id lists for each family |
| [`../docs/downscaled-data.md`](../docs/downscaled-data.md) | the input data and the ERA5 files |
| [`../docs/decisions-and-status.md`](../docs/decisions-and-status.md) | decisions, verified results, open questions |
| [`../docs/cloud-server.md`](../docs/cloud-server.md) | downloading, building and publishing on an AWS server |

## Setup

```bash
cd hires-maps
python3.13 -m venv .venv
.venv/bin/pip install -e ".[dev]"
source .venv/bin/activate
```

Point at the data with `PF_DOWNSCALED_DATA=/path/to/pf-downscaled-data` if it is not at the default
`~/work/pf-downscaled-data`.

Output lands under `data/mapbox/mts/` at the repo root, where `vector-tiles` reads it. The folder is
found by walking up for a parent holding `vector-tiles/` — a **tracked** marker, unlike the
gitignored `data/mapbox`, which a fresh clone does not have. Set **`PF_MTS_DIR`** to skip the search
(a wheel install, or any layout where the walk would not land in this repo).

## Build the maps

| Command | What it builds |
|---|---|
| `hires-maps build SLUG [--factor 1\|2\|8]` | v4 at one rung (0.1° / 0.2° / 0.8°) |
| `hires-maps pyramid SLUG` · `build-all [--pyramid]` | v4 at all three rungs · every indicator |
| `hires-maps diff SLUG [--factor]` · `diff-pyramid` · `diff-all [--pyramid]` | v4 − v3 comparison maps |
| `hires-maps absolute SLUG [--factor]` · `absolute-pyramid SLUG` | a v4 change map as an absolute map |
| `hires-maps v3-absolute SLUG` | a live v3 change map as an absolute map, one rung |
| `hires-maps era5-map SLUG` · `era5-map-all` | ERA5's own values on its 0.25° grid, one rung |
| `hires-maps era5-diff SLUG [--reference v3\|v4] [--factor] [--pyramid]` · `era5-diff-all` | v3 − ERA5 (default) or v4 − ERA5 |
| `hires-maps gfdl-diff SLUG [--factor] [--pyramid]` · `gfdl-diff-all [--pyramid]` | GFDL − MPI: do the two models agree |
| `hires-maps coverage` | what is on disk, and which families each indicator can be built as |

The v4 builds (`build`, `pyramid`, `build-all`, `absolute*`, `era5-diff* --reference v4`) take
**`--model mpi|gfdl`**: `mpi` is the default and v4 as published; `gfdl` reads the GFDL store and
writes the `gfdl`, `gfdlabs` or `era5gfdl` family instead. Every GFDL file, `gfdl-diff`'s
included, lands in `data/mapbox/mts/gfdl-geojson/`.

Single-slug builds take `--out PATH`; builds take `--limit N` to write only the first N features (a
smoke test in seconds). Each prints `slug: wrote N features -> file`, or `skip '<slug>' — <reason>`
when a half it needs is missing. `hires-maps --help` carries the rest; the full reference is
[`commands.md`](../docs/commands.md).

Two zarr warnings are expected when a store opens: a consolidated-metadata `RuntimeWarning` (running
`zarr.consolidate_metadata()` on the stores would silence it and speed up every open) and a
`.DS_Store` `ZarrUserWarning`.

Then publish: `cd ../vector-tiles && npm run create-tilesets -- 40105 --hi-res` — see
["Publishing to Mapbox"](../docs/hi-res-map-pipeline.md#publishing-to-mapbox).

## Layout

```text
src/hires_maps/
  cli.py            # every command — `hires-maps --help`
  config.py         # paths (PF_DOWNSCALED_DATA, PF_MTS_DIR), grid + warming-level constants
  indicators.py     # the registry: slug -> live id, unit, mid stat, change, transform
  models.py         # the climate models (MPI, GFDL) and their store names
  mapping.py        # warming level + stat -> property name
  transforms.py     # pct100, percentile_to_z
  formatting.py     # publication precision, matching the live importer
  geometry.py       # cell polygons
  aggregation.py    # coarsen (pyramid rungs) and upsample (parent lookup onto a finer grid)
  stores.py         # find and open the Zarr stores, one per indicator and model
  livemaps.py       # read the live 0.2° (v3) exports; exact grid alignment
  era5.py           # read the ERA5 netCDFs; longitude roll, Kelvin, exact 0.025° lookup
  geojson/
    stages.py             # Grid, load, transform, to_change / from_change, subtract, land_mask
    output.py             # Variant, MODEL_VARIANTS, rung names, output paths, feature writer
    builder.py            # build() — v4, and its absolute republish
    diff_builder.py       # build_diff() — v4 − v3
    era5_builder.py       # build_era5_map() — ERA5 on its own grid
    era5_diff_builder.py  # build_era5_v3_diff(), build_era5_v4_diff() — ours − ERA5
    gfdl_diff_builder.py  # build_gfdl_diff() — GFDL − MPI
    v3_absolute_builder.py  # build_v3_absolute() — a live change map as absolute
tests/              # .venv/bin/pytest
```

## Tooling

`pyproject.toml` (PEP 621), Python 3.13, `ruff` (lint + format), `pytest`, `typer` for the CLI.
Run `.venv/bin/ruff check .`, `.venv/bin/ruff format --check .` and `.venv/bin/pytest`.
