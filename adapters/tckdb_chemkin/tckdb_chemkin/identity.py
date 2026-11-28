"""Stage 3: species identity resolution (the crux, spec §5).

CHEMKIN carries no structure, so every species name must be mapped to a
``(canonical SMILES, charge, multiplicity)`` identity. **We never guess.** A
name that cannot be resolved through one of the accepted structure-map sources
is a hard error, and the run aborts before any upload (all-or-nothing identity).

Structure-map sources, in priority order (spec §5):
  1. User-supplied CSV map (``name,smiles,charge,multiplicity``; the charge
     may be left empty, the multiplicity may not).
  2. RMG ``species_dictionary.txt`` (adjacency lists -> RDKit -> SMILES).
  3. Inline ``! SMILES=...`` structure comments on SPECIES declarations.
  4. A small built-in table for unambiguous bath gases (AR, HE, NE, N2).

A multiplicity is never derived from a SMILES: the same structure can be a
singlet or a triplet (O=O, [C]=O), and a radical count cannot tell which. A CSV
row states it in its fourth column, an inline comment states it with
``MULT=<n>``, an RMG adjacency list states it with its ``multiplicity`` line (or,
when the line is absent, by the format's own rule of unpaired electrons + 1), and
the bath-gas table carries it. A CSV row or comment that states none is refused,
with every affected species listed in one error.

RDKit is confined to this module (the parser stays dependency-light).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from rdkit import Chem
from rdkit.Chem import rdMolDescriptors

from .ast import Mechanism, SpeciesDecl, ThermoEntry

_BOM = "\ufeff"  # a UTF-8 byte-order mark left at the top of a decoded file

_BOND_TYPES = {
    "S": Chem.BondType.SINGLE,
    "D": Chem.BondType.DOUBLE,
    "T": Chem.BondType.TRIPLE,
    "Q": Chem.BondType.QUADRUPLE,
    "B": Chem.BondType.AROMATIC,
}


@dataclass(frozen=True)
class MissingMultiplicity:
    """A species a structure source names without a multiplicity.

    It carries no multiplicity and no identity payload, so it cannot be sent by
    mistake: using it as a resolved species fails.

    :param name: The CHEMKIN species name.
    :param source: ``"csv"`` (a species-map row) or ``"comment"`` (a ``SMILES=``
        comment on the SPECIES entry).
    :param row: The line number of the species-map row; ``None`` for a comment.
    """

    name: str
    source: str
    row: int | None = None


def _plain(text: str) -> str:
    """User text for an error message, with non-ASCII characters escaped (no added quotes)."""
    return text.encode("ascii", "backslashreplace").decode("ascii")


def _missing_multiplicity_line(item: MissingMultiplicity) -> str:
    name = _plain(item.name)
    if item.source == "csv":
        return (
            f"  {name}: species-map row {item.row} has no multiplicity. "
            "Add it as the fourth column of that row "
            "(name,smiles,charge,multiplicity; charge may be left empty)."
        )
    return (
        f"  {name}: the structure comment on SPECIES entry {name} "
        "has SMILES= and no MULT=. Add MULT=<n> to that comment."
    )


class IdentityResolutionError(ValueError):
    """Raised (fail-loud) when identity cannot be resolved for all species.

    :param unmapped: Species names no source could resolve.
    :param mismatches: ``name -> (resolved_formula, thermo_formula)`` for
        species whose resolved structure disagrees with the NASA composition.
    :param missing_multiplicity: Species a CSV row or comment names with a
        structure but no multiplicity. The message says where to state it and
        names no value.
    """

    def __init__(
        self,
        unmapped: list[str] | None = None,
        mismatches: dict[str, tuple[str, str]] | None = None,
        missing_multiplicity: list[MissingMultiplicity] | None = None,
    ) -> None:
        self.unmapped = sorted(unmapped or [])
        self.mismatches = mismatches or {}
        self.missing_multiplicity = sorted(missing_multiplicity or [], key=lambda m: m.name)
        parts: list[str] = []
        if self.unmapped:
            parts.append(
                "Unmapped species (no structure map entry): "
                + ", ".join(_plain(n) for n in self.unmapped)
            )
        if self.mismatches:
            detail = "; ".join(
                f"{_plain(name)}: resolved={_plain(res)} vs thermo={_plain(thm)}"
                for name, (res, thm) in sorted(self.mismatches.items())
            )
            parts.append("Formula mismatches: " + detail)
        if self.missing_multiplicity:
            lines = [
                f"Multiplicity not stated for {len(self.missing_multiplicity)} species. "
                "The adapter does not derive a multiplicity from a SMILES; "
                "state it and run again:"
            ]
            lines.extend(_missing_multiplicity_line(m) for m in self.missing_multiplicity)
            parts.append("\n".join(lines))
        super().__init__(
            " | ".join(parts) or "Identity resolution failed."
        )


@dataclass
class ResolvedSpecies:
    """A CHEMKIN name resolved to a TCKDB identity."""

    name: str
    smiles: str
    charge: int
    multiplicity: int
    formula: dict[str, int]
    source: str  # "csv" | "rmg_dict" | "comment" | "bath_gas"
    molecule_kind: str = "molecule"

    def identity_payload(self) -> dict:
        """Return the SpeciesEntryIdentityPayload dict for upload."""
        return {
            "molecule_kind": self.molecule_kind,
            "smiles": self.smiles,
            "charge": self.charge,
            "multiplicity": self.multiplicity,
        }


# ---------------------------------------------------------------------------
# Built-in bath gases (unambiguous inerts, spec §5 source 4)
# ---------------------------------------------------------------------------

# name -> (SMILES, multiplicity). Closed-shell singlets, written here and not derived.
_BATH_GASES: dict[str, tuple[str, int]] = {
    "AR": ("[Ar]", 1),
    "HE": ("[He]", 1),
    "NE": ("[Ne]", 1),
    "N2": ("N#N", 1),
}


# ---------------------------------------------------------------------------
# RDKit helpers
# ---------------------------------------------------------------------------


def _formula_from_mol(mol: Chem.Mol) -> dict[str, int]:
    """Element symbol (upper-case) -> atom count, including hydrogens."""
    counts: dict[str, int] = {}
    mol_h = Chem.AddHs(mol)
    for atom in mol_h.GetAtoms():
        sym = atom.GetSymbol().upper()
        counts[sym] = counts.get(sym, 0) + 1
    return counts


def _read_smiles(smiles: str) -> tuple[Chem.Mol, str, int, dict[str, int]]:
    """Parse a SMILES; return the molecule, its canonical SMILES, formal charge and formula."""
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        raise ValueError(f"RDKit could not parse SMILES {ascii(smiles)}.")
    return mol, Chem.MolToSmiles(mol), Chem.GetFormalCharge(mol), _formula_from_mol(mol)


def _electron_count(mol: Chem.Mol, charge: int) -> int:
    """Electrons of ``mol`` (hydrogens included) at the given net charge."""
    return sum(a.GetAtomicNum() for a in Chem.AddHs(mol).GetAtoms()) - charge


def _multiplicity_from_token(token: str, where: str) -> int:
    """Read a stated multiplicity: a whole number >= 1 written with ASCII digits."""
    if not re.fullmatch(r"[0-9]+", token) or int(token) < 1:
        raise ValueError(f"{where}: multiplicity {ascii(token)} is not a whole number >= 1.")
    return int(token)


def _check_multiplicity(mult: int, *, electrons: int, structure: str, charge: int, where: str) -> None:
    """Refuse a multiplicity that cannot fit the electron count (parity, upper bound)."""
    even = electrons % 2 == 0
    if mult > electrons + 1:
        raise ValueError(
            f"{where}: multiplicity {mult} is higher than the electron count of the structure "
            f"{ascii(structure)} at charge {charge} allows."
        )
    if mult < 1 or even != (mult % 2 == 1):
        raise ValueError(
            f"{where}: multiplicity {mult} disagrees with the structure {ascii(structure)} "
            f"at charge {charge} ({electrons} electrons need an {'odd' if even else 'even'} multiplicity)."
        )


def species_from_smiles(
    name: str,
    smiles: str,
    charge: int | None = None,
    *,
    multiplicity: int,
    source: str = "csv",
    where: str | None = None,
) -> ResolvedSpecies:
    """Build a :class:`ResolvedSpecies` from a SMILES string and a stated multiplicity.

    The multiplicity is required and is never derived from the structure. The
    charge defaults to the SMILES formal charge. The multiplicity is checked
    against the electron count at the charge that is sent. ``where`` names the
    place the values came from in an error message.
    """
    mol, canonical, formal_charge, formula = _read_smiles(smiles)
    sent_charge = charge if charge is not None else formal_charge
    _check_multiplicity(
        multiplicity,
        electrons=_electron_count(mol, sent_charge),
        structure=smiles,
        charge=sent_charge,
        where=where or f"Species {ascii(name)}",
    )
    return ResolvedSpecies(
        name=name,
        smiles=canonical,
        charge=sent_charge,
        multiplicity=multiplicity,
        formula=formula,
        source=source,
    )


# ---------------------------------------------------------------------------
# RMG adjacency-list parsing
# ---------------------------------------------------------------------------

_ATOM_RE = re.compile(
    r"^\s*(\d+)\s+"  # index
    r"(?:\*\d+\s+)?"  # optional RMG atom label (*1, *2, ...): a reaction-site mark, no chemistry
    r"([A-Z][a-z]?)\s+"  # element
    r"u(-?\d+)\s+"  # unpaired electrons
    r"p(-?\d+)\s+"  # lone pairs
    r"c([+-]?\d+)"  # formal charge, signed as RMG writes it (c0, c+1, c-1)
    r"(?:\s+i(\d+))?"  # optional isotope mass number (i13): carried into the SMILES
    r"((?:\s*\{\d+,\s*[SDTQB]\})*)\s*$"  # bond list, nothing else
)
# Any line that opens like an atom (an index, then something). Such a line is
# an error if the parser above does not accept it, never something to skip.
_ATOM_LIKE_RE = re.compile(r"^\s*\d+\s+\S")
# The keyword lines RMG's molecule adjacency-list reader accepts besides the
# multiplicity line: ``metal <name>`` and ``facet <name>``.
_KEYWORD_LINE_RE = re.compile(r"^\s*(?:metal|facet)\s+[A-Za-z0-9_]+\s*$")
_BOND_RE = re.compile(r"\{(\d+),\s*([SDTQB])\}")


def _adjlist_to_species(
    name: str, atom_lines: list[str], stated_multiplicity: int | None = None
) -> ResolvedSpecies:
    """Convert one RMG adjacency-list block into a :class:`ResolvedSpecies`.

    The block's ``multiplicity`` line is used when present. Without it the
    multiplicity is unpaired electrons + 1, the rule the RMG format defines for an
    absent line. Either way it is checked against the electron count.
    """
    rw = Chem.RWMol()
    idx_map: dict[int, int] = {}
    parsed: list[tuple[int, int, list[tuple[int, str]]]] = []
    total_u = 0

    for line in atom_lines:
        m = _ATOM_RE.match(line)
        if not m:
            raise ValueError(f"Malformed adjacency-list atom line: {ascii(line)}")
        idx = int(m.group(1))
        element = m.group(2)
        u = int(m.group(3))
        c = int(m.group(5))
        bonds = [(int(a), b) for a, b in _BOND_RE.findall(m.group(7))]
        total_u += u
        atom = Chem.Atom(element)
        if m.group(6) is not None:
            # An isotope tag is chemistry (13CH4 is not CH4): keep it in the SMILES.
            atom.SetIsotope(int(m.group(6)))
        atom.SetFormalCharge(c)
        atom.SetNumRadicalElectrons(u)
        atom.SetNoImplicit(True)
        idx_map[idx] = rw.AddAtom(atom)
        parsed.append((idx, u, bonds))

    seen: set[tuple[int, int]] = set()
    for idx, _u, bonds in parsed:
        for other, btype in bonds:
            key = (min(idx, other), max(idx, other))
            if key in seen:
                continue
            seen.add(key)
            rw.AddBond(idx_map[idx], idx_map[other], _BOND_TYPES[btype])

    mol = rw.GetMol()
    Chem.SanitizeMol(mol)
    formula = _formula_from_mol(mol)  # explicit H already present
    # Drop explicit H to the implicit-count canonical form (matches TCKDB
    # identity), but skip RemoveHs when there is no heavy atom (e.g. the H
    # atom) — RDKit would only warn and leave it unchanged anyway.
    has_heavy = any(a.GetAtomicNum() > 1 for a in mol.GetAtoms())
    canonical = Chem.MolToSmiles(Chem.RemoveHs(mol) if has_heavy else mol)
    charge = Chem.GetFormalCharge(mol)
    if stated_multiplicity is None:
        multiplicity = total_u + 1
        where = f"Species {ascii(name)} (species dictionary)"
    else:
        multiplicity = stated_multiplicity
        where = f"Species {ascii(name)} (multiplicity line in the species dictionary)"
        if multiplicity > total_u + 1:
            raise ValueError(
                f"{where}: multiplicity {multiplicity} disagrees with the {total_u} "
                "unpaired electrons the atom lines state."
            )
    _check_multiplicity(
        multiplicity,
        electrons=_electron_count(mol, charge),
        structure=canonical,
        charge=charge,
        where=where,
    )
    return ResolvedSpecies(
        name=name,
        smiles=canonical,
        charge=charge,
        multiplicity=multiplicity,
        formula=formula,
        source="rmg_dict",
    )


def parse_species_dictionary(text: str) -> dict[str, ResolvedSpecies]:
    """Parse an RMG ``species_dictionary.txt`` into name -> ResolvedSpecies.

    Blocks are separated by blank lines. The first non-atom line of a block is
    the species label. An optional ``multiplicity N`` line is used when present:
    it must be one whole number >= 1, fit the electron count and not exceed the
    summed unpaired electrons + 1. When it is absent the format's rule applies
    (unpaired electrons + 1). Every other line after the label must be an atom
    line or a ``metal``/``facet`` keyword line; anything else is refused, so a
    mistyped multiplicity line cannot be dropped. A block with no label line is
    refused.
    """
    text = text.removeprefix(_BOM)
    resolved: dict[str, ResolvedSpecies] = {}
    block: list[str] = []

    def flush(block_lines: list[str]) -> None:
        lines = [ln for ln in block_lines if ln.strip()]
        if not lines:
            return
        label = lines[0].strip()
        if _ATOM_LIKE_RE.match(label) or label.split(None, 1)[0].lower() == "multiplicity":
            raise ValueError(
                f"Species dictionary block has no label line (its first line is {ascii(label)}); "
                "the first line of a block is the species label."
            )
        atom_lines = []
        stated: int | None = None
        for ln in lines[1:]:
            if _ATOM_RE.match(ln):
                atom_lines.append(ln)
            elif ln.split(None, 1)[0].lower() == "multiplicity":
                where = f"Species {ascii(label)} (multiplicity line in the species dictionary)"
                if stated is not None:
                    raise ValueError(f"{where}: more than one multiplicity line.")
                tokens = ln.split()[1:]
                if len(tokens) != 1:
                    raise ValueError(
                        f"{where}: expected 'multiplicity <n>' with one whole number, "
                        f"got {ascii(ln.strip())}."
                    )
                stated = _multiplicity_from_token(tokens[0], where)
            elif _KEYWORD_LINE_RE.match(ln):
                # RMG's molecule reader accepts ``metal <name>`` and ``facet <name>``
                # lines beside the atoms. They state no spin and nothing here uses them.
                continue
            elif _ATOM_LIKE_RE.match(ln):
                raise ValueError(
                    f"Malformed adjacency-list atom line in species {ascii(label)}: "
                    f"{ascii(ln.strip())} (expected 'index element uN pN cN {{bonds}}'; "
                    "the line is not skipped, because dropping an atom would change "
                    "the species)."
                )
            else:
                raise ValueError(
                    f"Unrecognised line in species {ascii(label)}: {ascii(ln.strip())} "
                    "(expected an atom line, 'multiplicity <n>', 'metal <name>' or "
                    "'facet <name>'; the line is not skipped, because it may be a "
                    "mistyped multiplicity)."
                )
        if not atom_lines:
            return
        resolved[label] = _adjlist_to_species(label, atom_lines, stated)

    for raw in text.splitlines():
        if raw.strip() == "":
            flush(block)
            block = []
        else:
            # Skip pure comment lines.
            if raw.lstrip().startswith(("//", "#")):
                continue
            block.append(raw)
    flush(block)
    return resolved


# ---------------------------------------------------------------------------
# CSV / inline-comment maps
# ---------------------------------------------------------------------------


def parse_species_map_csv(text: str) -> dict[str, ResolvedSpecies | MissingMultiplicity]:
    """Parse a ``name,smiles,charge,multiplicity`` CSV map (charge may be empty).

    Blank lines and ``#``-comment lines are skipped; an optional header row
    whose first cell is ``name`` (case-insensitive) is ignored. A row whose
    fourth cell is empty or absent maps to a :class:`MissingMultiplicity`; it is
    refused only if the mechanism resolves that name through the map. A stated
    multiplicity is checked here, on any row: a whole number >= 1 whose parity
    fits the electron count at the charge that is sent and does not exceed the
    electron count + 1. A second row for a name is refused.
    """
    text = text.removeprefix(_BOM)
    resolved: dict[str, ResolvedSpecies | MissingMultiplicity] = {}
    rows: dict[str, int] = {}
    for line_no, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        cells = [c.strip() for c in line.split(",")]
        # Skip an optional header row (``name,smiles,...``) wherever it appears
        # (a leading ``#`` comment can push it past line 1).
        if cells[0].lower() == "name" and len(cells) > 1 and cells[1].lower() == "smiles":
            continue
        if len(cells) < 2 or not cells[0] or not cells[1]:
            raise ValueError(
                f"Species-map row {line_no} needs at least name,smiles: {ascii(raw)}"
            )
        name = cells[0]
        smiles = cells[1]
        if name in rows:
            raise ValueError(
                f"Species {ascii(name)} is mapped twice in the species map (rows {rows[name]} and {line_no}); "
                "keep one row."
            )
        rows[name] = line_no
        charge = None
        if len(cells) > 2 and cells[2]:
            try:
                charge = int(cells[2])
            except ValueError:
                raise ValueError(
                    f"Species {ascii(name)} (species-map row {line_no}): charge {ascii(cells[2])} "
                    "is not a whole number."
                ) from None
        if len(cells) > 3 and cells[3]:
            where = f"Species {ascii(name)} (species-map row {line_no})"
            resolved[name] = species_from_smiles(
                name,
                smiles,
                charge,
                multiplicity=_multiplicity_from_token(cells[3], where),
                source="csv",
                where=where,
            )
        else:
            _read_smiles(smiles)  # an unparsable SMILES is a broken file, not a missing value
            resolved[name] = MissingMultiplicity(name, "csv", line_no)
    return resolved


# The key is a whole token (``CANONICAL_SMILES=`` is not it), like ``MULT=``.
_COMMENT_SMILES_RE = re.compile(r"(?<![\w])SMILES\s*[:=]\s*(\S+)", re.IGNORECASE)
# ``MULT=<m>``: the spin multiplicity a TCKDB CHEMKIN export writes on every
# species comment, so a structure shared by two spin states stays two species.
# The key is a whole token (``STEREO_MULT=`` is not it) and case-insensitive,
# like ``SMILES=``. The value is read as a token and validated below.
_COMMENT_MULT_RE = re.compile(r"(?<![\w])MULT\s*=\s*(\S+)", re.IGNORECASE)


def _from_inline_comment(decl: SpeciesDecl) -> ResolvedSpecies | MissingMultiplicity | None:
    if not decl.comment:
        return None
    smiles_tokens = _COMMENT_SMILES_RE.findall(decl.comment)
    if not smiles_tokens:
        return None
    where = f"Species {ascii(decl.name)} (MULT= in the structure comment)"
    # Two statements of one key cannot both be sent, and picking by position
    # would be a guess.
    if len(smiles_tokens) > 1:
        raise ValueError(
            f"Species {ascii(decl.name)} (structure comment): more than one SMILES= token; keep one."
        )
    mult_tokens = _COMMENT_MULT_RE.findall(decl.comment)
    if len(mult_tokens) > 1:
        raise ValueError(f"{where}: more than one MULT= token; keep one.")
    smiles = smiles_tokens[0]
    if not mult_tokens:
        _read_smiles(smiles)  # an unparsable SMILES is still an error
        return MissingMultiplicity(decl.name, "comment")
    return species_from_smiles(
        decl.name,
        smiles,
        multiplicity=_multiplicity_from_token(mult_tokens[0], where),
        source="comment",
        where=where,
    )


def _bath_gas(name: str) -> ResolvedSpecies | None:
    entry = _BATH_GASES.get(name.upper())
    if entry is None:
        return None
    smiles, multiplicity = entry
    return species_from_smiles(name, smiles, multiplicity=multiplicity, source="bath_gas")


# ---------------------------------------------------------------------------
# Resolver
# ---------------------------------------------------------------------------


@dataclass
class IdentityResolver:
    """Resolves CHEMKIN names to identities across the accepted sources.

    Later-added sources have *lower* priority: CSV map first, then the RMG
    dictionary, then inline comments, then the built-in bath-gas table.
    """

    csv_map: dict[str, ResolvedSpecies | MissingMultiplicity] = field(default_factory=dict)
    rmg_dict: dict[str, ResolvedSpecies] = field(default_factory=dict)
    allow_pseudo: bool = False

    def _lookup(self, decl: SpeciesDecl) -> ResolvedSpecies | MissingMultiplicity | None:
        """The first source that knows the name; a source that names it without a
        multiplicity is returned as a marker, never passed over for a later source."""
        name = decl.name
        if name in self.csv_map:
            return self.csv_map[name]
        if name in self.rmg_dict:
            return self.rmg_dict[name]
        from_comment = _from_inline_comment(decl)
        if from_comment is not None:
            return from_comment
        bath = _bath_gas(name)
        if bath is not None:
            return bath
        if self.allow_pseudo:
            return ResolvedSpecies(
                name=name,
                smiles=name,
                charge=0,
                multiplicity=1,
                formula={},
                source="pseudo",
                molecule_kind="pseudo",
            )
        return None

    def resolve_one(self, decl: SpeciesDecl) -> ResolvedSpecies | None:
        found = self._lookup(decl)
        if isinstance(found, MissingMultiplicity):
            raise IdentityResolutionError(missing_multiplicity=[found])
        return found

    def resolve_mechanism(self, mech: Mechanism) -> dict[str, ResolvedSpecies]:
        """Resolve every SPECIES name; fail loud with the full unmapped list and
        the full list of species whose multiplicity is not stated.

        Also cross-checks each resolved structure's formula against the NASA
        thermo composition (spec §5) and raises on any mismatch.
        """
        resolved: dict[str, ResolvedSpecies] = {}
        unmapped: list[str] = []
        missing: list[MissingMultiplicity] = []

        # Ensure we cover species referenced in reactions/thermo too, not just
        # the SPECIES block, by seeding declarations for any extra names.
        decls: dict[str, SpeciesDecl] = {s.name: s for s in mech.species}
        extra_names: set[str] = set()
        for rxn in mech.reactions:
            extra_names.update(rxn.reactant_names)
            extra_names.update(rxn.product_names)
            extra_names.update(rxn.efficiencies.keys())
            if rxn.falloff_collider and rxn.falloff_collider.upper() != "M":
                extra_names.add(rxn.falloff_collider)
        for name in extra_names:
            decls.setdefault(name, SpeciesDecl(name=name))

        for name, decl in decls.items():
            res = self._lookup(decl)
            if res is None:
                unmapped.append(name)
            elif isinstance(res, MissingMultiplicity):
                missing.append(res)
            else:
                resolved[name] = res

        if unmapped or missing:
            raise IdentityResolutionError(unmapped=unmapped, missing_multiplicity=missing)

        mismatches = _formula_cross_check(resolved, mech.thermo)
        if mismatches:
            raise IdentityResolutionError(mismatches=mismatches)

        return resolved


def _fmt_formula(counts: dict[str, int]) -> str:
    return "".join(f"{sym}{counts[sym]}" for sym in sorted(counts))


def _formula_cross_check(
    resolved: dict[str, ResolvedSpecies],
    thermo: dict[str, ThermoEntry],
) -> dict[str, tuple[str, str]]:
    """Return name -> (resolved_formula, thermo_formula) for any mismatch."""
    mismatches: dict[str, tuple[str, str]] = {}
    for name, species in resolved.items():
        entry = thermo.get(name)
        if entry is None or not entry.composition:
            continue
        res_norm = {k: v for k, v in species.formula.items() if v}
        thm_norm = {k.upper(): v for k, v in entry.composition.items() if v}
        # Ignore elements the thermo card zero-pads (e.g. trailing E/0).
        if res_norm != thm_norm:
            mismatches[name] = (_fmt_formula(res_norm), _fmt_formula(thm_norm))
    return mismatches
