"""MESS adapter for TCKDB, parts 1 to 3: readers for MESS and VaReCoF files, the deposit map, its checks and the bundle.

Pure functions that read a MESS input (``read_mess_input``), a MESS output (``read_mess_output``), the
flux file a ``Core Rotd`` names (``read_flux_file``) and the VaReCoF ``tst.inp``, ``divsur.inp`` and
``structure.inp`` (``read_tst_input``, ``read_divsur_input``, ``read_structure_input``), each returning frozen
dataclasses. A malformed file raises :class:`MessReadError` with a code, the file and the line; an unknown keyword is
kept raw and reported as a coded warning.

``load_deposit`` reads the depositor's map (SMILES, ESS logs, method statements, a rate fit) and
``check_deposit_files`` compares it with the MESS files and the Gaussian logs, returning refusals and findings.
``build_barrierless_bundle`` builds the computed-reaction payload of a ``vrc_tst`` or ``phase_space_theory`` rate from a
checked deposit (``variational_tst_scan`` is refused: not built yet) and returns it with its warnings. Nothing is
uploaded yet.
"""

from __future__ import annotations

from .bundle import BarrierlessBundle, build_barrierless_bundle, build_barrierless_request
from .checks import (
    CheckReport,
    DepositFiles,
    DepositLogs,
    Refusal,
    barrier_method,
    check_deposit,
    check_deposit_files,
    compare_frequencies,
    read_deposit_files,
    read_deposit_logs,
    reused_energy_usable,
    tst_level_from_mess_log,
)
from .deposit import (
    Deposit,
    Level,
    PathPoint,
    PhaseSpaceBlock,
    RateFit,
    SpeciesEntry,
    VariationalBlock,
    VrcTstBlock,
    load_deposit,
    parse_deposit,
)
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
    StructureAtom,
    StructureFragment,
    StructureInput,
    SurfaceGroup,
    TstGrid,
    TstInput,
    facets_covered,
    parse_divsur_input,
    parse_mc_flux_input,
    parse_structure_input,
    parse_tst_input,
    read_divsur_input,
    read_mc_flux_input,
    read_structure_input,
    read_tst_input,
)
from .warning_codes import MessReadErrorCode, MessWarning

__version__ = "0.1.0"

__all__ = [
    "Atom", "Barrier", "BarrierPartner", "BarrierRow", "BarrierlessBundle", "Bimolecular", "BimolecularRow", "CheckReport", "Core", "Deposit",
    "DepositFiles", "DepositLogs", "DivsurInput", "ElectronicLevel", "ElectronicLevels", "FluxFile", "Fragment", "FragmentPivots",
    "FragmentSymmetry", "Frequencies", "Geometry", "Keyword", "Level", "McFluxInput", "MessInput", "MessOutput",
    "MessReadError", "MessReadErrorCode", "MessWarning", "PathPoint", "PhaseSpaceBlock", "PhaseSpaceCore", "PivotPoint",
    "Quantity", "RateFit", "RateTable", "Refusal", "RotdCore", "Species", "SpeciesEntry", "StructureAtom",
    "StructureFragment", "StructureInput", "SurfaceGroup", "SymmetryInputs", "TstGrid", "TstInput", "Variational",
    "VariationalBlock", "VrcTstBlock", "Well", "WellRow", "atom_distance", "barrier_method", "build_barrierless_bundle", "build_barrierless_request", "check_deposit",
    "check_deposit_files", "compare_frequencies", "facets_covered", "identical_fragment_groups", "load_deposit",
    "parse_deposit", "parse_divsur_input", "parse_flux_file", "parse_mc_flux_input", "parse_mess_input",
    "parse_mess_output", "parse_structure_input", "parse_tst_input", "read_deposit_files", "read_deposit_logs", "read_divsur_input",
    "read_flux_file", "read_flux_for_barrier", "read_mc_flux_input", "read_mess_input", "read_mess_output",
    "read_structure_input", "read_tst_input", "reused_energy_usable", "symmetry_inputs", "tst_level_from_mess_log",
    "__version__",
]
