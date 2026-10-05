import mbxClient from "@mapbox/mapbox-sdk/lib/client";
import mbxTilesets from "@mapbox/mapbox-sdk/services/tilesets";
import mbxStyles from "@mapbox/mapbox-sdk/services/styles";
import { S3Client, GetObjectCommand } from "@aws-sdk/client-s3";

const eastRecipeTemplate = require("./templates/east.recipe.json");
const westRecipeTemplate = require("./templates/west.recipe.json");
const worldRecipeTemplate = require("./templates/world.recipe.json");
const debug = require("debug")("createTilesets");
const env = require("dotenv").config();

if (env.error && process.env["APP_ENV"] === "local") {
  throw env.error;
}

import {
  formatName,
  datasetFile,
  createTilesetId,
  createTilesetIds,
  createTilesetSourceId,
  setLayersSource,
  sanitizeTilesetName,
  injectStyle,
  wait,
  poll,
  randomBetween,
  parseDataset,
} from "./utils";
import { Recipe, ParsedDataset } from "./types";
import { DATASETS, MethodUsedForMid } from "./configs";
import {
  HiResRung,
  PyramidVariant,
  VARIANTS,
  pyramidId,
  setRungLayers,
  hiResCompositeUrl,
} from "./hires";

const baseClient = mbxClient({ accessToken: process.env["MAPBOX_ACCESS_TOKEN"] });
const geoJSONS3Bucket = process.env["S3_BUCKET_NAME"];
const appEnv = process.env["APP_ENV"];

console.log("App Environment:", appEnv);

const stylesService = mbxStyles(baseClient);
const tilesetsService = mbxTilesets(baseClient);

const mapboxUser = "probablefutures";
const isTilesetPrivate = false;

const debugTilesets = debug.extend("tilesets");

const debugMTSUpload = debugTilesets.extend("upload");
async function uploadTilesetGeoJSONSource(
  datasetId: string,
  datasetVersion: string,
  subdir = "", // see `datasetFile` in utils.ts
) {
  debugMTSUpload("input %i", datasetId);
  let fileStream;

  if (appEnv === "local") {
    fileStream = datasetFile(datasetId, subdir);
  } else {
    const prefix = subdir ? `${subdir}/` : "";
    const key = `climate-data-geojson/v${datasetVersion}/${prefix}${datasetId}.geojsonld`;
    const s3Client = new S3Client({});

    try {
      const { Body } = await s3Client.send(
        new GetObjectCommand({
          Bucket: geoJSONS3Bucket,
          Key: key,
        }),
      );
      if (!Body) {
        throw Error("File does not exist");
      }
      fileStream = Body;
    } catch (error) {
      console.error("Error fetching file from S3:", error);
      throw new Error(`Could not fetch file from S3: ${geoJSONS3Bucket}/${key}`);
    }
  }
  const { body, statusCode } = await tilesetsService
    .createTilesetSource({
      id: createTilesetSourceId(datasetId),
      file: fileStream,
      ownerId: mapboxUser,
    })
    .send();
  debugMTSUpload("response %O", { body, statusCode });
  return body;
}

type RecipeResponse = { body: any; recipe: Recipe };
const debugMTSValidate = debugTilesets.extend("validate");
async function createRecipe(source: string, { version, layers }): Promise<RecipeResponse> {
  debugMTSValidate("input %O", { source, version, layers });
  const recipe = { layers: setLayersSource({ layers, source }), version };
  const { body, statusCode } = await tilesetsService.validateRecipe({ recipe }).send();
  debugMTSValidate("response %O", { body, statusCode });
  return { body, recipe };
}

function appendMeanOrMedianToRecipe(recipeTemplate, methodUsedForMid?: MethodUsedForMid) {
  const additionalOutput =
    methodUsedForMid === "mean"
      ? [
          "data_baseline_median",
          "data_1c_median",
          "data_1_5c_median",
          "data_2c_median",
          "data_2_5c_median",
          "data_3c_median",
        ]
      : [
          "data_baseline_mean",
          "data_1c_mean",
          "data_1_5c_mean",
          "data_2c_mean",
          "data_2_5c_mean",
          "data_3c_mean",
        ];
  Object.values(recipeTemplate.layers).forEach((layer: any) => {
    const allowedOutput = layer.features.attributes.allowed_output;
    additionalOutput.forEach((val) => {
      if (!allowedOutput.includes(val)) {
        allowedOutput.push(val);
      }
    });
  });
  return recipeTemplate;
}

async function createRecipes(
  tilesetSourceId: string,
): Promise<{ east: RecipeResponse; west: RecipeResponse }> {
  const [east, west] = await Promise.all([
    createRecipe(tilesetSourceId, eastRecipeTemplate),
    createRecipe(tilesetSourceId, westRecipeTemplate),
  ]);
  return { east, west };
}

const debugMTSCreate = debugTilesets.extend("create");
async function createTileset({
  name,
  recipe,
  tilesetId,
}: {
  name: string;
  recipe: Recipe;
  tilesetId: string;
}) {
  debugMTSCreate("input %O", { name, tilesetId });
  const { body, statusCode } = await tilesetsService
    .createTileset({
      name: sanitizeTilesetName(name),
      recipe,
      tilesetId,
      private: isTilesetPrivate,
    })
    .send();
  debugMTSCreate("createTileset:response %O", { body, statusCode });
  return body;
}

async function createTilesets({
  dataset: { id, model, version },
  east,
  west,
  suffix = "",
}: {
  dataset: ParsedDataset;
  east: RecipeResponse;
  west: RecipeResponse;
  suffix?: string;
}) {
  const { eastId, westId } = createTilesetIds(id, version, suffix);
  await Promise.all([
    createTileset({
      tilesetId: eastId,
      name: formatName({ name: `${id} - East`, model, version, suffix }),
      recipe: east.recipe,
    }),
    createTileset({
      tilesetId: westId,
      name: formatName({ name: `${id} - West`, model, version, suffix }),
      recipe: west.recipe,
    }),
  ]);
}

const debugMTSPublish = debugTilesets.extend("publish");
async function publishTileset(tilesetId: string) {
  debugMTSPublish("publishTileset:input %O", { tilesetId });
  const { body, statusCode } = await tilesetsService.publishTileset({ tilesetId }).send();
  debugMTSPublish("publishTileset:response %O", { body, statusCode });
  return body;
}

async function publishTilesets(datasetId: string, version: string, suffix = "") {
  const { eastId, westId } = createTilesetIds(datasetId, version, suffix);
  const [{ jobId: eastJobId }, { jobId: westJobId }] = await Promise.all([
    publishTileset(eastId),
    publishTileset(westId),
  ]);
  return { eastJobId, westJobId };
}

function retryJobStatus(tilesetId: string): ({ statusCode, body }: any) => boolean {
  return ({ statusCode, body }) => {
    debugMTSJobs("retryJobStatus:input %O", { statusCode, body, tilesetId });
    if (statusCode >= 200 && statusCode < 300) {
      const { stage } = body;
      switch (stage) {
        case "queued":
          debugMTSJobs("retryJobStatus:queued %s", tilesetId);
          return true;
        case "processing":
          debugMTSJobs("retryJobStatus:processing %s", tilesetId);
          return true;
        case "failed":
          debugMTSJobs("retryJobStatus:failed %s", tilesetId);
          console.error("failed: %s", tilesetId);
          return false;
        case "success":
          debugMTSJobs("retryJobStatus:success %s", tilesetId);
          return false;
        default:
          console.error("!default case! %s", tilesetId);
          return false;
      }
    }
    return false;
  };
}

const debugMTSJobs = debugTilesets.extend("jobs");
async function waitForTilesetJob({ jobId, tilesetId, retryAfter }) {
  debugMTSJobs("input %O", { jobId, tilesetId, retryAfter });
  const { status, body } = await poll(
    () => tilesetsService.tilesetJob({ jobId, tilesetId }).send(),
    retryJobStatus(tilesetId),
    retryAfter,
  );
  debugMTSJobs("response %O", { status, body });
  return body;
}

async function waitForTilesetJobs({
  eastJobId,
  westJobId,
  datasetId,
  retryAfter,
  version,
  suffix = "",
}) {
  const { eastId, westId } = createTilesetIds(datasetId, version, suffix);
  const [eastJob, westJob] = await Promise.all([
    waitForTilesetJob({ jobId: eastJobId, tilesetId: eastId, retryAfter }),
    waitForTilesetJob({ jobId: westJobId, tilesetId: westId, retryAfter: retryAfter + 20 }),
  ]);
  return { eastJob, westJob };
}

const debugStyles = debug.extend("styles");
async function createStyle({ id, name, model, version, map }: ParsedDataset, suffix = "") {
  debugStyles("input %O", { id, name });
  if (!version) {
    throw Error(`Please set a version for dataset ${id} in the configs.ts file.`);
  }
  let style;
  if (model.grid === "GCM") {
    const tilesetId = createTilesetId(id, suffix);
    style = injectStyle({
      tilesetId,
      name: formatName({ name, version, suffix }),
    });
    debugStyles("%O", { id: tilesetId, style });
  } else {
    const { eastId, westId } = createTilesetIds(id, version, suffix);
    style = injectStyle({
      tilesetEastId: eastId,
      tilesetWestId: westId,
      name: formatName({ name, version, suffix }),
      map,
    });
    debugStyles("%O", { eastId, westId, style });
  }
  const { body, statusCode } = await stylesService.createStyle({ style }).send();
  debugStyles("response %O", { body, statusCode });
  return body;
}

async function processDataset(dataset: ParsedDataset, suffix = "") {
  console.log(`${dataset.id}: Starting tileset creation...\n`);

  // Stagger requests to avoid rate limiting
  // await wait(randomBetween(500, 5000));

  console.log(`${dataset.id}: Uploading GeoJSON tileset source...\n`);
  const { id: sourceId } = await uploadTilesetGeoJSONSource(dataset.id, dataset.version);

  console.log(`${dataset.id}: Validating recipes...\n`);
  console.log("");

  let recipes;
  if (dataset.model.grid === "GCM") {
    recipes = await createRecipe(sourceId, worldRecipeTemplate);
  } else {
    recipes = await createRecipes(sourceId);
  }

  console.log(`${dataset.id}: Creating tilesets...\n`);

  if (recipes.east && recipes.west) {
    const { east, west } = recipes;
    await createTilesets({ dataset, east, west, suffix });
  } else {
    await createTileset({
      tilesetId: createTilesetId(dataset.id, suffix),
      name: formatName({
        name: dataset.id,
        model: dataset.model,
        version: dataset.version,
        suffix,
      }),
      recipe: recipes.recipe,
    });
  }

  // Sometimes we try to publish a tileset too quickly after it's created
  // and mapbox hasn't had time to tell all it's servers and dbs about it.
  // So we wait for 5 seconds to give them time to catch up
  await wait(5000);

  console.log(`${dataset.id}: Publishing tilesets...\n`);
  let jobIds;
  if (dataset.model.grid === "GCM") {
    jobIds = await publishTileset(createTilesetId(dataset.id, suffix));
  } else {
    jobIds = await publishTilesets(dataset.id, dataset.version, suffix);
  }

  console.log(`${dataset.id}: Waiting on tileset jobs to finish...\n`);
  const retryAfter = randomBetween(2000, 5000);

  if (jobIds.eastJobId && jobIds.westJobId) {
    const { eastJobId, westJobId } = jobIds;
    await waitForTilesetJobs({
      retryAfter,
      datasetId: dataset.id,
      eastJobId,
      westJobId,
      version: dataset.version,
      suffix,
    });
  } else {
    await waitForTilesetJob({
      jobId: jobIds.jobId,
      tilesetId: createTilesetId(dataset.id, suffix),
      retryAfter,
    });
  }

  console.log(`${dataset.id}: Creating map style...\n`);
  await createStyle(dataset, suffix);

  console.log(`${dataset.id}: Finished!\n`);
}

// Mapbox reports a taken tileset id as a 400 "<id> already exists" (documented as 409).
function isAlreadyExists(err: any): boolean {
  const message = err?.body?.message ?? err?.message ?? "";
  return err?.statusCode === 409 || /already exists/i.test(message);
}

// Re-running a build updates an existing tileset's recipe instead of failing.
async function createOrUpdateTileset(args: { name: string; recipe: Recipe; tilesetId: string }) {
  try {
    return await createTileset(args);
  } catch (err: any) {
    if (isAlreadyExists(err)) {
      console.log(`  ${args.tilesetId} exists — updating its recipe instead\n`);
      const { body } = await tilesetsService
        .updateRecipe({ tilesetId: args.tilesetId, recipe: args.recipe })
        .send();
      return body;
    }
    throw err;
  }
}

// Publishing back-to-back trips Mapbox's rate limit (429), so publish one at a time with a gap,
// backing off exponentially when limited.
const PUBLISH_GAP_MS = 8000;
async function publishTilesetThrottled(tilesetId: string, attempts = 6) {
  for (let attempt = 0; ; attempt++) {
    try {
      return await publishTileset(tilesetId);
    } catch (err: any) {
      if (err?.statusCode !== 429 || attempt >= attempts - 1) throw err;
      const backoff = 20000 * 2 ** attempt; // 20s, 40s, 80s, ...
      console.log(
        `  rate limited publishing ${tilesetId} — retrying in ${backoff / 1000}s ` +
          `(attempt ${attempt + 2}/${attempts})\n`,
      );
      await wait(backoff);
    }
  }
}

/**
 * Publish one variant (see VARIANTS in hires.ts): upload one source per rung, create an east and a
 * west tileset per rung, publish them, and create ONE style compositing every rung. Reads the
 * `<id>-<variant>[-pNN].geojsonld` files the matching `hires-maps` command writes.
 *
 * `publishOnly` skips the source upload and tileset creation, to resume after a failed publish.
 */
async function processHiResDataset(
  dataset: ParsedDataset,
  variant: PyramidVariant,
  suffix = "",
  publishOnly = false,
) {
  const { id, version, model } = dataset;
  const spec = VARIANTS[variant];
  if (model.grid === "GCM") {
    throw Error(`${spec.flag} supports RCM (east/west) datasets only; ${id} is GCM.`);
  }
  const palette = spec.palettes.find((name) => dataset[name]) ?? spec.palettes[0];
  const map = dataset[palette];
  if (!map && palette !== "map") {
    throw Error(`${id}: ${spec.flag} needs a \`${palette}\` palette in configs.ts.`);
  }
  const { label, rungs } = spec;
  const rungIds = (rung: HiResRung) =>
    createTilesetIds(pyramidId(id, rung, variant), version, suffix);

  if (publishOnly) {
    console.log(`${id}: [${label}] --publish-only: skipping source upload + tileset creation\n`);
  } else {
    console.log(`${id}: [${label}] uploading ${rungs.length} rung source(s)...\n`);
    const sourceByRung: Record<string, string> = {};
    for (const rung of rungs) {
      const { id: sourceId } = await uploadTilesetGeoJSONSource(
        pyramidId(id, rung, variant),
        version,
        spec.subdir,
      );
      sourceByRung[rung.suffix] = sourceId;
    }

    console.log(`${id}: [${label}] validating + creating ${rungs.length * 2} tilesets...\n`);
    for (const rung of rungs) {
      const { eastId, westId } = rungIds(rung);
      const sides = [
        { side: "East", tilesetId: eastId, template: eastRecipeTemplate },
        { side: "West", tilesetId: westId, template: westRecipeTemplate },
      ];
      for (const { side, tilesetId, template } of sides) {
        const recipe: Recipe = {
          version: template.version,
          layers: setRungLayers(template.layers, sourceByRung[rung.suffix], rung),
        };
        await tilesetsService.validateRecipe({ recipe }).send();
        await createOrUpdateTileset({
          tilesetId,
          name: formatName({
            name: `${id} ${label} ${rung.label} ${side}`,
            model,
            version,
            suffix,
          }),
          recipe,
        });
      }
    }

    await wait(5000);
  }

  const eastIds = rungs.map((rung) => rungIds(rung).eastId);
  const westIds = rungs.map((rung) => rungIds(rung).westId);
  const allIds = rungs.flatMap((rung, i) => [eastIds[i], westIds[i]]);

  console.log(`${id}: [${label}] publishing ${allIds.length} tilesets (throttled)...\n`);
  const retryAfter = randomBetween(2000, 5000);
  const jobs: Array<{ jobId: string; tilesetId: string }> = [];
  for (const [i, tilesetId] of allIds.entries()) {
    if (i > 0) await wait(PUBLISH_GAP_MS);
    const { jobId } = await publishTilesetThrottled(tilesetId);
    console.log(`  published ${i + 1}/${allIds.length}: ${tilesetId}\n`);
    jobs.push({ jobId, tilesetId });
  }
  console.log(`${id}: [${label}] waiting on ${jobs.length} tileset jobs...\n`);
  await Promise.all(
    jobs.map((job, i) => waitForTilesetJob({ ...job, retryAfter: retryAfter + i * 10 })),
  );

  console.log(`${id}: [${label}] creating composited style...\n`);
  const style = injectStyle({
    tilesetEastId: eastIds[0],
    tilesetWestId: westIds[0],
    name: formatName({ name: `${id} ${label}`, version, suffix }),
    map,
  });
  (style.sources as any).composite.url = hiResCompositeUrl(eastIds, westIds);
  const { body } = await stylesService.createStyle({ style }).send();
  console.log(`  style id: ${body.id}  (put this in datasets.ts mapStyleId)\n`);

  console.log(`${id}: [${label}] finished!\n`);
}

interface StartOptions {
  /** Publish this variant instead of the production tilesets. */
  variant?: PyramidVariant;
  /** Appended to every tileset id and to the style name, to publish a fresh set. */
  suffix?: string;
  /** Variants only: skip upload + create and just publish the existing tilesets. */
  publishOnly?: boolean;
}

async function processSerial(
  datasets: ParsedDataset[],
  { variant, suffix = "", publishOnly = false }: StartOptions,
) {
  for await (const dataset of datasets) {
    await (variant
      ? processHiResDataset(dataset, variant, suffix, publishOnly)
      : processDataset(dataset, suffix));
  }
}

// TODO: Parallelize and ride rate limit
async function processParallel(datasets: ParsedDataset[], suffix = "") {
  await Promise.all(datasets.map((dataset) => processDataset(dataset, suffix)));
}

export async function start(
  datasetIds: string[],
  version?: string,
  options: StartOptions = {},
): Promise<void> {
  try {
    if (datasetIds.length === 0) {
      console.log("\nNo datasets provided. Please pass dataset IDs as arguments.\n");
      return;
    }

    const datasets = DATASETS.map((dataset) => parseDataset(dataset, version)).filter(({ id }) =>
      datasetIds.includes(id),
    );

    console.log(
      "\nCreating %s tilesets%s for %O \n",
      options.variant ? VARIANTS[options.variant].description : "standard",
      options.suffix ? ` (suffix "${options.suffix}")` : "",
      datasets,
    );

    await processSerial(datasets, options);
    // await processParallel(datasets, options.suffix);

    console.log("Finished tileset creation");
  } catch (error) {
    console.error("\n=+=+===+=+=+=+=+=+=FAILED=+=+===+=+=+=+=+=+=\n");
    console.error("%O", error);
    throw error;
  }
}

// Standalone usage (with npm, pass `--` first or npm swallows the flags):
//
//   npm run create-tilesets -- 40105                    # production tilesets
//   npm run create-tilesets -- 40105 --diff             # a variant: any `flag` in VARIANTS
//   npm run create-tilesets -- 40105 --diff --suffix=-3 # fresh ids + style name
//   npm run create-tilesets -- 40105 --diff --publish-only  # resume a failed publish
//
// docs/commands.md lists every variant and the `hires-maps` command that builds its files.
if (require.main === module) {
  const fail = (message: string) => {
    console.error(message);
    process.exit(1);
  };
  const args = process.argv.slice(2);
  // `--hi-res` alongside another variant flag is redundant, so the other one wins.
  const flagged = (Object.keys(VARIANTS) as PyramidVariant[]).filter((variant) =>
    args.includes(VARIANTS[variant].flag),
  );
  const selected = flagged.length > 1 ? flagged.filter((variant) => variant !== "hires") : flagged;
  if (selected.length > 1) {
    fail(`Pass only one of ${selected.map((variant) => VARIANTS[variant].flag).join(" / ")}.`);
  }
  if (args.includes("--suffix")) {
    fail("Write the suffix with '=', e.g. --suffix=-3.");
  }
  const variant = selected[0];
  const publishOnly = args.includes("--publish-only");
  if (publishOnly && !variant) {
    fail("--publish-only only applies to a variant (e.g. --hi-res); production always uploads.");
  }
  const suffix = args.find((a) => a.startsWith("--suffix="))?.slice("--suffix=".length) ?? "";
  const datasetIds = args.filter((a) => !a.startsWith("--"));
  start(datasetIds, undefined, { variant, suffix, publishOnly })
    .then(() => process.exit(0))
    .catch(() => process.exit(1));
}
