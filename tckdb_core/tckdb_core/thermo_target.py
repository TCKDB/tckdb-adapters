"""The ``thermodynamic_target`` block of a thermo record.

TCKDB accepts a thermo record that states no target, with the warning ``thermo_target_not_stated``,
and holds it back from approval until one is stated. It never defaults or infers one, and it still
refuses a block that contradicts itself. ``equilibrium_ensemble`` says the values describe the
species' thermally equilibrated conformer ensemble; ``single_conformer`` says they describe one
conformer, named by ``conformer_key`` (a conformer of the same upload) or, on the standalone thermo
route only, by ``conformer_group_ref``. The rule that each kind names a conformer or none is the one
``tckdb-schemas`` ships; this module builds the block and asks that rule.

Deciding which kind a record states is the producer's job; it reads facts only its own source has.
"""

from __future__ import annotations

from tckdb_schemas.thermo_declarations import ThermoTargetKind, thermo_target_error

__all__ = ["EQUILIBRIUM_ENSEMBLE", "SINGLE_CONFORMER", "thermodynamic_target"]

EQUILIBRIUM_ENSEMBLE: str = ThermoTargetKind.equilibrium_ensemble.value
SINGLE_CONFORMER: str = ThermoTargetKind.single_conformer.value


def thermodynamic_target(
    kind: str,
    *,
    conformer_key: str | None = None,
    conformer_group_ref: str | None = None,
    declared_by: str | None = None,
) -> dict[str, str]:
    """The ``thermodynamic_target`` block for ``kind``, with only the fields that are given.

    ``declared_by`` is left out unless given (TCKDB reads an omitted one as the depositor's own
    statement).

    :raises ValueError: the block contradicts itself under TCKDB's rule (an unknown kind, a
        ``single_conformer`` that names no conformer or two, an ``equilibrium_ensemble`` that
        names one).
    """
    block: dict[str, str] = {"kind": kind}
    if conformer_key is not None:
        block["conformer_key"] = conformer_key
    if conformer_group_ref is not None:
        block["conformer_group_ref"] = conformer_group_ref
    if declared_by is not None:
        block["declared_by"] = declared_by
    error = thermo_target_error(block)
    if error is not None:
        code, message = error
        raise ValueError(f"{code}: {message}")
    return block
