# Command reference — building and publishing the experimental maps

Every command used to build, publish and register the twelve experimental map families. How the
builds work is in [`hi-res-map-pipeline.md`](hi-res-map-pipeline.md).

Three steps, always in this order:

```text
hires-maps <command>                          # Zarr / live export / ERA5 netCDF -> .geojsonld on disk
npm run create-tilesets -- <id> --<variant>   # .geojsonld -> Mapbox tilesets + style
SQL                                           # style id -> a pf_maps row the app can read
```

Nothing is published until step 2, and nothing appears in the app until step 3.

## The twelve map families

They differ only in what a cell means and which grid it sits on, so they differ only by an infix in
every filename and tileset id. v4 has two climate models behind it — **MPI** (what `hires`, `diff`,
`abs` and `era5v4` are built from) and **GFDL** — and both publish as map version 4, told apart by the
infix: `probablefutures.40601-hires-west-v4` is MPI, `probablefutures.40601-gfdl-west-v4` is GFDL.
Every GFDL family, the three comparisons included, is written to one folder, `mts/gfdl-geojson/`.

| Variant | What a cell means | Grid | Rungs | Output folder | Colour ramp |
|---|---|---|---|---|---|
| `hires` | the new v4 data itself | 0.1° | 3: native z4–5, `-p02` z2–3, `-p08` z0–1 | `data/mapbox/mts/` | `map` |
| `diff` | v4 − v3 — *did the numbers move* | 0.1° | 3 | `mts/diff-geojson/` | `diffMap` |
| `era5` | ERA5's own observed values | 0.25° | 1 (z2–5) | `mts/era5-geojson/` | `absoluteMap`, else `map` |
| `era5v3` | v3 − ERA5 — *how wrong is what we publish today* | 0.2° | 1 (z2–5) | `mts/era5-geojson/` | `diffMap` |
| `era5v4` | v4 − ERA5 — *is the new data closer to reality* | 0.1° | 3 | `mts/era5-geojson/` | `diffMap` |
| `abs` | a v4 change map republished as absolute | 0.1° | 3 | `data/mapbox/mts/` | `absoluteMap` |
| `v3abs` | a v3 change map republished as absolute | 0.2° | 1 (z2–5) | `data/mapbox/mts/` | `absoluteMap` |
| `gfdl` | v4 from the GFDL model (`hires` is MPI) | 0.1° | 3 | `mts/gfdl-geojson/` | `map` |
| `gfdlabs` | a GFDL change map republished as absolute | 0.1° | 3 | `mts/gfdl-geojson/` | `absoluteMap` |
| `era5gfdl` | GFDL − ERA5 — `era5v4` for the second model | 0.1° | 3 | `mts/gfdl-geojson/` | `diffMap` |
| `gfdlmpi` | GFDL − MPI — *do the two models agree* | 0.1° | 3 | `mts/gfdl-geojson/` | `diffMap` |
| `gfdlv3` | GFDL − v3 — `diff` for the second model | 0.1° | 3 | `mts/gfdl-geojson/` | `diffMap` |

**Sign convention for the comparison families:** positive (red) means the **first-named**
dataset reads higher, so on `era5v3`, `era5v4` and `era5gfdl` red means we read hotter or wetter
than was observed, on `gfdlmpi` that GFDL reads higher than MPI, and on `gfdlv3` that GFDL reads
higher than the live v3 map. `gfdlv3` mixes two changes — the new downscaling and the other model —
so read it beside `diff` and `gfdlmpi`, which separate them. Run both ERA5 comparisons
and the migration argument becomes a number — see
[Verified results](decisions-and-status.md#verified-results).

## 1. Building — `hires-maps`

Run from `hires-maps/` with the venv active (or as `.venv/bin/hires-maps`). The commands in the
"One indicator" column take `--out PATH` and `--limit N` (write only the first N features: a smoke
test that touches the whole code path in seconds). A build that cannot run prints `skip '<slug>' — <reason>`;
a successful one prints e.g. `days-above-35c: wrote 1,234 features -> 40105-hires-p02.geojsonld`.

| Family | One indicator | All rungs | Every indicator |
|---|---|---|---|
| `hires` | `build SLUG [--factor 1\|2\|8]` | `pyramid SLUG` | `build-all [--pyramid]` |
| `diff` | `diff SLUG [--factor 1\|2\|8]` | `diff-pyramid SLUG` | `diff-all [--pyramid]` |
| `era5` | `era5-map SLUG` | — (single rung) | `era5-map-all` |
| `era5v3` | `era5-diff SLUG` | — (single rung) | `era5-diff-all` |
| `era5v4` | `era5-diff SLUG --reference v4 [--factor 1\|2\|8]` | `era5-diff SLUG --reference v4 --pyramid` | `era5-diff-all --reference v4 [--pyramid]` |
| `abs` | `absolute SLUG [--factor 1\|2\|8]` | `absolute-pyramid SLUG` | — |
| `v3abs` | `v3-absolute SLUG` | — (single rung) | — |
| `gfdl` | `build SLUG --model gfdl` | `pyramid SLUG --model gfdl` | `build-all --model gfdl [--pyramid]` |
| `gfdlabs` | `absolute SLUG --model gfdl` | `absolute-pyramid SLUG --model gfdl` | — |
| `era5gfdl` | `era5-diff SLUG --reference v4 --model gfdl` | add `--pyramid` | `era5-diff-all --reference v4 --model gfdl [--pyramid]` |
| `gfdlmpi` | `gfdl-diff SLUG [--factor 1\|2\|8]` | `gfdl-diff SLUG --pyramid` | `gfdl-diff-all [--pyramid]` |
| `gfdlv3` | `diff SLUG --model gfdl [--factor 1\|2\|8]` | `diff-pyramid SLUG --model gfdl` | `diff-all --model gfdl [--pyramid]` |

`--factor` picks the rung: `1` = 0.1° (z4–5), `2` = 0.2° (z2–3), `8` = 0.8° (z0–1). The `-all`
commands accept `--limit N` too.

**`--model mpi|gfdl`** picks which store a v4 build reads, and with it the family: `mpi` (the
default) gives `hires` / `diff` / `abs` / `era5v4`, `gfdl` gives `gfdl` / `gfdlv3` / `gfdlabs` /
`era5gfdl`. It is a usage error on `era5-diff --reference v3`, which has no model to pick. The `-all` commands with `--model gfdl`
build every indicator that has a GFDL store, so a new download is picked up without code changes.

`era5-diff`'s `--reference` defaults to `v3`, so the bare command judges the map live today.
`--factor` and `--pyramid` are a usage error with `v3` (its grid has one rung), and `--out` is
rejected with `--pyramid`.

| | `--reference v3` | `--reference v4` |
|---|---|---|
| Second half needed | a live v3 export | a downscaled v4 store |
| Buildable | 23 of 24 (40202 has no export) | 23 of 24 (`dry-hot-days` has no store) |
| Antarctica | fully covered | ~30% of land cells empty |

`era5-diff-all` therefore gates on the live exports for v3 and on the stores for v4, and names
whichever half is missing.

### What can be built

```bash
hires-maps coverage
```

One row per indicator: whether its v4 store, live v3 export and ERA5 file are on disk, and which
families it can therefore be built as, with a count per family. Below the table it lists anything
on disk the registry does not know: store folders, ERA5 files and live exports. Run it first when
something will not build, and after any data drop.

## 2. Publishing — `npm run create-tilesets`

Run from `vector-tiles/`. The `--` after `npm run` is required; npm swallows the flags otherwise.
Requires `MAPBOX_ACCESS_TOKEN`, `S3_BUCKET_NAME` and `APP_ENV` in `vector-tiles/.env` (see
`.env.example`).

```bash
npm run create-tilesets -- <id> [<id> ...] [variant flag] [--suffix=-N] [--publish-only]
```

| Flag | Publishes | Reads |
|---|---|---|
| *(none)* | production tilesets, no pyramid | `{id}.geojsonld` |
| `--hi-res` | `hires`, 3 rungs | `{id}-hires[-p02\|-p08].geojsonld` |
| `--diff` | `diff`, 3 rungs | `diff-geojson/{id}-diff[-p02\|-p08].geojsonld` |
| `--era5` | `era5`, 1 rung | `era5-geojson/{id}-era5.geojsonld` |
| `--era5-diff` | `era5v3`, 1 rung | `era5-geojson/{id}-era5v3.geojsonld` |
| `--era5-v4-diff` | `era5v4`, 3 rungs | `era5-geojson/{id}-era5v4[-p02\|-p08].geojsonld` |
| `--absolute` | `abs`, 3 rungs | `{id}-abs[-p02\|-p08].geojsonld` |
| `--v3-absolute` | `v3abs`, 1 rung | `{id}-v3abs.geojsonld` |
| `--gfdl` | `gfdl`, 3 rungs | `gfdl-geojson/{id}-gfdl[-p02\|-p08].geojsonld` |
| `--gfdl-absolute` | `gfdlabs`, 3 rungs | `gfdl-geojson/{id}-gfdlabs[-p02\|-p08].geojsonld` |
| `--era5-gfdl-diff` | `era5gfdl`, 3 rungs | `gfdl-geojson/{id}-era5gfdl[-p02\|-p08].geojsonld` |
| `--gfdl-mpi-diff` | `gfdlmpi`, 3 rungs | `gfdl-geojson/{id}-gfdlmpi[-p02\|-p08].geojsonld` |
| `--gfdl-v3-diff` | `gfdlv3`, 3 rungs | `gfdl-geojson/{id}-gfdlv3[-p02\|-p08].geojsonld` |

One variant flag per run; every flag's settings come from `VARIANTS` in `vector-tiles/hires.ts`.
Modifiers:

| Flag | Effect |
|---|---|
| `--suffix=-3` | appended to every tileset id **and** the style name, to publish a second set without colliding. Must be written with `=`; the space form is an error. |
| `--publish-only` | skip the slow upload + create and just publish tilesets that already exist (resume after a failure). Variants only — it errors without a variant flag. |

Re-running the same suffix is safe: an existing tileset has its recipe updated instead. There is
no "all datasets" mode — `start()` exits if no ids are passed. The script prints the new
`style id:` at the end; that is what step 3 needs.

## 3. Registering a map version in the database

The app only sees a style once a `pf_maps` row points at it. This clones the dataset's most recent
row, swaps in the new style id, and marks it the latest version:

```sql
insert into pf_public.pf_maps (
  dataset_id, map_style_id, name, description, stops, bin_hex_colors, status, "order",
  is_diff, step, binning_type, bin_labels, slug, data_labels, method_used_for_mid,
  map_version, is_latest
)
select
  m.dataset_id,
  '<NEW_MAPBOX_STYLE_ID>',   -- printed by create-tilesets: "style id: ..."
  m.name, m.description, m.stops, m.bin_hex_colors,
  'draft',                   -- keep out of production until reviewed
  m."order", m.is_diff, m.step, m.binning_type, m.bin_labels, m.slug,
  m.data_labels, m.method_used_for_mid,
  4,                         -- map_version: 4 = the v4 generation
  true                       -- is_latest
from pf_public.pf_maps m
where m.dataset_id = <DATASET_ID>
order by m.map_version desc nulls last
limit 1
returning *;
```

Only the **style id** and the **dataset id** change per dataset; the legend, stops and labels are
inherited, so only the tiles change. That is right for `hires`, and wrong for the comparison and
absolute families, whose rows need their own stops — an
[open question](decisions-and-status.md#open-questions).

**Do not register a GFDL style this way.** The app keeps one row per `(dataset, map_version)`, so a
second `map_version = 4` row would hide MPI's. GFDL styles go into a MapBuilder registry in the
apps repo, as the ERA5 styles do (`era5Maps.ts`).

```sql
-- what exists
select dataset_id, name, is_diff from pf_public.pf_maps where dataset_id > 40000 order by dataset_id;
select * from pf_public.pf_maps where is_latest and dataset_id > 40000;

-- roll back a batch (destructive — run it as a select first)
delete from pf_public.pf_maps
where map_version = 4 and extract(year from created_at)::int = 2026;
```

### Auditing what is on the Mapbox account

Mapbox has no reverse lookup from a tileset to the styles using it. `tileset-usage` builds one — it
lists every tileset and every style (drafts included), reads each style's `sources`, and subtracts:

```bash
npm run tileset-usage                                    # tilesets no style references
npm run tileset-usage -- --index                         # the full tileset -> styles index
npm run tileset-usage -- probablefutures.40101-east-v3   # check one tileset
npm run tileset-usage -- --no-drafts                     # faster, but misses draft-only use
```

Reports land in `vector-tiles/tileset-audit/` (gitignored). It is **read-only**. "No style
references it" is not "nobody needs it" — an app config or a saved URL can point at a tileset no
style does — so check before deleting.

## 4. Rebuilding each family

Build commands run from `hires-maps/`, publish commands from `vector-tiles/`. There is no
"all datasets" publish, so the ids are listed.

**The id sets:**

| Set | Ids |
|---|---|
| **V4** — every v4 store (28) | 40101 40102 40103 40104 40105 40106 40107 40110 40201 40202 40203 40204 40205 40206 40207 40301 40302 40303 40304 40305 40601 40613 40614 40616 40701 40702 40703 40704 |
| **E5** — every ERA5 file (24) | 40101 40102 40103 40104 40105 40106 40107 40201 40202 40203 40204 40205 40206 40207 40301 40302 40303 40304 40305 40601 40607 40613 40614 40616 |
| **G** — every GFDL store (24) | 40101 40102 40103 40104 40105 40106 40107 40110 40201 40202 40203 40204 40205 40206 40207 40301 40302 40303 40304 40305 40601 40613 40614 40616 — `hires-maps coverage` lists the current set |

| Family | Build | Publish (`npm run create-tilesets -- <ids> <flag>`) |
|---|---|---|
| `hires` | `hires-maps build-all --pyramid` | V4, `--hi-res` |
| `diff` | `hires-maps diff-all --pyramid` | V4 minus 40202, `--diff` |
| `era5` | `hires-maps era5-map-all` | E5, `--era5` |
| `era5v3` | `hires-maps era5-diff-all` | E5 minus 40202 and 40607, `--era5-diff` |
| `era5v4` | `hires-maps era5-diff-all --reference v4 --pyramid` | E5 minus 40607, `--era5-v4-diff` |
| `abs` | `absolute-pyramid` for each slug below | 40601 40613 40614 40616 40703 40704, `--absolute` |
| `v3abs` | `v3-absolute` for each slug below, plus `dry-hot-days` | 40601 40607 40613 40614 40616 40703 40704, `--v3-absolute` |
| `gfdl` | `hires-maps build-all --model gfdl --pyramid` | G, `--gfdl` |
| `gfdlabs` | `absolute-pyramid SLUG --model gfdl` for each change slug in G | the change ids in G (40601 40613 40614 40616), `--gfdl-absolute` |
| `era5gfdl` | `hires-maps era5-diff-all --reference v4 --model gfdl --pyramid` | G ∩ E5, `--era5-gfdl-diff` |
| `gfdlmpi` | `hires-maps gfdl-diff-all --pyramid` | G, `--gfdl-mpi-diff` |
| `gfdlv3` | `hires-maps diff-all --model gfdl --pyramid` | G minus 40202, `--gfdl-v3-diff` |

The change-indicator slugs for `abs` and `v3abs`: `total-annual-precipitation` (40601),
`wettest-day` (40613), `snowy-days` (40614), `wettest-90-days` (40616), `average-water-balance`
(40703), `wildfire-danger-days` (40704); `dry-hot-days` (40607) has no v4 store, so it is `v3abs`
only.

```bash
# e.g. the era5v4 family
hires-maps era5-diff-all --reference v4 --pyramid
cd ../vector-tiles
npm run create-tilesets -- \
  40101 40102 40103 40104 40105 40106 40107 40201 40202 40203 40204 40205 40206 40207 \
  40301 40302 40303 40304 40305 40601 40613 40614 40616 --era5-v4-diff
```

**Disk and time.** A 0.1° indicator is ~408 MB native + ~105 MB `-p02` + ~7 MB `-p08`, so a
23-indicator `--pyramid` batch is ~12 GB and ~6 min (native only, ~9 GB). `era5-diff-all` for v3 is
~2.5 GB and ~2 min. Each `--era5-diff` dataset uploads ~112 MB, each `--era5-v4-diff` ~520 MB.
Publish one, look at it in a dev style, then run the batch.

## 5. Known blockers and traps

- **40202 frost-nights has no v3 export** (`old-geojson/40202.geojsonld` is missing), so it has no
  `diff` and no `era5v3`. It does build `era5v4`, which needs only the ERA5 file and the v4 store.
- **40607 dry-hot-days** has no v4 store (so no `hires`, `diff`, `era5v4` or `abs`) and no `diffMap`
  in `configs.ts`, so `--era5-diff` throws for it even though `era5-diff dry-hot-days` builds. It
  takes `diffMap(DIFF_STOPS.days)` like every other day-count map when it is wanted.
- **A store whose folder name is not in the registry is skipped**, listed under "not in the
  indicator registry", by every `-all` command — a slug typo costs a whole map without failing. Run
  `hires-maps coverage` after any data drop. **`aridity-index`** in the bucket is such a folder: it
  is not one of the 28 indicators and has no live map, so it needs a registry entry (id, unit,
  stops) before it can be built.
- **A store no build reads is listed by `coverage`** under "stores no build reads": a third
  model's, or a misnamed one. A store must sit at
  `warming_levels_aggregates/<slug>/<slug>_<MODEL>_ww-isimip_ssp585_wls.zarr`, the bucket's own
  layout — see [Downloading more data](downscaled-data.md#downloading-more-data).
- **GFDL exists for some indicators only** (heat and water first, per Carlos). Every GFDL command
  builds whatever GFDL stores are on disk and names or skips the rest.
- **`era5v4` is blank over Antarctica** and prints the count of v4 cells with no ERA5 value; that is
  expected. **`era5_only` in the build output is not a check** — see
  [Things that look like bugs](hi-res-map-pipeline.md#things-that-look-like-bugs-but-are-not).
- **Absolute maps of change indicators need absolute stops.** On the live change ramp an absolute
  map of 40601, 40607, 40613, 40614 or 40616 renders in one colour. `--absolute` and `--v3-absolute`
  read `absoluteMap` and refuse a dataset without one; `--era5` uses `absoluteMap` when the dataset
  has one and `map` otherwise. ERA5 maps of those five published before this fix are on the change
  ramp and need re-publishing.
- **Comparison-map legends are open**: their `pf_maps` rows carry the climate ramp, `DIFF_STOPS`
  saturates on the millimetre maps and on 40704 at high warming levels, and the ERA5 families have
  only two warming levels. See [open questions](decisions-and-status.md#open-questions).

## Related documents

| Document | Covers |
|---|---|
| [hi-res-map-pipeline.md](hi-res-map-pipeline.md) | how every family is built and tiled, and why |
| [downscaled-data.md](downscaled-data.md) | the v4 data and the ERA5 files |
| [decisions-and-status.md](decisions-and-status.md) | decisions, verified results, open questions, what is blocked |
| [cloud-server.md](cloud-server.md) | running these commands on an AWS server instead of a laptop |
