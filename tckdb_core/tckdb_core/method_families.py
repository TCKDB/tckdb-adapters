"""Method-family classification, imported from TCKDB's shipped classifier, and the name TCKDB's level reading gives a route method.

Used for three rules. The first is TCKDB's one-electron Hartree-Fock exemption in the kinetics energy-level
check, which applies only when the declared level's method is a ``wavefunction`` or ``multireference``
method (so DFT, named composites and unclassified names get none). The second is the adapters' own: a PNO
truncation is stated only on a level whose method it can act on (:func:`pno_truncation_applies`). The server
decides the first with ``classify_method``, which ships in ``tckdb_schemas.method_families`` since tckdb-schemas 0.174;
the adapter-side replica (the stop-gap) is retired and this part is only the adapter-facing surface.

The third is :func:`level_method_name` (with :func:`spin_prefix_in_doubt`): how TCKDB's level reading names a route
method that carries a ``u``, ``r`` or ``ro`` spin prefix. TCKDB ships that rule since tckdb-schemas 0.221
(``tckdb_schemas.method_keys.method_comparison_keys``), so there is no copy of it here: the name is read off the keys
TCKDB compares the method under.
"""

from __future__ import annotations

from tckdb_schemas.method_families import CLASSIFICATION, SPIN_PREFIXES, MethodFamily, classify_method, method_stem_key
from tckdb_schemas.method_keys import NOT_SPIN_PREFIXED, method_comparison_keys
from tckdb_schemas.method_names import method_identity_key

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


def spin_prefix_read(method: str) -> tuple[str, str]:
    """``(prefix, rest)``: the ``ro``, ``r`` or ``u`` TCKDB reads off ``method`` and what is left, else ``("", key)``.

    TCKDB reads a prefix exactly when the name minus it is a key of
    :func:`tckdb_schemas.method_keys.method_comparison_keys` (so ``rpbe``, ``r2scan`` and ``rocbs-qb3``, which
    ``NOT_SPIN_PREFIXED`` lists, and a name its table lacks, read none). ``rest`` is the identity key of what is
    left; with no prefix read it is the identity key of the whole name.
    """
    name = method.strip().lower()
    key = method_identity_key(name)
    keys = method_comparison_keys(name)
    for prefix in SPIN_PREFIXES:
        if key.startswith(prefix):
            rest = method_identity_key(key[len(prefix):])
            if rest in keys:
                return prefix, rest
    return "", key


def level_method_name(method: str) -> str:
    """The method as TCKDB's level reading names it: a ``ro``, ``r`` or ``u`` prefix read through, else as written.

    TCKDB compares a route method under the keys of :func:`tckdb_schemas.method_keys.method_comparison_keys`, which
    include the name minus a spin prefix exactly when TCKDB reads one (the rest is a method in its table and the name is
    not one of ``NOT_SPIN_PREFIXED``). This is that key: ``ub3lyp`` gives ``b3lyp``, ``uhf`` and ``rohf`` give
    ``hf``, ``ub2plypd3`` gives ``b2plypd3``, while ``rpbe``, ``r2scan`` and ``rocbs-qb3`` (a recipe of its own, not
    ``cbs-qb3``) stay as written. Any other name, classified or not, is returned as written (lower case), never
    changed. The rule is TCKDB's and is not decided here: the keys are asked for with no dispersion stated apart, so
    a dispersion suffix, a core option and an ``RI`` form are left on the name.
    """
    prefix, rest = spin_prefix_read(method)
    return rest if prefix else method.strip().lower()


def spin_prefix_in_doubt(method: str) -> bool:
    """Whether ``method`` starts like a spin prefix that :func:`level_method_name` did not read, and TCKDB's table
    does not know the name either (``uqwerty``): the prefix could be a reference or a letter of the method's name.
    """
    name = method.strip().lower()
    key = method_identity_key(name)
    if level_method_name(name) != name or key in NOT_SPIN_PREFIXED or key in CLASSIFICATION:
        return False
    return any(key.startswith(prefix) and len(key) > len(prefix) for prefix in SPIN_PREFIXES)
