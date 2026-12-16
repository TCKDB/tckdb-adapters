"""MESS adapter for TCKDB, part 1: readers for MESS and VaReCoF files.

Pure functions that read a MESS input (``read_mess_input``), a MESS output (``read_mess_output``), the
flux file a ``Core Rotd`` names (``read_flux_file``) and the VaReCoF ``tst.inp`` and ``divsur.inp``
(``read_tst_input``, ``read_divsur_input``), each returning frozen dataclasses. A malformed file raises
:class:`MessReadError` with a code, the file and the line; an unknown keyword is kept raw and reported as a
coded warning. There is no upload step yet: it waits for TCKDB's barrierless contract.
"""

from __future__ import annotations

from .errors import MessReadError
from .flux import FluxFile, parse_flux_file, read_flux_file, read_flux_for_barrier
from .mess_input import (
    Atom,
    Barrier,
    BarrierPartner,
    Bimolecular,
    Core,
    ElectronicLevel,
    ElectronicLevels,
    Fragment,
    Frequencies,
    Geometry,
    Keyword,
    MessInput,
    PhaseSpaceCore,
    Quantity,
    RotdCore,
    Species,
    Variational,
    Well,
    atom_distance,
    parse_mess_input,
    read_mess_input,
)
from .mess_output import (
    BarrierRow,
    BimolecularRow,
    MessOutput,
    RateTable,
    WellRow,
    parse_mess_output,
    read_mess_output,
)
from .symmetry import FragmentSymmetry, SymmetryInputs, identical_fragment_groups, symmetry_inputs
from .varecof import (
    DivsurInput,
    FragmentPivots,
    McFluxInput,
    PivotPoint,
    SurfaceGroup,
    TstGrid,
    TstInput,
    facets_covered,
    parse_divsur_input,
    parse_mc_flux_input,
    parse_tst_input,
    read_divsur_input,
    read_mc_flux_input,
    read_tst_input,
)
from .warning_codes import MessReadErrorCode, MessWarning

__version__ = "0.1.1"

__all__ = [
    "Atom", "Barrier", "BarrierPartner", "BarrierRow", "Bimolecular", "BimolecularRow", "Core", "DivsurInput", "ElectronicLevel",
    "ElectronicLevels", "FluxFile", "Fragment", "FragmentPivots", "FragmentSymmetry", "Frequencies", "Geometry",
    "Keyword", "McFluxInput", "MessInput", "MessOutput", "MessReadError", "MessReadErrorCode", "MessWarning", "PhaseSpaceCore",
    "PivotPoint", "Quantity", "RateTable", "RotdCore", "Species", "SurfaceGroup", "SymmetryInputs", "TstGrid",
    "TstInput", "Variational", "Well", "WellRow", "atom_distance", "facets_covered", "identical_fragment_groups", "parse_divsur_input", "parse_mc_flux_input",
    "parse_flux_file", "parse_mess_input", "parse_mess_output", "parse_tst_input", "read_divsur_input",
    "read_flux_file", "read_flux_for_barrier", "read_mc_flux_input", "read_mess_input", "read_mess_output", "read_tst_input",
    "symmetry_inputs", "__version__",
]
