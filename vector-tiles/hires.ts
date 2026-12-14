/**
 * The non-production map families ("variants") and their resolution pyramids (see "The resolution
 * pyramid" in docs/hi-res-map-pipeline.md).
 *
 * The 0.1° data overflows low-zoom tiles, so 0.1° builds are published as coarser rungs at low
 * zoom. Each rung is its own tileset with the SAME layer keys over a disjoint zoom band, so
 * compositing all rungs in one style makes Mapbox serve the right one per zoom.
 */

import { RecipeLayers } from "./types";

export interface HiResRung {
  suffix: string; // geojsonld/tileset id suffix ("" for the native grid)
  minzoom: number;
  maxzoom: number;
  label: string;
}

// z0 and z1 share one rung: a tileset pinned to minzoom 1 / maxzoom 1 fails Mapbox's post-publish
// metadata check ("center zoom value must be greater than or equal to minzoom 1").
export const HIRES_RUNGS: HiResRung[] = [
  { suffix: "", minzoom: 4, maxzoom: 5, label: "0.1" },
  { suffix: "-p02", minzoom: 2, maxzoom: 3, label: "0.2" },
  { suffix: "-p08", minzoom: 0, maxzoom: 1, label: "0.8" },
];

// Grids of 0.2° or coarser fit the per-tile size limit at z2 (production has always served 0.2° as
// one tileset), so they publish one rung over z2-5, the same zooms production serves.
const singleRung = (label: string): HiResRung[] => [{ suffix: "", minzoom: 2, maxzoom: 5, label }];

/** Must match `Variant` in hires-maps/src/hires_maps/geojson/output.py: it is the id infix. */
export type PyramidVariant =
  | "hires"
  | "diff"
  | "era5"
  | "era5v3"
  | "era5v4"
  | "abs"
  | "v3abs"
  | "gfdl"
  | "gfdlabs"
  | "era5gfdl"
  | "gfdlmpi"
  | "gfdlv3";

export type Palette = "map" | "diffMap" | "absoluteMap";

export interface VariantSpec {
  flag: string; // the createTilesets CLI flag that selects it
  label: string; // used in console output and tileset names
  description: string;
  rungs: HiResRung[];
  // Subfolder of data/mapbox/mts holding the `.geojsonld` files ("" = the folder itself). Must
  // match `_VARIANT_DIRS` in hires-maps/src/hires_maps/geojson/output.py.
  subdir: string;
  // The configs.ts palettes that can style it, in order of preference; the first one the dataset
  // defines is used. `diffMap` is the diverging ramp for signed differences; `absoluteMap` exists
  // because `map` is the CHANGE ramp for the change datasets.
  palettes: Palette[];
}

export const VARIANTS: Record<PyramidVariant, VariantSpec> = {
  hires: {
    flag: "--hi-res",
    label: "hi-res",
    description: "hi-res (v4)",
    rungs: HIRES_RUNGS,
    subdir: "",
    palettes: ["map"],
  },
  diff: {
    flag: "--diff",
    label: "diff",
    description: "comparison (v4 - v3)",
    rungs: HIRES_RUNGS,
    subdir: "diff-geojson",
    palettes: ["diffMap"],
  },
  era5: {
    flag: "--era5",
    label: "era5",
    description: "ERA5 observations",
    rungs: singleRung("0.25"),
    subdir: "era5-geojson",
    palettes: ["absoluteMap", "map"], // ERA5 is absolute, even for the change datasets
  },
  era5v3: {
    flag: "--era5-diff",
    label: "era5v3",
    description: "comparison (v3 - ERA5)",
    rungs: singleRung("0.2"),
    subdir: "era5-geojson",
    palettes: ["diffMap"],
  },
  era5v4: {
    flag: "--era5-v4-diff",
    label: "era5v4",
    description: "comparison (v4 - ERA5)",
    rungs: HIRES_RUNGS,
    subdir: "era5-geojson",
    palettes: ["diffMap"],
  },
  abs: {
    flag: "--absolute",
    label: "abs",
    description: "absolute (v4)",
    rungs: HIRES_RUNGS,
    subdir: "",
    palettes: ["absoluteMap"],
  },
  v3abs: {
    flag: "--v3-absolute",
    label: "v3abs",
    description: "absolute (v3)",
    rungs: singleRung("0.2"),
    subdir: "",
    palettes: ["absoluteMap"],
  },
  // The second climate model. v4 is MPI, so `hires`, `diff`, `abs` and `era5v4` are MPI; these are
  // the same four built from the GFDL store, plus GFDL - MPI. Same map version (v4): only the infix
  // differs. All five read from their own folder, gfdl-geojson.
  gfdl: {
    flag: "--gfdl",
    label: "gfdl",
    description: "GFDL model (v4)",
    rungs: HIRES_RUNGS,
    subdir: "gfdl-geojson",
    palettes: ["map"],
  },
  gfdlabs: {
    flag: "--gfdl-absolute",
    label: "gfdlabs",
    description: "absolute (v4 GFDL)",
    rungs: HIRES_RUNGS,
    subdir: "gfdl-geojson",
    palettes: ["absoluteMap"],
  },
  era5gfdl: {
    flag: "--era5-gfdl-diff",
    label: "era5gfdl",
    description: "comparison (GFDL - ERA5)",
    rungs: HIRES_RUNGS,
    subdir: "gfdl-geojson",
    palettes: ["diffMap"],
  },
  gfdlmpi: {
    flag: "--gfdl-mpi-diff",
    label: "gfdlmpi",
    description: "comparison (GFDL - MPI)",
    rungs: HIRES_RUNGS,
    subdir: "gfdl-geojson",
    palettes: ["diffMap"],
  },
  gfdlv3: {
    flag: "--gfdl-v3-diff",
    label: "gfdlv3",
    description: "comparison (GFDL - v3)",
    rungs: HIRES_RUNGS,
    subdir: "gfdl-geojson",
    palettes: ["diffMap"],
  },
};

/**
 * File id and tileset dataset id for one rung of one variant, e.g. `40105-diff-p02`. The dataset
 * id itself stays the 5-digit production id, which `tokenizeDatasetId` requires.
 */
export const pyramidId = (datasetId: string, rung: HiResRung, variant: PyramidVariant): string =>
  `${datasetId}-${variant}${rung.suffix}`;

/** Point every layer at this rung's source and pin it to the rung's zoom band. */
export function setRungLayers(layers: RecipeLayers, source: string, rung: HiResRung): RecipeLayers {
  return Object.fromEntries(
    Object.entries(layers).map(([name, layer]) => [
      name,
      { ...layer, source, minzoom: rung.minzoom, maxzoom: rung.maxzoom },
    ]),
  ) as RecipeLayers;
}

/** Composite URL listing every rung tileset (east then west) plus the Mapbox base layers. */
export function hiResCompositeUrl(eastIds: string[], westIds: string[]): string {
  return `mapbox://${eastIds.join(",")},mapbox.mapbox-streets-v8,${westIds.join(
    ",",
  )},mapbox.mapbox-terrain-v2`;
}
