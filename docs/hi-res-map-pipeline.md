# The hi-res map pipeline — `hires-maps` + `vector-tiles`

How the 0.1° downscaled data, the live 0.2° maps and the ERA5 observations become Mapbox tilesets:
the tiling constraints, the resolution pyramid, and what each build computes. The input data is
described in [`downscaled-data.md`](downscaled-data.md), every command is in
[`commands.md`](commands.md), and the reasons behind the choices — plus what is still open — are in
[`decisions-and-status.md`](decisions-and-status.md).

## Contents

- [Vocabulary](#vocabulary)
- [Hard constraints](#hard-constraints)
- [Why low zoom overflows](#why-low-zoom-overflows)
- [The resolution pyramid](#the-resolution-pyramid)
- [Building the map data](#building-the-map-data)
- [Comparison maps: two different questions](#comparison-maps-two-different-questions)
- [ERA5 maps](#era5-maps)
- [A second model: GFDL](#a-second-model-gfdl)
- [Things that look like bugs but are not](#things-that-look-like-bugs-but-are-not)
- [Publishing to Mapbox](#publishing-to-mapbox)
- [Viewing and comparing](#viewing-and-comparing)

## Vocabulary

| Term | Meaning |
|---|---|
| **v3** | the maps live on probablefutures.org today, on a 0.2° (~22 km) grid |
| **v4** | the new downscaled data, on a 0.1° (~11 km) grid — from the MPI model, and now also from GFDL |
| **ERA5** | reanalysis — gridded observations at 0.25°, the yardstick v3 and v4 are judged against |
| **rung** | one complete copy of a map at one cell size, published as its own tileset over a band of zooms |
| **pyramid** | all the rungs of one map — coarse cells when zoomed out, fine cells when zoomed in |
| **variant** | which map family a build belongs to (`hires`, `diff`, `era5`, …); the infix in every file and tileset id. All twelve are listed in [`commands.md`](commands.md#the-twelve-map-families). |

## Hard constraints

> **These four are not tuning knobs. Changing one either costs money or silently breaks the map.**
>
> 1. **`maxzoom` must stay ≤ 5.** Under Mapbox's legacy pricing, tilesets with `maxzoom < 6` are
>    free; raising it can quietly start billing the account. Every recipe pins `maxzoom: 5`.
> 2. **`layer_size` is already maxed.** 2500 KB is the absolute MTS ceiling and every layer already
>    uses it. The only remaining fix for an overflowing tile is **fewer features**.
> 3. **Read the `W201 capped_list`; do not guess the cutover zoom.** Per-layer counts are much lower
>    than whole-tile arithmetic suggests, because the layers are already latitude bands. Any claim
>    about which zoom overflows must come from a publish job report.
> 4. **Publish under a new id namespace.** Every variant gets its own tileset and style ids on the
>    same `probablefutures` account, so production tilesets are never overwritten.

`maxzoom: 5` still gives a usable map because clients **overzoom** — they scale z5 tiles for deeper
zooms, and square grid cells scale perfectly. `maxzoom` limits what is generated, not how far a
user can zoom.

The production recipes (`templates/east.recipe.json`, `west.recipe.json`, `world.recipe.json`; 25
layers, 17 + 7 + 1) all use `minzoom: 2`, `maxzoom: 5`, `tiles.layer_size: 2500`. Each layer is a
regional latitude band (`region_eu_af_6`, …), which already keeps low-zoom tiles smaller than a
global layer would be. Production has never served z0–1, and the app's `MIN_ZOOM` (`mapConsts.ts`)
is 2.2.

## Why low zoom overflows

A web map is a pyramid of 512×512 vector tiles: one tile covers the world at z0, and each zoom step
splits every tile into four, so a tile at zoom `z` spans `360 / 2^z` degrees of longitude. The
number of tiles is fixed by the zoom, not by the data — finer data does not add tiles, it adds
**features inside each tile**, and a low-zoom tile must carry every cell in its area. Each cell is
a square polygon carrying its values as properties (`data_1c_mid`, …).

MTS caps each layer in each tile at `layer_size` (default 1250 KB, maximum 2500 KB). Over the cap it
**silently drops features** and records a **`W201`** warning in the publish job report. The
warning's `capped_list` names the layer, the zooms and the tiles that overflowed, plus the
`layer_size` that would have been needed — the primary diagnostic for this whole class of problem.

Worst-case 0.1° cells in one tile near the equator, order of magnitude only (see constraint 3):

| Zoom | Max 0.1° cells / tile | Fits a 2500 KB layer? (~80–150 B/feature) |
|---|---|---|
| 3 | ~200,000 | **No** — roughly 10× over |
| 4 | ~50,000 | borderline |
| 5 | ~12,600 | yes, comfortably |

Measured on the first native 0.1° publish with the production recipe: `W201` dropped features
**only at z2 and z3**; z4–5 were clean. Most overflowing tiles needed ~2500–3300 KB, and the worst
(the Asia tile `2/3/3`) needed **8183 KB**. Coarsening 2×2 blocks cuts the feature count 4×, which
clears even that tile (8183 → ~2050 KB). For `days-above-35c` the jump is from ~425K features on
the live 0.2° grid to **2,212,863** on the 0.1° grid. A synthetic 4× split of the live grid
reproduced the overflow even with an extra latitude split on top of the regional bands (see git
history), which is why the fix is fewer features rather than more layers.

## The resolution pyramid

The fix is to **show fewer, bigger squares when zoomed out**. At z4 a 0.1° cell is about 2 px, and
at z0 it is a fraction of one — invisible detail carrying many times what the tile can hold. The
rule of thumb behind every rung boundary: a cell should be at least ~1 pixel.

Each coarse rung is an N×N block average of the **native** grid
([`aggregation.py`](../hires-maps/src/hires_maps/aggregation.py)), so the squares nest exactly:

- **Ocean cells are skipped, not counted as zero.** A 2×2 block with two land cells averages only
  those two, so coastlines are not dragged toward zero; an all-ocean block stays blank.
- **The mean is area-weighted by `cos(latitude)`**, so small polar cells do not distort it. Every
  property is averaged this way, including `low` and `high`.

### Rungs per variant

| Variants | Native grid | Rungs: suffix, cell size, zooms |
|---|---|---|
| `hires`, `diff`, `era5v4`, `abs`, `gfdl`, `gfdlabs`, `era5gfdl`, `gfdlmpi`, `gfdlv3` | 0.1° | `""` 0.1° z4–5 · `-p02` 0.2° z2–3 · `-p08` 0.8° z0–1 |
| `era5` | 0.25° | `""` 0.25° z2–5 (single rung) |
| `era5v3`, `v3abs` | 0.2° | `""` 0.2° z2–5 (single rung) |

For `days-above-35c` the three 0.1° rungs hold **2,212,863 / 563,055 / 38,187** features; the
zoomed-out rung is 58× smaller than native. File names follow the suffix:
`40105-hires.geojsonld`, `40105-hires-p02.geojsonld`, `40105-hires-p08.geojsonld`.

**Why the coarser grids need no pyramid.** The pyramid answers feature density, nothing else. The
0.2° grid (~425K cells) is what production has always served at z2–5 as one tileset; its worst z2
tile is estimated at ~2044 KB. ERA5's 593K features are 3.7× sparser than the 2.21M on 0.1°, putting
its worst z2 tile at an estimated ~1665 KB — conservative, since the layers are latitude bands and
ERA5 features carry 6 properties against 18. `era5v4` sits on the 0.1° grid (~1.54M features) and
lands back near the 8183 KB worst case, so it takes the full pyramid. Single rungs start at z2 like
production; only the 0.1° pyramids reach down to z0
([why](decisions-and-status.md#serve-every-zoom-z0-to-z5), and why there is
[no 0.4° rung](decisions-and-status.md#no-04-rung-the-coarsest-rung-starts-at-z0)).

The executable version of this table is `HIRES_RUNGS` and `VARIANTS` in
[`vector-tiles/hires.ts`](../vector-tiles/hires.ts); the build side is `PYRAMID_FACTORS` (1, 2, 8)
in `hires_maps/cli.py`.

### How the map picks a rung

Each rung is uploaded as its own tileset pinned to its own zoom band, and **every rung uses the same
internal layer names**. The style composites every rung tileset and asks for "the climate layer";
Mapbox serves whichever rung owns the current zoom. Zooming in swaps 0.8° squares → 0.2° → 0.1°
without the style knowing the pyramid exists.

## Building the map data

The build goes **straight from Zarr to GeoJSON** — no netCDF step and no database on the way to the
map:

```text
Zarr / live .geojsonld / ERA5 netCDF → hires-maps → .geojsonld → vector-tiles → Mapbox tileset + style
```

The database is off the critical path for tiles. It is still needed for the app's other features —
click-a-point popups, CSV downloads, the public data API — which is Phase 3
([status](decisions-and-status.md#status)).

For every land cell a build writes one feature:

- **geometry** — a square of ± half the rung's cell size around the cell centre.
- **properties** — the 18 names the live maps and styles already use, `data_{baseline,1c,1_5c,2c,
  2_5c,3c}_{low,mid,high}`, from warming levels `0.5, 1.0, 1.5, 2.0, 2.5, 3.0` (the same mapping the
  database views apply). `low` = `p5`, `high` = `p95`, `mid` = `mean` or `p50` per indicator. ERA5
  builds carry only the first two levels, so six properties.
- Ocean and no-data cells are skipped; a cell that is NaN at only some levels gets `null` there,
  **never 0**.
- Values carry exactly the precision of the live importer's `stat_fmt`
  (`netcdfs/import/helpers.py`), re-implemented in `hires_maps/formatting.py`: **integers truncated
  toward zero** for °C / days / mm / %, one decimal for the z-score map. Truncation is parity, not
  cosmetics — 34.9 °C is published as 34 today, so rounding would make every popup and CSV disagree
  with the live maps by up to a unit. Comparison maps are the exception (see below).

Because format, property names and output path match what the existing tooling expects, the
`vector-tiles` uploader and the map styles need no changes.

### Stage order

Each builder runs the stages in [`geojson/stages.py`](../hires-maps/src/hires_maps/geojson/stages.py)
in its own order:

| Builder | Order |
|---|---|
| `build` (`hires`, `gfdl`; `abs`, `gfdlabs` skip the change) | transform → coarsen → land mask → change |
| `build_diff` (`diff`, `gfdlv3`) | transform → change → subtract live → coarsen → land mask |
| `build_gfdl_diff` (`gfdlmpi`) | transform → change, on both stores → subtract MPI → coarsen → land mask |
| `build_era5_map` (`era5`) | mask only — no transform, no change |
| `build_era5_v4_diff` (`era5v4`, `era5gfdl`) | subtract ERA5 → coarsen → land mask |
| `build_era5_v3_diff` (`era5v3`) | `from_change` → subtract ERA5 → land mask |
| `build_v3_absolute` (`v3abs`) | `from_change` → land mask |

- **The transform runs before coarsening**, so coarse rungs average in the published unit. That
  matters for water balance, whose percentile → z mapping is curved.
- **`build` takes the land mask before the change**, because the zeroed baseline is finite and
  would make every ocean cell look like land. (Change before or after coarsening is immaterial:
  both are linear, and the stores carry the same land mask at every level.)
- **`build_diff` must join the live map at native resolution.** `livemaps.parent_index` is exact
  integer-tenths arithmetic pinned to the live centres (89.8, 89.6, …), but block means at factor 2
  sit on half-tenths (89.95, 89.75, …) that `np.rint` rounds half-to-even (89.95 → 900 but
  89.75 → 898). Coarsening first would silently shift the parent map.
- **`build_diff` must mask after subtracting.** Its mask means "both halves have a value", which
  only exists once `new − live` has propagated NaN; masking on the new side alone would emit ~858K
  coastal cells whose value came from a NaN.

### Change maps and unit conversions

Not every store is in the form its live map publishes. The registry (`indicators.py`) records it:

| Live id | Map | What the builder does |
|---|---|---|
| 40601, 40613, 40614, 40616, 40704 | precipitation, snowy days, wildfire danger days | emit `value(wl) − value(0.5)` |
| 40703 | water balance | percentile → SPEI z-score, **then** the change |
| 40701, 40702 | drought | ×100 |
| all others | heat, day counts | absolute values, unchanged |

- **The change is derived, not read from the store's `diff_*` variable**
  ([why](decisions-and-status.md#change-maps-derive-the-change-rather-than-reading-diff_);
  equivalence is in [Verified results](decisions-and-status.md#verified-results)).
- **The baseline slot differs from live.** The hi-res `build` zeroes `data_baseline_*` on change
  maps (`stages.to_change(zero_baseline=True)`). The live exports do not: they carry the
  **absolute** baseline in the 0.5 °C slot (40601: median `data_baseline_mid` 727 mm beside a
  median `data_1c_mid` of +12 mm), because the zeroing view in `netcdfs/import/util/temp.sql` is
  commented out of `geojson/Makefile`. It only shows in popups and CSVs — the app never paints the
  baseline layer of a change map (picking 0.5 °C jumps to 1.0 °C). Which one is wanted is an
  [open question](decisions-and-status.md#open-questions).
- **`pct100`.** The drought stores hold a 0–1 fraction although their metadata says
  `units: percent`: their baselines land on 0.31 and 0.045, exactly the fractions the live
  definitions predict (share of months with SPEI-12 below −0.5 and −1.6), and they cap at 1.0.
- **`percentile_to_z`.** The water-balance store holds a percentile of the fitted distribution; the
  live map is an SPEI z-score, which is the standard-normal quantile of that percentile, so
  `z = Φ⁻¹(p / 100)`. Carlos confirmed the forward direction is `NormalDist().cdf(z) * 100`, so this
  is its exact inverse; the baseline converts to a land-mean z of +0.03, as it must. Only
  percentiles of exactly 0 (or 100), where Φ⁻¹ is infinite, are clamped to ±`Z_LIMIT` = 6.0 —
  3,800 of 79,669,080 finite values on the full grid, 3,582 in the 18 slices a build reads; the
  build logs the count. Everything else, down to a percentile of 0.00023 (z = −4.6), converts
  exactly: the tail is real, and a percentile floor (e.g. at the 0.05th) would collapse 522,057 of
  those values onto one number.

### Change maps republished as absolute

A change map cannot sit beside an ERA5 map, which is absolute. So the `is_change` indicators can be
rebuilt as absolute maps from either side; every other indicator is absolute already and both
commands refuse it.

- **`abs`** — v4 at 0.1°, three rungs. The store is already absolute, so the build skips the change.
- **`v3abs`** — the live map at 0.2°, one rung. `stages.from_change` adds the export's absolute
  baseline back: `absolute(wl) = data_baseline_* + data_{wl}_*`. The same sum exists in SQL
  (`pf_private.aggregate_pf_statistics_change_to_absolute` in `temp.sql`, wired through the
  commented-out `EXPORT_QUERY_WITH_ABSOLUTE_VALUES_FOR_CHANGE_MAPS` in `geojson/Makefile`) for when
  the values need to land in the database.

Seven indicators qualify: 40601, 40607 (v3 only), 40613, 40614, 40616, 40703 and 40704. **40612**
cannot: its export ships `data_baseline_mid` as null on every feature, and it is a return-period
ratio whose baseline is 1× by definition. **40703** is the quiet case: SPEI is normalised to the
baseline period, so its live baseline is ~0 everywhere (median 0.0, range −0.2…0.3) and the
republish lands within one legend bin of the change map.

**These need absolute stops.** The live `map.stops` are change scales (40601: −100…+100 mm) and
every absolute precipitation total exceeds the top one, so on the old ramp the whole map is one
colour. Each dataset carries an `absoluteMap` in `configs.ts` — stops at roughly the 14th–86th
percentiles of the combined v3 + ERA5 land distribution, except 40614, which uses thresholds (any
snow, a week, a month, a season) because most land has zero snowy days — and `create-tilesets`
refuses to publish without one.

## Comparison maps: two different questions

Because the grids differ by 4×, "how do the new maps differ from the live ones?" is really two
questions. Separating resolution effects from data changes is the classic trap when comparing
mismatched grids.

**Detail diff — "what detail did we gain?"** For each new 0.1° cell,
`new − the live 0.2° value covering it`, on the 0.1° grid. Highlights coastlines, mountains and
cities where the finer grid changes the picture. Four new cells share one live parent, so
0.2°-blocky structure at deep zoom is signal, not an artifact.

**Model diff — "did the underlying model change?"** (v4 against v3, not GFDL against MPI.) Aggregate
the new data back to 0.2° and diff at matched resolution. Near zero everywhere means pure refinement; hotspots mean the values moved.

The `diff` variant is the **detail diff**; the model diff is not built. A swipe comparison cannot
show a systematic bias — two uniformly offset maps still look alike — which is what these maps are
for.

### Details that matter

- **The live half is the published GeoJSON** in `data/mapbox/mts/old-geojson/`, read by
  `livemaps.py`, so the comparison is against what users see. `-99999` (error) and `-88888` (barren
  land) are sentinels, read as no-data.
- **The grids are centre-aligned**: live cell *k* sits exactly on new index `2 + 2k` on both axes,
  so the parent lookup is integer arithmetic with no interpolation. It is done in integer tenths of
  a degree because floating point fails — `(89.8 − 89.7) / 0.2` is `0.49999999999999994`. The grids
  are not nested, so a new cell at an odd index sits on a live boundary; the tie breaks upward
  (south for latitude, east for longitude). A cell more than half a live cell outside the live grid
  gets no parent, so the poles are null rather than extrapolated.
- **Only cells where both halves have a value are compared**; the rest are `null`, never 0, or
  every coastline would read as a disagreement. Each build prints the three counts **on the native
  0.1° grid** even when writing a coarse rung (at factor 8 a block holding one comparable cell
  would count as wholly comparable). For 40105: **1,354,932** comparable, **858,098** new-only,
  **347,280** live-only — both fringes are coastline and island effects. A large live-only count is
  the one that signals a problem.
- **Change maps keep the v4 absolute baseline** (`zero_baseline=False`) to match the live exports, so
  the baseline slot compares absolute with absolute and every other slot change with change.
- **One decimal for every unit** (`DIFF_DECIMALS`), unlike the maps themselves. The live values are
  already truncated, but a real +0.7 °C disagreement truncated again to 0 would make the map claim
  agreement — the one thing a comparison map must never do.
- **`low`/`mid`/`high` stop being an ordered range.** Each compares its own statistic, so `low` can
  exceed `high` — a cell in India reads `low +2.0, mid −4.9, high −17.0`. The fill reads `mid`
  only, but the app's popup renders the triplet as a "cooler / average / warmer year" range, which
  is meaningless here.
- **Output** goes to `data/mapbox/mts/diff-geojson/{id}-diff[-p02|-p08].geojsonld`, beside
  `old-geojson/`. The folder name is the `subdir` of `VARIANTS` in `hires.ts` and must match
  `_VARIANT_DIRS` in `hires_maps/geojson/output.py`. It is passed to the uploader separately from
  the dataset id because that id becomes the Mapbox tileset source id, which cannot contain a slash.

### The diverging ramp

Every signed variant (`diff`, `era5v3`, `era5v4`) is styled with `diffMap` — `DIFF_COLORS` with a
`DIFF_STOPS` family per unit, in `vector-tiles/configs.ts` — and `create-tilesets` refuses a dataset
without one. Zero means "the two datasets agree", so the ramp is **diverging**, following
matplotlib's `RdBu_r`: hue carries the sign (blue = first-named dataset lower, red = higher),
saturation the magnitude. The palette follows four rules:

1. **No hex may appear in any climate ramp**, so a comparison map is never mistakable for a climate
   map at a glance.
2. **Lightest in the middle, darkest at both ends**, so agreement is the reading the eye skips.
3. **The neutral band must not resemble `#f5f5f5` or `#e6e6e6`.** `getFillColorExpresion` in
   `utils.ts` reserves those for the `step` default (which catches null, outside-the-intersection
   cells) and for barren land; *no data* must never look like *no difference*. That is why the
   textbook `RdBu_r` centre `#f7f7f7` is not used.
4. **Stops stay symmetric about zero**, or the eye reads a bias that is not there.

## ERA5 maps

ERA5 is **reanalysis**: real observations — stations, satellites, buoys — fed through a weather
model to fill the gaps. v3 and v4 are both models, so comparing them shows only that they disagree;
ERA5 is the one dataset here that can say which is closer to what happened. What the files contain
is in [`downscaled-data.md`](downscaled-data.md#era5-files).

| Variant | Value | Grid | Question |
|---|---|---|---|
| `era5` | ERA5's own values | 0.25° | what was observed |
| `era5v3` | v3 − ERA5 | 0.2° | how wrong is the map we publish today |
| `era5v4` | v4 − ERA5 | 0.1° | is the new data closer to reality |

Positive (red) means **we** read higher than was observed — the same reading as `diff`, where red
means the first-named dataset is higher. At the baseline (0.5 °C) the comparison is a straight model
bias, modelled 1971–2000 against the observed equivalent, and is the headline; 1.0 °C is a softer
check because the observed window is short.

**The standalone map** applies no transform (every transform belongs to the drought and
water-balance maps, which ERA5 lacks) and no change step, even for the change indicators
([why](decisions-and-status.md#era5-stays-absolute)). It uses the live truncation rule, so its
popups compare directly with published maps, and the dataset's normal `map` ramp — a change scale
for the five change indicators, an [open question](decisions-and-status.md#for-the-team). It is
**not land-masked**: it emits ERA5's finite mask as is, minus the duplicate +180° seam column. It
is the place to catch reader bugs — a wrong longitude roll, a missed Kelvin conversion or the wrong
percentile column is obvious on a standalone map and invisible inside a subtraction.

**The comparisons** are built on the grid of the dataset being judged, with ERA5 looked up per cell
([why](decisions-and-status.md#era5-comparisons-sit-on-the-grid-of-the-dataset-being-judged)):

- **The lookup is exact.** 0.25° divides into neither 0.2° nor 0.1°, so `livemaps`' tenths do not
  apply, but in units of 0.025° every grid is an integer lattice: ERA5 centres are multiples of 10
  with boundaries at `10k ± 5` (odd), while every v4 centre (multiples of 4) and v3 centre
  (`3592 + 8k`) is even. No target centre ever lands on an ERA5 boundary, so there are no ties;
  `test_era5.py` asserts this on the real axes. Latitude is clipped at the poles (NaN, never a
  borrowed edge value); longitude wraps, so 179.975° belongs to ERA5's 180.0° cell, the same column
  as −180°.
- **Both sides are absolute.** The v3 side runs `from_change` on the change maps; the v4 stores are
  already absolute (40601's baseline median is 387 mm, not a delta), so the v4 side never runs
  `to_change`. No unit transform is involved.
- **One decimal on both**, for opposite reasons: v3 is already truncated, so truncating the
  difference again would erase a real +0.7 bias; v4 is never truncated, so its sub-integer signal is
  genuine.
- **`era5v4` subtracts at native resolution and coarsens afterwards**, because
  `coarsen(ours − ERA5)` area-weights all 3–4 ERA5 cells a 0.8° block spans, while
  `coarsen(ours) − ERA5[parent(block centre)]` would pick one.
- **Antarctica.** ERA5 stops at 64.25°S. v4 covers Antarctica, so `era5v4` loses **668,445 of
  2,213,030 land cells (30.2%)**, all polar. v3 stops at 56.8°S, so ERA5 covers everything v3
  publishes and `era5v3` loses only 813 cells, scattered between 51.6°N and 43.6°S — coastline and
  small-island mask differences. Missing cells are not emitted; 0 would paint a continent as
  agreement.
- **The hole's edge happens to fall on a block boundary.** ERA5's last finite row puts the null
  boundary at v4 row 1543, and 1544 = 8 × 193 = 2 × 772, so no 0.2° or 0.8° block is partly covered.
  That is a property of today's data, not of the code: if ERA5's mask moved one row the edge would
  straddle blocks, and the native-grid coverage counts would not reveal it.

## A second model: GFDL

v4 is one climate model, MPI-ESM1-2-HR, downscaled. **GFDL-ESM4** has been through the same
downscaling, so every v4 map can be redrawn from it to show where a second model agrees. The stores
sit beside MPI's (`<slug>/<slug>_GFDL-ESM4_ww-isimip_ssp585_wls.zarr`) and match them in format,
grid, land mask, warming levels and variable names, so nothing in the pipeline changes except which
store `stages.load` opens.

| Family | Built by | What it is |
|---|---|---|
| `gfdl` | `build --model gfdl` | GFDL itself — `hires` for the second model |
| `gfdlabs` | `absolute --model gfdl` | a GFDL change map as absolute — `abs` for the second model |
| `era5gfdl` | `era5-diff --reference v4 --model gfdl` | GFDL − ERA5 — `era5v4` for the second model |
| `gfdlmpi` | `gfdl-diff` | GFDL − MPI |
| `gfdlv3` | `diff --model gfdl` | GFDL − v3 — `diff` for the second model |

All five are 0.1° pyramids, written to one folder, `data/mapbox/mts/gfdl-geojson/`, and publish as
map version 4; the infix is the only thing that tells a GFDL tileset from an MPI one ([why](decisions-and-status.md#a-second-model-is-a-family-under-v4-not-a-new-map-version)).

**`gfdlmpi` compares published values**, like `diff`: both stores go through the transform and,
for a change map, the change step with the absolute baseline kept. So the baseline slot answers "do
the models agree on today's climate?" and every other slot "do they agree on the change?". The
second is where they differ most: on precipitation MPI gets wetter by +3 °C where GFDL gets slightly
drier, and the two disagree on the direction of change in ~21% of land cells at +3 °C. The grids are
identical, so the subtraction is cell for cell, and only cells where both models have a value are
emitted. The build refuses two stores on different grids rather than misalign them.

**`gfdlv3` is `diff` with the GFDL store**: the same detail comparison against the live v3 map,
the same parent lookup and the same coastline fringe left out. It mixes two changes at once — the
new downscaling and the other climate model — so it is read beside `diff` (the downscaling alone)
and `gfdlmpi` (the model alone). 40202 has no v3 export, so it has no `gfdlv3` map, as it has no
`diff`.

## Things that look like bugs but are not

- **Antarctica is blank on every ERA5 map** — ERA5 has no data south of 64.25°S.
- **ERA5 comparison blocks are unevenly sized.** 0.25 / 0.1 = 2.5, so ERA5 replicated onto 0.1°
  gives blocks 2 or 3 cells per side, alternating; on 0.2° it is 1 or 2.
- **ERA5 maps have only two warming levels**, because the observed record only reaches ~1.2 °C.
  `data_1_5c_*` and up are absent, not null.
- **The standalone ERA5 map has values over some ocean** — open Pacific but not open Atlantic, in
  ~5° rectangles. That is ERA5's own finite mask.
- **`era5_only` in an ERA5 comparison's build output is not a check.** ERA5 has values over water
  where v3 and v4 have no land, so it runs to ~500K (v3) or millions (v4). Read `both` and the ours-only
  count: `both` collapsing, or v3-only jumping from a few hundred into the tens of thousands, is
  what a longitude-roll regression looks like.
- **Every 40704 `diff` value is a whole number.** Its `mid` is `p50`, and the median of an integer
  day count is an integer: 0 of 1,433,646 `p50` values in the store are fractional, against 94.5% of
  the `mean` values. Its live export is also unusually sparse — 682,452 sentinel values, because
  barren land has no fuel and is flagged rather than zeroed.

## Publishing to Mapbox

```bash
cd vector-tiles
npm run create-tilesets -- 40105 --hi-res   # 6 tilesets (east + west × 3 rungs), 1 style
```

Each variant flag selects one entry of `VARIANTS` in [`hires.ts`](../vector-tiles/hires.ts): its
rungs, its source subfolder and its palettes (`map`, `diffMap` or `absoluteMap`; the first one the
dataset defines wins). For each rung the uploader uploads the source, validates the recipe, creates
an east and a west tileset pinned to the
rung's zoom band (`setRungLayers`), publishes them one at a time (back-to-back publishes trip
Mapbox's 429 rate limit), then creates **one** style compositing every rung (`hiResCompositeUrl`).
The code is `processHiResDataset` in `createTilesets.ts`. The dataset id stays the 5-digit
production id (`tokenizeDatasetId` requires it) and the variant goes in the infix; the longest
tileset id, `40105-era5v4-p08-east-v4`, is 24 characters against Mapbox's 32. Every flag is in
[`commands.md`](commands.md#2-publishing--npm-run-create-tilesets).

After publishing, **read the job report's `W201`** and expect no drops at any zoom. If z0 still
overflows for a large landmass, the answer is a coarser 1.6° (`-p16`) rung; if z0 is comfortable,
z0–1 could merge onto a finer rung.

## Viewing and comparing

**MapBuilder** loads `mapbox://styles/{account}/{dataset.mapStyleId}` (from
`packages/lib/src/consts/datasets.ts`): point a dev/staging entry at the style id `create-tilesets`
prints. **CompareMaps.tsx** is a `mapbox-gl-compare` swipe between two styles, live against new.
The app's own map list reads `pf_maps`; the SQL that registers a style is in
[`commands.md`](commands.md#3-registering-a-map-version-in-the-database).
