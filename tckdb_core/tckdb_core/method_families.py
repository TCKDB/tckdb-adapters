"""Method-family classification, imported from TCKDB's shipped classifier, and the spin-prefix rule of its level reading.

Used for three rules. The first is TCKDB's one-electron Hartree-Fock exemption in the kinetics energy-level
check, which applies only when the declared level's method is a ``wavefunction`` or ``multireference``
method (so DFT, named composites and unclassified names get none). The second is the adapters' own: a PNO
truncation is stated only on a level whose method it can act on (:func:`pno_truncation_applies`). The server
decides the first with ``classify_method``, which ships in ``tckdb_schemas.method_families`` since tckdb-schemas 0.174;
the adapter-side replica (the stop-gap) is retired and this part is only the adapter-facing surface.

The third is :func:`strip_spin_prefix` (with :func:`spin_prefix_in_doubt`): how TCKDB's level reading names a route
method that carries a ``u``, ``r`` or ``ro`` spin prefix. That rule exists only in the backend
(``app/services/parameter_reconciliation.py``), so it is a replica here, with ``BACKEND_SPIN_PREFIXES`` and
``BACKEND_NOT_SPIN_PREFIXED``, and ``tests/test_method_families.py`` compares it with the backend source.
"""

from __future__ import annotations

from tckdb_schemas.method_families import CLASSIFICATION, MethodFamily, classify_method, method_stem_key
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


#: The spin prefixes TCKDB's backend reads off a route method, tried in this order (``ro`` before ``r``).
#: A replica of ``_SPIN_PREFIXES`` in the backend's ``app/services/parameter_reconciliation.py``, which only the backend
#: holds; ``tests/test_method_families.py`` compares it with the backend's source.
BACKEND_SPIN_PREFIXES: tuple[str, ...] = ("ro", "u", "r")

#: Functionals whose names merely start with ``r`` or ``u``: not a spin prefix on a shorter method. A replica of
#: ``_NOT_SPIN_PREFIXED`` in the same backend module, compared with its source by the same test.
BACKEND_NOT_SPIN_PREFIXED = frozenset(
    {
        "r2scan", "r2scan-3c", "r2scan0", "r2scan50", "r2scanh", "rscan", "revpbe", "revpbe0", "revtpss", "revtpssh",
        "revdsd-pbep86", "revdsd-pbepbe", "rpbe", "rs2", "rs2c", "rs3", "rasscf", "rm1", "reaxff", "uff",
    }
)


def strip_spin_prefix(method: str) -> str:
    """The method as TCKDB's level reading names it: a ``ro``, ``u`` or ``r`` prefix read through, else as written.

    The backend compares a route method under every spelling ``_method_keys`` yields; the one the prefix adds is
    this. A prefix is read through only when the rest is a method in TCKDB's table and the whole name is not one of
    :data:`BACKEND_NOT_SPIN_PREFIXED` (``rpbe`` is not ``pbe``). So ``ub3lyp`` gives ``b3lyp``, ``uhf`` and ``rohf``
    give ``hf``, ``ub2plypd3`` gives ``b2plypd3``, and ``r2scan`` stays ``r2scan``. Any other name, classified or not,
    is returned as written (lower case), never changed. ``tests/test_method_families.py`` runs the backend's own
    ``_method_keys`` over a corpus where the backend source is available.
    """
    name = method.strip().lower()
    key = method_identity_key(name)
    if key not in BACKEND_NOT_SPIN_PREFIXED:
        for prefix in BACKEND_SPIN_PREFIXES:
            if key.startswith(prefix) and method_identity_key(key[len(prefix):]) in CLASSIFICATION:
                return method_identity_key(key[len(prefix):])
    return name


def spin_prefix_in_doubt(method: str) -> bool:
    """Whether ``method`` starts like a spin prefix that :func:`strip_spin_prefix` did not read, and TCKDB's table
    does not know the name either (``uqwerty``): the prefix could be a reference or a letter of the method's name.
    """
    name = method.strip().lower()
    key = method_identity_key(name)
    if strip_spin_prefix(name) != name or key in BACKEND_NOT_SPIN_PREFIXED or key in CLASSIFICATION:
        return False
    return any(key.startswith(prefix) and len(key) > len(prefix) for prefix in BACKEND_SPIN_PREFIXES)
