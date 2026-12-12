# `pf-downscaled-data/` — the new climate data and the ERA5 observations

**Reference for the raw material**: where the delivered data lives, how its grids work, what units
the numbers are in, what the 28 indicators are, what the ERA5 files contain, and how to open a
store. How it becomes a web map is in [`hi-res-map-pipeline.md`](hi-res-map-pipeline.md); what was
decided about it is in [`decisions-and-status.md`](decisions-and-status.md).

## Contents

- [Where it lives](#where-it-lives)
- [Where the numbers come from](#where-the-numbers-come-from)
- [The file format: Zarr](#the-file-format-zarr)
- [The grid](#the-grid)
- [Reading the file names](#reading-the-file-names)
- [The folders on disk](#the-folders-on-disk)
- [Inside one warming-level store](#inside-one-warming-level-store)
- [The indicators](#the-indicators)
- [Units](#units)
- [ERA5 files](#era5-files)
- [Opening a store yourself](#opening-a-store-yourself)
- [Downloading more data](#downloading-more-data)

## Where it lives

Outside this repo, at **`$PF_DOWNSCALED_DATA`** (default `~/work/pf-downscaled-data`), resolved by
`hires_maps/config.py`.

## Where the numbers come from

The data is the CMIP6 global climate model **`MPI-ESM1-2-HR`** (chosen because ISIMIP and REMO
both use it), **statistically downscaled** from its ~100 km grid to ~11 km and bias-corrected
against observations, under the high-emissions scenario **`ssp585`**. "Downscaled" means
sharpened: smaller squares, so mountains, coasts and cities show up distinctly. The maps live today
(v3) are a separate lineage — regional climate models at 0.2°.

A **second model, `GFDL-ESM4`**, has since been put through the same downscaling, so a map can be
checked against a second opinion: where MPI and GFDL agree the projection is more trustworthy. The
GFDL stores are identical in format, grid, land mask, warming levels and variable names; only the
numbers differ. On the first two indicators compared, GFDL's baseline is ~0.4 °C warmer than MPI's
with nearly the same warming by +3 °C, while on precipitation the two disagree on the *direction*
of change in ~21% of land cells at +3 °C. Both stay v4; the map families built from GFDL carry a `gfdl`
infix ([commands.md](commands.md#the-eleven-map-families)).

## The file format: Zarr

Today's maps are **GeoJSON**: shapes, each carrying its values. This data is **Zarr**: a big grid of
raw numbers plus small coordinate arrays saying what each row and column means (`lat`, `lon`, and a
warming-level or year axis). There are no shapes inside; the build reconstructs the geometry.

A `.zarr` is a **folder**, compressed, so it needs a few lines of Python to read:

```text
tasmax_..._1971-2010.zarr/
├── zarr.json      <- table of contents
├── tasmax/        <- the grid of numbers
├── lat/           <- 1801 latitudes
└── lon/           <- 3601 longitudes
```

> These are **Zarr version 3** folders; a reader that only understands Zarr v2 fails on them. That
> is why `hires-maps/` has its own venv: `netcdfs/import` pins an old `xarray` with no v3 support.

## The grid

Every store uses the same global grid:

| Property | Value |
|---|---|
| Cell size | **0.1°** — about **11 km** at the equator |
| Rows (north → south) | **1801**, from `+90°` to `−90°` |
| Columns (west → east) | **3601**, from `−180°` to `+180°` (the +180° column duplicates −180°) |
| Total cells | ≈ **6.5 million** |
| Land cells with data | ≈ **2.2 million** (2,212,863 for `days-above-35c`) |
| Ocean | **blank** (`NaN`) — about **66%** of the grid |

The ocean is skipped on purpose, so real per-tile feature counts are well below the full-grid worst
case, and the stress cases for tiling are coastlines and islands. The live 0.2° grid is
**centre-aligned** with this one (every live centre falls exactly on a new centre), which makes the
comparison maps exact integer arithmetic — see
[Details that matter](hi-res-map-pipeline.md#details-that-matter).

## Reading the file names

```text
tasmax_MPI-ESM1-2-HR_ww-isimip_ssp585_mean_1971-2010.zarr
```

| Piece | Meaning |
|---|---|
| `tasmax` | **what** it measures — here the daily **high** temperature |
| `MPI-ESM1-2-HR` | **which** model produced it (`GFDL-ESM4` for the second model) |
| `ww-isimip` | **how** it was processed (the science team's recipe) |
| `ssp585` | **which** emissions scenario |
| `mean_1971-2010` | a **climatology**: one long-term average per cell, no time axis |
| `day` | an **aggregate** built from daily data, one value per calendar year |
| `wls` | an aggregate sliced by **warming level** rather than by year |

## The folders on disk

| Folder | What it holds | Used for |
|---|---|---|
| `warming_levels_aggregates/` | 28 indicators × 6 warming levels (≈7 GB per model), one folder per indicator holding one store per model | **building the v4 maps** |
| `era5/` | ERA5 observations, 24 indicators × 2 warming levels | the ERA5 maps — see [ERA5 files](#era5-files) |
| `annual_aggregates/` | the same indicators, one value per calendar year 1961–2099 | nothing in this repo |
| `climatologies/` | the raw ingredients, averaged over 1971–2010 | context; unit checks |
| `climatologies_diff_era5land/` | model minus ERA5-Land observations | validation |
| `daily/` | the raw day-by-day values (~140 years × 365 days × 6.5 M cells) | spot checks only |

**Why the warming-level batch, not the calendar-year one.** The live maps do not show a year; they
show *worlds* — "a place when the planet is 1.5 °C warmer" — at six levels: 0.5 °C (the
1971–2000 baseline), 1.0, 1.5, 2.0, 2.5 and 3.0. Different scenarios reach +2 °C in different years,
so the calendar-year batch would need a year → warming-level conversion before it could match a live
map; the warming-level batch has it applied already, by the people who own the science.

### `climatologies/`

Each folder is one measurement averaged over 1971–2010: a single map, no time axis.

| Folder | What it measures | Measured range | Units |
|---|---|---|---|
| `tasmax` | daily **high** temperature | 221 to 336 | **Kelvin** — subtract 273.15 for °C |
| `tasmin` | daily **low** temperature | 216 to 301 | Kelvin |
| `tas` | daily **average** temperature | 219 to 307 | Kelvin |
| `pr` | **precipitation** rate | 0.00000002 to 0.001 | per-second rate — ×86,400 for mm/day (max ≈ 91) |
| `hurs` | **humidity** | 16 to 94 | percent |
| `sfcwind` | **wind speed** | 0.1 to 15 | m/s (×3.6 for km/h) |
| `rsds` | **sunshine** reaching the ground | 71 to 309 | W/m² |
| `pr_bil`, `pr_con2` | precipitation, two other methods | — | experiments — compare against `pr` |
| `temperature`, `precipitation` | nothing new | — | byte-for-byte copies of `tas` and `pr` |

### `climatologies_diff_era5land/`

Two stores (`temperature`, `precipitation`), each a map of **model minus ERA5-Land**, a trusted
observational dataset. A perfect model reads zero everywhere; the measured land-mean temperature
difference is **+0.008 °C**. This folder is for confidence, not for maps.

## Inside one warming-level store

Each indicator is one Zarr folder, `wl × lat × lon × stat`. A single number needs:

1. **a warming level** — 0.5 through 3.0
2. **a place** — a cell on the 0.1° grid, land only
3. **a statistic** — one of `min`, `p5`, `p50` (median), `p95`, `max`, `mean`

`p5` and `p95` are the low and high estimate. The live maps publish three per level: `low` = `p5`,
`high` = `p95`, and `mid` = `mean` or `p50` depending on the indicator.

Each store also ships the change from baseline as a second variable (e.g. `diff_days_above_35c`,
next to `days_above_35c`), defined as exactly `value(level) − value(0.5)`. The build derives the
change itself rather than reading it — see
[Decisions](decisions-and-status.md#change-maps-derive-the-change-rather-than-reading-diff_).

**`ten-hottest-wbmax-days` has five warming levels, not six** — an
[open question for Carlos](decisions-and-status.md#open-questions).

## The indicators

**28 stores are on disk**, each mapping one-to-one onto a live map. Units come from
`netcdfs/import/conf.yaml`, the file the current maps use; the stores carry no unit labels.

> **The source of truth is `hires_maps/indicators.py`.** This table is a readable copy; if they
> disagree, the code is right. The registry also has one entry with no store — `dry-hot-days`
> (40607), which exists so the ERA5 and v3 builds have its live id and unit — so it holds 29
> entries against 28 folders. A store folder whose name is not in the registry is skipped by every
> `-all` command, which is why the slug must match the folder (`wildfire-danger-days`, not
> `conf.yaml`'s `change-wildfire-days_v03`).

| Folder / slug | Live id | Unit | `mid` is | Change map? | Transform |
|---|---|---|---|---|---|
| `average-temperature` | 40101 | °C | mean | — | — |
| `average-daytime-temperature` | 40102 | °C | mean | — | — |
| `average-nighttime-temperature` | 40201 | °C | mean | — | — |
| `average-winter-temperature` | 40207 | °C | mean | — | — |
| `ten-hottest-days` | 40103 | °C | mean | — | — |
| `ten-hottest-nights` | 40206 | °C | mean | — | — |
| `ten-hottest-wbmax-days` | 40305 | °C | mean | — | — |
| `days-above-32c` | 40104 | days | mean | — | — |
| `days-above-35c` | 40105 | days | mean | — | — |
| `days-above-38c` | 40106 | days | mean | — | — |
| `days-above-45c` | 40107 | days | mean | — | — |
| `days-above-50c` | 40110 | days | mean | — | — |
| `days-above-26c-wbmax` | 40301 | days | mean | — | — |
| `days-above-28c-wbmax` | 40302 | days | mean | — | — |
| `days-above-30c-wbmax` | 40303 | days | mean | — | — |
| `days-above-32c-wbmax` | 40304 | days | mean | — | — |
| `nights-above-20c` | 40203 | days | mean | — | — |
| `nights-above-25c` | 40204 | days | mean | — | — |
| `frost-nights` | 40202 | days | mean | — | — |
| `freezing-days` | 40205 | days | mean | — | — |
| `total-annual-precipitation` | 40601 | mm | p50 | yes | — |
| `wettest-90-days` | 40616 | mm | p50 | yes | — |
| `wettest-day` | 40613 | mm | p50 | yes | — |
| `snowy-days` | 40614 | days | p50 | yes | — |
| `average-water-balance` | 40703 | z-score | p50 | yes | `percentile_to_z` |
| `wildfire-danger-days` | 40704 | days | p50 | yes | — |
| `probability-of-drought` | 40702 | % | mean | — | `pct100` |
| `probability-of-extreme-drought` | 40701 | % | mean | — | `pct100` |

- **`mid` is** — the headline statistic: `mean` for heat and the two drought maps, `p50` for
  precipitation, snowy days, water balance and wildfire danger days. It follows `use_mean_for_mid`
  in `conf.yaml`, so the new maps make the same choice as the live ones.
- **Change map?** — published as a change from the baseline world, not an absolute value. They can
  also be republished as absolute maps to sit beside ERA5.
- **Transform** — a unit conversion, because the store differs from what the live map publishes:
  the drought pair holds a 0–1 fraction (live: 0–100), water balance a percentile (live: an SPEI
  z-score). `Unit` is always the unit **after** the transform. Both are described in
  [Change maps and unit conversions](hi-res-map-pipeline.md#change-maps-and-unit-conversions).

## Units

Never trust a number's units by looking at it. Units differ **per folder**: `climatologies/` is in
Kelvin while both aggregate batches are already in °C.

| If you see… | It's stored as… | To make it readable… |
|---|---|---|
| a temperature ~200–340 in `climatologies/` | **Kelvin** | subtract **273.15** → °C |
| a temperature ~−40 to +40 in the aggregate batches | **already °C** | nothing |
| a rain number like `0.00002` | a per-**second** rate | ×**86,400** → mm/day (~1.6 here) |
| humidity 0–100 | percent | nothing |
| wind 0–15 | m/s | ×3.6 → km/h |
| a drought value 0–1 | a **fraction** | ×100 → % (`pct100`) |
| a blank / `NaN` | **no data** — ocean | skip it |
| `-inf` | another no-data marker (only in the ERA5-Land diff stores) | skip it |

## ERA5 files

`$PF_DOWNSCALED_DATA/era5/` holds **24 netCDF files**, one per indicator, named
`era5_{slug}_wls.nc` — the only netCDF `hires-maps` reads (hence its `netcdf4` dependency).
[`hires_maps/era5.py`](../hires-maps/src/hires_maps/era5.py) reads them and normalises every quirk
below, so the builders never see them.

| | |
|---|---|
| Grid | 721 × 1440 at **0.25°** (~28 km); `latitude` 90 → −90, `longitude` **0 → 359.75** |
| Warming levels | **0.5 and 1.0 only** — the observed record reaches ~1.2 °C, so no warmer world exists to aggregate |
| Statistics | `mean` plus percentiles, under two naming schemes (below) |
| Coverage | one finite mask, identical across all 24 files and both levels: **57.1%** of the globe |
| Covers | 24 PF maps, including 40607 `dry-hot-days`, which has no v4 store |
| Does not cover | drought (40701, 40702), water balance (40703), wildfire (40704), climate zones (40901), storm frequency (40612), `days-above-50c` (40110) |

**Coverage is not a land mask.** 57.1% finite is neither land (~29%) nor everything: it includes
open Pacific but not open Atlantic, and the ocean gaps are rectangles aligned to a ~5° grid (87% of
5° × 5° blocks are all-or-nothing). On land it is complete **except Antarctica**: ERA5's last finite
row is centred at 64.25°S, and all 668,445 v4 land cells without an ERA5 value lie south of 60°S
(30.2% of v4's land).

Quirks the reader handles:

- **Longitude is 0–360**, where every other grid here is −180…180. Columns are rolled and re-sorted
  on load.
- **Six files are in Kelvin**, listed explicitly in `era5.KELVIN_SLUGS`: `average-temperature`,
  `average-daytime-temperature`, `average-nighttime-temperature`, `average-winter-temperature`,
  `ten-hottest-days`, `ten-hottest-nights`. **`ten-hottest-wb-days` is the one temperature file
  already in °C** (range −10…30), so no rule based on the name works. Checked against v4 at several
  cities: Cairo average temperature reads 294.54 K → 21.39 °C in ERA5, 21.37 °C in v4.
- **Two statistic spellings.** The 19 heat files use `perc05` / `perc50` / `perc95`; the five water
  files (`dry-hot-days`, `snowy-days`, `total-annual-precipitation`, `wettest-90-days`,
  `wettest-day`) use `perc_5` / `perc_50` / `perc_95`, plus `perc_0`, `perc_25`, `perc_75` and
  `perc_100`, which no map publishes. The scheme is detected per file.
- **Five slugs differ from the registry**, translated by `era5.file_slug()`:

  | ERA5 file | Registry slug | Live id |
  |---|---|---|
  | `days-above-26c-wb` | `days-above-26c-wbmax` | 40301 |
  | `days-above-28c-wb` | `days-above-28c-wbmax` | 40302 |
  | `days-above-30c-wb` | `days-above-30c-wbmax` | 40303 |
  | `days-above-32c-wb` | `days-above-32c-wbmax` | 40304 |
  | `ten-hottest-wb-days` | `ten-hottest-wbmax-days` | 40305 |

Day counts and millimetres are already in map units, and none of the existing transforms
(`pct100`, `percentile_to_z`) applies — they belong to the drought and water-balance maps, which
ERA5 lacks.

## Opening a store yourself

Use `hires-maps`' venv, or a throwaway one (`pip install "zarr>=3" xarray numpy`):

```python
import os
import xarray as xr

BASE = os.environ.get("PF_DOWNSCALED_DATA", os.path.expanduser("~/work/pf-downscaled-data"))

# a warming-level store: the batch the map build reads
ds = xr.open_zarr(f"{BASE}/warming_levels_aggregates/days-above-35c/"
                  "days-above-35c_MPI-ESM1-2-HR_ww-isimip_ssp585_wls.zarr")
print(ds["days_above_35c"].sel(wl=1.5, stat="mean")
        .sel(lat=33.9, lon=35.5, method="nearest").item())

# a climatology: one map, in Kelvin
clim = xr.open_zarr(f"{BASE}/climatologies/tasmax/"
                    "tasmax_MPI-ESM1-2-HR_ww-isimip_ssp585_mean_1971-2010.zarr")
print(float((clim["tasmax"] - 273.15).sel(lat=40.7, lon=-74.0, method="nearest")), "°C")

# an ERA5 file: netCDF, `latitude`/`longitude` (0-360) rather than `lat`/`lon`
era5 = xr.open_dataset(f"{BASE}/era5/era5_days-above-35c_wls.nc")
print(era5["mean"].sel(wl=0.5)
          .sel(latitude=33.9, longitude=35.5, method="nearest").item())
```

## Downloading more data

The builds look for each store at

```text
$PF_DOWNSCALED_DATA/warming_levels_aggregates/<slug>/<slug>_<MODEL>_ww-isimip_ssp585_wls.zarr
```

which is the bucket's own layout, so copying an indicator's folder from
`gs://clim_data_reg_useast1/cmip6_downscaled_woodwell/warming_levels_aggregates/` into
`warming_levels_aggregates/` is all a new indicator or model needs:

```bash
cd ~/work/pf-downscaled-data/warming_levels_aggregates
gcloud storage cp -r \
  gs://clim_data_reg_useast1/cmip6_downscaled_woodwell/warming_levels_aggregates/wettest-day .
```

On the cloud server, [`infra/hires-server/download-data.sh`](../infra/hires-server/download-data.sh)
fetches every indicator folder this way, plus the ERA5 files and live exports (see
[cloud-server.md](cloud-server.md)).

Then run `hires-maps coverage`: a folder the registry does not know (e.g. `aridity-index`) and a
store no build reads (a misnamed or third-model one) are listed under the table. A store is a folder,
so an interrupted download leaves a store that exists but fails to open; re-copy it.
