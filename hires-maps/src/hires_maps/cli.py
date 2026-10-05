"""The build pipeline CLI: turn warming-level Zarr (and the ERA5 netCDFs) into map GeoJSON.

    build / pyramid / build-all            the new v4 data itself
    diff / diff-pyramid / diff-all         v4 minus the currently-live v3 export
    absolute* / v3-absolute                a change map republished as an absolute map
    era5-map*                              ERA5 as a map in its own right
    era5-diff*  --reference v3|v4          ours minus the observations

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

app = typer.Typer(
    add_completion=False,
    help="Build Probable Futures map data (GeoJSON) from the warming-level Zarr data.",
)

# The rungs every 0.1° build publishes: 0.1° (z4-5), 0.2° (z2-3), 0.8° (z0-1). See HIRES_RUNGS in
# vector-tiles/hires.ts.
PYRAMID_FACTORS = (1, 2, 8)


def _resolve(slug: str) -> Indicator:
    """The registry entry for a slug typed on the command line, or a usage error naming it."""
    ind = get(slug)
    if ind is None:
        raise typer.BadParameter(f"unknown indicator '{slug}'")
    return ind


def _on_disk(live_ids: set[str] | None = None) -> tuple[list[Indicator], list[str], list[str]]:
    """The slugs on disk, split into (buildable, no live export, not in the registry).

    Without `live_ids`, every registered slug is buildable.
    """
    buildable: list[Indicator] = []
    no_live: list[str] = []
    unregistered: list[str] = []
    for slug in stores.list_on_disk():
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
) -> None:
    """Build one indicator's GeoJSON at a single resolution rung."""
    ind = _resolve(slug)
    _run(slug, lambda: geojson.build(ind.slug, out, factor=factor, limit=limit))


@app.command()
def pyramid(slug: str = typer.Argument(..., help="indicator slug, e.g. days-above-35c")) -> None:
    """Build the resolution pyramid we publish for one indicator (native + p02 + p08)."""
    ind = _resolve(slug)
    for f in PYRAMID_FACTORS:
        _run(slug, lambda f=f: geojson.build(ind.slug, factor=f))


@app.command("build-all")
def build_all(
    with_pyramid: bool = typer.Option(False, "--pyramid", help="build all rungs, not just native"),
    limit: int | None = typer.Option(None, help="per-indicator feature cap (smoke test)"),
) -> None:
    """Build every indicator found on disk (native only, or the full pyramid with --pyramid)."""
    buildable, _, unregistered = _on_disk()
    factors = _factors(with_pyramid)
    typer.echo(f"building {len(buildable)} indicators × {len(factors)} rung(s)…")
    if unregistered:
        typer.echo(f"  not in the indicator registry: {', '.join(unregistered)}")
    for ind in buildable:
        for f in factors:
            _run(ind.slug, lambda ind=ind, f=f: geojson.build(ind.slug, factor=f, limit=limit))


@app.command()
def diff(
    slug: str = typer.Argument(..., help="indicator slug, e.g. days-above-35c"),
    factor: int = typer.Option(1, help="rung: 1=0.1° 2=0.2° 8=0.8°"),
    out: Path | None = typer.Option(None, help="output .geojsonld path"),
    limit: int | None = typer.Option(None, help="only emit the first N features (smoke test)"),
) -> None:
    """Build one indicator's comparison map: the new data minus the currently-live map."""
    ind = _resolve(slug)
    _run(slug, lambda: geojson.build_diff(ind.slug, out, factor=factor, limit=limit))


@app.command("diff-pyramid")
def diff_pyramid(
    slug: str = typer.Argument(..., help="indicator slug, e.g. days-above-35c"),
) -> None:
    """Build the comparison map at every rung we publish (native + p02 + p08)."""
    ind = _resolve(slug)
    for f in PYRAMID_FACTORS:
        _run(slug, lambda f=f: geojson.build_diff(ind.slug, factor=f))


@app.command("diff-all")
def diff_all(
    with_pyramid: bool = typer.Option(False, "--pyramid", help="build all rungs, not just native"),
    limit: int | None = typer.Option(None, help="per-indicator feature cap (smoke test)"),
) -> None:
    """Build comparison maps for every indicator that has both new data and a live export."""
    factors = _factors(with_pyramid)
    buildable, no_live, unregistered = _on_disk(set(livemaps.available()))
    typer.echo(f"building {len(buildable)} comparison maps × {len(factors)} rung(s)…")
    if no_live:
        typer.echo(f"  no live export for: {', '.join(no_live)}")
    if unregistered:
        typer.echo(f"  not in the indicator registry: {', '.join(unregistered)}")
    for ind in buildable:
        for f in factors:
            _run(ind.slug, lambda ind=ind, f=f: geojson.build_diff(ind.slug, factor=f, limit=limit))


@app.command("absolute")
def absolute(
    slug: str = typer.Argument(..., help="a change indicator, e.g. total-annual-precipitation"),
    factor: int = typer.Option(1, help="rung: 1=0.1° 2=0.2° 8=0.8°"),
    out: Path | None = typer.Option(None, help="output .geojsonld path"),
    limit: int | None = typer.Option(None, help="only emit the first N features (smoke test)"),
) -> None:
    """Build one v4 change map as an ABSOLUTE map (`{id}-abs`), for comparison against ERA5."""
    ind = _resolve(slug)
    _run(slug, lambda: geojson.build(ind.slug, out, factor=factor, limit=limit, absolute=True))


@app.command("absolute-pyramid")
def absolute_pyramid(
    slug: str = typer.Argument(..., help="a change indicator, e.g. total-annual-precipitation"),
) -> None:
    """Build the absolute v4 map at every rung we publish (native + p02 + p08)."""
    ind = _resolve(slug)
    for f in PYRAMID_FACTORS:
        _run(slug, lambda f=f: geojson.build(ind.slug, factor=f, absolute=True))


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
    ind: Indicator, reference: Reference, out: Path | None, factor: int, limit: int | None
) -> None:
    if reference is Reference.V3:
        _run(ind.slug, lambda: geojson.build_era5_v3_diff(ind.slug, out, limit=limit))
    else:
        _run(
            ind.slug,
            lambda: geojson.build_era5_v4_diff(ind.slug, out, factor=factor, limit=limit),
        )


def _reject_rung_options(reference: Reference, factor: int, with_pyramid: bool) -> None:
    """The v3 comparison is a single rung, so fail loudly rather than ignore rung options."""
    if reference is Reference.V3 and (factor != 1 or with_pyramid):
        raise typer.BadParameter(
            "the v3 comparison is a single rung on the 0.2° grid, so --factor/--pyramid do not "
            "apply. Use --reference v4 for the 0.1° build, which has the usual three rungs."
        )


@app.command("era5-diff")
def era5_diff(
    slug: str = typer.Argument(..., help="indicator slug, e.g. days-above-35c"),
    reference: Reference = typer.Option(Reference.V3, help="which of our datasets to judge"),
    factor: int = typer.Option(1, help="v4 only — rung: 1=0.1° 2=0.2° 8=0.8°"),
    with_pyramid: bool = typer.Option(False, "--pyramid", help="v4 only — build all three rungs"),
    out: Path | None = typer.Option(None, help="output .geojsonld path"),
    limit: int | None = typer.Option(None, help="only emit the first N features (smoke test)"),
) -> None:
    """Build one indicator's ERA5 comparison map: our data minus the observations.

    Positive (red) means we read higher than ERA5. `--reference v3` (the default) judges the live
    map on its 0.2° grid; `--reference v4` judges the new data on its 0.1° grid, where Antarctica
    is empty because ERA5 does not reach it.
    """
    _reject_rung_options(reference, factor, with_pyramid)
    if with_pyramid and out:
        raise typer.BadParameter("--out names one file, so it cannot be combined with --pyramid")
    ind = _resolve(slug)
    for f in PYRAMID_FACTORS if with_pyramid else (factor,):
        _era5_diff_one(ind, reference, out, f, limit)


@app.command("era5-diff-all")
def era5_diff_all(
    reference: Reference = typer.Option(Reference.V3, help="which of our datasets to judge"),
    with_pyramid: bool = typer.Option(False, "--pyramid", help="v4 only — build all three rungs"),
    limit: int | None = typer.Option(None, help="per-indicator feature cap (smoke test)"),
) -> None:
    """Build ERA5 comparison maps for every indicator that has both halves on disk.

    v3 needs a live export, v4 a downscaled store, so the two sets differ.
    """
    _reject_rung_options(reference, 1, with_pyramid)
    slugs = era5.available()
    indicators = [ind for s in slugs if (ind := get(s)) is not None]
    unregistered = [s for s in slugs if get(s) is None]

    if reference is Reference.V3:
        have = set(livemaps.available())
        ok = [ind for ind in indicators if ind.live_id in have]
        reason = "no live export"
    else:
        have = set(stores.list_on_disk())
        ok = [ind for ind in indicators if ind.slug in have]
        reason = "no v4 store"
    blocked = sorted(ind.live_id for ind in indicators if ind not in ok)

    typer.echo(f"building {len(ok)} ERA5-vs-{reference.value} comparison maps…")
    if blocked:
        typer.echo(f"  {reason} (blocked): {', '.join(blocked)}")
    if unregistered:
        typer.echo(f"  not in the indicator registry: {', '.join(unregistered)}")
    for ind in ok:
        for f in _factors(with_pyramid):
            _era5_diff_one(ind, reference, None, f, limit)


def _families(ind: Indicator, v4: bool, v3: bool, era5_file: bool) -> list[Variant]:
    """The map families `ind` can be built as, given which of its inputs are on disk."""
    can = {
        Variant.HIRES: v4,
        Variant.DIFF: v4 and v3,
        Variant.ERA5: era5_file,
        Variant.ERA5_V3: era5_file and v3,
        Variant.ERA5_V4: era5_file and v4 and ind.transform is None,  # see build_era5_v4_diff
        Variant.ABS: v4 and ind.is_change,
        Variant.V3ABS: v3 and ind.is_change,
    }
    return [variant for variant, ok in can.items() if ok]


@app.command()
def coverage() -> None:
    """What is on disk, and which map families each indicator can be built as.

    Run it after any data drop: a store folder the registry does not know is skipped by every
    `-all` command, and is listed at the bottom here.
    """
    on_disk = set(stores.list_on_disk())
    live_ids = set(livemaps.available())
    era5_files = set(era5.available())
    typer.echo(f"v4 stores:    {len(on_disk):3d} under {WL_ROOT}")
    typer.echo(f"live exports: {len(live_ids):3d} under {livemaps.LIVE_MAPS_DIR}")
    typer.echo(f"ERA5 files:   {len(era5_files):3d} under {era5.ERA5_DIR}\n")

    mark = {True: "yes", False: "—"}
    counts: Counter[Variant] = Counter()
    typer.echo(f"  {'indicator':30s} {'id':6s} {'v4':4s} {'v3':4s} {'era5':5s} buildable")
    for ind in sorted(INDICATORS.values(), key=lambda i: i.live_id):
        v4, v3, e5 = ind.slug in on_disk, ind.live_id in live_ids, ind.slug in era5_files
        families = _families(ind, v4, v3, e5)
        counts.update(families)
        typer.echo(
            f"  {ind.slug:30s} {ind.live_id:6s} {mark[v4]:4s} {mark[v3]:4s} {mark[e5]:5s} "
            f"{' '.join(families) or '—'}"
        )

    typer.echo("\nbuildable: " + ", ".join(f"{variant} {counts[variant]}" for variant in Variant))
    registered_ids = {ind.live_id for ind in INDICATORS.values()}
    for label, extra in (
        ("store folders not in the registry", on_disk - INDICATORS.keys()),
        ("ERA5 files not in the registry", era5_files - INDICATORS.keys()),
        ("live exports with no indicator", live_ids - registered_ids),
    ):
        if extra:
            typer.echo(f"  {label}: {', '.join(sorted(extra))}")


if __name__ == "__main__":
    app()
