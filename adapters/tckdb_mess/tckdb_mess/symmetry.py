"""The inputs of the symmetry-factor check, read from the files and reported without deciding anything.

The ``SymmetryFactor`` that MESS divides a barrier's number of states by is built from parts that live in
different files and that no file states together: the fragments' rotational symmetry numbers (the MESS
``RigidRotor`` blocks), whether the two fragments are identical (no keyword; two ``Fragment`` blocks of the
same content), and, for a VRC-TST barrier, the faces the flux covers (``face`` and ``face_symm`` of
``tst.inp``) out of the faces that exist (the pivot-point counts of ``divsur.inp``).

This module reads those inputs and exposes them as plain values. It does **not** check that they multiply to
the barrier's value: the rule is TCKDB's, and the repository imports TCKDB's own check rather than copying it
once it ships one.

The bundle builder (:mod:`tckdb_mess.bundle`, not the deposit checks) feeds these inputs to TCKDB's own check,
``tckdb_schemas.barrierless_symmetry.barrierless_symmetry_warnings``, through the core's wrapper
(``tckdb_core.barrierless.symmetry_findings``), once every part is in the block it sends, and reports a mismatch as
``barrierless_symmetry_factor_mismatch``. The deposit checks (:mod:`tckdb_mess.checks`) do not call it and write no
replica of it.
"""

from __future__ import annotations

from dataclasses import dataclass

from tckdb_core.adapter_warnings import AdapterWarning

from ._text import warn
from .errors import MessReadError
from .mess_input import Barrier, Bimolecular, MessInput, Species
from .varecof import DivsurInput, McFluxInput, TstInput, facets_covered
from .warning_codes import MessReadErrorCode as E
from .warning_codes import MessWarning as W


@dataclass(frozen=True)
class FragmentSymmetry:
    """A fragment of the bimolecular as the MESS input states it.

    ``symmetry_factor`` is the ``SymmetryFactor`` of the fragment's core, else the one written directly in its
    RRHO, else ``None`` (an ``Atom`` has no such keyword). ``source`` is ``core``, ``rrho`` or ``None``.
    """

    name: str
    kind: str
    core_kind: str | None
    symmetry_factor: float | None
    source: str | None


@dataclass(frozen=True)
class SymmetryInputs:
    """The inputs of the symmetry check for one barrier.

    * ``master_equation_symmetry_factor``: the barrier's own ``SymmetryFactor`` (its core's, else the RRHO's), the
      number given to MESS; ``None`` when the barrier states none. A ``Variational`` barrier has none of its own: its
      points state theirs, in ``point_symmetry_factors`` (one entry per point, in file order, each the point's core
      factor, else its RRHO factor, else ``None``), and ``mess_symmetry_factor_not_stated`` is reported with a note
      saying so;
    * ``fragments`` and ``identical_fragment_groups``: groups of fragment names whose blocks are equal in content
      (geometry, frequencies, symmetry factor, electronic levels, ZeroEnergy, mass, core), whatever their names or
      comments. A group is reported, not decided: MESS has no keyword that declares two fragments identical;
    * ``facets_sampled``: the sum of ``face_symm`` over the faces ``tst.inp`` sampled that ``mc_flux.inp`` selects
      (all of them when it has no ``Face``), which is what the flux file covers (``None`` when no ``tst.inp`` was
      given or it has no ``face``). ``facets_sampled_source`` says where it came from: ``"tst.inp and mc_flux.inp"``,
      or ``"tst.inp alone"`` when no ``mc_flux.inp`` was given (reported as ``varecof_facets_sampled_from_tst_only``);
    * ``facets_total``: the product of the two fragments' pivot-point counts in ``divsur.inp`` (``None`` when no
      ``divsur.inp`` was given or its groups disagree).
    """

    barrier: str
    core_kind: str | None
    master_equation_symmetry_factor: float | None
    fragments: tuple[FragmentSymmetry, ...]
    identical_fragment_groups: tuple[tuple[str, ...], ...]
    facets_sampled: int | None
    facets_total: int | None
    point_symmetry_factors: tuple[float | None, ...] = ()
    facets_sampled_source: str | None = None
    warnings: tuple[AdapterWarning, ...] = ()


def _own_symmetry(species: Species) -> tuple[float | None, str | None]:
    if species.core is not None and species.core.symmetry_factor is not None:
        return species.core.symmetry_factor, "core"
    if species.symmetry_factor is not None:
        return species.symmetry_factor, "rrho"
    return None, None


def identical_fragment_groups(bimolecular: Bimolecular) -> tuple[tuple[str, ...], ...]:
    """Names of fragments with equal content, in groups of two or more, in file order.

    Equal means every typed field equal (geometry, frequencies, symmetry factors, levels, zero energy,
    mass, core); names, comments and line numbers do not count.
    """
    groups: list[list] = []
    for fragment in bimolecular.fragments:
        for group in groups:
            if group[0].species == fragment.species:
                group.append(fragment)
                break
        else:
            groups.append([fragment])
    return tuple(tuple(f.name for f in group) for group in groups if len(group) > 1)


def symmetry_inputs(mess: MessInput, barrier: str | Barrier, *, tst: TstInput | None = None,
                    divsur: DivsurInput | None = None, mc_flux: McFluxInput | None = None) -> SymmetryInputs:
    """Collect the symmetry inputs for ``barrier`` (a name or a :class:`~tckdb_mess.mess_input.Barrier`).

    ``tst``, ``divsur`` and ``mc_flux`` are the VaReCoF inputs of a VRC-TST run (``tst.inp``, ``divsur.inp`` and the
    ``mc_flux.inp`` that made the flux file); leave them out for any other barrier.
    """
    found = mess.barrier(barrier) if isinstance(barrier, str) else barrier
    warnings: list[AdapterWarning] = []
    where = f"barrier.{found.name}"
    core_kind = None
    factor = None
    point_factors: tuple[float | None, ...] = ()
    if found.species is not None:
        core_kind = found.species.core.kind if found.species.core else None
        factor, _ = _own_symmetry(found.species)
        if factor is None:
            warn(warnings, W.SYMMETRY_FACTOR_NOT_STATED,
                 f"{mess.source}:{found.line}: barrier {found.name} states no SymmetryFactor; MESS would use its "
                 "default of 1, which the file does not state",
                 f"{where}.SymmetryFactor", path=mess.source, line=found.line, action="left_unset")
    elif found.variational is not None:
        point_factors = tuple(_own_symmetry(point)[0] for point in found.variational.points)
        warn(warnings, W.SYMMETRY_FACTOR_NOT_STATED,
             f"{mess.source}:{found.line}: variational barrier {found.name} states no SymmetryFactor at the barrier "
             "level; its points state theirs, see point_symmetry_factors",
             f"{where}.SymmetryFactor", path=mess.source, line=found.line, action="left_unset",
             note="the points' factors are exposed per point; no barrier-level value is chosen from them")
    if not found.bimolecular_partners:
        raise MessReadError(
            E.SYMMETRY_NO_BIMOLECULAR_SIDE,
            f"barrier {found.name} connects {' and '.join(found.well_partners)}, both wells: it has no bimolecular "
            "fragments to read", path=mess.source, line=found.line)
    product = mess.bimolecular_named(found.bimolecular_partners[0])
    fragments = []
    for fragment in product.fragments:
        species = fragment.species
        own, source = _own_symmetry(species)
        fragments.append(FragmentSymmetry(
            name=fragment.name, kind=species.kind, core_kind=species.core.kind if species.core else None,
            symmetry_factor=own, source=source))
        if own is None and species.kind != "Atom":
            warn(warnings, W.SYMMETRY_FACTOR_NOT_STATED,
                 f"{mess.source}:{fragment.line}: fragment {fragment.name} states no SymmetryFactor; MESS would use "
                 "its default of 1, which the file does not state",
                 f"bimolecular.{product.name}.{fragment.name}.SymmetryFactor", path=mess.source,
                 line=fragment.line, action="left_unset")
    sampled = sampled_source = None
    if tst is not None and tst.face_weights is not None:
        if mc_flux is not None:
            sampled, sampled_source = facets_covered(tst, mc_flux), "tst.inp and mc_flux.inp"
        else:
            sampled, sampled_source = tst.facets_sampled, "tst.inp alone"
            warn(warnings, W.FACETS_SAMPLED_FROM_TST_ONLY,
                 f"{tst.source}: no mc_flux.inp was given, so facets_sampled is the sum of face_symm over the faces "
                 "tst.inp sampled; mc_flux sums only the faces of its own Face keyword, so the flux file may cover fewer",
                 "facets_sampled", path=tst.source, action="from_tst_inp_alone")
    return SymmetryInputs(
        barrier=found.name,
        core_kind=core_kind,
        master_equation_symmetry_factor=factor,
        fragments=tuple(fragments),
        identical_fragment_groups=identical_fragment_groups(product),
        facets_sampled=sampled,
        facets_total=divsur.facets_total if divsur is not None else None,
        point_symmetry_factors=point_factors,
        facets_sampled_source=sampled_source,
        warnings=tuple(warnings),
    )
