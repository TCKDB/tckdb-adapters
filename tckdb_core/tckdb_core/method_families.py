"""Method-family classification, imported from TCKDB's shipped classifier.

Used for two rules. The first is TCKDB's one-electron Hartree-Fock exemption in the kinetics energy-level
check applies only when the declared level's method is a ``wavefunction`` or ``multireference``
method (so DFT, named composites and unclassified names get none). The second is the adapters' own: a PNO
truncation is stated only on a level whose method it can act on (:func:`pno_truncation_applies`). The server
decides the first with
``classify_method``, which ships in ``tckdb_schemas.method_families`` since tckdb-schemas 0.174.
The adapter-side replica (the stop-gap) is retired; this module is only the adapter-facing surface.
"""

from __future__ import annotations

from tckdb_schemas.method_families import MethodFamily, classify_method, method_stem_key

#: Alias kept for callers that used the replica's name.
Family = MethodFamily

#: Families for which TCKDB exempts a one-electron Hartree-Fock link under the declared level.
ONE_ELECTRON_EXEMPT_FAMILIES = frozenset({MethodFamily.wavefunction, MethodFamily.multireference})


def method_family(name: str | None) -> MethodFamily:
    """The family of a method name; ``unclassified`` for ``None``, blank, or a name the table does not hold."""
    return classify_method(name).family


#: Spellings of Hartree-Fock on TCKDB's table (after the dispersion suffix and the identity-key folding). They all
#: classify as ``wavefunction``, so the family alone does not tell Hartree-Fock from a correlated method.
_HARTREE_FOCK_KEYS = frozenset({"hf", "uhf", "rhf", "rohf"})


def is_hartree_fock(name: str | None) -> bool:
    """Whether ``name`` is Hartree-Fock (``HF``, ``UHF``, ``RHF``, ``ROHF``; a dispersion suffix is read through)."""
    return isinstance(name, str) and bool(name.strip()) and method_stem_key(name) in _HARTREE_FOCK_KEYS


def pno_truncation_applies(name: str | None) -> bool:
    """Whether a PNO truncation can act on the energy of a calculation at method ``name``.

    A PNO truncation controls the local correlation step. Hartree-Fock has none, and a density functional
    (family ``dft``) has no PNO-truncated wavefunction step either, so neither carries one. Every other method,
    including a name the table does not classify, keeps whatever the job states: the table cannot show that the
    truncation is without effect there.
    """
    return not (is_hartree_fock(name) or method_family(name) is MethodFamily.dft)
