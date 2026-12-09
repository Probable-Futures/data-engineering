"""The global climate models the downscaled (v4) data is available for.

Every store is one model put through the same statistical downscaling (`ww-isimip`, ssp585), so
the models share a grid, land mask, warming levels and variable names; only the numbers differ.
v4 was built from MPI, so the original families (`hires`, `abs`, `era5v4`) mean MPI, and GFDL's
publish as their own families under the same map version — see "A second model" in
docs/hi-res-map-pipeline.md.
"""

from __future__ import annotations

from enum import StrEnum


class Model(StrEnum):
    """The value is how the CLI spells it (`--model gfdl`)."""

    MPI = "mpi"
    GFDL = "gfdl"

    @property
    def source_id(self) -> str:
        """The CMIP6 model name, as the store filenames spell it."""
        return _SOURCE_IDS[self]


_SOURCE_IDS = {
    Model.MPI: "MPI-ESM1-2-HR",
    Model.GFDL: "GFDL-ESM4",
}
