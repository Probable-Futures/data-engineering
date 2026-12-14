# `hires-maps` — decisions, status and open questions

**The one file in `docs/` that is meant to change.** It carries where the work stands, why each
non-obvious choice was made, what has been verified, and what is still open. The reference docs —
[`downscaled-data.md`](downscaled-data.md), [`hi-res-map-pipeline.md`](hi-res-map-pipeline.md) and
[`commands.md`](commands.md) — describe only what is true now. To reverse a decision, edit them in
place and update the entry here.

## Contents

- [Status](#status)
- [Decision log](#decision-log)
- [Verified results](#verified-results)
- [Open questions](#open-questions)
- [Still to do](#still-to-do)
- [Deferred: raw GCM data](#deferred-raw-gcm-data)
- [The database schema (Phase 3)](#the-database-schema-phase-3)
- [Project background](#project-background)
- [Source material](#source-material)

## Status

Everything runs on the `feat-hi-res-maps-experiment` branch, under its own Mapbox id namespace.
**Production is untouched.**

| Phase | What it is | Where it stands |
|---|---|---|
| **1 — get the maps up** | `.geojsonld` straight from the warming-level Zarr for all 28 indicators, published to a new namespace, swiped against the live map | Shipped. |
| **2 — make the low zooms fit** | the three-rung pyramid, `-p08` z0–1 / `-p02` z2–3 / native z4–5 | Shipped. Re-publish verification outstanding. |
| **3 — the database** | settle the schema, write the v4 statistics, reconcile with the app's point-value / download / API consumers | Not started; nothing writes to the database yet. See [below](#the-database-schema-phase-3). |

The other families, all with commands in [`commands.md`](commands.md):

| Family | Where it stands |
|---|---|
| `diff` (v4 − v3) | Shipped — the **detail** diff only; the model diff is not built. 40202 blocked (no v3 export). |
| `era5` (ERA5's own values) | Shipped for the 24 indicators with an ERA5 file. The five change indicators now publish on their `absoluteMap`; any published before that fix need re-publishing. |
| `era5v3` (v3 − ERA5) | 23 buildable, 22 published — 40607 has no `diffMap`. |
| `era5v4` (v4 − ERA5) | 23 buildable, all 23 published. |
| `abs` / `v3abs` (change maps as absolute) | Built for the change indicators; absolute stops are in `configs.ts`; the matching `pf_maps` rows are not written. |
| `gfdl` / `gfdlabs` / `era5gfdl` / `gfdlmpi` (the second model) | All published from the cloud server: `gfdl` 24, `gfdlmpi` 24, `gfdlabs` 4, `era5gfdl` 23 (40110 has no ERA5 file). MapBuilder registries are on the apps branch `feat/gfdl-maps`, not merged yet. `gfdlv3` (GFDL − v3) was added after: 23 buildable (G minus 40202, which has no v3 export), not yet built. |

## Decision log

### Build straight from Zarr to GeoJSON, skipping netCDF and the database

A map needs only square polygons plus the warming-level values, which the Zarr holds. The netCDF
import and a PostGIS round-trip would change nothing about the output, and keeping the database off
the critical path lets the schema questions be settled without blocking the maps.

### Precompute the coarse rungs; do not use Mapbox `union`

MTS recipes can aggregate at publish time (a `union` block with `group_by` and per-attribute
`mean`), keeping one source instead of three. Generating the rungs in `hires-maps` is nearly free —
it reuses the builder's arrays and feature writer — so `union`'s main advantage is gone:

| Aspect | `union` (MTS-side) | Precompute (what ships) |
|---|---|---|
| Datasets to maintain | **1** | one per rung |
| Who averages | Mapbox, on every publish | us, once, offline |
| Publish time | slower — merges millions of features every time | faster |
| Inspect low-zoom values offline | no | yes |
| Custom aggregation | built-in methods only | full control |

The last row decides it: the rungs use an **area-weighted (cos-lat)** mean, which MTS's plain
`mean` cannot express. `union` stays viable if the number of sources ever has to shrink.

### No 0.4° rung: the coarsest rung starts at z0

A tileset pinned to `minzoom: 1, maxzoom: 1` fails Mapbox's post-publish metadata validation
(*"center zoom value must be greater than or equal to minzoom 1"*), because the centre zoom Mapbox
derives sits below that minzoom. Letting the coarsest rung cover z0–1 avoids it, and nothing visible
is lost: at z1 a 0.8° cell is about 2 px. Three rungs instead of four also means six tilesets
instead of eight — fewer publishes and less rate-limiting.

### Serve every zoom, z0 to z5

Production stops at `minzoom: 2`. The 0.1° pyramids extend to `minzoom: 0` so the map works at
every zoom, including embeds and downloads — which is what makes the coarse rungs necessary. The
single-rung families (`era5`, `era5v3`, `v3abs`) start at z2 like production: their grids fit the
tile budget at z2 ([sizing](hi-res-map-pipeline.md#rungs-per-variant)), and nothing coarser is
built. The tiling constraints themselves (`maxzoom` ≤ 5, the new id namespace) and their reasons
are in [Hard constraints](hi-res-map-pipeline.md#hard-constraints).

### Headline value: mean for heat and drought, median for precipitation and water

`mid` mirrors `use_mean_for_mid` in `netcdfs/import/conf.yaml`, so the new maps make the same
choice as the live ones (per-indicator table in [`downscaled-data.md`](downscaled-data.md#the-indicators)).

### Change maps derive the change rather than reading `diff_*`

Every store ships a precomputed `diff_*` variable, unused for two reasons: it is all-NaN at the
0.5 °C baseline, which would leave the land mask nothing to key off; and water balance has to be
differenced *after* its curved percentile → z-score transform. The equivalence check is under
[Verified results](#verified-results).

### The comparison's "old" half is the published GeoJSON, not the source netCDF

`data/mapbox/mts/old-geojson/` holds every live map, so comparisons are against the numbers users
see, with no `rclone` sync. The netCDFs could not have served — only `days-above-35c` is on disk
and `data/woodwell/water_module/` is empty — and `v3abs` cannot read Postgres either, because
`pf_dataset_statistics` is empty locally.

### Comparison-map conventions

- **One decimal, not integer truncation** — a real +0.7 °C disagreement truncated to 0 would make
  the map claim agreement. The maps themselves keep `stat_fmt` parity.
- **The comparison side keeps the absolute baseline** (`zero_baseline=False`) to match the live
  exports, so the baseline slot compares absolute with absolute. The hi-res maps themselves zero
  that slot — an [open question](#for-the-team).
- **A diverging red/blue ramp** that must not look like a climate map, because it answers a
  different question. Its rules are in
  [The diverging ramp](hi-res-map-pipeline.md#the-diverging-ramp).

### ERA5 comparisons sit on the grid of the dataset being judged

`era5v3` is built on v3's 0.2° grid and `era5v4` on v4's 0.1°, with ERA5 replicated onto each by
nearest parent. Neither ERA5 (0.25°) nor v3 has 0.1° detail, so building `era5v3` on 0.1° would
invent detail and quadruple every file (each v3-grid map is well under 100 MB instead of ~700 MB).

The alternative — aggregating v3 *up* onto ERA5's 0.25° grid with area weights — was measured. On
`days-above-35c` it gives the same area-weighted global bias to two decimals (+9.95 days either
way): the two differ only by `leak × local ERA5 gradient`, where `leak` is the share of a cell
drawn from v3 cells whose nearest ERA5 parent is a neighbour. It moves individual cells at sharp
edges (8.4% by more than 2 days). It is the better method for a **quoted** land mean —
nearest-neighbour reuses 360 of ERA5's 1440 columns twice, so averaging the result counts those
cells twice — but not for the rendered map, which wants v3's detail intact.

### ERA5 builds: two levels, `ours − ERA5`

Only the levels that exist are emitted (`data_baseline_*`, `data_1c_*`), not four more as null. The
sign matches `diff`, so red means "first-named is higher" on every comparison family.

### ERA5 stays absolute

ERA5 is published absolute at both levels, including for the five indicators the live maps publish
as a change (40601, 40607, 40613, 40614, 40616). Deriving a change — ERA5 at 1.0 °C minus ERA5 at
0.5 °C — would be a difference between two windows of a single observed record, carrying weather
and multi-decadal variability rather than a clean climate signal, from windows that sit close
together. An ERA5 map says what was measured; no trend is manufactured from it.

The consequence is that for those five an ERA5 map and the live map are different quantities — at
11.5°N 9.5°W the live map reads `+12 mm` where ERA5 reads `1071 mm` — which is why the change maps
are also republished as absolute (`abs`, `v3abs`), each with its own absolute stops.

### A second model is a family under v4, not a new map version

GFDL-ESM4 went through the same downscaling as MPI, so it is the same generation of data; calling
it v5 would say the method changed. It publishes as map version 4 with a `gfdl` infix
(`probablefutures.40601-gfdl-west-v4`), the way `era5v3` and `diff` are told apart. MPI keeps the
original names (`hires`, `abs`, `era5v4`) because they were published before there was a second
model, and renaming them would orphan styles already in use.

The app identifies a map by `(dataset, map_version)`, so a GFDL `pf_maps` row at version 4 would
hide MPI's. GFDL goes into a MapBuilder registry instead, as ERA5 does.

The model is a build option (`--model gfdl`), not a set of new commands, so every v4 family —
and every indicator that gets a GFDL store later — is covered without new code. The one new build
is `gfdlmpi`, which subtracts the two stores cell for cell: same grid, same land mask, no lookup.

## Verified results

**The new data runs cooler than the live maps at every warming level.** Area-weighted land means
for `days-above-35c`:

| Warming level | New (0.1°) | Live (0.2°) |
|---|---|---|
| 0.5 (baseline) | 27.7 days | 35.9 days |
| 1.5 | 34.4 days | 48.2 days |
| 2.0 | 38.9 days | 51.8 days |
| 3.0 | 50.3 days | 64.3 days |

This matches earlier inspection — the live maps run too hot in places like the Congo rainforest —
and the ERA5-Land validation, where the new data's land-mean temperature bias against observations
is **+0.008 °C**.

**Against ERA5, v4 is much closer to observations than v3.** Area-weighted bias on
`days-above-35c`, ours − ERA5, in days:

| Domain | v4 mean absolute | v3 mean absolute | v4 signed | v3 signed |
|---|---|---|---|---|
| Cells both families cover (quote these) | **3.45** | **16.68** | **−0.52** | **+12.14** |
| Each family's full grid | 3.26 | 13.66 | −0.50 | +9.95 |

On the common domain v4 is 4.8× closer. The full-grid rows are not comparable with each other,
because v3 covers less of the globe than v4.

**Spot checks against ERA5** (single cities, not grid-wide): annual precipitation in New York reads
1150 mm in ERA5, 1141 mm in v4 and 1571 mm in v3, and across the cities tested v3 ran 30–90% high on
annual precipitation where v4 agreed within a few percent — worth confirming grid-wide before
quoting. Cairo average temperature: ERA5 21.39 °C, v4 21.37 °C, v3 22 °C; v3's baseline temperature
ran ~1 °C hot at Delhi and Cairo.

**The ERA5 reader is exact.** 240 spot checks across 40105 (no conversion) and 40101 (Kelvin),
each read independently from the netCDF and truncated by hand: 240 matched. A native `era5` map has
593,276 features (57.1% of the 721 × 1440 grid), values 0–321 days and −28…+33 °C, and rasterized
back from the GeoJSON it shows the continents in place (no longitude shift) and mountain ranges in
the temperature field.

**The comparison pipeline is exact where it can be checked.** On 40105, the one indicator with two
independent sources of live values: the GeoJSON-derived live array equals `trunc(netCDF)` for all
425,553 cells at every warming level; the emitted diffs are exact on all 74,643 cells that coincide
with a live centre; and the area-weighted mean difference is negative at every level (−13.0 /
−20.5 / −21.9 days at 0.5 / 1.5 / 3.0 °C).

**The grids are centre-aligned.** Every live 0.2° cell centre falls exactly on a new 0.1° centre,
checked against both the netCDF coordinates and the published polygons: max error 2.8e-14, and 0
of 20,000 sampled polygon centres off-grid.

**The derived change matches `diff_*`.** At publication precision, 2 of 905K `mid` values across
four change maps truncate one step differently (always by 1); at one
decimal, 8 of 1.2 M sampled values differ, all by 0.1, all at float32 rounding boundaries. Both are
far below the maps' bin widths.

## Open questions

### For Carlos

None of these block the build.

- **`ten-hottest-wbmax-days` has five warming levels**, where every other store has six. Missing,
  or deliberate?
- **Sign-off on the headline statistic** — `mean` for heat, median for precipitation and water —
  for this data too.
- **The coarsening rule.** The coarse rungs use an area-weighted mean; max (worst-case bands) is a
  defensible data-semantics choice.
- **The raw SPEI field for water balance.** It would remove the clamp on percentiles of exactly 0.
- **ERA5's ocean gaps are ~5° rectangles** (87% of 5° blocks all-or-nothing), which looks like
  tile-wise processing rather than a physical mask. No map is affected — land outside Antarctica is
  complete — but did the same tiling touch any land values?
- **The raw GCM data** — three questions in [Deferred](#deferred-raw-gcm-data).
- **Why GFDL-ESM4**, and is it the second of several models? Which indicators will get it (heat and
  water so far)?
- **`aridity-index`** is in the bucket but is not one of the 28 indicators and has no live map:
  what is it, which unit and range, and is it meant to be published?

### For the team

- **Hi-res change maps zero the baseline slot; live keeps it absolute — which do we want?** It only
  shows in popups and CSVs; the app never paints the baseline layer of a change map.
- **Comparison-map legends.** The style's fill bakes in `["get", "data_1c_mid"]` and renders
  `DIFF_COLORS` correctly, but the app's legend reads `stops` / `bin_hex_colors` from `pf_maps`, and
  the comparison rows inherit the climate ramp (40105's is `[1, 8, 31, 91, 181]`). Those rows need
  the diff stops. `types.ts` declares an `isDiff` field mirroring the DB's `is_diff`; nothing in
  this repo reads it.
- **The ERA5 families have two warming levels** while the app's slider offers six.
- **`DIFF_STOPS.millimeters` saturates.** For 40601 ~19% of `era5v4` cells and 15.6% of `diff`
  cells fall beyond ±100 mm. Widening it (or adding a `precipitationTotal` entry) fixes all three
  diverging variants at once.
- **40704 outgrows `DIFF_STOPS.days` (±20) at high warming.** Share of `diff` cells beyond ±20:
  1.2% at 1 °C (the default fill), 6.3% at 2 °C, 20.5% at 3 °C. If the 2.5/3 °C views matter, 40704
  needs its own stops (about ±40 brings 3 °C to ~5%) rather than a change to the shared
  `DIFF_STOPS.days`, which fits every other day-count map.
- **Two absolute ramps are compromises.** 40607: v3 and ERA5 medians are 34 vs 1 day, because each
  defines the indicator against its own historic percentiles. 40613: the live map is the
  1-in-100-year 1-day event while the ERA5 file and the v4 store are `wettest-day`, the annual
  maximum (medians 135 vs 29 mm). Revisit both before publishing.
- **A land-masked standalone ERA5 map** for presentation, if one is wanted; the current build
  shows the file's own mask, ocean included.
- **Re-confirm the `maxzoom` ≤ 5 pricing rule with Mapbox support** before any publish at scale.

## Still to do

- **Re-publish hi-res 40105 and read the `W201` report.** Expect no drops; if z0 overflows add a
  `-p16` rung, if z0 is comfortable z0–1 could merge onto a finer rung.
- **Re-create 40105's comparison style** with the current `DIFF_COLORS`:
  `npm run create-tilesets -- 40105 --diff --publish-only`, then repoint the dev/staging
  `mapStyleId`.
- **Re-publish the `era5` maps of 40601 40607 40613 40614 40616** (`--era5`), which were styled
  with the change ramp before `era5` learned to use `absoluteMap`.
- **Export 40202 from production** into `old-geojson/`, which unblocks its `diff` and `era5v3`.
- **Give 40607 a `diffMap`** (`diffMap(DIFF_STOPS.days)`) to publish its `era5v3`.
- **Write the `pf_maps` rows** for the comparison and absolute families, with their own stops.
- **Build the model diff** — aggregate v4 to 0.2° before subtracting, to separate "the model moved"
  from "the resolution changed". (Not `gfdlmpi`, which compares two climate models.)
- **Publish the GFDL families** for 40101 and 40601 and add them to a MapBuilder registry in the
  apps repo, labelled "v4 · GFDL".
- **Lower the app's `MIN_ZOOM`** (2.2 in `mapConsts.ts`) when the z0–1 rung should be visible.
- **Consider a rendered-pixel regression**: snapshot fixed cameras via the Static Images API for
  both styles and `pixelmatch` the PNGs, which catches low-zoom corruption without eyeballing Studio.

## Deferred: raw GCM data

Carlos also sent raw output of the global model v4 was downscaled from (MPI-ESM1-2-HR, CMIP6):

| Folder | Contents |
|---|---|
| `GCM-CMIP6-historical-1850-2014` | 18 GB, daily `tas`, 60,265 days |
| `gcm-simulated-data-SSP858-2015-2100` | 9 GB, daily `tas`, 31,411 days — the data is **ssp585**; the folder name has a typo |

Both are on a 192 × 384 Gaussian grid (~0.94°, non-uniform latitudes, so no integer alignment),
in Kelvin. Beside v4 it would show what the downscaling bought, but unlike ERA5 — finished
indicators at warming levels — it is raw daily temperature. One map would mean rebuilding
Woodwell's science: find each warming level's 20–30-year window from global mean temperature,
compute the annual indicator inside it and its `min`…`max` spread, then regrid; getting that
subtly wrong yields a plausible, wrong map. And `tas` alone gives only **average temperature
(40101)**: the day counts need `tasmax` / `tasmin`, wet-bulb needs humidity, precipitation `pr`.

Questions for Carlos before any work starts:

1. Can Woodwell supply it already aggregated to warming levels, as ERA5 was? Days of work instead
   of weeks, without the risk of getting the science wrong.
2. If not, which warming-level year windows did v3 and v4 use? A comparison on different windows
   is meaningless.
3. Is average temperature enough to make the point, or are `tasmax` / `tasmin` / `pr` needed?

## The database schema (Phase 3)

Nothing writes the v4 statistics to the database yet. The plan is to target the tables the current
pipeline already uses — `pf_grid_coordinates` for cells, `pf_dataset_statistics` for values —
rather than a parallel schema, which forces three decisions:

- **A new grid.** The 0.1° grid is ~2.21 M new coordinates, each with its own square `cell`
  polygon, registered alongside the 0.2° grid the live maps keep using.
- **Volume.** ≈2.21 M cells × 6 warming levels ≈ **13.3 M rows per map**, × 28 maps ≈ **372 M
  rows** — an order of magnitude above today's statistics table. That forces choices on
  partitioning (likely by dataset), indexing and bulk loading (COPY / pgloader, not row-by-row).
- **Which statistics to store.** The stores carry six (`min`, `p5`, `p50`, `p95`, `max`, `mean`);
  today's columns are `low` / `mid` / `high` plus `mean` / `median`. Keep `min` and `max`, or drop
  them? Only the native rung would be stored; the coarse rungs are tile-only.

## Project background

Distilled from the meetings; the dated minutes are in
[`history/2026-downscaling-meetings.md`](history/2026-downscaling-meetings.md).

**Apr 7, 2026 — scoped and approved.** A statistical downscaling experiment on **one CMIP6 model**
(**MPI**, already used by ISIMIP and REMO) covering **all 30 Probable Futures maps**, at **9–11 km**
against today's 22 km. Estimated compute **~$3,000 for the downscaling plus ~$372 to recalculate
all maps**, on Woodwell's Google Cloud account; Carlos at three days a week for about **12 weeks
from April 20, 2026**. The purpose is **internal evaluation first** — compare against the dynamical
maps, including how each represents tipping points, before deciding whether to publish — which is
why everything here publishes to a separate namespace.

**Jul 22, 2026 — the analysis wish list** (Carlos, Richard, Moustafa, Peter): compare against
observations, old maps against new, raw variables, single-location histograms, and difference
maps. Three items are the provenance of shipped work: *"blue and red for higher and lower"* → the
diverging ramp; *"regrid with nearest neighbor — using the grid of the new maps"* → the detail diff
on 0.1°; *"compare against observational data"* → the ERA5 families.

## Source material

- [`history/2026-downscaling-meetings.md`](history/2026-downscaling-meetings.md) — the dated
  April/July 2026 minutes. Append-only; distil into this file rather than editing them.
- [`charting-modeled-weather-ranges.pdf`](charting-modeled-weather-ranges.pdf) — a 5-page,
  image-only Probable Futures brief on charting the modeled range (p5/p95); no text layer, and no
  part of the pipeline depends on it. It most likely relates to the Factbook "Likelihood chart" in
  [`../DATA.md`](../DATA.md).
