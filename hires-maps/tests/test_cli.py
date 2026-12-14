"""Tests for the command layer: which builds each command fans out to, and what it reports.

The builders are replaced with recorders, so this is about argument plumbing and the skip paths,
not map values. `cli` calls `geojson.build...` through the module, so patching the module works.
"""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from hires_maps import cli, era5, geojson, livemaps, stores
from hires_maps.models import Model

runner = CliRunner()

# 40105 / 40101; the second has no live export unless a test says otherwise.
KNOWN = ["days-above-35c", "average-temperature"]
BUILDERS = [
    "build",
    "build_diff",
    "build_era5_map",
    "build_era5_v3_diff",
    "build_era5_v4_diff",
    "build_gfdl_diff",
    "build_v3_absolute",
]


def _recorder(log: list[dict]):
    def fake(slug, out=None, **kwargs):
        log.append({"slug": slug, "out": out, **kwargs})
        return Path(f"{slug}.geojsonld"), 7

    return fake


def _stores(monkeypatch, mpi, gfdl=()) -> None:
    """Make `stores.list_on_disk` report these slugs per model."""
    disk = {Model.MPI: list(mpi), Model.GFDL: list(gfdl)}
    monkeypatch.setattr(stores, "list_on_disk", lambda model=Model.MPI: disk[model])


@pytest.fixture
def recorded(monkeypatch) -> dict[str, list[dict]]:
    """Swap every builder for a recorder; returns each builder's calls."""
    calls: dict[str, list[dict]] = {name: [] for name in BUILDERS}
    for name in BUILDERS:
        monkeypatch.setattr(geojson, name, _recorder(calls[name]))
    _stores(monkeypatch, KNOWN)
    monkeypatch.setattr(stores, "unknown_stores", lambda: [])
    monkeypatch.setattr(livemaps, "available", lambda: ["40105"])
    monkeypatch.setattr(era5, "available", lambda: list(KNOWN))
    return calls


def _invoke(*args: str, code: int = 0):
    result = runner.invoke(cli.app, list(args))
    assert result.exit_code == code, result.output
    return result


@pytest.mark.parametrize(
    "command",
    ["build", "pyramid", "diff", "diff-pyramid", "absolute", "era5-map", "era5-diff", "gfdl-diff"],
)
def test_unknown_slug_is_a_usage_error_not_a_crash(recorded, command):
    result = _invoke(command, "not-a-map", code=2)
    assert "unknown indicator 'not-a-map'" in result.output
    assert not any(recorded.values())


def test_build_passes_its_options_through_and_reports_what_it_wrote(recorded):
    result = _invoke("build", "days-above-35c", "--factor", "2", "--limit", "9")
    assert recorded["build"] == [
        {"slug": "days-above-35c", "out": None, "factor": 2, "limit": 9, "model": Model.MPI}
    ]
    assert "days-above-35c: wrote 7 features -> days-above-35c.geojsonld" in result.output


@pytest.mark.parametrize(
    ("command", "builder"),
    [("pyramid", "build"), ("diff-pyramid", "build_diff"), ("absolute-pyramid", "build")],
)
def test_pyramid_commands_build_one_rung_per_pyramid_factor(recorded, command, builder):
    _invoke(command, "total-annual-precipitation")
    assert [c["factor"] for c in recorded[builder]] == list(cli.PYRAMID_FACTORS)


@pytest.mark.parametrize("command", ["absolute", "v3-absolute"])
def test_an_absolute_republish_of_an_absolute_map_is_a_skip_not_a_traceback(command):
    # The real builders: they refuse before reading anything.
    result = _invoke(command, "days-above-35c")
    assert result.exception is None
    assert result.output.startswith("skip 'days-above-35c' — ")
    assert "already published as an absolute map" in result.output


def test_build_all_fans_out_over_indicators_and_rungs(recorded):
    _invoke("build-all", "--pyramid")
    for slug in KNOWN:
        factors = [c["factor"] for c in recorded["build"] if c["slug"] == slug]
        assert factors == list(cli.PYRAMID_FACTORS)


def test_build_all_without_pyramid_builds_only_the_native_rung(recorded):
    _invoke("build-all")
    assert [c["factor"] for c in recorded["build"]] == [1] * len(KNOWN)


def test_build_all_reports_a_slug_that_is_not_in_the_registry(recorded, monkeypatch):
    _stores(monkeypatch, [*KNOWN, "mystery-dataset"])
    result = _invoke("build-all")
    assert "not in the indicator registry: mystery-dataset" in result.output
    assert "mystery-dataset" not in {c["slug"] for c in recorded["build"]}


def test_diff_all_builds_only_indicators_with_a_live_export(recorded):
    result = _invoke("diff-all")
    assert [c["slug"] for c in recorded["build_diff"]] == ["days-above-35c"]
    assert "no live export for: average-temperature" in result.output


def test_diff_all_with_gfdl_gates_on_the_gfdl_store_and_passes_the_model(recorded, monkeypatch):
    _stores(monkeypatch, KNOWN, ["average-temperature", "days-above-35c"])
    monkeypatch.setattr(livemaps, "available", lambda: ["40101"])
    result = _invoke("diff-all", "--model", "gfdl", "--pyramid")
    assert [(c["slug"], c["factor"], c["model"]) for c in recorded["build_diff"]] == [
        ("average-temperature", f, Model.GFDL) for f in cli.PYRAMID_FACTORS
    ]
    assert "building 1 GFDL-ESM4-vs-v3 comparison maps" in result.output
    assert "no live export for: days-above-35c" in result.output


def test_diff_defaults_to_mpi(recorded):
    _invoke("diff", "days-above-35c")
    assert recorded["build_diff"][0]["model"] is Model.MPI


def test_diff_all_calls_an_unregistered_slug_unregistered_not_missing_a_live_export(
    recorded, monkeypatch
):
    _stores(monkeypatch, [*KNOWN, "mystery-dataset"])
    result = _invoke("diff-all")
    assert "not in the indicator registry: mystery-dataset" in result.output
    no_live_line = next(ln for ln in result.output.splitlines() if "no live export for" in ln)
    assert "mystery-dataset" not in no_live_line
    assert "average-temperature" in no_live_line


def test_diff_all_skips_an_indicator_whose_live_export_vanished(recorded, monkeypatch):
    def missing(slug, out=None, **kw):
        raise FileNotFoundError(f"no live export for dataset {slug}")

    monkeypatch.setattr(geojson, "build_diff", missing)
    result = _invoke("diff-all")
    assert "skip 'days-above-35c' — no live export for dataset days-above-35c" in result.output


def _coverage_row(output: str, slug: str) -> list[str]:
    return next(line for line in output.splitlines() if line.split()[:1] == [slug]).split()


def test_coverage_lists_the_families_each_indicator_can_be_built_as(recorded, monkeypatch):
    _stores(monkeypatch, [*KNOWN, "total-annual-precipitation"], ["total-annual-precipitation"])
    monkeypatch.setattr(livemaps, "available", lambda: ["40105", "40601"])
    result = _invoke("coverage")
    # slug, id, mpi, gfdl, v3, era5, then the buildable families
    assert _coverage_row(result.output, "days-above-35c")[2:] == [
        "yes", "—", "yes", "yes", "hires", "diff", "era5", "era5v3", "era5v4"
    ]  # fmt: skip
    assert _coverage_row(result.output, "average-temperature")[2:] == [
        "yes", "—", "—", "yes", "hires", "era5", "era5v4"
    ]  # fmt: skip
    # A change map also gets the absolute republishes; a GFDL store adds the GFDL families.
    assert _coverage_row(result.output, "total-annual-precipitation")[2:] == [
        "yes", "yes", "yes", "—", "hires", "diff", "abs", "v3abs", "gfdl", "gfdlabs", "gfdlmpi",
        "gfdlv3",
    ]  # fmt: skip
    assert _coverage_row(result.output, "frost-nights")[2:] == ["—", "—", "—", "—", "—"]
    assert (
        "buildable: hires 3, diff 2, era5 2, era5v3 1, era5v4 2, abs 1, v3abs 1, "
        "gfdl 1, gfdlabs 1, era5gfdl 0, gfdlmpi 1, gfdlv3 1"
    ) in result.output


def test_coverage_names_what_the_registry_does_not_know(recorded, monkeypatch):
    _stores(monkeypatch, [*KNOWN, "mystery-dataset"])
    monkeypatch.setattr(era5, "available", lambda: [*KNOWN, "some-new-era5-file"])
    monkeypatch.setattr(livemaps, "available", lambda: ["40105", "40901"])
    result = _invoke("coverage")
    assert "store folders not in the registry: mystery-dataset" in result.output
    assert "ERA5 files not in the registry: some-new-era5-file" in result.output
    assert "live exports with no indicator: 40901" in result.output


def test_coverage_names_a_store_no_model_reads(recorded, monkeypatch):
    monkeypatch.setattr(stores, "unknown_stores", lambda: ["wettest-day/wettest-day_IPSL.zarr"])
    result = _invoke("coverage")
    assert "stores no build reads: wettest-day/wettest-day_IPSL.zarr" in result.output


def test_coverage_counts_a_gfdl_only_folder_the_registry_does_not_know(recorded, monkeypatch):
    _stores(monkeypatch, KNOWN, ["aridity-index"])
    result = _invoke("coverage")
    assert "store folders not in the registry: aridity-index" in result.output


def test_era5_map_builds_one_file_and_takes_no_rung_options(recorded):
    result = _invoke("era5-map", "days-above-35c")
    assert recorded["build_era5_map"] == [{"slug": "days-above-35c", "out": None, "limit": None}]
    assert result.output.count("wrote 7 features") == 1
    _invoke("era5-map", "days-above-35c", "--factor", "2", code=2)
    _invoke("era5-map-all", "--pyramid", code=2)
    assert len(recorded["build_era5_map"]) == 1


def test_era5_diff_passes_its_options_through(recorded, tmp_path):
    out = tmp_path / "x.geojsonld"
    _invoke("era5-diff", "days-above-35c", "--out", str(out), "--limit", "9")
    assert recorded["build_era5_v3_diff"] == [{"slug": "days-above-35c", "out": out, "limit": 9}]


def test_era5_diff_reference_v4_reaches_the_v4_builder(recorded):
    _invoke("era5-diff", "days-above-35c", "--reference", "v4", "--factor", "8")
    assert recorded["build_era5_v4_diff"] == [
        {"slug": "days-above-35c", "out": None, "factor": 8, "limit": None, "model": Model.MPI}
    ]
    assert recorded["build_era5_v3_diff"] == []


def test_era5_diff_v4_pyramid_builds_one_rung_per_factor(recorded):
    _invoke("era5-diff", "days-above-35c", "--reference", "v4", "--pyramid")
    assert [c["factor"] for c in recorded["build_era5_v4_diff"]] == list(cli.PYRAMID_FACTORS)


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["--factor", "8"], "single rung"),  # v3 is one rung; ignoring this would be silent
        (["--pyramid"], "single rung"),
        (["--reference", "v4", "--pyramid", "--out", "x.geojsonld"], "--out names one file"),
        (["--reference", "v5"], "v5"),
    ],
)
def test_era5_diff_rejects_options_that_do_not_fit(recorded, args, message):
    result = _invoke("era5-diff", "days-above-35c", *args, code=2)
    assert message in result.output
    assert not any(recorded.values())


def test_era5_diff_all_builds_only_indicators_with_a_live_export(recorded):
    # An ERA5 file with no v3 export to compare against is named as a blocker.
    result = _invoke("era5-diff-all")
    assert [c["slug"] for c in recorded["build_era5_v3_diff"]] == ["days-above-35c"]
    assert "no live export (blocked): 40101" in result.output


def test_era5_diff_all_names_a_slug_the_registry_does_not_know(recorded, monkeypatch):
    monkeypatch.setattr(era5, "available", lambda: [*KNOWN, "some-new-era5-file"])
    result = _invoke("era5-diff-all")
    assert "not in the indicator registry: some-new-era5-file" in result.output


def test_era5_diff_all_v4_gates_on_the_store_not_the_live_export(recorded, monkeypatch):
    # `average-temperature` has a store but no live export, so v4 must build it.
    monkeypatch.setattr(era5, "available", lambda: [*KNOWN, "no-store-here"])
    result = _invoke("era5-diff-all", "--reference", "v4")
    assert sorted(c["slug"] for c in recorded["build_era5_v4_diff"]) == sorted(KNOWN)
    assert "not in the indicator registry: no-store-here" in result.output
    assert "no live export" not in result.output


def test_era5_diff_all_v4_names_a_slug_with_no_store(recorded, monkeypatch):
    _stores(monkeypatch, ["days-above-35c"])
    result = _invoke("era5-diff-all", "--reference", "v4")
    assert [c["slug"] for c in recorded["build_era5_v4_diff"]] == ["days-above-35c"]
    assert "no MPI-ESM1-2-HR store (blocked): 40101" in result.output


# --- the second model ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("args", "builder"),
    [
        (["build", "average-temperature"], "build"),
        (["pyramid", "average-temperature"], "build"),
        (["absolute", "total-annual-precipitation"], "build"),
        (["absolute-pyramid", "total-annual-precipitation"], "build"),
        (["era5-diff", "average-temperature", "--reference", "v4"], "build_era5_v4_diff"),
        (
            ["era5-diff", "average-temperature", "--reference", "v4", "--pyramid"],
            "build_era5_v4_diff",
        ),
    ],
)
def test_model_reaches_every_v4_builder(recorded, args, builder):
    _invoke(*args, "--model", "gfdl")
    assert recorded[builder]
    assert {c["model"] for c in recorded[builder]} == {Model.GFDL}


def test_build_all_with_a_model_builds_only_that_models_stores(recorded, monkeypatch):
    _stores(monkeypatch, KNOWN, ["average-temperature"])
    result = _invoke("build-all", "--model", "gfdl")
    assert [(c["slug"], c["model"]) for c in recorded["build"]] == [
        ("average-temperature", Model.GFDL)
    ]
    assert "building 1 GFDL-ESM4 indicators" in result.output


def test_era5_diff_rejects_a_model_for_the_live_map(recorded):
    result = _invoke("era5-diff", "days-above-35c", "--model", "gfdl", code=2)
    assert "needs --reference v4" in result.output
    _invoke("era5-diff-all", "--model", "gfdl", code=2)
    assert not any(recorded.values())


def test_era5_diff_all_with_a_model_gates_on_that_models_stores(recorded, monkeypatch):
    _stores(monkeypatch, KNOWN, ["average-temperature"])
    result = _invoke("era5-diff-all", "--reference", "v4", "--model", "gfdl")
    assert [c["slug"] for c in recorded["build_era5_v4_diff"]] == ["average-temperature"]
    assert "no GFDL-ESM4 store (blocked): 40105" in result.output


def test_gfdl_diff_passes_its_options_through(recorded, tmp_path):
    out = tmp_path / "x.geojsonld"
    _invoke("gfdl-diff", "average-temperature", "--factor", "2", "--out", str(out), "--limit", "9")
    assert recorded["build_gfdl_diff"] == [
        {"slug": "average-temperature", "out": out, "factor": 2, "limit": 9}
    ]


def test_gfdl_diff_pyramid_builds_one_rung_per_factor(recorded):
    _invoke("gfdl-diff", "average-temperature", "--pyramid")
    assert [c["factor"] for c in recorded["build_gfdl_diff"]] == list(cli.PYRAMID_FACTORS)
    _invoke("gfdl-diff", "average-temperature", "--pyramid", "--out", "x.geojsonld", code=2)


def test_gfdl_diff_all_needs_both_models_stores(recorded, monkeypatch):
    # GFDL without MPI is blocked and named; MPI without GFDL is simply not a candidate.
    _stores(monkeypatch, ["average-temperature"], ["average-temperature", "days-above-35c"])
    result = _invoke("gfdl-diff-all", "--pyramid")
    assert [(c["slug"], c["factor"]) for c in recorded["build_gfdl_diff"]] == [
        ("average-temperature", f) for f in cli.PYRAMID_FACTORS
    ]
    assert "no MPI-ESM1-2-HR store (blocked): 40105" in result.output


def test_gfdl_diff_skips_when_a_store_is_missing(recorded, monkeypatch):
    def missing(slug, out=None, **kw):
        raise FileNotFoundError(f"no GFDL-ESM4 store for {slug}")

    monkeypatch.setattr(geojson, "build_gfdl_diff", missing)
    result = _invoke("gfdl-diff", "days-above-35c")
    assert "skip 'days-above-35c' — no GFDL-ESM4 store for days-above-35c" in result.output
