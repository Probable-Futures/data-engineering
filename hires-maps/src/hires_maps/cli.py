"""The build pipeline CLI: turn warming-level Zarr (and the ERA5 netCDFs) into map GeoJSON.

    build / pyramid / build-all            the new v4 data itself
    diff / diff-pyramid / diff-all         v4 minus the currently-live v3 export
    absolute* / v3-absolute                a change map republished as an absolute map
    era5-map*                              ERA5 as a map in its own right
    era5-diff*  --reference v3|v4          ours minus the observations
    gfdl-diff*                             the GFDL model minus MPI (v4's model)

The v4 commands (build*, pyramid, diff*, absolute*, era5-diff --reference v4) take
`--model mpi|gfdl`; MPI is the default and GFDL publishes as its own families (gfdl, gfdlv3,
gfdlabs, era5gfdl).

`coverage` reports what is on disk and which families each indicator can be built as.
Run `hires-maps --help` for the full list.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from enum import StrEnum
from pathlib import Path

import typer

from . import era5, geojson, livemaps, stores
from .config import WL_ROOT
from .geojson import Variant
from .indicators import INDICATORS, Indicator, get
from .models import Model

app = typer.Typer(
    add_completion=False,
    help="Build Probable Futures map data (GeoJSON) from the warming-level Zarr data.",
)

# The rungs every 0.1° build publishes: 0.1° (z4-5), 0.2° (z2-3), 0.8° (z0-1). See HIRES_RUNGS in
# vector-tiles/hires.ts.
PYRAMID_FACTORS = (1, 2, 8)

MODEL_HELP = "which climate model's v4 store to read: mpi (v4 as published) or gfdl"


def _resolve(slug: str) -> Indicator:
    """The registry entry for a slug typed on the command line, or a usage error naming it."""
    ind = get(slug)
    if ind is None:
        raise typer.BadParameter(f"unknown indicator '{slug}'")
    return ind


def _on_disk(
    live_ids: set[str] | None = None, model: Model = Model.MPI
) -> tuple[list[Indicator], list[str], list[str]]:
    """The slugs with a `model` store, split into (buildable, no live export, not in the registry).

    Without `live_ids`, every registered slug is buildable.
    """
    buildable: list[Indicator] = []
    no_live: list[str] = []
    unregistered: list[str] = []
    for slug in stores.list_on_disk(model):
        ind = get(slug)
        if ind is None:
            unregistered.append(slug)
        elif live_ids is not None and ind.live_id not in live_ids:
            no_live.append(slug)
        else:
            buildable.append(ind)
    return buildable, no_live, unregistered


def _run(slug: str, build: Callable[[], tuple]) -> None:
    """Run one build and report what it wrote, or skip it when an input it needs is missing."""
    try:
        path, n, *_ = build()
    except (FileNotFoundError, ValueError) as exc:
        typer.echo(f"skip '{slug}' — {exc}")
        return
    typer.echo(f"{slug}: wrote {n:,} features -> {path.name}")


def _factors(with_pyramid: bool) -> tuple[int, ...]:
    return PYRAMID_FACTORS if with_pyramid else (1,)


@app.command()
def build(
    slug: str = typer.Argument(..., help="indicator slug, e.g. days-above-35c"),
    factor: int = typer.Option(1, help="rung: 1=0.1° 2=0.2° 8=0.8°"),
    out: Path | None = typer.Option(None, help="output .geojsonld path"),
    limit: int | None = typer.Option(None, help="only emit the first N features (smoke test)"),
    model: Model = typer.Option(Model.MPI, help=MODEL_HELP),
) -> None:
    """Build one indicator's GeoJSON at a single resolution rung."""
    ind = _resolve(slug)
    _run(slug, lambda: geojson.build(ind.slug, out, factor=factor, limit=limit, model=model))


@app.command()
def pyramid(
    slug: str = typer.Argument(..., help="indicator slug, e.g. days-above-35c"),
    model: Model = typer.Option(Model.MPI, help=MODEL_HELP),
) -> None:
    """Build the resolution pyramid we publish for one indicator (native + p02 + p08)."""
    ind = _resolve(slug)
    for f in PYRAMID_FACTORS:
        _run(slug, lambda f=f: geojson.build(ind.slug, factor=f, model=model))


@app.command("build-all")
def build_all(
    with_pyramid: bool = typer.Option(False, "--pyramid", help="build all rungs, not just native"),
    limit: int | None = typer.Option(None, help="per-indicator feature cap (smoke test)"),
    model: Model = typer.Option(Model.MPI, help=MODEL_HELP),
) -> None:
    """Build every indicator with a --model store (native only, or every rung with --pyramid)."""
    buildable, _, unregistered = _on_disk(model=model)
    factors = _factors(with_pyramid)
    typer.echo(f"building {len(buildable)} {model.source_id} indicators × {len(factors)} rung(s)…")
    if unregistered:
        typer.echo(f"  not in the indicator registry: {', '.join(unregistered)}")
    for ind in buildable:
        for f in factors:
            _run(
                ind.slug,
                lambda ind=ind, f=f: geojson.build(ind.slug, factor=f, limit=limit, model=model),
            )


@app.command()
def diff(
    slug: str = typer.Argument(..., help="indicator slug, e.g. days-above-35c"),
    factor: int = typer.Option(1, help="rung: 1=0.1° 2=0.2° 8=0.8°"),
    out: Path | None = typer.Option(None, help="output .geojsonld path"),
    limit: int | None = typer.Option(None, help="only emit the first N features (smoke test)"),
    model: Model = typer.Option(Model.MPI, help=MODEL_HELP),
) -> None:
    """Build one indicator's comparison map: the new data minus the currently-live map."""
    ind = _resolve(slug)
    _run(slug, lambda: geojson.build_diff(ind.slug, out, factor=factor, limit=limit, model=model))


@app.command("diff-pyramid")
def diff_pyramid(
    slug: str = typer.Argument(..., help="indicator slug, e.g. days-above-35c"),
    model: Model = typer.Option(Model.MPI, help=MODEL_HELP),
) -> None:
    """Build the comparison map at every rung we publish (native + p02 + p08)."""
    ind = _resolve(slug)
    for f in PYRAMID_FACTORS:
        _run(slug, lambda f=f: geojson.build_diff(ind.slug, factor=f, model=model))


@app.command("diff-all")
def diff_all(
    with_pyramid: bool = typer.Option(False, "--pyramid", help="build all rungs, not just native"),
    limit: int | None = typer.Option(None, help="per-indicator feature cap (smoke test)"),
    model: Model = typer.Option(Model.MPI, help=MODEL_HELP),
) -> None:
    """Build comparison maps for every indicator with a --model store and a live export."""
    factors = _factors(with_pyramid)
    buildable, no_live, unregistered = _on_disk(set(livemaps.available()), model=model)
    typer.echo(
        f"building {len(buildable)} {model.source_id}-vs-v3 comparison maps "
        f"× {len(factors)} rung(s)…"
    )
    if no_live:
        typer.echo(f"  no live export for: {', '.join(no_live)}")
    if unregistered:
        typer.echo(f"  not in the indicator registry: {', '.join(unregistered)}")
    for ind in buildable:
        for f in factors:
            _run(
                ind.slug,
                lambda ind=ind, f=f: geojson.build_diff(
                    ind.slug, factor=f, limit=limit, model=model
                ),
            )


@app.command("absolute")
def absolute(
    slug: str = typer.Argument(..., help="a change indicator, e.g. total-annual-precipitation"),
    factor: int = typer.Option(1, help="rung: 1=0.1° 2=0.2° 8=0.8°"),
    out: Path | None = typer.Option(None, help="output .geojsonld path"),
    limit: int | None = typer.Option(None, help="only emit the first N features (smoke test)"),
    model: Model = typer.Option(Model.MPI, help=MODEL_HELP),
) -> None:
    """Build one v4 change map as an ABSOLUTE map (`{id}-abs`, or `{id}-gfdlabs`), for ERA5."""
    ind = _resolve(slug)
    _run(
        slug,
        lambda: geojson.build(
            ind.slug, out, factor=factor, limit=limit, absolute=True, model=model
        ),
    )


@app.command("absolute-pyramid")
def absolute_pyramid(
    slug: str = typer.Argument(..., help="a change indicator, e.g. total-annual-precipitation"),
    model: Model = typer.Option(Model.MPI, help=MODEL_HELP),
) -> None:
    """Build the absolute v4 map at every rung we publish (native + p02 + p08)."""
    ind = _resolve(slug)
    for f in PYRAMID_FACTORS:
        _run(slug, lambda f=f: geojson.build(ind.slug, factor=f, absolute=True, model=model))


@app.command("v3-absolute")
def v3_absolute(
    slug: str = typer.Argument(..., help="a change indicator, e.g. total-annual-precipitation"),
    out: Path | None = typer.Option(None, help="output .geojsonld path"),
    limit: int | None = typer.Option(None, help="only emit the first N features (smoke test)"),
) -> None:
    """Rebuild one currently-live change map as an ABSOLUTE map (`{id}-v3abs`), on the 0.2° grid."""
    ind = _resolve(slug)
    _run(slug, lambda: geojson.build_v3_absolute(ind.slug, out, limit=limit))


@app.command("era5-map")
def era5_map(
    slug: str = typer.Argument(..., help="indicator slug, e.g. days-above-35c"),
    out: Path | None = typer.Option(None, help="output .geojsonld path"),
    limit: int | None = typer.Option(None, help="only emit the first N features (smoke test)"),
) -> None:
    """Build one indicator's standalone ERA5 map, on ERA5's 0.25° grid (one rung)."""
    ind = _resolve(slug)
    _run(slug, lambda: geojson.build_era5_map(ind.slug, out, limit=limit))


@app.command("era5-map-all")
def era5_map_all(
    limit: int | None = typer.Option(None, help="per-indicator feature cap (smoke test)"),
) -> None:
    """Build a standalone ERA5 map for every indicator with an ERA5 file on disk."""
    slugs = era5.available()
    known = [s for s in slugs if get(s) is not None]
    unregistered = [s for s in slugs if get(s) is None]
    typer.echo(f"building {len(known)} ERA5 maps…")
    if unregistered:
        typer.echo(f"  not in the indicator registry: {', '.join(unregistered)}")
    for slug in known:
        _run(slug, lambda slug=slug: geojson.build_era5_map(slug, limit=limit))


class Reference(StrEnum):
    """Which of our datasets an ERA5 comparison judges."""

    V3 = "v3"
    V4 = "v4"


def _era5_diff_one(
    ind: Indicator,
    reference: Reference,
    out: Path | None,
    factor: int,
    limit: int | None,
    model: Model,
) -> None:
    if reference is Reference.V3:
        _run(ind.slug, lambda: geojson.build_era5_v3_diff(ind.slug, out, limit=limit))
    else:
        _run(
            ind.slug,
            lambda: geojson.build_era5_v4_diff(
                ind.slug, out, factor=factor, limit=limit, model=model
            ),
        )


def _reject_v3_options(reference: Reference, factor: int, with_pyramid: bool, model: Model) -> None:
    """Fail loudly on options the v3 comparison would otherwise silently ignore."""
    if reference is not Reference.V3:
        return
    if factor != 1 or with_pyramid:
        raise typer.BadParameter(
            "the v3 comparison is a single rung on the 0.2° grid, so --factor/--pyramid do not "
            "apply. Use --reference v4 for the 0.1° build, which has the usual three rungs."
        )
    if model is not Model.MPI:
        raise typer.BadParameter(
            "--model picks a v4 store, so it needs --reference v4; v3 is the live map."
        )


@app.command("era5-diff")
def era5_diff(
    slug: str = typer.Argument(..., help="indicator slug, e.g. days-above-35c"),
    reference: Reference = typer.Option(Reference.V3, help="which of our datasets to judge"),
    factor: int = typer.Option(1, help="v4 only — rung: 1=0.1° 2=0.2° 8=0.8°"),
    with_pyramid: bool = typer.Option(False, "--pyramid", help="v4 only — build all three rungs"),
    out: Path | None = typer.Option(None, help="output .geojsonld path"),
    limit: int | None = typer.Option(None, help="only emit the first N features (smoke test)"),
    model: Model = typer.Option(Model.MPI, help="v4 only — " + MODEL_HELP),
) -> None:
    """Build one indicator's ERA5 comparison map: our data minus the observations.

    Positive (red) means we read higher than ERA5. `--reference v3` (the default) judges the live
    map on its 0.2° grid; `--reference v4` judges the new data on its 0.1° grid, where Antarctica
    is empty because ERA5 does not reach it. With `--model gfdl` it judges GFDL (`era5gfdl`).
    """
    _reject_v3_options(reference, factor, with_pyramid, model)
    if with_pyramid and out:
        raise typer.BadParameter("--out names one file, so it cannot be combined with --pyramid")
    ind = _resolve(slug)
    for f in PYRAMID_FACTORS if with_pyramid else (factor,):
        _era5_diff_one(ind, reference, out, f, limit, model)


@app.command("era5-diff-all")
def era5_diff_all(
    reference: Reference = typer.Option(Reference.V3, help="which of our datasets to judge"),
    with_pyramid: bool = typer.Option(False, "--pyramid", help="v4 only — build all three rungs"),
    limit: int | None = typer.Option(None, help="per-indicator feature cap (smoke test)"),
    model: Model = typer.Option(Model.MPI, help="v4 only — " + MODEL_HELP),
) -> None:
    """Build ERA5 comparison maps for every indicator that has both halves on disk.

    v3 needs a live export, v4 a downscaled store for --model, so the sets differ.
    """
    _reject_v3_options(reference, 1, with_pyramid, model)
    slugs = era5.available()
    indicators = [ind for s in slugs if (ind := get(s)) is not None]
    unregistered = [s for s in slugs if get(s) is None]

    if reference is Reference.V3:
        have = set(livemaps.available())
        ok = [ind for ind in indicators if ind.live_id in have]
        reason = "no live export"
    else:
        have = set(stores.list_on_disk(model))
        ok = [ind for ind in indicators if ind.slug in have]
        reason = f"no {model.source_id} store"
    blocked = sorted(ind.live_id for ind in indicators if ind not in ok)

    label = reference.value if reference is Reference.V3 else model.source_id
    typer.echo(f"building {len(ok)} ERA5-vs-{label} comparison maps…")
    if blocked:
        typer.echo(f"  {reason} (blocked): {', '.join(blocked)}")
    if unregistered:
        typer.echo(f"  not in the indicator registry: {', '.join(unregistered)}")
    for ind in ok:
        for f in _factors(with_pyramid):
            _era5_diff_one(ind, reference, None, f, limit, model)


@app.command("gfdl-diff")
def gfdl_diff(
    slug: str = typer.Argument(..., help="indicator slug, e.g. average-temperature"),
    factor: int = typer.Option(1, help="rung: 1=0.1° 2=0.2° 8=0.8°"),
    with_pyramid: bool = typer.Option(False, "--pyramid", help="build all three rungs"),
    out: Path | None = typer.Option(None, help="output .geojsonld path"),
    limit: int | None = typer.Option(None, help="only emit the first N features (smoke test)"),
) -> None:
    """Build one indicator's model comparison map: GFDL minus MPI (`{id}-gfdlmpi`).

    Positive (red) means GFDL reads higher. Needs both models' stores.
    """
    if with_pyramid and out:
        raise typer.BadParameter("--out names one file, so it cannot be combined with --pyramid")
    ind = _resolve(slug)
    for f in PYRAMID_FACTORS if with_pyramid else (factor,):
        _run(slug, lambda f=f: geojson.build_gfdl_diff(ind.slug, out, factor=f, limit=limit))


@app.command("gfdl-diff-all")
def gfdl_diff_all(
    with_pyramid: bool = typer.Option(False, "--pyramid", help="build all rungs, not just native"),
    limit: int | None = typer.Option(None, help="per-indicator feature cap (smoke test)"),
) -> None:
    """Build GFDL-minus-MPI maps for every indicator with both models' stores on disk."""
    gfdl, _, unregistered = _on_disk(model=Model.GFDL)
    mpi = set(stores.list_on_disk(Model.MPI))
    ok = [ind for ind in gfdl if ind.slug in mpi]
    no_mpi = sorted(ind.live_id for ind in gfdl if ind.slug not in mpi)

    typer.echo(f"building {len(ok)} GFDL-vs-MPI comparison maps…")
    if no_mpi:
        typer.echo(f"  no {Model.MPI.source_id} store (blocked): {', '.join(no_mpi)}")
    if unregistered:
        typer.echo(f"  not in the indicator registry: {', '.join(unregistered)}")
    for ind in ok:
        for f in _factors(with_pyramid):
            _run(
                ind.slug,
                lambda ind=ind, f=f: geojson.build_gfdl_diff(ind.slug, factor=f, limit=limit),
            )


def _families(ind: Indicator, mpi: bool, gfdl: bool, v3: bool, era5_file: bool) -> list[Variant]:
    """The map families `ind` can be built as, given which of its inputs are on disk."""
    vs_era5 = era5_file and ind.transform is None  # see build_era5_v4_diff
    can = {
        Variant.HIRES: mpi,
        Variant.DIFF: mpi and v3,
        Variant.ERA5: era5_file,
        Variant.ERA5_V3: era5_file and v3,
        Variant.ERA5_V4: vs_era5 and mpi,
        Variant.ABS: mpi and ind.is_change,
        Variant.V3ABS: v3 and ind.is_change,
        Variant.GFDL: gfdl,
        Variant.GFDL_ABS: gfdl and ind.is_change,
        Variant.ERA5_GFDL: vs_era5 and gfdl,
        Variant.GFDL_MPI: gfdl and mpi,
        Variant.GFDL_V3: gfdl and v3,
    }
    return [variant for variant, ok in can.items() if ok]


@app.command()
def coverage() -> None:
    """What is on disk, and which map families each indicator can be built as.

    Run it after any data drop: a store folder the registry does not know, or a store no build
    reads (another model's, or a misnamed download), is skipped by every `-all` command, and is
    listed at the bottom here.
    """
    mpi_stores = set(stores.list_on_disk(Model.MPI))
    gfdl_stores = set(stores.list_on_disk(Model.GFDL))
    live_ids = set(livemaps.available())
    era5_files = set(era5.available())
    typer.echo(f"MPI stores:   {len(mpi_stores):3d} under {WL_ROOT}")
    typer.echo(f"GFDL stores:  {len(gfdl_stores):3d} under {WL_ROOT}")
    typer.echo(f"live exports: {len(live_ids):3d} under {livemaps.LIVE_MAPS_DIR}")
    typer.echo(f"ERA5 files:   {len(era5_files):3d} under {era5.ERA5_DIR}\n")

    mark = {True: "yes", False: "—"}
    counts: Counter[Variant] = Counter()
    typer.echo(
        f"  {'indicator':30s} {'id':6s} {'mpi':4s} {'gfdl':4s} {'v3':4s} {'era5':5s} buildable"
    )
    for ind in sorted(INDICATORS.values(), key=lambda i: i.live_id):
        mpi, gfdl = ind.slug in mpi_stores, ind.slug in gfdl_stores
        v3, e5 = ind.live_id in live_ids, ind.slug in era5_files
        families = _families(ind, mpi, gfdl, v3, e5)
        counts.update(families)
        typer.echo(
            f"  {ind.slug:30s} {ind.live_id:6s} {mark[mpi]:4s} {mark[gfdl]:4s} {mark[v3]:4s} "
            f"{mark[e5]:5s} {' '.join(families) or '—'}"
        )

    typer.echo("\nbuildable: " + ", ".join(f"{variant} {counts[variant]}" for variant in Variant))
    registered_ids = {ind.live_id for ind in INDICATORS.values()}
    for label, extra in (
        ("store folders not in the registry", (mpi_stores | gfdl_stores) - INDICATORS.keys()),
        ("stores no build reads", stores.unknown_stores()),
        ("ERA5 files not in the registry", era5_files - INDICATORS.keys()),
        ("live exports with no indicator", live_ids - registered_ids),
    ):
        if extra:
            typer.echo(f"  {label}: {', '.join(sorted(extra))}")


if __name__ == "__main__":
    app()
